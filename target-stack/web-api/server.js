const express = require("express");
const Redis = require("ioredis");

const SERVICE_NAME = "web-api";
const PORT = Number(process.env.PORT || 8001);
const REDIS_HOST = process.env.REDIS_HOST || "redis";
const REDIS_PORT = Number(process.env.REDIS_PORT || 6379);
const ORDERS_API_URL = process.env.ORDERS_API_URL || "http://orders-api:8002";

const app = express();
app.use(express.json());

const redis = new Redis({
  host: REDIS_HOST,
  port: REDIS_PORT,
  connectTimeout: 3000,
  maxRetriesPerRequest: 1,
  retryStrategy(times) {
    return Math.min(times * 200, 2000);
  },
});

function logJson(level, endpoint, latencyMs, message) {
  const entry = {
    timestamp: new Date().toISOString(),
    service: SERVICE_NAME,
    level,
    endpoint,
    latency_ms: Number(latencyMs.toFixed(2)),
    message,
  };
  process.stdout.write(`${JSON.stringify(entry)}\n`);
}

redis.on("error", (err) => {
  logJson("ERROR", "redis", 0, `Redis connection error: ${err.message}`);
});

app.get("/health", async (_req, res) => {
  const start = performance.now();
  const details = {
    redis: "unknown",
    orders_api: "unknown",
  };
  let healthy = true;

  try {
    const pong = await redis.ping();
    details.redis = pong === "PONG" ? "connected" : `unexpected:${pong}`;
    if (pong !== "PONG") healthy = false;
  } catch (err) {
    healthy = false;
    details.redis = `error: ${err.message}`;
  }

  try {
    const resp = await fetch(`${ORDERS_API_URL}/health`, {
      signal: AbortSignal.timeout(3000),
    });
    if (resp.ok) {
      details.orders_api = "connected";
    } else {
      healthy = false;
      details.orders_api = `unhealthy (status ${resp.status})`;
    }
  } catch (err) {
    healthy = false;
    details.orders_api = `error: ${err.message}`;
  }

  const latencyMs = performance.now() - start;
  if (healthy) {
    logJson("INFO", "/health", latencyMs, "Health check passed");
    return res.status(200).json({
      status: "ok",
      service: SERVICE_NAME,
      dependencies: details,
    });
  }

  logJson("ERROR", "/health", latencyMs, `Health check failed: ${JSON.stringify(details)}`);
  return res.status(503).json({
    status: "unhealthy",
    service: SERVICE_NAME,
    dependencies: details,
  });
});

app.post("/order", async (_req, res) => {
  const start = performance.now();
  try {
    const orderCount = await redis.incr("order_count");

    const resp = await fetch(`${ORDERS_API_URL}/orders`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      signal: AbortSignal.timeout(3000),
    });

    if (!resp.ok) {
      const errorText = await resp.text();
      const latencyMs = performance.now() - start;
      logJson(
        "ERROR",
        "/order",
        latencyMs,
        `orders-api returned ${resp.status}: ${errorText}`
      );
      return res.status(502).json({
        status: "error",
        service: SERVICE_NAME,
        order_count: orderCount,
        detail: `orders-api failed with status ${resp.status}`,
      });
    }

    const orderData = await resp.json();
    const latencyMs = performance.now() - start;
    logJson("INFO", "/order", latencyMs, `Order ${orderData.order_id} processed (count=${orderCount})`);
    return res.status(201).json({
      status: "created",
      service: SERVICE_NAME,
      order_count: orderCount,
      order: orderData,
      total_latency_ms: Number(latencyMs.toFixed(2)),
    });
  } catch (err) {
    const latencyMs = performance.now() - start;
    logJson("ERROR", "/order", latencyMs, `Order processing failed: ${err.message}`);
    return res.status(500).json({
      status: "error",
      service: SERVICE_NAME,
      detail: err.message,
    });
  }
});

app.listen(PORT, "0.0.0.0", () => {
  logJson("INFO", "startup", 0, `web-api listening on port ${PORT}`);
});
