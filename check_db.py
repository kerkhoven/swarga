import sqlite3
conn = sqlite3.connect('swarga.db')
c = conn.cursor()
cols = [row[1] for row in c.execute("PRAGMA table_info(users)").fetchall()]
print(cols)
conn.close()
