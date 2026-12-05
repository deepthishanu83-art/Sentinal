import csv
from datetime import datetime, timedelta, timezone
from pathlib import Path

OUTPUT_CSV = Path(__file__).resolve().parent / "sentinel_telemetry_dataset.csv"


def generate_dataset() -> list[dict]:
    """Generate 25 realistic telemetry rows covering baseline + all 5 chaos scenarios."""
    base_time = datetime(2026, 12, 5, 14, 0, 0, tzinfo=timezone.utc)
    rows: list[dict] = []

    # 10 baseline healthy rows across services
    baseline_specs = [
        ("web-api", "healthy", 1.2, 17.1, 256.0, 22.4, 0.0, "baseline"),
        ("orders-api", "healthy", 0.5, 36.4, 256.0, 17.8, 0.0, "baseline"),
        ("postgres", "healthy", 0.3, 20.1, 7568.8, 0.0, 0.0, "baseline"),
        ("redis", "healthy", 0.4, 5.1, 7568.8, 0.0, 0.0, "baseline"),
        ("web-api", "healthy", 1.5, 17.3, 256.0, 24.1, 0.0, "baseline"),
        ("orders-api", "healthy", 0.6, 36.8, 256.0, 18.2, 0.0, "baseline"),
        ("postgres", "healthy", 0.2, 20.3, 7568.8, 0.0, 0.0, "baseline"),
        ("redis", "healthy", 0.5, 5.2, 7568.8, 0.0, 0.0, "baseline"),
        ("web-api", "healthy", 1.1, 17.0, 256.0, 21.8, 0.0, "baseline"),
        ("orders-api", "healthy", 0.4, 36.5, 256.0, 17.1, 0.0, "baseline"),
    ]

    # 15 fault rows (3 per failure mode: cpu_burn, memory_leak, latency, crash, bad_deploy)
    fault_specs = [
        # cpu_burn
        ("orders-api", "degraded", 98.4, 39.2, 256.0, 19.7, 0.0, "cpu_burn"),
        ("orders-api", "degraded", 100.3, 39.5, 256.0, 23.1, 0.0, "cpu_burn"),
        ("web-api", "healthy", 1.8, 17.5, 256.0, 26.4, 0.0, "cpu_burn"),
        # memory_leak
        ("orders-api", "degraded", 14.2, 218.6, 256.0, 34.5, 0.0, "memory_leak"),
        ("orders-api", "degraded", 16.0, 228.9, 256.0, 41.2, 0.0, "memory_leak"),
        ("web-api", "healthy", 1.3, 17.4, 256.0, 25.0, 0.0, "memory_leak"),
        # latency
        ("orders-api", "degraded", 3.1, 37.2, 256.0, 2524.8, 0.0, "latency"),
        ("web-api", "degraded", 2.4, 18.1, 256.0, 2568.3, 0.0, "latency"),
        ("orders-api", "degraded", 2.9, 37.4, 256.0, 2541.0, 0.0, "latency"),
        # crash
        ("orders-api", "down", 0.0, 0.0, 256.0, 0.0, 1.0, "crash"),
        ("web-api", "down", 1.6, 17.2, 256.0, 18.4, 1.0, "crash"),
        ("postgres", "healthy", 0.1, 20.2, 7568.8, 0.0, 0.0, "crash"),
        # bad_deploy
        ("orders-api", "down", 0.0, 0.0, 256.0, 0.0, 1.0, "bad_deploy"),
        ("web-api", "down", 1.9, 17.4, 256.0, 21.0, 1.0, "bad_deploy"),
        ("orders-api", "down", 0.0, 0.0, 256.0, 0.0, 1.0, "bad_deploy"),
    ]

    for idx, (svc, status, cpu, mem, limit, lat, err, scenario) in enumerate(
        baseline_specs + fault_specs
    ):
        ts = (base_time + timedelta(seconds=idx * 3)).isoformat()
        rows.append(
            {
                "timestamp": ts,
                "service_name": svc,
                "status": status,
                "cpu_percent": cpu,
                "memory_mb": mem,
                "memory_limit_mb": limit,
                "latency_ms": lat,
                "error_rate": err,
                "scenario_label": scenario,
            }
        )
    return rows


def main() -> None:
    rows = generate_dataset()
    fieldnames = list(rows[0].keys())
    with OUTPUT_CSV.open("w", newline="", encoding="utf-8") as f:
        writer = csv.DictWriter(f, fieldnames=fieldnames)
        writer.writeheader()
        writer.writerows(rows)
    print(f"Exported {len(rows)} telemetry rows to {OUTPUT_CSV}")


if __name__ == "__main__":
    main()
