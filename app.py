from flask import Flask, render_template, jsonify
import random
import math
from datetime import datetime, timedelta

app = Flask(__name__)

# ── Canonical Pipeline Tables ──────────────────────────────────────
TABLES = {
    "bronze": [
        {"name": "raw_orders",    "rows": 2_412_847, "source": "PostgreSQL",  "schedule": "*/5 min",  "freshness_min": 3},
        {"name": "raw_customers", "rows":   891_234, "source": "PostgreSQL",  "schedule": "*/5 min",  "freshness_min": 3},
        {"name": "raw_products",  "rows":    45_892, "source": "REST API",    "schedule": "*/15 min", "freshness_min": 12},
        {"name": "raw_payments",  "rows": 3_187_445, "source": "Kafka",       "schedule": "streaming","freshness_min": 1},
    ],
    "silver": [
        {"name": "cleaned_orders",      "rows": 2_156_312, "source": "raw_orders",    "schedule": "*/10 min", "freshness_min": 8},
        {"name": "enriched_customers",  "rows":   847_891, "source": "raw_customers", "schedule": "*/10 min", "freshness_min": 8},
        {"name": "validated_payments",  "rows": 2_934_156, "source": "raw_payments",  "schedule": "*/10 min", "freshness_min": 15},
    ],
    "gold": [
        {"name": "daily_revenue",        "rows":  1_247, "source": "silver.*",             "schedule": "hourly", "freshness_min": 42},
        {"name": "customer_segments",    "rows":     12, "source": "enriched_customers",   "schedule": "*/6 hr", "freshness_min": 180},
        {"name": "product_performance",  "rows": 45_892, "source": "silver.*",             "schedule": "hourly", "freshness_min": 42},
    ],
}


def _jitter(val, pct=0.03):
    """Add small random jitter to a value for live feel."""
    return val + int(val * random.uniform(-pct, pct))


def _throughput_curve(hour):
    """Simulate realistic throughput: low at night, high during business hours."""
    base = 50_000
    if 0 <= hour < 6:
        return base + random.randint(0, 20_000)
    elif 6 <= hour < 9:
        return base + int(150_000 * ((hour - 6) / 3)) + random.randint(0, 30_000)
    elif 9 <= hour < 18:
        return 200_000 + random.randint(0, 150_000)
    elif 18 <= hour < 22:
        return 150_000 - int(100_000 * ((hour - 18) / 4)) + random.randint(0, 30_000)
    else:
        return base + random.randint(0, 25_000)


# ── Routes ─────────────────────────────────────────────────────────
@app.route("/")
def index():
    return render_template("index.html")


@app.route("/api/overview")
def api_overview():
    return jsonify({
        "success_rate":      round(random.uniform(93.5, 98.8), 1),
        "avg_latency_sec":   round(random.uniform(3.2, 6.8), 1),
        "total_runs_today":  random.randint(142, 168),
        "active_alerts":     random.randint(1, 4),
        "freshness_score":   random.randint(84, 96),
        "total_tables":      sum(len(v) for v in TABLES.values()),
        "uptime_pct":        round(random.uniform(99.2, 99.9), 1),
        "data_processed_gb": round(random.uniform(12.4, 18.7), 1),
    })


@app.route("/api/layers")
def api_layers():
    result = {}
    for layer, tables in TABLES.items():
        layer_tables = []
        for t in tables:
            status = random.choices(["healthy", "warning", "error"], weights=[85, 12, 3])[0]
            layer_tables.append({
                "name": t["name"],
                "rows": _jitter(t["rows"]),
                "source": t["source"],
                "schedule": t["schedule"],
                "freshness_min": t["freshness_min"] + random.randint(-1, 3),
                "status": status,
            })
        result[layer] = layer_tables
    return jsonify(result)


@app.route("/api/throughput")
def api_throughput():
    now = datetime.now()
    labels, bronze, silver, gold = [], [], [], []
    for i in range(24):
        h = (now - timedelta(hours=23 - i)).hour
        labels.append(f"{h:02d}:00")
        b = _throughput_curve(h)
        bronze.append(b)
        silver.append(int(b * random.uniform(0.78, 0.88)))
        gold.append(int(b * random.uniform(0.15, 0.25)))
    return jsonify({"labels": labels, "bronze": bronze, "silver": silver, "gold": gold})


@app.route("/api/quality")
def api_quality():
    return jsonify({
        "completeness": round(random.uniform(91, 99), 1),
        "accuracy":     round(random.uniform(88, 97), 1),
        "consistency":  round(random.uniform(90, 98), 1),
        "freshness":    round(random.uniform(82, 96), 1),
        "uniqueness":   round(random.uniform(94, 99.5), 1),
        "overall":      round(random.uniform(89, 96), 1),
    })


@app.route("/api/runs")
def api_runs():
    pipelines = [
        "raw_orders → cleaned_orders",
        "raw_customers → enriched_customers",
        "raw_payments → validated_payments",
        "silver.* → daily_revenue",
        "silver.* → product_performance",
        "enriched_customers → customer_segments",
        "raw_products (API sync)",
        "full_refresh_bronze",
    ]
    now = datetime.now()
    runs = []
    for i in range(12):
        status = random.choices(["success", "warning", "failed"], weights=[80, 14, 6])[0]
        duration = round(random.uniform(8, 180), 1) if status != "failed" else round(random.uniform(2, 15), 1)
        rows = random.randint(5_000, 500_000) if status != "failed" else 0
        runs.append({
            "pipeline": random.choice(pipelines),
            "started_at": (now - timedelta(minutes=i * random.randint(4, 12))).strftime("%H:%M:%S"),
            "duration_sec": duration,
            "rows_processed": rows,
            "status": status,
        })
    return jsonify(runs)


@app.route("/api/alerts")
def api_alerts():
    pool = [
        {"severity": "warning", "message": "raw_payments freshness > 15min", "table": "raw_payments", "time": "2min ago"},
        {"severity": "error",   "message": "validated_payments schema drift detected", "table": "validated_payments", "time": "8min ago"},
        {"severity": "warning", "message": "daily_revenue processing latency spike", "table": "daily_revenue", "time": "14min ago"},
        {"severity": "info",    "message": "customer_segments refresh completed", "table": "customer_segments", "time": "22min ago"},
        {"severity": "warning", "message": "raw_products API rate limit approaching", "table": "raw_products", "time": "31min ago"},
    ]
    return jsonify(random.sample(pool, k=random.randint(2, 4)))


if __name__ == "__main__":
    app.run(debug=True, host="0.0.0.0", port=5000)
