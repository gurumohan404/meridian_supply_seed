import csv
from pathlib import Path
import sqlite3

DB_PATH = Path("challenge_07/outputs/meridian_ops_c7.sqlite")


def get_conn(db_path: Path = DB_PATH) -> sqlite3.Connection:
    db_path.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(str(db_path))
    conn.row_factory = sqlite3.Row
    return conn


def init_and_seed(catalog_csv: Path = Path("data/catalog.csv"), db_path: Path = DB_PATH) -> dict:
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
        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS shipments (
                tracking_id TEXT PRIMARY KEY,
                order_id TEXT NOT NULL,
                carrier TEXT NOT NULL,
                hub TEXT NOT NULL,
                transit_status TEXT NOT NULL,
                eta_date TEXT NOT NULL
            );
            """
        )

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
                    qty = 40 if idx % 3 != 0 else 0
                    eta = 0 if qty > 0 else 6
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

        shipments = [
            ("TRK-MS-10422", "MS-10422", "Delhivery Freight", "BLR-Hub", "held_at_hub", "2026-12-04"),
            ("TRK-MS-10429", "MS-10429", "BlueDart Surface", "BOM-Hub", "awaiting_stock", "2026-12-06"),
            ("TRK-MS-10440", "MS-10440", "Delhivery Freight", "BLR-Hub", "in_transit", "2026-12-03"),
        ]
        for sh in shipments:
            conn.execute(
                """
                INSERT INTO shipments (tracking_id, order_id, carrier, hub, transit_status, eta_date)
                VALUES (?, ?, ?, ?, ?, ?)
                ON CONFLICT(tracking_id) DO UPDATE SET
                    carrier = excluded.carrier,
                    hub = excluded.hub,
                    transit_status = excluded.transit_status,
                    eta_date = excluded.eta_date;
                """,
                sh,
            )

    conn.close()
    return {"db_path": str(db_path), "catalog_seeded": catalog_loaded, "orders_seeded": len(sample_orders)}


def get_order(order_id: str) -> dict:
    oid = (order_id or "").strip().upper()
    if not oid:
        return {"ok": False, "error": "INVALID_ORDER_ID", "message": "order_id is required."}
    conn = get_conn()
    try:
        row = conn.execute(
            "SELECT order_id, customer_name, sku, qty, unit_price_inr, status, days_delayed, promised_date, notes FROM orders WHERE UPPER(order_id) = ?",
            (oid,),
        ).fetchone()
    finally:
        conn.close()
    if not row:
        return {"ok": False, "error": "ORDER_NOT_FOUND", "message": f"Order '{oid}' not found."}
    return {"ok": True, "order": dict(row)}


def list_customer_orders(customer_name: str, min_days_delayed: int = 0) -> dict:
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


def check_stock(sku: str) -> dict:
    clean_sku = (sku or "").strip().upper()
    if not clean_sku:
        return {"ok": False, "error": "INVALID_SKU", "message": "sku is required."}
    conn = get_conn()
    try:
        row = conn.execute(
            "SELECT sku, name, category, unit_price_inr, available_qty, restock_eta_days, status FROM stock WHERE UPPER(sku) = ?",
            (clean_sku,),
        ).fetchone()
    finally:
        conn.close()
    if not row:
        return {"ok": False, "error": "SKU_NOT_FOUND", "message": f"SKU '{clean_sku}' not found."}
    return {"ok": True, "stock": dict(row)}


def search_catalog(query: str, filters: dict | None = None) -> dict:
    f = filters or {}
    q = (query or "").strip()
    sql = "SELECT sku, name, category, unit_price_inr, available_qty, restock_eta_days, status FROM stock WHERE 1=1"
    params: list = []
    if q:
        sql += " AND (LOWER(sku) LIKE LOWER(?) OR LOWER(name) LIKE LOWER(?) OR LOWER(category) LIKE LOWER(?))"
        pat = f"%{q}%"
        params.extend([pat, pat, pat])
    if f.get("category"):
        sql += " AND LOWER(category) LIKE LOWER(?)"
        params.append(f"%{str(f['category']).strip()}%")
    if f.get("max_price_inr") is not None:
        sql += " AND unit_price_inr <= ?"
        params.append(float(f["max_price_inr"]))
    sql += " ORDER BY sku ASC LIMIT 6;"

    conn = get_conn()
    try:
        rows = conn.execute(sql, params).fetchall()
    finally:
        conn.close()
    return {"ok": True, "query": q, "matches": [dict(r) for r in rows]}


def get_shipment_status(order_id: str) -> dict:
    """Third-party carrier integration hook (simulated local carrier adapter)."""
    oid = (order_id or "").strip().upper()
    if not oid:
        return {"ok": False, "error": "INVALID_ORDER_ID", "message": "order_id is required."}
    conn = get_conn()
    try:
        row = conn.execute(
            "SELECT tracking_id, order_id, carrier, hub, transit_status, eta_date FROM shipments WHERE UPPER(order_id) = ?",
            (oid,),
        ).fetchone()
    finally:
        conn.close()
    if not row:
        return {"ok": False, "error": "SHIPMENT_NOT_FOUND", "message": f"No carrier shipment record for order '{oid}'."}
    return {"ok": True, "shipment": dict(row)}
