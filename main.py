"""
Zomato Delivery Intelligence API
Single-file FastAPI backend for an analytics dashboard.

Install:
    pip install fastapi uvicorn sqlalchemy psycopg[binary] pandas python-dotenv

Run:
    # Put DB_HOST, DB_PORT, DB_NAME, DB_USER, and DB_PASSWORD in your .env
    # file or set them as environment variables, then run:
    uvicorn main:app --reload

Optional environment variables:
    CORS_ORIGINS="http://localhost:3000,http://localhost:5173"
    API_KEY="your-secret-key"   # If set, send X-API-Key on protected endpoints.

Notes:
- Assumes the PostgreSQL tables/columns from the supplied schema exist in `public`.
- Analytics are read-only. Do not expose this API publicly without authentication,
  HTTPS, rate limiting, and appropriate database permissions.
- Interactive API docs: /docs ; OpenAPI JSON: /openapi.json
"""

from __future__ import annotations

import csv
import io
import os
from datetime import date, datetime
from typing import Any, Optional

from fastapi import Depends, FastAPI, Header, HTTPException, Query, Response
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import StreamingResponse
from pydantic import BaseModel
from sqlalchemy import create_engine, text
from sqlalchemy.engine import Engine, URL
from sqlalchemy.exc import SQLAlchemyError
from dotenv import load_dotenv

# ---------------------------------------------------------------------------
# Configuration and database
# ---------------------------------------------------------------------------

# Load values from a local .env file when present. Existing shell environment
# variables take precedence over values in .env.
load_dotenv()

# DATABASE_URL remains an optional override. Otherwise, build the connection
# safely from the DB_* variables (special characters in DB_PASSWORD are handled).
DATABASE_URL = os.getenv("DATABASE_URL", "").strip()

def get_default_driver() -> str:
    # Explicit DB_DRIVER override if configured
    driver = os.getenv("DB_DRIVER", "").strip()
    if driver:
        return driver
    # Check if psycopg (v3) is available, else fallback to psycopg2
    try:
        import psycopg  # noqa: F401
        return "postgresql+psycopg"
    except ImportError:
        return "postgresql+psycopg2"

if DATABASE_URL:
    database_url = DATABASE_URL
else:
    database_url = URL.create(
        drivername=get_default_driver(),
        username=os.getenv("DB_USER", "postgres"),
        password=os.getenv("DB_PASSWORD", ""),
        host=os.getenv("DB_HOST", "localhost"),
        port=int(os.getenv("DB_PORT", "5432")),
        database=os.getenv("DB_NAME", "food_delivery_db"),
    )

API_KEY = os.getenv("API_KEY", "").strip()
CORS_ORIGINS = [
    origin.strip()
    for origin in os.getenv(
        "CORS_ORIGINS", "http://localhost:3000,http://localhost:5173"
    ).split(",")
    if origin.strip()
]

engine: Engine = create_engine(
    database_url,
    pool_pre_ping=True,
    pool_size=int(os.getenv("DB_POOL_SIZE", "5")),
    max_overflow=int(os.getenv("DB_MAX_OVERFLOW", "10")),
    pool_recycle=1800,
)

app = FastAPI(
    title="Zomato Delivery Intelligence API",
    description=(
        "Read-only analytics APIs for orders, delivery SLAs, restaurants, "
        "cancellations, payments, retention, and app engagement."
    ),
    version="1.0.0",
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=CORS_ORIGINS,
    allow_credentials=True,
    allow_methods=["GET", "OPTIONS"],
    allow_headers=["Authorization", "Content-Type", "X-API-Key"],
)


def verify_api_key(x_api_key: Optional[str] = Header(default=None)) -> None:
    """If API_KEY is configured, require X-API-Key for API routes."""
    if API_KEY and x_api_key != API_KEY:
        raise HTTPException(status_code=401, detail="Missing or invalid API key")


def get_conn():
    """Yield a SQLAlchemy connection and translate DB failures to HTTP 503."""
    try:
        with engine.connect() as conn:
            yield conn
    except SQLAlchemyError as exc:
        # Avoid returning connection strings or internal database details.
        raise HTTPException(
            status_code=503,
            detail="Database unavailable. Check DATABASE_URL and database status.",
        ) from exc


def rows(conn, sql: str, params: Optional[dict[str, Any]] = None) -> list[dict]:
    return [dict(row) for row in conn.execute(text(sql), params or {}).mappings().all()]


def one(conn, sql: str, params: Optional[dict[str, Any]] = None) -> dict:
    result = conn.execute(text(sql), params or {}).mappings().first()
    return dict(result) if result else {}


def date_filters(
    start_date: Optional[date],
    end_date: Optional[date],
    restaurant_id: Optional[int] = None,
    customer_id: Optional[int] = None,
    status: Optional[str] = None,
    payment_method: Optional[str] = None,
) -> tuple[str, dict[str, Any]]:
    """Build safe, parameterized order filters; column names are fixed here."""
    clauses = ["1=1"]
    params: dict[str, Any] = {}
    if start_date:
        clauses.append("o.order_time >= :start_date")
        params["start_date"] = datetime.combine(start_date, datetime.min.time())
    if end_date:
        # Exclusive upper bound includes the whole end_date.
        clauses.append("o.order_time < :end_date_exclusive")
        params["end_date_exclusive"] = datetime.combine(
            end_date.fromordinal(end_date.toordinal() + 1), datetime.min.time()
        )
    if restaurant_id is not None:
        clauses.append("o.restaurant_id = :restaurant_id")
        params["restaurant_id"] = restaurant_id
    if customer_id is not None:
        clauses.append("o.customer_id = :customer_id")
        params["customer_id"] = customer_id
    if status:
        clauses.append("o.order_status = :status")
        params["status"] = status
    if payment_method:
        clauses.append("o.payment_method = :payment_method")
        params["payment_method"] = payment_method
    return " AND ".join(clauses), params


def bounded_limit(limit: int, maximum: int = 500) -> int:
    return min(max(limit, 1), maximum)


def bounded_offset(offset: int) -> int:
    return max(offset, 0)


# ---------------------------------------------------------------------------
# Root, health, schema metadata, and filters
# ---------------------------------------------------------------------------

@app.get("/", tags=["System"])
def root():
    return {
        "name": app.title,
        "version": app.version,
        "docs": "/docs",
        "health": "/health",
        "message": "Use the analytics endpoints to power a dashboard.",
    }


