"""
Verification Script for Zomato Delivery Intelligence FastAPI
Tests key analytics endpoints against the database and prints results.
"""

import sys
import os

# Ensure project root is in sys.path
sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..")))

from fastapi.testclient import TestClient
from main import app

def run_checks():
    client = TestClient(app)
    endpoints = [
        ("System Root", "GET", "/"),
        ("Health Check", "GET", "/health"),
        ("Table Metadata", "GET", "/api/v1/meta/tables"),
        ("Dashboard Filters", "GET", "/api/v1/filters"),
        ("Dashboard Summary", "GET", "/api/v1/dashboard/summary"),
        ("Dashboard Trends (monthly)", "GET", "/api/v1/dashboard/trends?grain=month"),
        ("Order Status Distribution", "GET", "/api/v1/dashboard/order-status"),
        ("Orders List (limit 5)", "GET", "/api/v1/orders?limit=5"),
        ("Delivery Summary", "GET", "/api/v1/delivery/summary"),
        ("Restaurants Ranking (top 5)", "GET", "/api/v1/restaurants/rankings?metric=orders&limit=5"),
        ("Cancellations Summary", "GET", "/api/v1/cancellations/summary"),
        ("Retention Summary", "GET", "/api/v1/retention/summary"),
        ("Payments Summary", "GET", "/api/v1/payments/summary"),
        ("App Events Summary", "GET", "/api/v1/app-events/summary"),
        ("Data Quality Row Counts", "GET", "/api/v1/quality/row-counts"),
    ]

    print("=" * 75)
    print(" Zomato Business Intelligence API - Verification Suite")
    print("=" * 75)

    all_passed = True
    for name, method, url in endpoints:
        try:
            if method == "GET":
                response = client.get(url)
            status = response.status_code
            if status == 200:
                print(f"[PASS] {name:<35} | Status: {status} | Endpoint: {url}")
            else:
                print(f"[FAIL] {name:<35} | Status: {status} | Endpoint: {url}")
                print(f"       Detail: {response.text}")
                all_passed = False
        except Exception as e:
            print(f"[ERROR] {name:<35} | Exception: {e}")
            all_passed = False

    print("=" * 75)
    if all_passed:
        print("ALL ENDPOINTS VERIFIED AND RETURNING 200 OK WITH DATABASE CONNECTION!")
    else:
        print("SOME ENDPOINTS FAILED. Please review the output above.")
    print("=" * 75)

if __name__ == "__main__":
    run_checks()
