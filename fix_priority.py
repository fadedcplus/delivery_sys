"""
Фикс: старые заказы имеют NULL в поле priority.
SQLAlchemy не может прочитать NULL как OrderPriority enum.

Запусти: python fix_priority.py
"""
import sqlite3, os

DB_PATH = "data/delivery.db"
if not os.path.exists(DB_PATH):
    print("БД не найдена")
    exit()

conn = sqlite3.connect(DB_PATH)
cur  = conn.cursor()

# Заполняем NULL и любые некорректные значения
cur.execute("UPDATE orders SET priority = 'normal' WHERE priority IS NULL OR priority = ''")
cur.execute("UPDATE orders SET priority = 'normal' WHERE priority NOT IN ('normal','high','vip')")

updated = conn.total_changes
conn.commit()

# Проверка
cur.execute("SELECT DISTINCT priority, COUNT(*) FROM orders GROUP BY priority")
rows = cur.fetchall()
print("Значения priority в БД:")
for r in rows:
    print(f"  '{r[0]}' — {r[1]} записей")

conn.close()
print(f"\nИсправлено: {updated} записей")
print("Готово! Теперь: python run.py")