@app.get("/health", tags=["System"])
def health(conn=Depends(get_conn)):
    conn.execute(text("SELECT 1"))
    return {"status": "ok", "database": "connected", "timestamp": datetime.utcnow()}


@app.get("/api/v1/meta/tables", tags=["Metadata"], dependencies=[Depends(verify_api_key)])
def table_metadata(conn=Depends(get_conn)):
    return rows(
        conn,
        """
        SELECT table_name
        FROM information_schema.tables
        WHERE table_schema = 'public' AND table_type = 'BASE TABLE'
          AND table_name IN (
            'restaurants','orders','transactions','delivery_events',
            'app_events','cancellations','retention_activity'
          )
        ORDER BY table_name
        """,
    )


@app.get("/api/v1/meta/columns/{table_name}", tags=["Metadata"], dependencies=[Depends(verify_api_key)])
def column_metadata(table_name: str, conn=Depends(get_conn)):
    allowed = {
        "restaurants", "orders", "transactions", "delivery_events",
        "app_events", "cancellations", "retention_activity",
    }
    if table_name not in allowed:
        raise HTTPException(status_code=404, detail="Unknown table")
    return rows(
        conn,
        """
        SELECT column_name, data_type, is_nullable
        FROM information_schema.columns
        WHERE table_schema='public' AND table_name=:table_name
        ORDER BY ordinal_position
        """,
        {"table_name": table_name},
    )


@app.get("/api/v1/filters", tags=["Metadata"], dependencies=[Depends(verify_api_key)])
def dashboard_filters(conn=Depends(get_conn)):
    return {
        "order_statuses": rows(
            conn, "SELECT DISTINCT order_status AS value FROM orders WHERE order_status IS NOT NULL ORDER BY 1"
        ),
        "payment_methods": rows(
            conn, "SELECT DISTINCT payment_method AS value FROM orders WHERE payment_method IS NOT NULL ORDER BY 1"
        ),
        "restaurant_locations": rows(
            conn, "SELECT DISTINCT location AS value FROM restaurants WHERE location IS NOT NULL ORDER BY 1"
        ),
        "restaurant_types": rows(
            conn, "SELECT DISTINCT rest_type AS value FROM restaurants WHERE rest_type IS NOT NULL ORDER BY 1"
        ),
        "cancellation_reasons": rows(
            conn, "SELECT DISTINCT cancellation_reason AS value FROM cancellations WHERE cancellation_reason IS NOT NULL ORDER BY 1"
        ),
        "churn_statuses": rows(
            conn, "SELECT DISTINCT churn_status AS value FROM retention_activity WHERE churn_status IS NOT NULL ORDER BY 1"
        ),
    }


# ---------------------------------------------------------------------------
# Dashboard summary and time series
# ---------------------------------------------------------------------------

@app.get("/api/v1/dashboard/summary", tags=["Dashboard"], dependencies=[Depends(verify_api_key)])
def dashboard_summary(
    start_date: Optional[date] = None,
    end_date: Optional[date] = None,
    restaurant_id: Optional[int] = None,
    customer_id: Optional[int] = None,
    status: Optional[str] = None,
    payment_method: Optional[str] = None,
    conn=Depends(get_conn),
):
    where, params = date_filters(
        start_date, end_date, restaurant_id, customer_id, status, payment_method
    )
    order_kpis = one(
        conn,
        f"""
        SELECT
            COUNT(*) AS total_orders,
            COUNT(DISTINCT o.customer_id) AS unique_customers,
            COUNT(DISTINCT o.restaurant_id) AS active_restaurants,
            COALESCE(ROUND(SUM(o.order_amount)::numeric, 2), 0) AS total_order_value,
            COALESCE(ROUND(AVG(o.order_amount)::numeric, 2), 0) AS average_order_value,
            COALESCE(ROUND(AVG(o.delivery_time_minutes)::numeric, 2), 0) AS avg_delivery_minutes,
            COUNT(*) FILTER (WHERE o.delivery_time_minutes <= 30) AS orders_within_sla,
            COUNT(*) FILTER (WHERE o.delivery_time_minutes > 30) AS orders_beyond_sla,
            ROUND(
                100.0 * COUNT(*) FILTER (WHERE o.delivery_time_minutes <= 30)
                / NULLIF(COUNT(o.delivery_time_minutes), 0), 2
            ) AS sla_compliance_pct
        FROM orders o
        WHERE {where}
        """,
        params,
    )
    cancellations = one(
        conn,
        f"""
        SELECT COUNT(DISTINCT c.order_id) AS cancelled_orders
        FROM cancellations c
        JOIN orders o ON o.order_id = c.order_id
        WHERE {where}
        """,
        params,
    )
    churn = one(
        conn,
        """
        SELECT
            COUNT(*) FILTER (WHERE churn_status ILIKE 'churned') AS churned_customers,
            COUNT(*) AS customers_in_retention_table
        FROM retention_activity
        """,
    )
    order_count = order_kpis.get("total_orders") or 0
    cancelled = cancellations.get("cancelled_orders") or 0
    order_kpis["cancellation_rate_pct"] = (
        round(100.0 * cancelled / order_count, 2) if order_count else 0
    )
    order_kpis["cancelled_orders"] = cancelled
    order_kpis["churned_customers"] = churn.get("churned_customers", 0)
    order_kpis["customers_in_retention_table"] = churn.get("customers_in_retention_table", 0)
    return order_kpis


@app.get("/api/v1/dashboard/trends", tags=["Dashboard"], dependencies=[Depends(verify_api_key)])
def dashboard_trends(
    grain: str = Query("month", pattern="^(day|week|month)$"),
    start_date: Optional[date] = None,
    end_date: Optional[date] = None,
    conn=Depends(get_conn),
):
    where, params = date_filters(start_date, end_date)
    # `grain` is allow-listed above, not user-controlled SQL.
    return rows(
        conn,
        f"""
        SELECT
            DATE_TRUNC('{grain}', o.order_time)::date AS period,
            COUNT(*) AS total_orders,
            COUNT(DISTINCT o.customer_id) AS unique_customers,
            ROUND(COALESCE(SUM(o.order_amount),0)::numeric, 2) AS order_value,
            ROUND(AVG(o.order_amount)::numeric, 2) AS avg_order_value,
            ROUND(AVG(o.delivery_time_minutes)::numeric, 2) AS avg_delivery_minutes
        FROM orders o
        WHERE {where} AND o.order_time IS NOT NULL
        GROUP BY 1
        ORDER BY 1
        """,
        params,
    )


