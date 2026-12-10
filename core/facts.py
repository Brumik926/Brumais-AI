import sqlite3
from pathlib import Path

DB = Path(__file__).resolve().parent.parent / "memory" / "brumais.db"
DB.parent.mkdir(parents=True, exist_ok=True)


def initialize():
    with sqlite3.connect(DB) as db:
        db.execute("""
            CREATE TABLE IF NOT EXISTS facts (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                user_id TEXT NOT NULL,
                fact TEXT NOT NULL,
                created_at DATETIME DEFAULT CURRENT_TIMESTAMP,
                UNIQUE(user_id, fact)
            )
        """)


def remember(user_id, fact):
    fact = fact.strip()
    if not fact:
        return False

    with sqlite3.connect(DB) as db:
        db.execute(
            "INSERT OR IGNORE INTO facts (user_id, fact) VALUES (?, ?)",
            (str(user_id), fact)
        )
        return True


def get_facts(user_id):
    with sqlite3.connect(DB) as db:
        return db.execute(
            "SELECT id, fact FROM facts WHERE user_id = ? ORDER BY id",
            (str(user_id),)
        ).fetchall()


def forget(user_id, fact):
    with sqlite3.connect(DB) as db:
        cursor = db.execute(
            "DELETE FROM facts WHERE user_id = ? AND fact = ?",
            (str(user_id), fact.strip())
        )
        return cursor.rowcount > 0


initialize()
