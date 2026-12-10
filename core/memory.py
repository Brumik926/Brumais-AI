import re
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


def search_history(user_id, query, limit=5):
    """Vyhľadá staršie správy obsahujúce kľúčové slová z dotazu.

    Slová kratšie ako 3 znaky sa ignorujú. Hľadá sa parametrizovaným
    LIKE (žiadny vstup sa nevkladá priamo do SQL). Vráti najviac
    ``limit`` správ od najstaršej po najnovšiu.
    """
    words = [w for w in re.findall(r"\w+", query or "") if len(w) >= 3]
    if not words:
        return []
    limit = max(1, min(int(limit), 20))
    conditions = " OR ".join("content LIKE ?" for _ in words)
    params = [str(user_id)] + [f"%{word}%" for word in words]
    with connect() as db:
        rows = db.execute(
            f"""
            SELECT role, content
            FROM messages
            WHERE user_id = ? AND ({conditions})
            ORDER BY id DESC
            LIMIT ?
            """,
            (*params, limit),
        ).fetchall()
    return list(reversed(rows))


def summarize_history(user_id, keep_recent=10, max_chars=12000):
    """Zhrnie staršiu históriu (všetko okrem posledných správ) cez Gemini.

    Vráti text zhrnutia po slovensky, alebo ``None``, keď nie je čo
    zhrnovať. Nič nevymazáva — len vráti zhrnutie, s ktorým môže
    volajúci ďalej pracovať.
    """
    from core.gemini import call_gemini

    all_messages = load_history(user_id, limit=100)
    if len(all_messages) <= keep_recent:
        return None
    older = all_messages[:-keep_recent] if keep_recent > 0 else all_messages
    text = "\n".join(f"{role}: {content}" for role, content in older)
    prompt = (
        "Zhrň túto staršiu konverzáciu s používateľom do krátkeho "
        "prehľadu po slovensky: hlavné témy, dohody a fakty, ktoré "
        "sa oplatí pamätať. Len fakty z textu, nič si nevymýšľaj.\n\n"
        + text[:max_chars]
    )
    return call_gemini(prompt)


def clear_history(user_id):
    with connect() as db:
        db.execute(
            "DELETE FROM messages WHERE user_id = ?",
            (str(user_id),)
        )


initialize()
