# 🍽️ Zomato Delivery Analytics & Business Intelligence Platform

An end-to-end data platform and analytics system for food delivery operations. This project integrates an enterprise **Power BI Dashboard** with a high-performance **FastAPI Analytics Engine** backed by **PostgreSQL**, delivering real-time metrics across order lifecycle, delivery SLAs, customer retention, financial reconciliation, and rider performance.

---

## 📌 Project Architecture

```
                                  ┌────────────────────────┐
                                  │   Raw & Processed Data │
                                  │    (CSV Datasets)      │
                                  └───────────┬────────────┘
                                              │
                                              ▼ (scripts/load_data.py)
                                  ┌────────────────────────┐
                                  │  PostgreSQL Database   │
                                  │   (food_delivery_db)   │
                                  └───────────┬────────────┘
                                              │
                      ┌───────────────────────┴───────────────────────┐
                      ▼                                               ▼
          ┌───────────────────────┐                       ┌───────────────────────┐
          │    FastAPI Backend    │                       │  Power BI Dashboard   │
          │    (Analytics API)    │                       │   (Zomato2.pbix)      │
          └───────────┬───────────┘                       └───────────────────────┘
                      │
       ┌──────────────┴──────────────┐
       ▼                             ▼
 Interactive Docs              Downstream BI /
  (/docs, /redoc)            Custom Dashboards
```

---

## 📁 Repository Structure

```
.
├── dashboard/
│   └── Zomato2.pbix             # Power BI interactive executive dashboard
├── data/
│   ├── data (1).csv             # Raw source dataset
│   └── Food_Delivery_Dataset (1).csv
├── processed/                   # Cleaned, standardized tabular data
│   ├── app_events.csv           # In-app user interactions and telemetry
│   ├── cancellations.csv        # Order cancellation records and reasons
│   ├── clean_orders.csv         # Validated order transaction records
│   ├── clean_restaurants1.csv   # Restaurant profiles, ratings, and cuisines
│   ├── clean_transactions.csv   # Payment transaction records and statuses
│   ├── delivery_events.csv      # Rider delivery milestone timeline
│   └── retention_activity.csv   # Customer repeat frequency and churn classification
├── scripts/
│   ├── load_data.py             # Automated ingestion pipeline (CSVs -> PostgreSQL)
│   └── verify_api.py            # API smoke testing and database validation suite
├── .env.example                 # Safe environment configuration template
├── .gitignore                   # Git exclusion rules (venv, .env, caches)
├── main.py                      # FastAPI application with 40+ analytics endpoints
├── requirements.txt             # Python dependencies
└── README.md                    # Project documentation
```

---

## ⚡ Tech Stack & Tools

