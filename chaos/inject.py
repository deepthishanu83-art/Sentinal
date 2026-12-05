import argparse
import os
import shutil
import subprocess
import sys
from pathlib import Path

import docker

ROOT_DIR = Path(__file__).resolve().parent.parent
TARGET_STACK_DIR = ROOT_DIR / "target-stack"
COMPOSE_FILE = TARGET_STACK_DIR / "docker-compose.yml"
COMPOSE_ENV_FILE = TARGET_STACK_DIR / ".env"
BAD_DEPLOY_DIR = Path(__file__).resolve().parent / "bad-deploy"


def find_docker_bin() -> str:
    """Resolve the docker CLI executable path on Windows or POSIX."""
    found = shutil.which("docker")
    if found:
        return found
    win_default = Path(r"C:\Program Files\Docker\Docker\resources\bin\docker.exe")
    if win_default.exists():
        return str(win_default)
    raise RuntimeError("docker CLI not found in PATH or standard Docker Desktop location.")


def run_cmd(cmd: list[str], env: dict[str, str] | None = None) -> None:
    """Run a subprocess command and raise on non-zero exit."""
    merged_env = os.environ.copy()
    if env:
        merged_env.update(env)
    print(f"[chaos] Running: {' '.join(cmd)}")
    subprocess.run(cmd, env=merged_env, check=True)


def get_service_container(client: docker.DockerClient, service_name: str):
    """Find the running container for a Compose service."""
    containers = client.containers.list(
        filters={"label": f"com.docker.compose.service={service_name}"}
    )
    if not containers:
        raise RuntimeError(f"No running container found for service '{service_name}'.")
    return containers[0]


def write_compose_env(values: dict[str, str]) -> None:
    """Write temporary Compose environment overrides to target-stack/.env."""
    lines = [f"{k}={v}" for k, v in values.items()]
    COMPOSE_ENV_FILE.write_text("\n".join(lines) + "\n", encoding="utf-8")


def clear_compose_env() -> None:
    """Remove temporary Compose environment overrides if present."""
    if COMPOSE_ENV_FILE.exists():
        COMPOSE_ENV_FILE.unlink()


def scenario_cpu_burn(client: docker.DockerClient, docker_bin: str) -> None:
    container = get_service_container(client, "orders-api")
    script = "import time; end=time.time()+25\nwhile time.time()<end: pass"
    run_cmd([docker_bin, "exec", "-d", container.name, "python", "-c", script])
    print(f"[chaos] Injected 25s CPU burn into {container.name}.")


def scenario_memory_leak(client: docker.DockerClient, docker_bin: str) -> None:
    container = get_service_container(client, "orders-api")
    script = "x = bytearray(205 * 1024 * 1024); import time; time.sleep(25)"
    run_cmd([docker_bin, "exec", "-d", container.name, "python", "-c", script])
    print(f"[chaos] Injected ~205MB memory allocation into {container.name} for 25s.")


def scenario_latency(docker_bin: str) -> None:
    write_compose_env({"INJECT_DELAY_MS": "2500"})
    run_cmd(
        [
            docker_bin,
            "compose",
            "-f",
            str(COMPOSE_FILE),
            "up",
            "-d",
            "orders-api",
        ],
        env={"INJECT_DELAY_MS": "2500"},
    )
    print("[chaos] Injected INJECT_DELAY_MS=2500 into orders-api.")


def scenario_crash(client: docker.DockerClient) -> None:
    container = get_service_container(client, "orders-api")
    container.kill()
    print(f"[chaos] Killed container {container.name} (orders-api).")


def scenario_bad_deploy(docker_bin: str) -> None:
    run_cmd(
        [
            docker_bin,
            "build",
            "-t",
            "sentinel-orders-api:v2-bad",
            str(BAD_DEPLOY_DIR),
        ]
    )
    write_compose_env({"ORDERS_API_IMAGE": "sentinel-orders-api:v2-bad"})
    run_cmd(
        [
            docker_bin,
            "compose",
            "-f",
            str(COMPOSE_FILE),
            "up",
            "-d",
            "--no-build",
            "orders-api",
        ],
        env={"ORDERS_API_IMAGE": "sentinel-orders-api:v2-bad"},
    )
    print("[chaos] Deployed sentinel-orders-api:v2-bad to orders-api (v1 preserved).")


def scenario_reset(docker_bin: str) -> None:
    clear_compose_env()
    run_cmd(
        [
            docker_bin,
            "compose",
            "-f",
            str(COMPOSE_FILE),
            "up",
            "-d",
            "--force-recreate",
        ],
        env={"INJECT_DELAY_MS": "0", "ORDERS_API_IMAGE": "sentinel-orders-api:v1"},
    )
    print("[chaos] Reset target-stack to clean baseline state.")


def main() -> int:
    parser = argparse.ArgumentParser(description="Project Sentinel Chaos Injector")
    parser.add_argument(
        "--scenario",
        required=True,
        choices=["cpu_burn", "memory_leak", "latency", "crash", "bad_deploy", "reset"],
        help="Failure scenario to inject into target-stack.",
    )
    args = parser.parse_args()

    docker_bin = find_docker_bin()
    client = docker.from_env()

    if args.scenario == "cpu_burn":
        scenario_cpu_burn(client, docker_bin)
    elif args.scenario == "memory_leak":
        scenario_memory_leak(client, docker_bin)
    elif args.scenario == "latency":
        scenario_latency(docker_bin)
    elif args.scenario == "crash":
        scenario_crash(client)
    elif args.scenario == "bad_deploy":
        scenario_bad_deploy(docker_bin)
    elif args.scenario == "reset":
        scenario_reset(docker_bin)

    return 0


if __name__ == "__main__":
    sys.exit(main())
