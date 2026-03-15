import os
import sqlite3


def get_db_connection() -> sqlite3.Connection:
    db_path = os.getenv("BOT_DB_PATH", "bot.db")
    conn = sqlite3.connect(db_path, check_same_thread=False)
    conn.row_factory = sqlite3.Row
    return conn


def init_db() -> None:
    conn = get_db_connection()
    conn.execute(
        """
        CREATE TABLE IF NOT EXISTS conversations (
            from_number TEXT PRIMARY KEY,
            pm_text TEXT NOT NULL,
            pm_sent_at INTEGER NOT NULL,
            status TEXT NOT NULL,
            llegue_at INTEGER,
            reminder_sent_at INTEGER,
            b_sent_at INTEGER
        )
        """
    )
    conn.commit()
    conn.close()