- **Backend Framework**: [FastAPI](https://fastapi.tiangolo.com/) (Python 3.12)
- **ASGI Server**: [Uvicorn](https://www.uvicorn.org/)
- **Database**: [PostgreSQL](https://www.postgresql.org/)
- **ORM / Query Engine**: [SQLAlchemy 2.0](https://www.sqlalchemy.org/) with multi-driver auto-detection (`psycopg` / `psycopg2-binary`)
- **Data Manipulation**: [Pandas](https://pandas.pydata.org/)
- **Business Intelligence**: [Microsoft Power BI](https://powerbi.microsoft.com/)

---

## 🚀 Quickstart Guide

### 1. Prerequisites
- **Python 3.10+** (Tested on Python 3.12)
- **PostgreSQL 14+** running locally or in the cloud
- **Power BI Desktop** (to view `.pbix` dashboards)

### 2. Virtual Environment Setup
Clone the repository and create an isolated virtual environment:

```bash
# Clone the repository
git clone https://github.com/Namratapaul26/-Zomato-Delivery-Analytics.git
cd -Zomato-Delivery-Analytics

# Create and activate virtual environment
python -m venv venv

# On Windows:
.\venv\Scripts\activate
# On Linux/macOS:
source venv/bin/activate

# Install required dependencies
pip install -r requirements.txt
```

### 3. Environment Configuration
Copy `.env.example` to `.env` and fill in your PostgreSQL credentials:

```bash
cp .env.example .env
```

Edit `.env`:
```env
DB_HOST=localhost
DB_PORT=5432
DB_NAME=food_delivery_db
DB_USER=postgres
DB_PASSWORD=your_password
DB_POOL_SIZE=5
DB_MAX_OVERFLOW=10
CORS_ORIGINS=http://localhost:3000,http://localhost:5173
# Optional: API_KEY=your_secret_api_key
```

### 4. (Optional) Ingest Processed Data to PostgreSQL
If your database tables are not yet populated, run the automated data loader:

```bash
python scripts/load_data.py
```
This loads and indexes all datasets from the `processed/` directory into their corresponding PostgreSQL tables (`restaurants`, `orders`, `transactions`, `delivery_events`, `app_events`, `cancellations`, `retention_activity`).

### 5. Verify Setup
Run the included verification suite to smoke-test all endpoints against your database:

```bash
python scripts/verify_api.py
```

### 6. Run the FastAPI Application
Start the development server with live reload:

```bash
uvicorn main:app --reload
```
or run directly:
```bash
python main.py
```

The API will be available at:
- **Root**: `http://127.0.0.1:8000/`
- **Swagger UI Interactive Docs**: `http://127.0.0.1:8000/docs`
- **ReDoc UI**: `http://127.0.0.1:8000/redoc`
- **Health Check**: `http://127.0.0.1:8000/health`

---

## 📊 Power BI Dashboard

The `dashboard/Zomato2.pbix` file contains a pre-built executive dashboard providing:
- **Executive Summary**: Total revenue, gross orders, average order value (AOV), and customer retention.
- **Delivery SLA Performance**: On-time delivery rate vs 30-minute benchmark, delay heatmaps, and rider utilization.
- **Restaurant Intelligence**: Top performing restaurant clusters, rating distributions, and cost-for-two correlations.
- **Cancellation & Churn Drivers**: Root causes behind cancellations, churn rates, and inactivity cohorts.
- **Financial Reconciliation**: Payment gateway transaction breakdowns, settlement status, and discrepancy audits.

---

## 📡 API Endpoints Catalog

The FastAPI service exposes over 40 parameterized analytics endpoints:

### System & Metadata
| Endpoint | Method | Description |
| :--- | :---: | :--- |
| `/` | `GET` | Service version, available docs, and system greeting |
| `/health` | `GET` | Live PostgreSQL connectivity check and timestamp |
| `/api/v1/meta/tables` | `GET` | Catalog of monitored analytics database tables |
| `/api/v1/meta/columns/{table_name}` | `GET` | Schema structure, types, and nullability for a table |
| `/api/v1/filters` | `GET` | Distinct dropdown filter values (statuses, locations, payment modes) |

### Dashboard & Executive KPIs
| Endpoint | Method | Description |
| :--- | :---: | :--- |
| `/api/v1/dashboard/summary` | `GET` | High-level KPIs: GMV, total orders, SLA compliance %, cancellations, churn |
| `/api/v1/dashboard/trends` | `GET` | Time-series aggregations (day / week / month grain) |
| `/api/v1/dashboard/order-status` | `GET` | Breakdown of orders across lifecycle stages |

### Orders
| Endpoint | Method | Description |
| :--- | :---: | :--- |
| `/api/v1/orders` | `GET` | Filtered, paginated list of customer orders with restaurant names |
| `/api/v1/orders/by-payment-method` | `GET` | Order volume and GMV grouped by payment method |
| `/api/v1/orders/by-status` | `GET` | Volume and revenue by order status |
| `/api/v1/orders/export.csv` | `GET` | Stream CSV export of filtered orders |
| `/api/v1/orders/{order_id}` | `GET` | Order details, including linked payment transactions and delivery timeline |

### Delivery SLAs & Rider Tracking
| Endpoint | Method | Description |
| :--- | :---: | :--- |
| `/api/v1/delivery/summary` | `GET` | SLA compliance rate, avg delivery duration, delayed order counts |
| `/api/v1/delivery/distribution` | `GET` | Delivery duration histogram bins (<20m, 20-30m, 30-45m, 45m+) |
| `/api/v1/delivery/by-restaurant` | `GET` | Average delivery speed and delay rates ranked by restaurant |
| `/api/v1/delivery/events` | `GET` | Rider event telemetry (assigned, accepted, picked_up, delivered) |

### Restaurant Analytics
| Endpoint | Method | Description |
| :--- | :---: | :--- |
| `/api/v1/restaurants` | `GET` | Search and filter restaurants with location, ratings, and order metrics |
| `/api/v1/restaurants/rankings` | `GET` | Leaderboard ranked by order value, order count, ratings, or cancellation rate |
| `/api/v1/restaurants/{restaurant_id}` | `GET` | Deep-dive profile: order count, AOV, monthly trends, and delay stats |

### Cancellations & Churn
| Endpoint | Method | Description |
| :--- | :---: | :--- |
| `/api/v1/cancellations/summary` | `GET` | Cancellation rate and total canceled orders |
| `/api/v1/cancellations/by-reason` | `GET` | Frequency of cancellation drivers (e.g. restaurant delay, rider unavailable) |
| `/api/v1/cancellations/by-restaurant` | `GET` | Cancellation concentration across restaurants |
| `/api/v1/retention/summary` | `GET` | Churn percentage, repeat buyer counts, active base |
| `/api/v1/retention/by-status` | `GET` | Customer counts by churn status (Active, At-Risk, Churned) |
| `/api/v1/retention/cohorts` | `GET` | Repeat order frequency groupings (1 order, 2-5, 6-10, 10+) |
| `/api/v1/retention/customers` | `GET` | Paginated customer retention activity list |

### Payments & Financials
| Endpoint | Method | Description |
| :--- | :---: | :--- |
| `/api/v1/payments/summary` | `GET` | Total payment volume, successful vs failed rates |
| `/api/v1/payments/by-status` | `GET` | Payment status breakdown (Success, Failed, Pending, Refunded) |
| `/api/v1/payments/reconciliation` | `GET` | Order value vs transaction payment reconciliation audit |
| `/api/v1/payments/transactions` | `GET` | Paginated ledger of individual transaction records |

### User Engagement & App Telemetry
| Endpoint | Method | Description |
| :--- | :---: | :--- |
| `/api/v1/app-events/summary` | `GET` | Total app sessions, unique engaged users, event counts |
| `/api/v1/app-events/by-type` | `GET` | Breakdown of event types (view_menu, add_to_cart, search, etc.) |
| `/api/v1/app-events/daily-active-users` | `GET` | DAU trend tracking across dates |
| `/api/v1/app-events/customers/{customer_id}` | `GET` | Chronological session event stream for a specific customer |

### Data Quality Auditing
| Endpoint | Method | Description |
| :--- | :---: | :--- |
| `/api/v1/quality/row-counts` | `GET` | Current table record counts across all core entities |
| `/api/v1/quality/referential-integrity` | `GET` | Orphaned record count (e.g. orders without matching restaurant) |
| `/api/v1/quality/nulls` | `GET` | Audit of missing essential values across critical columns |
| `/api/v1/quality/duplicate-checks` | `GET` | Duplicate primary key checks on event and transaction tables |

---

## 🔒 Security & Best Practices

- **Zero Secret Leaks**: The `.env` file containing local credentials is fully excluded in `.gitignore`. Use `.env.example` as a template for team onboarding.
- **Optional API Key Protection**: Protected routes check the `X-API-Key` header when `API_KEY` is configured in the environment.
- **SQL Injection Prevention**: All queries use SQLAlchemy parameterized queries (`:param`), strictly sanitizing user input.
- **Connection Pooling**: PostgreSQL connection pooling with automated pre-ping (`pool_pre_ping=True`) prevents dropped connections during high concurrency.

---

## 📤 Pushing Changes to GitHub

To stage, commit, and push your FastAPI backend, Power BI dashboard, and configuration to your GitHub repository:

```bash
# Check git status
git status

# Stage all files (excluding ignored files like .env and venv)
git add .

# Commit changes
git commit -m "feat: integrate FastAPI analytics engine, requirements, scripts, and documentation"

# Push to your remote repository
git push origin main
```

---

## 📄 License
This project is for educational and analytics evaluation purposes.
