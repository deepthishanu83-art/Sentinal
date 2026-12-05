import json
import os
import time
from contextlib import asynccontextmanager
from datetime import datetime, timezone

import psycopg2
from fastapi import FastAPI, HTTPException
from fastapi.responses import JSONResponse

SERVICE_NAME = "orders-api"

DB_HOST = os.getenv("POSTGRES_HOST", "postgres")
DB_PORT = int(os.getenv("POSTGRES_PORT", "5432"))
DB_NAME = os.getenv("POSTGRES_DB", "sentinel")
DB_USER = os.getenv("POSTGRES_USER", "sentinel")
DB_PASSWORD = os.getenv("POSTGRES_PASSWORD", "sentinel")


def log_json(level: str, endpoint: str, latency_ms: float, message: str) -> None:
    """Emit a single-line structured JSON log to stdout."""
    payload = {
        "timestamp": datetime.now(timezone.utc).isoformat(),
        "service": SERVICE_NAME,
        "level": level,
        "endpoint": endpoint,
        "latency_ms": round(latency_ms, 2),
        "message": message,
    }
    print(json.dumps(payload), flush=True)


def get_db_connection():
    """Open a new Postgres connection using environment configuration."""
    return psycopg2.connect(
        host=DB_HOST,
        port=DB_PORT,
        dbname=DB_NAME,
        user=DB_USER,
        password=DB_PASSWORD,
        connect_timeout=3,
    )


def init_db_with_retry(max_attempts: int = 15, delay_seconds: float = 2.0) -> None:
    """Create the orders table on startup, retrying until Postgres is ready."""
    for attempt in range(1, max_attempts + 1):
        start = time.perf_counter()
        try:
            with get_db_connection() as conn:
                with conn.cursor() as cur:
                    cur.execute(
                        """
                        CREATE TABLE IF NOT EXISTS orders (
                            id SERIAL PRIMARY KEY,
                            item VARCHAR(255) NOT NULL,
                            amount NUMERIC(10, 2) NOT NULL,
                            created_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
                        );
                        """
                    )
                conn.commit()
            latency_ms = (time.perf_counter() - start) * 1000
            log_json("INFO", "startup", latency_ms, "Postgres initialized and orders table ready")
            return
        except Exception as exc:
            latency_ms = (time.perf_counter() - start) * 1000
            log_json(
                "WARNING",
                "startup",
                latency_ms,
                f"Postgres not ready (attempt {attempt}/{max_attempts}): {exc}",
            )
            if attempt < max_attempts:
                time.sleep(delay_seconds)

    log_json("ERROR", "startup", 0.0, "Failed to initialize Postgres after max attempts")


@asynccontextmanager
async def lifespan(_app: FastAPI):
    init_db_with_retry()
    yield


app = FastAPI(title="Orders API", lifespan=lifespan)


def maybe_inject_delay() -> None:
    """Sleep for INJECT_DELAY_MS milliseconds if latency fault injection is active."""
    delay_ms = int(os.getenv("INJECT_DELAY_MS", "0"))
    if delay_ms > 0:
        time.sleep(delay_ms / 1000.0)


@app.get("/health")
def health_check():
    """Verify Postgres connectivity with SELECT 1."""
    start = time.perf_counter()
    maybe_inject_delay()
    try:
        with get_db_connection() as conn:
            with conn.cursor() as cur:
                cur.execute("SELECT 1;")
                cur.fetchone()
        latency_ms = (time.perf_counter() - start) * 1000
        log_json("INFO", "/health", latency_ms, "Health check passed")
        return {"status": "ok", "service": SERVICE_NAME, "db": "connected"}
    except Exception as exc:
        latency_ms = (time.perf_counter() - start) * 1000
        log_json("ERROR", "/health", latency_ms, f"Health check failed: {exc}")
        return JSONResponse(
            status_code=503,
            content={
                "status": "unhealthy",
                "service": SERVICE_NAME,
                "db": "disconnected",
                "error": str(exc),
            },
        )


@app.post("/orders", status_code=201)
def create_order():
    """Insert a sample order row into Postgres and return order metadata."""
    start = time.perf_counter()
    maybe_inject_delay()
    try:
        with get_db_connection() as conn:
            with conn.cursor() as cur:
                cur.execute(
                    """
                    INSERT INTO orders (item, amount)
                    VALUES (%s, %s)
                    RETURNING id, created_at;
                    """,
                    ("sentinel-widget", 49.99),
                )
                order_id, created_at = cur.fetchone()
            conn.commit()
        latency_ms = (time.perf_counter() - start) * 1000
        log_json("INFO", "/orders", latency_ms, f"Created order {order_id}")
        return {
            "order_id": order_id,
            "item": "sentinel-widget",
            "amount": 49.99,
            "created_at": created_at.isoformat(),
            "processing_time_ms": round(latency_ms, 2),
        }
    except Exception as exc:
        latency_ms = (time.perf_counter() - start) * 1000
        log_json("ERROR", "/orders", latency_ms, f"Order creation failed: {exc}")
        raise HTTPException(status_code=500, detail=f"Database error: {exc}") from exc
