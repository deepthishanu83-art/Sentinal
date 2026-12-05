import argparse
import asyncio
import json
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Optional

import docker
import httpx

from . import database
from shared.schemas import ServiceHealth

ROOT_DIR = Path(__file__).resolve().parent.parent
DEPENDENCY_GRAPH_PATH = ROOT_DIR / "target-stack" / "dependency_graph.json"

HTTP_HEALTH_ENDPOINTS = {
    "web-api": "http://localhost:8001/health",
    "orders-api": "http://localhost:8002/health",
}


def load_services() -> dict[str, dict[str, Any]]:
    """Load service definitions from target-stack/dependency_graph.json."""
    data = json.loads(DEPENDENCY_GRAPH_PATH.read_text(encoding="utf-8"))
    return data["services"]


def compute_cpu_percent(stats: dict[str, Any]) -> float:
    """Compute container CPU usage percentage from Docker stats delta."""
    cpu_stats = stats.get("cpu_stats", {})
    precpu_stats = stats.get("precpu_stats", {})

    cpu_usage = cpu_stats.get("cpu_usage", {})
    precpu_usage = precpu_stats.get("cpu_usage", {})

    cpu_delta = cpu_usage.get("total_usage", 0) - precpu_usage.get("total_usage", 0)
    system_delta = cpu_stats.get("system_cpu_usage", 0) - precpu_stats.get("system_cpu_usage", 0)

    if system_delta <= 0 or cpu_delta < 0:
        return 0.0

    online_cpus = (
        cpu_stats.get("online_cpus")
        or len(cpu_usage.get("percpu_usage") or [])
        or 1
    )
    return round((cpu_delta / system_delta) * online_cpus * 100.0, 2)


def compute_memory_mb(stats: dict[str, Any]) -> tuple[float, float]:
    """Compute (memory_mb, memory_limit_mb) from Docker memory_stats."""
    mem_stats = stats.get("memory_stats", {})
    usage = mem_stats.get("usage", 0)
    mem_detail = mem_stats.get("stats", {})
    cache = mem_detail.get("inactive_file", mem_detail.get("cache", 0))
    working_usage = max(0, usage - cache)
    limit = mem_stats.get("limit", 0)
    return (
        round(working_usage / (1024 * 1024), 2),
        round(limit / (1024 * 1024), 2),
    )


def inspect_container_sync(
    client: docker.DockerClient,
    service_name: str,
    since_ts: int,
) -> dict[str, Any]:
    """Inspect container status, resource stats, and recent logs synchronously."""
    containers = client.containers.list(
        all=True,
        filters={"label": f"com.docker.compose.service={service_name}"},
    )
    if not containers:
        return {
            "running": False,
            "cpu_percent": 0.0,
            "memory_mb": 0.0,
            "memory_limit_mb": 0.0,
            "logs": [],
        }

    container = containers[0]
    container.reload()
    running = container.status == "running"

    cpu_percent = 0.0
    memory_mb = 0.0
    memory_limit_mb = 0.0
    if running:
        stats = container.stats(stream=False)
        cpu_percent = compute_cpu_percent(stats)
        memory_mb, memory_limit_mb = compute_memory_mb(stats)

    raw_logs = container.logs(since=max(1, since_ts), timestamps=True, stdout=True, stderr=True)
    log_lines = [line for line in raw_logs.decode("utf-8", errors="replace").splitlines() if line.strip()]

    return {
        "running": running,
        "cpu_percent": cpu_percent,
        "memory_mb": memory_mb,
        "memory_limit_mb": memory_limit_mb,
        "logs": log_lines,
    }


def parse_log_line(service_name: str, raw_line: str) -> tuple[str, str, str, str]:
    """Extract (level, message, raw_json, timestamp) from a Docker log line."""
    # Docker timestamps=True prefixes each line with "<RFC3339> <content>"
    parts = raw_line.split(" ", 1)
    docker_ts = parts[0] if len(parts) == 2 else datetime.now(timezone.utc).isoformat()
    content = parts[1] if len(parts) == 2 else raw_line

    try:
        parsed = json.loads(content)
        level = str(parsed.get("level", "INFO"))
        message = str(parsed.get("message", content))
        ts = str(parsed.get("timestamp", docker_ts))
        return level, message, content, ts
    except json.JSONDecodeError:
        return "INFO", content, json.dumps({"raw": content}), docker_ts


