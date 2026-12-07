import csv
import json
from pathlib import Path
import sqlite3

DB_PATH = Path("challenge_06/outputs/meridian_ops.sqlite")


def get_conn(db_path: Path = DB_PATH) -> sqlite3.Connection:
    db_path.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(str(db_path))
    conn.row_factory = sqlite3.Row
    return conn


def init_and_seed(catalog_csv: Path = Path("data/catalog.csv"), db_path: Path = DB_PATH) -> dict:
    """
    Create local operational tables (orders, stock) and seed from data/catalog.csv
    plus realistic Meridian order/delay scenarios (including Apex Industries & MS-10422).
    """
    conn = get_conn(db_path)
    with conn:
        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS stock (
                sku TEXT PRIMARY KEY,
                name TEXT NOT NULL,
                category TEXT NOT NULL,
                unit_price_inr REAL NOT NULL,
                available_qty INT NOT NULL,
                restock_eta_days INT NOT NULL,
                status TEXT NOT NULL
            );
            """
        )
        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS orders (
                order_id TEXT PRIMARY KEY,
                customer_name TEXT NOT NULL,
                sku TEXT NOT NULL,
                qty INT NOT NULL,
                unit_price_inr REAL NOT NULL,
                status TEXT NOT NULL,
                days_delayed INT NOT NULL,
                promised_date TEXT NOT NULL,
                notes TEXT NOT NULL
            );
            """
        )

        # Load catalog items into stock if catalog.csv exists
        catalog_loaded = 0
        if catalog_csv.exists():
            with catalog_csv.open(encoding="utf-8", errors="replace") as f:
                for idx, row in enumerate(csv.DictReader(f), start=1):
                    sku = (row.get("sku") or f"MS-ITEM-{idx:04d}").strip()
                    name = (row.get("name") or row.get("description") or "Industrial Supply Item").strip()
                    cat = (row.get("category") or "General").strip()
                    raw_price = (row.get("price") or row.get("unit_price") or "1200").replace("₹", "").replace(",", "").strip()
                    try:
                        price = float(raw_price)
                    except ValueError:
                        price = 1200.0
                    qty = 45 if idx % 3 != 0 else 0
                    eta = 0 if qty > 0 else 7
                    st = "in_stock" if qty > 0 else "backordered"
                    conn.execute(
                        """
                        INSERT INTO stock (sku, name, category, unit_price_inr, available_qty, restock_eta_days, status)
                        VALUES (?, ?, ?, ?, ?, ?, ?)
                        ON CONFLICT(sku) DO NOTHING;
                        """,
                        (sku, name, cat, price, qty, eta, st),
                    )
                    catalog_loaded += 1

        # Ensure key SKUs referenced in challenges exist
        key_skus = [
            ("MS-VLV-0200", "High-Pressure Ball Valve 2-inch", "Valves", 1875.0, 120, 0, "in_stock"),
            ("MS-GSK-0090", "PTFE Flange Gasket DN50", "Gaskets", 450.0, 25, 0, "in_stock"),
            ("MS-PMP-0410", "Centrifugal Booster Pump Seal Kit", "Pumps", 3200.0, 0, 4, "restocking_soon"),
        ]
        for s in key_skus:
            conn.execute(
                """
                INSERT INTO stock (sku, name, category, unit_price_inr, available_qty, restock_eta_days, status)
                VALUES (?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(sku) DO UPDATE SET
                    name = excluded.name,
                    category = excluded.category,
                    unit_price_inr = excluded.unit_price_inr,
                    available_qty = excluded.available_qty,
                    restock_eta_days = excluded.restock_eta_days,
                    status = excluded.status;
                """,
                s,
            )

        sample_orders = [
            ("MS-10422", "Apex Industries", "MS-VLV-0200", 120, 1875.0, "delayed", 7, "2026-11-24", "Carrier linehaul backlog"),
            ("MS-10429", "Apex Industries", "MS-PMP-0410", 30, 3200.0, "delayed", 9, "2026-11-22", "Awaiting pump seal replenishment"),
            ("MS-10435", "Apex Industries", "MS-GSK-0090", 50, 450.0, "delayed", 2, "2026-11-29", "Minor transit delay"),
            ("MS-10440", "Deccan FabWorks", "MS-VLV-0200", 80, 1875.0, "shipped", 0, "2026-12-01", "Dispatched via BLR hub"),
        ]
        for o in sample_orders:
            conn.execute(
                """
                INSERT INTO orders (order_id, customer_name, sku, qty, unit_price_inr, status, days_delayed, promised_date, notes)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(order_id) DO UPDATE SET
                    customer_name = excluded.customer_name,
                    sku = excluded.sku,
                    qty = excluded.qty,
                    unit_price_inr = excluded.unit_price_inr,
                    status = excluded.status,
                    days_delayed = excluded.days_delayed,
                    promised_date = excluded.promised_date,
                    notes = excluded.notes;
                """,
                o,
            )

    conn.close()
    return {"db_path": str(db_path), "catalog_seeded": catalog_loaded, "orders_seeded": len(sample_orders)}