@app.get("/api/v1/dashboard/order-status", tags=["Dashboard"], dependencies=[Depends(verify_api_key)])
def order_status_breakdown(
    start_date: Optional[date] = None,
    end_date: Optional[date] = None,
    conn=Depends(get_conn),
):
    where, params = date_filters(start_date, end_date)
    return rows(
        conn,
        f"""
        SELECT o.order_status, COUNT(*) AS orders,
               ROUND(100.0 * COUNT(*) / NULLIF(SUM(COUNT(*)) OVER (),0), 2) AS percentage
        FROM orders o WHERE {where}
        GROUP BY o.order_status ORDER BY orders DESC
        """,
        params,
    )


# ---------------------------------------------------------------------------
# Orders: list, detail, and analytical breakdowns
# ---------------------------------------------------------------------------

@app.get("/api/v1/orders", tags=["Orders"], dependencies=[Depends(verify_api_key)])
def list_orders(
    start_date: Optional[date] = None,
    end_date: Optional[date] = None,
    restaurant_id: Optional[int] = None,
    customer_id: Optional[int] = None,
    status: Optional[str] = None,
    payment_method: Optional[str] = None,
    min_amount: Optional[float] = Query(None, ge=0),
    max_amount: Optional[float] = Query(None, ge=0),
    limit: int = Query(100, ge=1, le=500),
    offset: int = Query(0, ge=0),
    conn=Depends(get_conn),
):
    where, params = date_filters(
        start_date, end_date, restaurant_id, customer_id, status, payment_method
    )
    if min_amount is not None:
        where += " AND o.order_amount >= :min_amount"
        params["min_amount"] = min_amount
    if max_amount is not None:
        where += " AND o.order_amount <= :max_amount"
        params["max_amount"] = max_amount
    params.update(limit=bounded_limit(limit), offset=bounded_offset(offset))
    return {
        "items": rows(
            conn,
            f"""
            SELECT o.order_id, o.delivery_id, o.customer_id, o.restaurant_id,
                   r.restaurant_name, o.order_time, o.delivery_time,
                   o.delivery_time_minutes, o.order_amount, o.payment_method,
                   o.order_status
            FROM orders o
            LEFT JOIN restaurants r ON r.restaurant_id=o.restaurant_id
            WHERE {where}
            ORDER BY o.order_time DESC NULLS LAST, o.order_id DESC
            LIMIT :limit OFFSET :offset
            """,
            params,
        ),
        "limit": params["limit"],
        "offset": params["offset"],
    }


@app.get("/api/v1/orders/by-payment-method", tags=["Orders"], dependencies=[Depends(verify_api_key)])
def orders_by_payment_method(
    start_date: Optional[date] = None,
    end_date: Optional[date] = None,
    conn=Depends(get_conn),
):
    where, params = date_filters(start_date, end_date)
    return rows(
        conn,
        f"""
        SELECT o.payment_method, COUNT(*) AS total_orders,
               ROUND(COALESCE(SUM(o.order_amount),0)::numeric,2) AS total_order_value,
               ROUND(AVG(o.order_amount)::numeric,2) AS avg_order_value
        FROM orders o WHERE {where}
        GROUP BY o.payment_method ORDER BY total_order_value DESC
        """,
        params,
    )


@app.get("/api/v1/orders/by-status", tags=["Orders"], dependencies=[Depends(verify_api_key)])
def orders_by_status(
    start_date: Optional[date] = None,
    end_date: Optional[date] = None,
    conn=Depends(get_conn),
):
    where, params = date_filters(start_date, end_date)
    return rows(
        conn,
        f"""
        SELECT o.order_status, COUNT(*) AS total_orders,
               ROUND(COALESCE(SUM(o.order_amount),0)::numeric,2) AS order_value
        FROM orders o WHERE {where}
        GROUP BY o.order_status ORDER BY total_orders DESC
        """,
        params,
    )


@app.get("/api/v1/orders/export.csv", tags=["Exports"], dependencies=[Depends(verify_api_key)])
def export_orders_csv(
    start_date: Optional[date] = None,
    end_date: Optional[date] = None,
    limit: int = Query(10000, ge=1, le=50000),
    conn=Depends(get_conn),
):
    where, params = date_filters(start_date, end_date)
    params["limit"] = limit
    data = rows(
        conn,
        f"""
        SELECT o.order_id, o.customer_id, o.restaurant_id, r.restaurant_name,
               o.order_time, o.delivery_time, o.delivery_time_minutes,
               o.order_amount, o.payment_method, o.order_status
        FROM orders o LEFT JOIN restaurants r ON r.restaurant_id=o.restaurant_id
        WHERE {where}
        ORDER BY o.order_time DESC NULLS LAST LIMIT :limit
        """,
        params,
    )
    output = io.StringIO()
    if data:
        writer = csv.DictWriter(output, fieldnames=list(data[0].keys()), extrasaction="ignore")
        writer.writeheader()
        for item in data:
            writer.writerow({
                key: value.isoformat() if isinstance(value, (datetime, date)) else value
                for key, value in item.items()
            })
    else:
        output.write("order_id,customer_id,restaurant_id,restaurant_name,order_time,delivery_time,delivery_time_minutes,order_amount,payment_method,order_status\n")
    output.seek(0)
    return StreamingResponse(
        iter([output.getvalue()]),
        media_type="text/csv",
        headers={"Content-Disposition": 'attachment; filename="orders_export.csv"'},
    )


@app.get("/api/v1/orders/{order_id}", tags=["Orders"], dependencies=[Depends(verify_api_key)])
def order_detail(order_id: int, conn=Depends(get_conn)):
    order = one(
        conn,
        """
        SELECT o.*, r.restaurant_name, r.location, r.rest_type, r.cuisines
        FROM orders o LEFT JOIN restaurants r ON r.restaurant_id=o.restaurant_id
        WHERE o.order_id=:order_id
        """,
        {"order_id": order_id},
    )
    if not order:
        raise HTTPException(status_code=404, detail="Order not found")
    order["transactions"] = rows(
        conn, "SELECT * FROM transactions WHERE order_id=:order_id ORDER BY payment_time",
        {"order_id": order_id},
    )
    order["delivery_events"] = rows(
        conn, "SELECT * FROM delivery_events WHERE order_id=:order_id ORDER BY event_timestamp",
        {"order_id": order_id},
    )
    order["cancellations"] = rows(
        conn, "SELECT * FROM cancellations WHERE order_id=:order_id ORDER BY cancelled_at",
        {"order_id": order_id},
    )
    return order