async def probe_http_health(
    http_client: httpx.AsyncClient,
    url: Optional[str],
) -> tuple[bool, float]:
    """Probe an HTTP /health endpoint and return (is_ok, latency_ms)."""
    if not url:
        return True, 0.0

    start = time.perf_counter()
    try:
        resp = await http_client.get(url)
        latency_ms = round((time.perf_counter() - start) * 1000.0, 2)
        return resp.status_code < 500 and resp.status_code == 200, latency_ms
    except Exception:
        latency_ms = round((time.perf_counter() - start) * 1000.0, 2)
        return False, latency_ms


async def collect_once(
    docker_client: docker.DockerClient,
    http_client: httpx.AsyncClient,
    services: dict[str, dict[str, Any]],
    last_poll_ts: int,
) -> int:
    """Run one telemetry collection cycle across all configured services."""
    now = datetime.now(timezone.utc)
    next_poll_ts = int(now.timestamp())

    service_names = list(services.keys())
    docker_tasks = [
        asyncio.to_thread(inspect_container_sync, docker_client, name, last_poll_ts)
        for name in service_names
    ]
    http_tasks = [
        probe_http_health(http_client, HTTP_HEALTH_ENDPOINTS.get(name))
        for name in service_names
    ]

    docker_results, http_results = await asyncio.gather(
        asyncio.gather(*docker_tasks),
        asyncio.gather(*http_tasks),
    )

    for name, d_res, (http_ok, latency_ms) in zip(service_names, docker_results, http_results):
        running = d_res["running"]
        cpu_percent = d_res["cpu_percent"]
        memory_mb = d_res["memory_mb"]
        memory_limit_mb = d_res["memory_limit_mb"]
        mem_percent = (memory_mb / memory_limit_mb * 100.0) if memory_limit_mb > 0 else 0.0

        error_rate = 0.0
        if not running or not http_ok:
            status = "down"
            error_rate = 1.0
        elif latency_ms > 1000.0 or cpu_percent > 80.0 or mem_percent > 80.0:
            status = "degraded"
        else:
            status = "healthy"

        health = ServiceHealth(
            service_name=name,
            status=status,
            cpu_percent=cpu_percent,
            memory_mb=memory_mb,
            memory_limit_mb=memory_limit_mb,
            latency_ms=latency_ms,
            error_rate=error_rate,
            timestamp=now,
        )
        await database.insert_metric(health)

        for raw_line in d_res["logs"]:
            level, message, raw_json, ts = parse_log_line(name, raw_line)
            await database.insert_log(name, level, message, raw_json, ts)

        print(
            f"[{now.strftime('%H:%M:%S')}] {name:<10} status={status:<8} "
            f"cpu={cpu_percent:5.1f}% mem={memory_mb:5.1f}/{memory_limit_mb:5.1f}MB "
            f"latency={latency_ms:6.1f}ms"
        )

    return next_poll_ts


async def run_collector(duration: int = 0) -> None:
    """Initialize DB and poll telemetry every 3 seconds."""
    await database.init_db()
    services = load_services()
    docker_client = docker.from_env()
    start_time = time.monotonic()
    last_poll_ts = int(time.time()) - 5

    async with httpx.AsyncClient(timeout=4.0) as http_client:
        while True:
            cycle_start = time.monotonic()
            last_poll_ts = await collect_once(
                docker_client, http_client, services, last_poll_ts
            )

            if duration > 0 and (time.monotonic() - start_time) >= duration:
                break

            elapsed = time.monotonic() - cycle_start
            sleep_for = max(0.0, 3.0 - elapsed)
            if duration > 0:
                remaining = duration - (time.monotonic() - start_time)
                if remaining <= 0:
                    break
                sleep_for = min(sleep_for, remaining)
            if sleep_for > 0:
                await asyncio.sleep(sleep_for)


def main() -> int:
    parser = argparse.ArgumentParser(description="Project Sentinel Telemetry Collector")
    parser.add_argument(
        "--duration",
        type=int,
        default=0,
        help="Run duration in seconds (0 = run indefinitely).",
    )
    args = parser.parse_args()
    asyncio.run(run_collector(duration=args.duration))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
