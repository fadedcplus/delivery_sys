"""
Миграция БД — добавляет все новые колонки без потери данных.
Запусти ОДИН РАЗ перед запуском сервера: python migrate_db.py
"""
import sqlite3, os

DB_PATH = "data/delivery.db"
if not os.path.exists(DB_PATH):
    print("БД не найдена — будет создана при python run.py")
    exit()

conn = sqlite3.connect(DB_PATH)
cur  = conn.cursor()

cur.execute("PRAGMA table_info(orders)")
existing = {row[1] for row in cur.fetchall()}
print("Существующие колонки orders:", sorted(existing))

migrations_orders = [
    ("route_id",          "INTEGER REFERENCES routes(id)"),
    ("sequence_in_route", "INTEGER"),
    ("cargo_description", "VARCHAR(500)"),
    ("eta_minutes",       "FLOAT"),
    ("priority",          "VARCHAR(20) DEFAULT 'normal'"),
    ("client_confirmed",  "BOOLEAN DEFAULT 0"),
    ("client_rating",     "INTEGER"),
    ("client_comment",    "VARCHAR(500)"),
    ("last_active_at",    "DATETIME"),
]

for col_name, col_def in migrations_orders:
    if col_name not in existing:
        cur.execute(f"ALTER TABLE orders ADD COLUMN {col_name} {col_def}")
        print(f"  ✅ orders.{col_name}")
    else:
        print(f"  ⏭  orders.{col_name} уже есть")

# Таблица истории позиций курьера
cur.execute("""CREATE TABLE IF NOT EXISTS courier_location_history (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    courier_id  INTEGER NOT NULL REFERENCES users(id),
    order_id    INTEGER REFERENCES orders(id),
    lat         REAL NOT NULL,
    lon         REAL NOT NULL,
    speed       REAL DEFAULT 0,
    recorded_at DATETIME DEFAULT CURRENT_TIMESTAMP
)""")
print("  ✅ courier_location_history")

conn.commit()
conn.close()
print("\nГотово! Теперь: python run.py")
