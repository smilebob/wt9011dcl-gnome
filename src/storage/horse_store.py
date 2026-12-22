"""
Local SQLite storage for multi-horse profiles, session history, and rolling
symmetry baseline statistics (stored under $XDG_DATA_HOME/wt9011dcl-gnome/).
"""

from contextlib import closing
from dataclasses import dataclass
import os
import sqlite3
import threading
import time
from typing import List, Optional

import numpy as np

from ..equine.models import BaselineStats, SessionSummary
from ..logger import get_logger

logger = get_logger("horse_store")

SCHEMA_VERSION = 1


def default_data_dir() -> str:
    xdg_data = os.environ.get("XDG_DATA_HOME") or os.path.expanduser("~/.local/share")
    return os.path.join(xdg_data, "wt9011dcl-gnome")


@dataclass(frozen=True)
class HorseProfile:
    id: int
    name: str
    notes: str
    created_at: float


@dataclass(frozen=True)
class SessionRecord:
    id: int
    horse_id: int
    started_at: float
    ended_at: float
    source_type: str
    csv_path: str
    stride_count: int
    si_mean: Optional[float]
    si_std: Optional[float]
    slip_detected: bool
    diagonal_balanced: bool
    alert_triggered: bool
    valid_for_baseline: bool


class HorseStore:
    """Thread-safe SQLite store for horses, sessions, and rolling baseline stats."""

    def __init__(self, db_path: Optional[str] = None):
        if db_path is None:
            self.base_dir = default_data_dir()
            self.db_path = os.path.join(self.base_dir, "equine.db")
        else:
            self.db_path = db_path
            self.base_dir = os.path.dirname(os.path.abspath(db_path))

        os.makedirs(self.base_dir, exist_ok=True)
        self._lock = threading.Lock()
        self._init_db()

    def _connect(self) -> sqlite3.Connection:
        conn = sqlite3.connect(self.db_path)
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA foreign_keys = ON;")
        return conn

    def _init_db(self) -> None:
        with self._lock, closing(self._connect()) as conn:
            conn.execute(
                """
                CREATE TABLE IF NOT EXISTS horses (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    name TEXT NOT NULL UNIQUE,
                    notes TEXT NOT NULL DEFAULT '',
                    created_at REAL NOT NULL
                );
                """
            )
            conn.execute(
                """
                CREATE TABLE IF NOT EXISTS sessions (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    horse_id INTEGER NOT NULL REFERENCES horses(id) ON DELETE CASCADE,
                    started_at REAL NOT NULL,
                    ended_at REAL NOT NULL,
                    source_type TEXT NOT NULL,
                    csv_path TEXT NOT NULL,
                    stride_count INTEGER NOT NULL DEFAULT 0,
                    si_mean REAL,
                    si_std REAL,
                    slip_detected INTEGER NOT NULL DEFAULT 0,
                    diagonal_balanced INTEGER NOT NULL DEFAULT 0,
                    alert_triggered INTEGER NOT NULL DEFAULT 0,
                    valid_for_baseline INTEGER NOT NULL DEFAULT 0
                );
                """
            )
            conn.execute(
                """
                CREATE INDEX IF NOT EXISTS idx_sessions_horse_baseline
                ON sessions(horse_id, valid_for_baseline, started_at DESC);
                """
            )
            conn.execute(f"PRAGMA user_version = {SCHEMA_VERSION};")
            conn.commit()
        logger.info(f"Base SQLite equine initialisée : {self.db_path}")

    def sessions_dir_for_horse(self, horse_id: int) -> str:
        path = os.path.join(self.base_dir, "sessions", str(horse_id))
        os.makedirs(path, exist_ok=True)
        return path

    def list_horses(self) -> List[HorseProfile]:
        with self._lock, closing(self._connect()) as conn:
            rows = conn.execute(
                "SELECT id, name, notes, created_at FROM horses ORDER BY name COLLATE NOCASE ASC;"
            ).fetchall()
            return [
                HorseProfile(
                    id=int(r["id"]),
                    name=str(r["name"]),
                    notes=str(r["notes"]),
                    created_at=float(r["created_at"]),
                )
                for r in rows
            ]

    def create_horse(self, name: str, notes: str = "") -> HorseProfile:
        clean_name = name.strip()
        if not clean_name:
            raise ValueError("Le nom du cheval ne peut pas être vide.")
        now = time.time()
        with self._lock, closing(self._connect()) as conn:
            cur = conn.execute(
                "INSERT INTO horses (name, notes, created_at) VALUES (?, ?, ?);",
                (clean_name, notes.strip(), now),
            )
            conn.commit()
            return HorseProfile(id=int(cur.lastrowid), name=clean_name, notes=notes.strip(), created_at=now)

    def update_horse(self, horse_id: int, name: str, notes: str = "") -> None:
        clean_name = name.strip()
        if not clean_name:
            raise ValueError("Le nom du cheval ne peut pas être vide.")
        with self._lock, closing(self._connect()) as conn:
            conn.execute(
                "UPDATE horses SET name = ?, notes = ? WHERE id = ?;",
                (clean_name, notes.strip(), horse_id),
            )
            conn.commit()

    def delete_horse(self, horse_id: int) -> None:
        with self._lock, closing(self._connect()) as conn:
            conn.execute("DELETE FROM horses WHERE id = ?;", (horse_id,))
            conn.commit()

    def save_session(
        self,
        horse_id: int,
        started_at: float,
        ended_at: float,
        source_type: str,
        csv_path: str,
        summary: SessionSummary,
    ) -> SessionRecord:
        with self._lock, closing(self._connect()) as conn:
            cur = conn.execute(
                """
                INSERT INTO sessions (
                    horse_id, started_at, ended_at, source_type, csv_path,
                    stride_count, si_mean, si_std,
                    slip_detected, diagonal_balanced, alert_triggered, valid_for_baseline
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?);
                """,
                (
                    horse_id,
                    started_at,
                    ended_at,
                    source_type,
                    csv_path,
                    summary.stride_count,
                    summary.si_mean,
                    summary.si_std,
                    int(summary.slip_detected),
                    int(summary.diagonal_balanced),
                    int(summary.alert_triggered),
                    int(summary.valid_for_baseline),
                ),
            )
            conn.commit()
            return SessionRecord(
                id=int(cur.lastrowid),
                horse_id=horse_id,
                started_at=started_at,
                ended_at=ended_at,
                source_type=source_type,
                csv_path=csv_path,
                stride_count=summary.stride_count,
                si_mean=summary.si_mean,
                si_std=summary.si_std,
                slip_detected=summary.slip_detected,
                diagonal_balanced=summary.diagonal_balanced,
                alert_triggered=summary.alert_triggered,
                valid_for_baseline=summary.valid_for_baseline,
            )

    def list_sessions(self, horse_id: int, limit: int = 50) -> List[SessionRecord]:
        with self._lock, closing(self._connect()) as conn:
            rows = conn.execute(
                """
                SELECT * FROM sessions
                WHERE horse_id = ?
                ORDER BY started_at DESC
                LIMIT ?;
                """,
                (horse_id, limit),
            ).fetchall()
            return [
                SessionRecord(
                    id=int(r["id"]),
                    horse_id=int(r["horse_id"]),
                    started_at=float(r["started_at"]),
                    ended_at=float(r["ended_at"]),
                    source_type=str(r["source_type"]),
                    csv_path=str(r["csv_path"]),
                    stride_count=int(r["stride_count"]),
                    si_mean=float(r["si_mean"]) if r["si_mean"] is not None else None,
                    si_std=float(r["si_std"]) if r["si_std"] is not None else None,
                    slip_detected=bool(r["slip_detected"]),
                    diagonal_balanced=bool(r["diagonal_balanced"]),
                    alert_triggered=bool(r["alert_triggered"]),
                    valid_for_baseline=bool(r["valid_for_baseline"]),
                )
                for r in rows
            ]

    def delete_session(self, session_id: int) -> None:
        with self._lock, closing(self._connect()) as conn:
            conn.execute("DELETE FROM sessions WHERE id = ?;", (session_id,))
            conn.commit()

    def get_horse_baseline(self, horse_id: int, window: int = 10) -> BaselineStats:
        """Computes rolling mean and sample std (ddof=1) over the last `window` valid sessions."""
        with self._lock, closing(self._connect()) as conn:
            rows = conn.execute(
                """
                SELECT si_mean FROM sessions
                WHERE horse_id = ? AND valid_for_baseline = 1 AND si_mean IS NOT NULL
                ORDER BY started_at DESC
                LIMIT ?;
                """,
                (horse_id, window),
            ).fetchall()

        values = [float(r["si_mean"]) for r in rows]
        count = len(values)
        if count == 0:
            return BaselineStats(session_count=0, si_mean=0.0, si_std=0.0)
        mean_val = float(np.mean(values))
        std_val = float(np.std(values, ddof=1)) if count > 1 else 0.0
        return BaselineStats(session_count=count, si_mean=mean_val, si_std=std_val)