# ---------------------------------------------------------------------------
# Delivery SLA and delivery event analytics
# ---------------------------------------------------------------------------

@app.get("/api/v1/delivery/summary", tags=["Delivery"], dependencies=[Depends(verify_api_key)])
def delivery_summary(
    start_date: Optional[date] = None,
    end_date: Optional[date] = None,
    sla_minutes: int = Query(30, ge=1, le=240),
    conn=Depends(get_conn),
):
    where, params = date_filters(start_date, end_date)
    params["sla_minutes"] = sla_minutes
    return one(
        conn,
        f"""
        SELECT COUNT(*) AS orders_with_delivery_data,
               ROUND(AVG(o.delivery_time_minutes)::numeric,2) AS avg_minutes,
               ROUND(PERCENTILE_CONT(0.5) WITHIN GROUP
                     (ORDER BY o.delivery_time_minutes)::numeric,2) AS median_minutes,
               ROUND(PERCENTILE_CONT(0.9) WITHIN GROUP
                     (ORDER BY o.delivery_time_minutes)::numeric,2) AS p90_minutes,
               MIN(o.delivery_time_minutes) AS min_minutes,
               MAX(o.delivery_time_minutes) AS max_minutes,
               COUNT(*) FILTER (WHERE o.delivery_time_minutes <= :sla_minutes) AS within_sla,
               COUNT(*) FILTER (WHERE o.delivery_time_minutes > :sla_minutes) AS beyond_sla,
               ROUND(100.0 * COUNT(*) FILTER
                     (WHERE o.delivery_time_minutes <= :sla_minutes)
                     / NULLIF(COUNT(o.delivery_time_minutes),0),2) AS sla_compliance_pct
        FROM orders o
        WHERE {where} AND o.delivery_time_minutes >= 0
        """,
        params,
    )


@app.get("/api/v1/delivery/distribution", tags=["Delivery"], dependencies=[Depends(verify_api_key)])
def delivery_distribution(
    bucket_size: int = Query(10, ge=1, le=60),
    start_date: Optional[date] = None,
    end_date: Optional[date] = None,
    conn=Depends(get_conn),
):
    where, params = date_filters(start_date, end_date)
    params["bucket_size"] = bucket_size
    return rows(
        conn,
        f"""
        SELECT (FLOOR(o.delivery_time_minutes / :bucket_size) * :bucket_size)::int AS bucket_start_minutes,
               COUNT(*) AS order_count
        FROM orders o
        WHERE {where} AND o.delivery_time_minutes >= 0
        GROUP BY 1 ORDER BY 1
        """,
        params,
    )


@app.get("/api/v1/delivery/by-restaurant", tags=["Delivery"], dependencies=[Depends(verify_api_key)])
def delivery_by_restaurant(
    min_orders: int = Query(5, ge=1),
    sort_by: str = Query("avg_delivery_minutes", pattern="^(avg_delivery_minutes|delayed_pct|total_orders)$"),
    descending: bool = True,
    limit: int = Query(20, ge=1, le=200),
    start_date: Optional[date] = None,
    end_date: Optional[date] = None,
    conn=Depends(get_conn),
):
    where, params = date_filters(start_date, end_date)
    params.update(min_orders=min_orders, limit=limit)
    direction = "DESC" if descending else "ASC"
    return rows(
        conn,
        f"""
        SELECT r.restaurant_id, r.restaurant_name, r.location,
               COUNT(*) AS total_orders,
               ROUND(AVG(o.delivery_time_minutes)::numeric,2) AS avg_delivery_minutes,
               ROUND(PERCENTILE_CONT(0.5) WITHIN GROUP
                     (ORDER BY o.delivery_time_minutes)::numeric,2) AS median_delivery_minutes,
               ROUND(100.0 * COUNT(*) FILTER (WHERE o.delivery_time_minutes > 30)
                     / NULLIF(COUNT(o.delivery_time_minutes),0),2) AS delayed_pct
        FROM orders o JOIN restaurants r ON r.restaurant_id=o.restaurant_id
        WHERE {where} AND o.delivery_time_minutes >= 0
        GROUP BY r.restaurant_id, r.restaurant_name, r.location
        HAVING COUNT(*) >= :min_orders
        ORDER BY {sort_by} {direction} NULLS LAST
        LIMIT :limit
        """,
        params,
    )


@app.get("/api/v1/delivery/events", tags=["Delivery"], dependencies=[Depends(verify_api_key)])
def delivery_event_breakdown(
    start_date: Optional[date] = None,
    end_date: Optional[date] = None,
    conn=Depends(get_conn),
):
    clauses = ["1=1"]
    params: dict[str, Any] = {}
    if start_date:
        clauses.append("d.event_timestamp >= :start_date")
        params["start_date"] = datetime.combine(start_date, datetime.min.time())
    if end_date:
        clauses.append("d.event_timestamp < :end_date")
        params["end_date"] = datetime.combine(end_date.fromordinal(end_date.toordinal() + 1), datetime.min.time())
    return rows(
        conn,
        f"""
        SELECT d.event_type, COUNT(*) AS event_count,
               COUNT(DISTINCT d.order_id) AS affected_orders,
               COUNT(DISTINCT d.rider_id) AS distinct_riders
        FROM delivery_events d WHERE {' AND '.join(clauses)}
        GROUP BY d.event_type ORDER BY event_count DESC
        """,
        params,
    )


# ---------------------------------------------------------------------------
# Restaurant analytics
# ---------------------------------------------------------------------------

