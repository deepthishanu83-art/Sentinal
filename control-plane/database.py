import json
from pathlib import Path
from typing import Any, Optional

import aiosqlite

from shared.schemas import IncidentRecord, ServiceHealth

DB_PATH = Path(__file__).resolve().parent / "sentinel.db"


async def init_db() -> None:
    """Create SQLite tables if they do not exist."""
    async with aiosqlite.connect(DB_PATH) as db:
        await db.execute(
            """
            CREATE TABLE IF NOT EXISTS metrics_history (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                service_name TEXT NOT NULL,
                status TEXT NOT NULL,
                cpu_percent REAL NOT NULL,
                memory_mb REAL NOT NULL,
                memory_limit_mb REAL NOT NULL,
                latency_ms REAL NOT NULL,
                error_rate REAL NOT NULL,
                timestamp TEXT NOT NULL
            )
            """
        )
        await db.execute(
            """
            CREATE TABLE IF NOT EXISTS service_logs (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                service_name TEXT NOT NULL,
                level TEXT NOT NULL,
                message TEXT NOT NULL,
                raw_json TEXT NOT NULL,
                timestamp TEXT NOT NULL
            )
            """
        )
        await db.execute(
            """
            CREATE TABLE IF NOT EXISTS incidents (
                incident_id TEXT PRIMARY KEY,
                status TEXT NOT NULL,
                payload_json TEXT NOT NULL,
                created_at TEXT NOT NULL,
                resolved_at TEXT
            )
            """
        )
        await db.commit()


async def insert_metric(health: ServiceHealth) -> None:
    """Insert a validated ServiceHealth record into metrics_history."""
    async with aiosqlite.connect(DB_PATH) as db:
        await db.execute(
            """
            INSERT INTO metrics_history (
                service_name, status, cpu_percent, memory_mb,
                memory_limit_mb, latency_ms, error_rate, timestamp
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                health.service_name,
                health.status,
                health.cpu_percent,
                health.memory_mb,
                health.memory_limit_mb,
                health.latency_ms,
                health.error_rate,
                health.timestamp.isoformat(),
            ),
        )
        await db.commit()


async def insert_log(
    service_name: str,
    level: str,
    message: str,
    raw_json: str,
    timestamp: str,
) -> None:
    """Insert a parsed or raw container log entry into service_logs."""
    async with aiosqlite.connect(DB_PATH) as db:
        await db.execute(
            """
            INSERT INTO service_logs (
                service_name, level, message, raw_json, timestamp
            ) VALUES (?, ?, ?, ?, ?)
            """,
            (service_name, level, message, raw_json, timestamp),
        )
        await db.commit()


async def get_recent_metrics(service_name: str, limit: int = 20) -> list[dict[str, Any]]:
    """Fetch recent metrics for a service ordered newest-first."""
    async with aiosqlite.connect(DB_PATH) as db:
        db.row_factory = aiosqlite.Row
        async with db.execute(
            """
            SELECT * FROM metrics_history
            WHERE service_name = ?
            ORDER BY id DESC
            LIMIT ?
            """,
            (service_name, limit),
        ) as cursor:
            rows = await cursor.fetchall()
            return [dict(row) for row in rows]


async def get_recent_logs(
    service_name: Optional[str] = None,
    limit: int = 30,
) -> list[dict[str, Any]]:
    """Fetch recent service logs, optionally filtered by service_name."""
    async with aiosqlite.connect(DB_PATH) as db:
        db.row_factory = aiosqlite.Row
        if service_name:
            query = """
                SELECT * FROM service_logs
                WHERE service_name = ?
                ORDER BY id DESC
                LIMIT ?
            """
            params: tuple[Any, ...] = (service_name, limit)
        else:
            query = """
                SELECT * FROM service_logs
                ORDER BY id DESC
                LIMIT ?
            """
            params = (limit,)

        async with db.execute(query, params) as cursor:
            rows = await cursor.fetchall()
            return [dict(row) for row in rows]


async def save_incident(incident: IncidentRecord) -> None:
    """Insert or update an IncidentRecord in the incidents table."""
    async with aiosqlite.connect(DB_PATH) as db:
        await db.execute(
            """
            INSERT INTO incidents (
                incident_id, status, payload_json, created_at, resolved_at
            ) VALUES (?, ?, ?, ?, ?)
            ON CONFLICT(incident_id) DO UPDATE SET
                status = excluded.status,
                payload_json = excluded.payload_json,
                resolved_at = excluded.resolved_at
            """,
            (
                incident.incident_id,
                incident.status,
                incident.model_dump_json(),
                incident.created_at.isoformat(),
                incident.resolved_at.isoformat() if incident.resolved_at else None,
            ),
        )
        await db.commit()


async def list_incidents() -> list[dict[str, Any]]:
    """Return all recorded incidents ordered newest-first."""
    async with aiosqlite.connect(DB_PATH) as db:
        db.row_factory = aiosqlite.Row
        async with db.execute(
            "SELECT * FROM incidents ORDER BY created_at DESC"
        ) as cursor:
            rows = await cursor.fetchall()
            results: list[dict[str, Any]] = []
            for row in rows:
                item = dict(row)
                item["payload"] = json.loads(item["payload_json"])
                results.append(item)
            return results
