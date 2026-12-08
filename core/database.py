"""Local SQLite storage for Smart Photo Studio session state."""

from __future__ import annotations

import sqlite3
from contextlib import closing
from pathlib import Path
from typing import Mapping


APP_ROOT = Path(__file__).resolve().parent.parent


class StudioDatabase:
    def __init__(self, path: str | Path | None = None):
        self.path = Path(path) if path else APP_ROOT / "data" / "studio_state.db"
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self._initialize()

    def _connect(self) -> sqlite3.Connection:
        return sqlite3.connect(str(self.path), timeout=5)

    def _initialize(self):
        with closing(self._connect()) as connection:
            with connection:
                connection.execute("PRAGMA journal_mode=WAL")
                connection.execute(
                    """
                    CREATE TABLE IF NOT EXISTS app_settings (
                        key TEXT PRIMARY KEY,
                        value TEXT NOT NULL
                    )
                    """
                )
                connection.execute(
                    """
                    CREATE TABLE IF NOT EXISTS scan_history (
                        id INTEGER PRIMARY KEY AUTOINCREMENT,
                        folder_path TEXT NOT NULL,
                        last_opened_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
                    )
                    """
                )
                connection.execute(
                    "CREATE INDEX IF NOT EXISTS idx_scan_history_folder "
                    "ON scan_history(folder_path)"
                )
                defaults = {
                    "last_active_page": "0",
                    "last_workspace_folder": "",
                    "last_manual_sort_index": "0",
                    "mascot_image_path": str(APP_ROOT / "assets" / "anime_mascot.png"),
                    "sorter_sensitivity": "85",
                    "studio_last_photo": "",
                    "studio_sliders_json": "{}",
                }
                connection.executemany(
                    "INSERT OR IGNORE INTO app_settings(key, value) VALUES(?, ?)",
                    defaults.items(),
                )

    def get_setting(self, key: str, default: str | None = None) -> str | None:
        with closing(self._connect()) as connection:
            row = connection.execute(
                "SELECT value FROM app_settings WHERE key = ?", (key,)
            ).fetchone()
        return row[0] if row else default

    def set_setting(self, key: str, value: str):
        self.set_settings({key: value})

    def set_settings(self, values: Mapping[str, str]):
        if not values:
            return
        rows = [(key, str(value)) for key, value in values.items()]
        with closing(self._connect()) as connection:
            with connection:
                connection.executemany(
                    """
                    INSERT INTO app_settings(key, value) VALUES(?, ?)
                    ON CONFLICT(key) DO UPDATE SET value = excluded.value
                    """,
                    rows,
                )

    def record_folder(self, folder: str | Path):
        with closing(self._connect()) as connection:
            with connection:
                connection.execute(
                    "INSERT INTO scan_history(folder_path) VALUES(?)", (str(folder),)
                )

    def get_recent_folders(self, limit: int = 10) -> list[str]:
        with closing(self._connect()) as connection:
            rows = connection.execute(
                """
                SELECT folder_path, MAX(id) AS latest_id
                FROM scan_history
                GROUP BY folder_path
                ORDER BY latest_id DESC
                LIMIT ?
                """,
                (max(0, int(limit)),),
            ).fetchall()
        return [row[0] for row in rows]