@app.get("/api/v1/restaurants", tags=["Restaurants"], dependencies=[Depends(verify_api_key)])
def list_restaurants(
    search: Optional[str] = None,
    location: Optional[str] = None,
    rest_type: Optional[str] = None,
    min_rating: Optional[float] = Query(None, ge=0, le=5),
    limit: int = Query(100, ge=1, le=500),
    offset: int = Query(0, ge=0),
    conn=Depends(get_conn),
):
    clauses = ["1=1"]
    params: dict[str, Any] = {"limit": limit, "offset": offset}
    if search:
        clauses.append("r.restaurant_name ILIKE :search")
        params["search"] = f"%{search}%"
    if location:
        clauses.append("r.location = :location")
        params["location"] = location
    if rest_type:
        clauses.append("r.rest_type = :rest_type")
        params["rest_type"] = rest_type
    if min_rating is not None:
        clauses.append("r.rating >= :min_rating")
        params["min_rating"] = min_rating
    return {
        "items": rows(
            conn,
            f"""
            SELECT r.restaurant_id, r.restaurant_name, r.online_order, r.book_table,
                   r.rating, r.votes, r.location, r.rest_type, r.cuisines,
                   r.approx_cost_for_two_people,
                   COUNT(o.order_id) AS order_count,
                   ROUND(AVG(o.delivery_time_minutes)::numeric,2) AS avg_delivery_minutes
            FROM restaurants r LEFT JOIN orders o ON o.restaurant_id=r.restaurant_id
            WHERE {' AND '.join(clauses)}
            GROUP BY r.restaurant_id
            ORDER BY order_count DESC, r.rating DESC NULLS LAST
            LIMIT :limit OFFSET :offset
            """,
            params,
        ),
        "limit": limit,
        "offset": offset,
    }


@app.get("/api/v1/restaurants/rankings", tags=["Restaurants"], dependencies=[Depends(verify_api_key)])
def restaurant_rankings(
    metric: str = Query("order_value", pattern="^(order_value|orders|avg_rating|avg_delivery_minutes|cancellation_rate_pct)$"),
    limit: int = Query(10, ge=1, le=100),
    conn=Depends(get_conn),
):
    # All sort expressions are allow-listed.
    sort_map = {
        "order_value": "order_value",
        "orders": "total_orders",
        "avg_rating": "r.rating",
        "avg_delivery_minutes": "avg_delivery_minutes",
        "cancellation_rate_pct": "cancellation_rate_pct",
    }
    sort_col = sort_map[metric]
    return rows(
        conn,
        f"""
        SELECT r.restaurant_id, r.restaurant_name, r.location, r.rating,
               COUNT(DISTINCT o.order_id) AS total_orders,
               ROUND(COALESCE(SUM(o.order_amount),0)::numeric,2) AS order_value,
               ROUND(AVG(o.delivery_time_minutes)::numeric,2) AS avg_delivery_minutes,
               ROUND(100.0 * COUNT(DISTINCT c.order_id)
                     / NULLIF(COUNT(DISTINCT o.order_id),0),2) AS cancellation_rate_pct
        FROM restaurants r
        LEFT JOIN orders o ON o.restaurant_id=r.restaurant_id
        LEFT JOIN cancellations c ON c.order_id=o.order_id
        GROUP BY r.restaurant_id
        ORDER BY {sort_col} DESC NULLS LAST
        LIMIT :limit
        """,
        {"limit": limit},
    )


@app.get("/api/v1/restaurants/{restaurant_id}", tags=["Restaurants"], dependencies=[Depends(verify_api_key)])
def restaurant_detail(restaurant_id: int, conn=Depends(get_conn)):
    restaurant = one(
        conn, "SELECT * FROM restaurants WHERE restaurant_id=:id", {"id": restaurant_id}
    )
    if not restaurant:
        raise HTTPException(status_code=404, detail="Restaurant not found")
    restaurant["metrics"] = one(
        conn,
        """
        SELECT COUNT(*) AS total_orders,
               COUNT(DISTINCT customer_id) AS unique_customers,
               ROUND(COALESCE(SUM(order_amount),0)::numeric,2) AS order_value,
               ROUND(AVG(order_amount)::numeric,2) AS avg_order_value,
               ROUND(AVG(delivery_time_minutes)::numeric,2) AS avg_delivery_minutes,
               COUNT(*) FILTER (WHERE delivery_time_minutes > 30) AS delayed_orders
        FROM orders WHERE restaurant_id=:id
        """,
        {"id": restaurant_id},
    )
    restaurant["monthly_trend"] = rows(
        conn,
        """
        SELECT DATE_TRUNC('month', order_time)::date AS month,
               COUNT(*) AS orders,
               ROUND(COALESCE(SUM(order_amount),0)::numeric,2) AS order_value
        FROM orders WHERE restaurant_id=:id
        GROUP BY 1 ORDER BY 1
        """,
        {"id": restaurant_id},
    )
    return restaurant


# ---------------------------------------------------------------------------
# Cancellation analysis
# ---------------------------------------------------------------------------

@app.get("/api/v1/cancellations/summary", tags=["Cancellations"], dependencies=[Depends(verify_api_key)])
def cancellation_summary(
    start_date: Optional[date] = None,
    end_date: Optional[date] = None,
    conn=Depends(get_conn),
):
    clauses = ["1=1"]
    params: dict[str, Any] = {}
    if start_date:
        clauses.append("c.cancelled_at >= :start_date")
        params["start_date"] = datetime.combine(start_date, datetime.min.time())
    if end_date:
        clauses.append("c.cancelled_at < :end_date")
        params["end_date"] = datetime.combine(end_date.fromordinal(end_date.toordinal() + 1), datetime.min.time())
    return one(
        conn,
        f"""
        SELECT COUNT(*) AS cancellation_records,
               COUNT(DISTINCT c.order_id) AS cancelled_orders,
               COUNT(DISTINCT c.customer_id) AS customers_with_cancellations,
               COUNT(DISTINCT c.restaurant_id) AS restaurants_with_cancellations
        FROM cancellations c WHERE {' AND '.join(clauses)}
        """,
        params,
    )


@app.get("/api/v1/cancellations/by-reason", tags=["Cancellations"], dependencies=[Depends(verify_api_key)])
def cancellations_by_reason(
    start_date: Optional[date] = None,
    end_date: Optional[date] = None,
    conn=Depends(get_conn),
):
    clauses = ["1=1"]
    params: dict[str, Any] = {}
    if start_date:
        clauses.append("c.cancelled_at >= :start_date")
        params["start_date"] = datetime.combine(start_date, datetime.min.time())
    if end_date:
        clauses.append("c.cancelled_at < :end_date")
        params["end_date"] = datetime.combine(end_date.fromordinal(end_date.toordinal() + 1), datetime.min.time())
    return rows(
        conn,
        f"""
        SELECT c.cancellation_reason, COUNT(*) AS cancellations,
               COUNT(DISTINCT c.order_id) AS affected_orders,
               ROUND(100.0 * COUNT(*) / NULLIF(SUM(COUNT(*)) OVER (),0),2) AS percentage
        FROM cancellations c WHERE {' AND '.join(clauses)}
        GROUP BY c.cancellation_reason ORDER BY cancellations DESC
        """,
        params,
    )


