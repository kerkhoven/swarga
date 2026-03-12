import sqlite3
conn = sqlite3.connect('swarga.db')
c = conn.cursor()
tables = [row[0] for row in c.execute("SELECT name FROM sqlite_master WHERE type='table'").fetchall()]
print(f"Tables: {tables}")
for t in tables:
    cols = [row[1] for row in c.execute(f"PRAGMA table_info({t})").fetchall()]
    print(f"Table {t} cols: {cols}")
conn.close()
