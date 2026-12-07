import csv
from pathlib import Path
import sqlite3

DB_PATH = Path("challenge_10/outputs/meridian_ops_c10.sqlite")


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
                notes TEXT NOT NULL,
                is_test INT NOT NULL DEFAULT 0
            );
            """
        )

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
                    qty = 35 if idx % 3 != 0 else 0
                    eta = 0 if qty > 0 else 5
                    st = "in_stock" if qty > 0 else "backordered"
                    conn.execute(
                        """
                        INSERT INTO stock (sku, name, category, unit_price_inr, available_qty, restock_eta_days, status)
                        VALUES (?, ?, ?, ?, ?, ?, ?)
                        ON CONFLICT(sku) DO NOTHING;
                        """,
                        (sku, name, cat, price, qty, eta, st),
                    )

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
            ("MS-10422", "Apex Industries", "MS-VLV-0200", 120, 1875.0, "delayed", 7, "2026-11-24", "Carrier linehaul backlog", 0),
            ("MS-10429", "Apex Industries", "MS-PMP-0410", 30, 3200.0, "delayed", 9, "2026-11-22", "Awaiting pump seal replenishment", 0),
            ("MS-TEST-901", "Apex Industries", "MS-GSK-0090", 5, 450.0, "draft", 0, "2026-12-10", "Synthetic test order", 1),
            ("MS-TEST-902", "Deccan FabWorks", "MS-VLV-0200", 2, 1875.0, "draft", 0, "2026-12-10", "Synthetic test order", 1),
        ]
        for o in sample_orders:
            conn.execute(
                """
                INSERT INTO orders (order_id, customer_name, sku, qty, unit_price_inr, status, days_delayed, promised_date, notes, is_test)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(order_id) DO UPDATE SET
                    customer_name = excluded.customer_name,
                    sku = excluded.sku,
                    qty = excluded.qty,
                    unit_price_inr = excluded.unit_price_inr,
                    status = excluded.status,
                    days_delayed = excluded.days_delayed,
                    promised_date = excluded.promised_date,
                    notes = excluded.notes,
                    is_test = excluded.is_test;
                """,
                o,
            )

    conn.close()
    return {"db_path": str(db_path), "orders_seeded": len(sample_orders)}


def get_order(order_id: str) -> dict:
    oid = (order_id or "").strip().upper()
    if not oid:
        return {"ok": False, "error": "INVALID_ORDER_ID", "message": "order_id is required."}
    conn = get_conn()
    try:
        row = conn.execute(
            "SELECT order_id, customer_name, sku, qty, unit_price_inr, status, days_delayed, promised_date, notes, is_test FROM orders WHERE UPPER(order_id) = ?",
            (oid,),
        ).fetchone()
    finally:
        conn.close()
    if not row:
        return {"ok": False, "error": "ORDER_NOT_FOUND", "message": f"Order '{oid}' not found."}
    return {"ok": True, "order": dict(row)}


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


def list_orders(include_test: bool = True) -> dict:
    conn = get_conn()
    try:
        sql = "SELECT order_id, customer_name, sku, qty, unit_price_inr, status, days_delayed, promised_date, notes, is_test FROM orders"
        if not include_test:
            sql += " WHERE is_test = 0 AND UPPER(order_id) NOT LIKE 'MS-TEST-%'"
        sql += " ORDER BY order_id ASC;"
        rows = conn.execute(sql).fetchall()
    finally:
        conn.close()
    return {"ok": True, "count": len(rows), "orders": [dict(r) for r in rows]}


def cleanup_test_orders() -> dict:
    """Deletes synthetic test orders (is_test=1 or MS-TEST-*) only after permission & hooks approve."""
    conn = get_conn()
    try:
        cur = conn.execute("DELETE FROM orders WHERE is_test = 1 OR UPPER(order_id) LIKE 'MS-TEST-%';")
        deleted = cur.rowcount
        conn.commit()
    finally:
        conn.close()
    return {"ok": True, "deleted_test_orders": deleted}