@app.get("/api/v1/cancellations/by-restaurant", tags=["Cancellations"], dependencies=[Depends(verify_api_key)])
def cancellations_by_restaurant(
    min_orders: int = Query(5, ge=1),
    limit: int = Query(20, ge=1, le=200),
    conn=Depends(get_conn),
):
    return rows(
        conn,
        """
        SELECT r.restaurant_id, r.restaurant_name,
               COUNT(DISTINCT o.order_id) AS total_orders,
               COUNT(DISTINCT c.order_id) AS cancelled_orders,
               ROUND(100.0 * COUNT(DISTINCT c.order_id)
                     / NULLIF(COUNT(DISTINCT o.order_id),0),2) AS cancellation_rate_pct
        FROM restaurants r
        JOIN orders o ON o.restaurant_id=r.restaurant_id
        LEFT JOIN cancellations c ON c.order_id=o.order_id
        GROUP BY r.restaurant_id, r.restaurant_name
        HAVING COUNT(DISTINCT o.order_id) >= :min_orders
        ORDER BY cancellation_rate_pct DESC NULLS LAST
        LIMIT :limit
        """,
        {"min_orders": min_orders, "limit": limit},
    )


@app.get("/api/v1/cancellations/validation", tags=["Cancellations"], dependencies=[Depends(verify_api_key)])
def cancellation_validation(conn=Depends(get_conn)):
    return rows(
        conn,
        """
        SELECT o.order_status, COUNT(*) AS total_orders,
               COUNT(*) FILTER (WHERE EXISTS (
                   SELECT 1 FROM cancellations c WHERE c.order_id=o.order_id
               )) AS orders_with_cancellation_record,
               COUNT(*) FILTER (WHERE NOT EXISTS (
                   SELECT 1 FROM cancellations c WHERE c.order_id=o.order_id
               )) AS orders_without_cancellation_record
        FROM orders o GROUP BY o.order_status ORDER BY total_orders DESC
        """,
    )


# ---------------------------------------------------------------------------
# Customer retention and churn
# ---------------------------------------------------------------------------

@app.get("/api/v1/retention/summary", tags=["Retention"], dependencies=[Depends(verify_api_key)])
def retention_summary(conn=Depends(get_conn)):
    return one(
        conn,
        """
        SELECT COUNT(*) AS customers,
               COUNT(*) FILTER (WHERE churn_status ILIKE 'churned') AS churned_customers,
               ROUND(100.0 * COUNT(*) FILTER (WHERE churn_status ILIKE 'churned')
                     / NULLIF(COUNT(*),0),2) AS churn_rate_pct,
               ROUND(AVG(days_since_last_order)::numeric,2) AS avg_days_since_last_order,
               ROUND(AVG(repeat_orders)::numeric,2) AS avg_repeat_orders
        FROM retention_activity
        """,
    )


@app.get("/api/v1/retention/by-status", tags=["Retention"], dependencies=[Depends(verify_api_key)])
def retention_by_status(conn=Depends(get_conn)):
    return rows(
        conn,
        """
        SELECT churn_status, COUNT(*) AS customers,
               ROUND(100.0 * COUNT(*) / NULLIF(SUM(COUNT(*)) OVER (),0),2) AS customer_pct,
               ROUND(AVG(days_since_last_order)::numeric,2) AS avg_days_since_last_order,
               ROUND(AVG(repeat_orders)::numeric,2) AS avg_repeat_orders
        FROM retention_activity GROUP BY churn_status ORDER BY customers DESC
        """,
    )


@app.get("/api/v1/retention/cohorts", tags=["Retention"], dependencies=[Depends(verify_api_key)])
def retention_by_repeat_orders(conn=Depends(get_conn)):
    return rows(
        conn,
        """
        SELECT repeat_orders, COUNT(*) AS total_customers,
               ROUND(AVG(days_since_last_order)::numeric,2) AS avg_days_inactive,
               COUNT(*) FILTER (WHERE churn_status ILIKE 'churned') AS churned_customers
        FROM retention_activity
        GROUP BY repeat_orders ORDER BY repeat_orders
        """,
    )


@app.get("/api/v1/retention/customers", tags=["Retention"], dependencies=[Depends(verify_api_key)])
def retention_customers(
    churn_status: Optional[str] = None,
    min_days_inactive: Optional[int] = Query(None, ge=0),
    min_repeat_orders: Optional[int] = Query(None, ge=0),
    limit: int = Query(100, ge=1, le=500),
    offset: int = Query(0, ge=0),
    conn=Depends(get_conn),
):
    clauses = ["1=1"]
    params: dict[str, Any] = {"limit": limit, "offset": offset}
    if churn_status:
        clauses.append("churn_status = :churn_status")
        params["churn_status"] = churn_status
    if min_days_inactive is not None:
        clauses.append("days_since_last_order >= :min_days")
        params["min_days"] = min_days_inactive
    if min_repeat_orders is not None:
        clauses.append("repeat_orders >= :min_repeat")
        params["min_repeat"] = min_repeat_orders
    return {
        "items": rows(
            conn,
            f"""
            SELECT retention_id, customer_id, repeat_orders, last_active_date,
                   days_since_last_order, churn_status
            FROM retention_activity WHERE {' AND '.join(clauses)}
            ORDER BY days_since_last_order DESC NULLS LAST
            LIMIT :limit OFFSET :offset
            """,
            params,
        ),
        "limit": limit,
        "offset": offset,
    }


# ---------------------------------------------------------------------------
# Payments and transaction reconciliation
# ---------------------------------------------------------------------------

@app.get("/api/v1/payments/summary", tags=["Payments"], dependencies=[Depends(verify_api_key)])
def payment_summary(
    start_date: Optional[date] = None,
    end_date: Optional[date] = None,
    conn=Depends(get_conn),
):
    clauses = ["1=1"]
    params: dict[str, Any] = {}
    if start_date:
        clauses.append("t.payment_time >= :start_date")
        params["start_date"] = datetime.combine(start_date, datetime.min.time())
    if end_date:
        clauses.append("t.payment_time < :end_date")
        params["end_date"] = datetime.combine(end_date.fromordinal(end_date.toordinal() + 1), datetime.min.time())
    return one(
        conn,
        f"""
        SELECT COUNT(*) AS transaction_records,
               COUNT(DISTINCT t.order_id) AS orders_with_transactions,
               COUNT(DISTINCT t.customer_id) AS customers_with_transactions,
               ROUND(COALESCE(SUM(t.payment_amount),0)::numeric,2) AS payment_amount_sum,
               ROUND(COALESCE(SUM(t.total_payment),0)::numeric,2) AS total_payment_sum,
               COUNT(*) FILTER (WHERE t.payment_status ILIKE 'success') AS successful_transactions,
               COUNT(*) FILTER (WHERE t.payment_status ILIKE 'failed') AS failed_transactions
        FROM transactions t WHERE {' AND '.join(clauses)}
        """,
        params,
    )


