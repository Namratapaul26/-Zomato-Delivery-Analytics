"""
Database Loader Script for Zomato Business Intelligence Platform
Loads cleaned CSV datasets from the `processed/` directory into PostgreSQL tables.

Usage:
    python scripts/load_data.py
"""

import os
import sys
import pandas as pd
from sqlalchemy import create_engine, text
from dotenv import load_dotenv

# Ensure project root is in sys.path
sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..")))

load_dotenv()

from main import database_url

TABLE_MAPPINGS = [
    {
        "table_name": "restaurants",
        "csv_path": os.path.join("processed", "clean_restaurants1.csv"),
    },
    {
        "table_name": "orders",
        "csv_path": os.path.join("processed", "clean_orders.csv"),
    },
    {
        "table_name": "transactions",
        "csv_path": os.path.join("processed", "clean_transactions.csv"),
    },
    {
        "table_name": "delivery_events",
        "csv_path": os.path.join("processed", "delivery_events.csv"),
    },
    {
        "table_name": "app_events",
        "csv_path": os.path.join("processed", "app_events.csv"),
    },
    {
        "table_name": "cancellations",
        "csv_path": os.path.join("processed", "cancellations.csv"),
    },
    {
        "table_name": "retention_activity",
        "csv_path": os.path.join("processed", "retention_activity.csv"),
    },
]

def load_data():
    engine = create_engine(database_url)
    print("Connecting to database...")

    with engine.connect() as conn:
        print("Connected successfully!")
        for mapping in TABLE_MAPPINGS:
            tbl = mapping["table_name"]
            csv_path = mapping["csv_path"]

            if not os.path.exists(csv_path):
                print(f"[SKIP] CSV not found: {csv_path}")
                continue

            print(f"\nProcessing {csv_path} -> table '{tbl}'...")
            df = pd.read_csv(csv_path)
            row_count = len(df)
            print(f"Loaded {row_count} rows from {csv_path}. Writing to database...")

            df.to_sql(tbl, con=engine, if_exists="replace", index=False, chunksize=10000)
            print(f"[OK] Successfully populated table '{tbl}' ({row_count} rows).")

    print("\nAll datasets processed successfully!")

if __name__ == "__main__":
    load_data()