def query_order(order_id: str) -> dict:
    clean_id = (order_id or "").strip().upper()
    if not clean_id:
        return {"ok": False, "error": "INVALID_ORDER_ID", "message": "order_id must be a non-empty string."}
    conn = get_conn()
    try:
        row = conn.execute(
            "SELECT order_id, customer_name, sku, qty, unit_price_inr, status, days_delayed, promised_date, notes FROM orders WHERE UPPER(order_id) = ?",
            (clean_id,),
        ).fetchone()
    finally:
        conn.close()
    if not row:
        return {"ok": False, "error": "ORDER_NOT_FOUND", "message": f"Order '{clean_id}' was not found in the database."}
    return {"ok": True, "order": dict(row)}


def list_orders_for_customer(customer_name: str, min_days_delayed: int = 0) -> dict:
    name = (customer_name or "").strip()
    if not name:
        return {"ok": False, "error": "INVALID_CUSTOMER", "message": "customer_name is required."}
    conn = get_conn()
    try:
        rows = conn.execute(
            """
            SELECT order_id, customer_name, sku, qty, unit_price_inr, status, days_delayed, promised_date, notes
            FROM orders
            WHERE LOWER(customer_name) LIKE LOWER(?) AND days_delayed >= ?
            ORDER BY days_delayed DESC, order_id ASC;
            """,
            (f"%{name}%", int(min_days_delayed)),
        ).fetchall()
    finally:
        conn.close()
    return {"ok": True, "customer": name, "min_days_delayed": int(min_days_delayed), "orders": [dict(r) for r in rows]}


def query_stock(sku: str) -> dict:
    clean_sku = (sku or "").strip().upper()
    if not clean_sku:
        return {"ok": False, "error": "INVALID_SKU", "message": "sku must be a non-empty string."}
    conn = get_conn()
    try:
        row = conn.execute(
            "SELECT sku, name, category, unit_price_inr, available_qty, restock_eta_days, status FROM stock WHERE UPPER(sku) = ?",
            (clean_sku,),
        ).fetchone()
    finally:
        conn.close()
    if not row:
        return {"ok": False, "error": "SKU_NOT_FOUND", "message": f"SKU '{clean_sku}' was not found in stock."}
    return {"ok": True, "stock": dict(row)}


def query_catalog(query: str, category: str | None = None, max_price_inr: float | None = None, limit: int = 5) -> dict:
    q = (query or "").strip()
    if not q and not category and max_price_inr is None:
        return {"ok": False, "error": "EMPTY_QUERY", "message": "Provide a search query, category, or max_price_inr."}
    sql = "SELECT sku, name, category, unit_price_inr, available_qty, restock_eta_days, status FROM stock WHERE 1=1"
    params: list = []
    if q:
        sql += " AND (LOWER(sku) LIKE LOWER(?) OR LOWER(name) LIKE LOWER(?) OR LOWER(category) LIKE LOWER(?))"
        pat = f"%{q}%"
        params.extend([pat, pat, pat])
    if category:
        sql += " AND LOWER(category) LIKE LOWER(?)"
        params.append(f"%{category.strip()}%")
    if max_price_inr is not None:
        sql += " AND unit_price_inr <= ?"
        params.append(float(max_price_inr))
    sql += " ORDER BY sku ASC LIMIT ?;"
    params.append(max(1, min(int(limit), 20)))

    conn = get_conn()
    try:
        rows = conn.execute(sql, params).fetchall()
    finally:
        conn.close()
    return {"ok": True, "query": q, "matches": [dict(r) for r in rows]}