@app.get("/api/v1/payments/by-status", tags=["Payments"], dependencies=[Depends(verify_api_key)])
def payments_by_status(conn=Depends(get_conn)):
    return rows(
        conn,
        """
        SELECT payment_status, COUNT(*) AS transaction_count,
               ROUND(COALESCE(SUM(payment_amount),0)::numeric,2) AS payment_amount
        FROM transactions GROUP BY payment_status ORDER BY transaction_count DESC
        """,
    )


@app.get("/api/v1/payments/by-country", tags=["Payments"], dependencies=[Depends(verify_api_key)])
def payments_by_country(conn=Depends(get_conn)):
    return rows(
        conn,
        """
        SELECT country, COUNT(*) AS transaction_count,
               ROUND(COALESCE(SUM(payment_amount),0)::numeric,2) AS payment_amount,
               COUNT(DISTINCT customer_id) AS customers
        FROM transactions GROUP BY country ORDER BY payment_amount DESC
        """,
    )


@app.get("/api/v1/payments/reconciliation", tags=["Payments"], dependencies=[Depends(verify_api_key)])
def payment_reconciliation(conn=Depends(get_conn)):
    return {
        "transactions_without_order": one(
            conn,
            """
            SELECT COUNT(*) AS issue_count FROM transactions t
            LEFT JOIN orders o ON o.order_id=t.order_id
            WHERE t.order_id IS NOT NULL AND o.order_id IS NULL
            """,
        )["issue_count"],
        "order_vs_transaction_amount": rows(
            conn,
            """
            SELECT o.order_id, o.order_amount,
                   ROUND(SUM(t.payment_amount)::numeric,2) AS transaction_amount_sum,
                   ROUND((o.order_amount - SUM(t.payment_amount))::numeric,2) AS difference
            FROM orders o JOIN transactions t ON t.order_id=o.order_id
            GROUP BY o.order_id, o.order_amount
            HAVING ABS(COALESCE(o.order_amount,0)-COALESCE(SUM(t.payment_amount),0)) > 0.01
            ORDER BY ABS(COALESCE(o.order_amount,0)-COALESCE(SUM(t.payment_amount),0)) DESC
            LIMIT 500
            """,
        ),
    }


@app.get("/api/v1/payments/transactions", tags=["Payments"], dependencies=[Depends(verify_api_key)])
def list_transactions(
    order_id: Optional[int] = None,
    customer_id: Optional[int] = None,
    payment_status: Optional[str] = None,
    limit: int = Query(100, ge=1, le=500),
    offset: int = Query(0, ge=0),
    conn=Depends(get_conn),
):
    clauses = ["1=1"]
    params: dict[str, Any] = {"limit": limit, "offset": offset}
    if order_id is not None:
        clauses.append("t.order_id=:order_id")
        params["order_id"] = order_id
    if customer_id is not None:
        clauses.append("t.customer_id=:customer_id")
        params["customer_id"] = customer_id
    if payment_status:
        clauses.append("t.payment_status=:payment_status")
        params["payment_status"] = payment_status
    return {
        "items": rows(
            conn,
            f"""
            SELECT t.* FROM transactions t WHERE {' AND '.join(clauses)}
            ORDER BY t.payment_time DESC NULLS LAST
            LIMIT :limit OFFSET :offset
            """,
            params,
        ),
        "limit": limit,
        "offset": offset,
    }


# ---------------------------------------------------------------------------
# App engagement analytics
# ---------------------------------------------------------------------------

@app.get("/api/v1/app-events/summary", tags=["App Events"], dependencies=[Depends(verify_api_key)])
def app_event_summary(
    start_date: Optional[date] = None,
    end_date: Optional[date] = None,
    conn=Depends(get_conn),
):
    clauses = ["1=1"]
    params: dict[str, Any] = {}
    if start_date:
        clauses.append("event_timestamp >= :start_date")
        params["start_date"] = datetime.combine(start_date, datetime.min.time())
    if end_date:
        clauses.append("event_timestamp < :end_date")
        params["end_date"] = datetime.combine(end_date.fromordinal(end_date.toordinal() + 1), datetime.min.time())
    return one(
        conn,
        f"""
        SELECT COUNT(*) AS total_events,
               COUNT(DISTINCT customer_id) AS unique_users,
               COUNT(DISTINCT session_id) AS unique_sessions,
               COUNT(DISTINCT event_type) AS event_types
        FROM app_events WHERE {' AND '.join(clauses)}
        """,
        params,
    )


@app.get("/api/v1/app-events/by-type", tags=["App Events"], dependencies=[Depends(verify_api_key)])
def app_events_by_type(
    start_date: Optional[date] = None,
    end_date: Optional[date] = None,
    conn=Depends(get_conn),
):
    clauses = ["1=1"]
    params: dict[str, Any] = {}
    if start_date:
        clauses.append("event_timestamp >= :start_date")
        params["start_date"] = datetime.combine(start_date, datetime.min.time())
    if end_date:
        clauses.append("event_timestamp < :end_date")
        params["end_date"] = datetime.combine(end_date.fromordinal(end_date.toordinal() + 1), datetime.min.time())
    return rows(
        conn,
        f"""
        SELECT event_type, COUNT(*) AS event_count,
               COUNT(DISTINCT customer_id) AS unique_users,
               COUNT(DISTINCT session_id) AS unique_sessions
        FROM app_events WHERE {' AND '.join(clauses)}
        GROUP BY event_type ORDER BY event_count DESC
        """,
        params,
    )


