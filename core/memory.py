import sqlite3
from pathlib import Path

DB = Path(__file__).resolve().parent.parent / "memory" / "brumais.db"
DB.parent.mkdir(parents=True, exist_ok=True)


def connect():
    return sqlite3.connect(DB)


def initialize():
    with connect() as db:
        db.execute("""
            CREATE TABLE IF NOT EXISTS messages (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                user_id TEXT NOT NULL,
                role TEXT NOT NULL,
                content TEXT NOT NULL,
                created_at DATETIME DEFAULT CURRENT_TIMESTAMP
            )
        """)
        db.execute("""
            CREATE INDEX IF NOT EXISTS idx_messages_user
            ON messages(user_id, id)
        """)


def load_history(user_id, limit=10):
    with connect() as db:
        rows = db.execute("""
            SELECT role, content
            FROM messages
            WHERE user_id = ?
            ORDER BY id DESC
            LIMIT ?
        """, (str(user_id), limit)).fetchall()

    return list(reversed(rows))


def save_exchange(user_id, question, answer):
    with connect() as db:
        db.executemany("""
            INSERT INTO messages (user_id, role, content)
            VALUES (?, ?, ?)
        """, [
            (str(user_id), "Používateľ", question),
            (str(user_id), "Asistent", answer)
        ])


def clear_history(user_id):
    with connect() as db:
        db.execute(
            "DELETE FROM messages WHERE user_id = ?",
            (str(user_id),)
        )


initialize()