@app.get("/api/v1/app-events/daily-active-users", tags=["App Events"], dependencies=[Depends(verify_api_key)])
def daily_active_users(
    start_date: Optional[date] = None,
    end_date: Optional[date] = None,
    conn=Depends(get_conn),
):
    clauses = ["1=1"]
    params: dict[str, Any] = {}
    if start_date:
        clauses.append("event_timestamp >= :start_date")
        params["start_date"] = datetime.combine(start_date, datetime.min.time())
    if end_date:
        clauses.append("event_timestamp < :end_date")
        params["end_date"] = datetime.combine(end_date.fromordinal(end_date.toordinal() + 1), datetime.min.time())
    return rows(
        conn,
        f"""
        SELECT event_timestamp::date AS event_date,
               COUNT(DISTINCT customer_id) AS daily_active_users,
               COUNT(DISTINCT session_id) AS sessions,
               COUNT(*) AS events
        FROM app_events WHERE {' AND '.join(clauses)}
        GROUP BY event_timestamp::date ORDER BY event_date
        """,
        params,
    )


@app.get("/api/v1/app-events/customers/{customer_id}", tags=["App Events"], dependencies=[Depends(verify_api_key)])
def customer_app_activity(
    customer_id: int,
    limit: int = Query(100, ge=1, le=500),
    conn=Depends(get_conn),
):
    return rows(
        conn,
        """
        SELECT event_id, customer_id, session_id, event_type, event_timestamp
        FROM app_events WHERE customer_id=:customer_id
        ORDER BY event_timestamp DESC NULLS LAST LIMIT :limit
        """,
        {"customer_id": customer_id, "limit": limit},
    )


# ---------------------------------------------------------------------------
# Data quality and operational diagnostics
# ---------------------------------------------------------------------------

@app.get("/api/v1/quality/row-counts", tags=["Data Quality"], dependencies=[Depends(verify_api_key)])
def row_counts(conn=Depends(get_conn)):
    tables = [
        "restaurants", "orders", "transactions", "delivery_events",
        "app_events", "cancellations", "retention_activity",
    ]
    result = {}
    for table in tables:
        # Table names are from this fixed allow-list, not request input.
        result[table] = one(conn, f"SELECT COUNT(*) AS count FROM public.{table}")["count"]
    return result


@app.get("/api/v1/quality/referential-integrity", tags=["Data Quality"], dependencies=[Depends(verify_api_key)])
def referential_integrity(conn=Depends(get_conn)):
    return rows(
        conn,
        """
        SELECT 'orders_without_restaurant' AS check_name, COUNT(*) AS issue_count
        FROM orders o LEFT JOIN restaurants r ON r.restaurant_id=o.restaurant_id
        WHERE o.restaurant_id IS NOT NULL AND r.restaurant_id IS NULL
        UNION ALL
        SELECT 'transactions_without_order', COUNT(*)
        FROM transactions t LEFT JOIN orders o ON o.order_id=t.order_id
        WHERE t.order_id IS NOT NULL AND o.order_id IS NULL
        UNION ALL
        SELECT 'delivery_events_without_order', COUNT(*)
        FROM delivery_events d LEFT JOIN orders o ON o.order_id=d.order_id
        WHERE d.order_id IS NOT NULL AND o.order_id IS NULL
        UNION ALL
        SELECT 'cancellations_without_order', COUNT(*)
        FROM cancellations c LEFT JOIN orders o ON o.order_id=c.order_id
        WHERE c.order_id IS NOT NULL AND o.order_id IS NULL
        """,
    )


@app.get("/api/v1/quality/nulls", tags=["Data Quality"], dependencies=[Depends(verify_api_key)])
def null_quality(conn=Depends(get_conn)):
    return {
        "orders": one(
            conn,
            """
            SELECT COUNT(*) FILTER (WHERE customer_id IS NULL) AS null_customer_id,
                   COUNT(*) FILTER (WHERE restaurant_id IS NULL) AS null_restaurant_id,
                   COUNT(*) FILTER (WHERE order_time IS NULL) AS null_order_time,
                   COUNT(*) FILTER (WHERE order_amount IS NULL) AS null_order_amount,
                   COUNT(*) FILTER (WHERE delivery_time_minutes IS NULL) AS null_delivery_minutes
            FROM orders
            """,
        ),
        "restaurants": one(
            conn,
            """
            SELECT COUNT(*) FILTER (WHERE restaurant_name IS NULL) AS null_restaurant_name,
                   COUNT(*) FILTER (WHERE rating IS NULL) AS null_rating,
                   COUNT(*) FILTER (WHERE location IS NULL) AS null_location
            FROM restaurants
            """,
        ),
        "transactions": one(
            conn,
            """
            SELECT COUNT(*) FILTER (WHERE order_id IS NULL) AS null_order_id,
                   COUNT(*) FILTER (WHERE payment_amount IS NULL) AS null_payment_amount,
                   COUNT(*) FILTER (WHERE payment_status IS NULL) AS null_payment_status
            FROM transactions
            """,
        ),
    }


@app.get("/api/v1/quality/duplicate-checks", tags=["Data Quality"], dependencies=[Depends(verify_api_key)])
def duplicate_checks(conn=Depends(get_conn)):
    return {
        "duplicate_order_ids": one(
            conn,
            "SELECT COUNT(*) AS count FROM (SELECT order_id FROM orders GROUP BY order_id HAVING COUNT(*)>1) x",
        )["count"],
        "duplicate_restaurant_ids": one(
            conn,
            "SELECT COUNT(*) AS count FROM (SELECT restaurant_id FROM restaurants GROUP BY restaurant_id HAVING COUNT(*)>1) x",
        )["count"],
        "duplicate_event_ids": one(
            conn,
            """
            SELECT
              (SELECT COUNT(*) FROM (SELECT event_id FROM app_events GROUP BY event_id HAVING COUNT(*)>1) a)
              +
              (SELECT COUNT(*) FROM (SELECT event_id FROM delivery_events GROUP BY event_id HAVING COUNT(*)>1) d)
              AS count
            """,
        )["count"],
    }


# ---------------------------------------------------------------------------
# Error handlers
# ---------------------------------------------------------------------------

@app.exception_handler(SQLAlchemyError)
def sqlalchemy_error_handler(request, exc):
    return Response(
        content='{"detail":"A database error occurred. Check server logs."}',
        status_code=503,
        media_type="application/json",
    )


@app.on_event("shutdown")
def shutdown_event():
    engine.dispose()


if __name__ == "__main__":
    import uvicorn
    host = os.getenv("HOST", "127.0.0.1")
    port = int(os.getenv("PORT", "8000"))
    uvicorn.run("main:app", host=host, port=port, reload=True)
