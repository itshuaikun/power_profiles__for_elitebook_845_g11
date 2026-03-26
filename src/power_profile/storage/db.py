from __future__ import annotations

import json
import sqlite3
from pathlib import Path
from typing import Any

from power_profile.models import TelemetrySample
from power_profile.paths import DATABASE_PATH


SCHEMA = """
CREATE TABLE IF NOT EXISTS samples (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    timestamp TEXT NOT NULL,
    source TEXT NOT NULL,
    session_id INTEGER,
    preset_name TEXT,
    platform_profile TEXT,
    epp TEXT,
    governor TEXT,
    boost INTEGER,
    ac_online INTEGER,
    battery_status TEXT,
    load1 REAL,
    load5 REAL,
    load15 REAL,
    cpu_temp_c REAL,
    gpu_temp_c REAL,
    gpu_power_w REAL,
    gpu_freq_mhz REAL,
    cpu_cur_freq_mhz REAL,
    cpu_max_freq_mhz REAL,
    nvme_composite_c REAL,
    nvme_sensor1_c REAL,
    nvme_sensor2_c REAL,
    thermal_zones_json TEXT NOT NULL,
    raw_state_json TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS profile_events (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    timestamp TEXT NOT NULL,
    user_name TEXT,
    action TEXT NOT NULL,
    from_preset TEXT,
    to_preset TEXT,
    before_state_json TEXT NOT NULL,
    after_state_json TEXT NOT NULL,
    success INTEGER NOT NULL,
    error_message TEXT
);

CREATE TABLE IF NOT EXISTS sessions (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    tag TEXT NOT NULL,
    interval_seconds INTEGER NOT NULL,
    source TEXT NOT NULL,
    started_at TEXT NOT NULL,
    ended_at TEXT,
    pid INTEGER,
    active INTEGER NOT NULL DEFAULT 1
);

CREATE TABLE IF NOT EXISTS notes (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    timestamp TEXT NOT NULL,
    session_id INTEGER,
    note TEXT NOT NULL
);
"""


class TelemetryStore:
    def __init__(self, db_path: Path = DATABASE_PATH) -> None:
        self.db_path = Path(db_path)
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        self._initialize()

    def _connect(self) -> sqlite3.Connection:
        conn = sqlite3.connect(self.db_path)
        conn.row_factory = sqlite3.Row
        return conn

    def _initialize(self) -> None:
        with self._connect() as conn:
            conn.executescript(SCHEMA)

    def insert_sample(self, sample: TelemetrySample) -> None:
        with self._connect() as conn:
            conn.execute(
                """
                INSERT INTO samples (
                    timestamp, source, session_id, preset_name, platform_profile, epp,
                    governor, boost, ac_online, battery_status, load1, load5, load15,
                    cpu_temp_c, gpu_temp_c, gpu_power_w, gpu_freq_mhz, cpu_cur_freq_mhz,
                    cpu_max_freq_mhz, nvme_composite_c, nvme_sensor1_c, nvme_sensor2_c,
                    thermal_zones_json, raw_state_json
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                sample.to_db_tuple(),
            )

    def log_profile_event(
        self,
        *,
        timestamp: str,
        user_name: str | None,
        action: str,
        from_preset: str | None,
        to_preset: str | None,
        before_state: dict[str, Any],
        after_state: dict[str, Any],
        success: bool,
        error_message: str | None = None,
    ) -> None:
        with self._connect() as conn:
            conn.execute(
                """
                INSERT INTO profile_events (
                    timestamp, user_name, action, from_preset, to_preset,
                    before_state_json, after_state_json, success, error_message
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    timestamp,
                    user_name,
                    action,
                    from_preset,
                    to_preset,
                    json.dumps(before_state, sort_keys=True),
                    json.dumps(after_state, sort_keys=True),
                    1 if success else 0,
                    error_message,
                ),
            )

    def start_session(self, tag: str, interval_seconds: int, source: str = "manual") -> int:
        with self._connect() as conn:
            cur = conn.execute(
                """
                INSERT INTO sessions (tag, interval_seconds, source, started_at)
                VALUES (?, ?, ?, datetime('now'))
                """,
                (tag, interval_seconds, source),
            )
            return int(cur.lastrowid)

    def attach_session_pid(self, session_id: int, pid: int) -> None:
        with self._connect() as conn:
            conn.execute("UPDATE sessions SET pid = ? WHERE id = ?", (pid, session_id))

    def stop_session(self, session_id: int) -> None:
        with self._connect() as conn:
            conn.execute(
                """
                UPDATE sessions
                SET active = 0, ended_at = COALESCE(ended_at, datetime('now'))
                WHERE id = ?
                """,
                (session_id,),
            )

    def add_note(self, note: str, session_id: int | None = None) -> None:
        with self._connect() as conn:
            conn.execute(
                "INSERT INTO notes (timestamp, session_id, note) VALUES (datetime('now'), ?, ?)",
                (session_id, note),
            )

    def prune_old_samples(self, retention_days: int) -> int:
        with self._connect() as conn:
            cur = conn.execute(
                "DELETE FROM samples WHERE timestamp < datetime('now', ?)",
                (f"-{retention_days} days",),
            )
            return cur.rowcount

    def fetch_samples(self, *, since: str | None = None, session_id: int | None = None) -> list[sqlite3.Row]:
        query = "SELECT * FROM samples"
        clauses: list[str] = []
        params: list[Any] = []
        if since:
            clauses.append("timestamp >= ?")
            params.append(since)
        if session_id is not None:
            clauses.append("session_id = ?")
            params.append(session_id)
        if clauses:
            query += " WHERE " + " AND ".join(clauses)
        query += " ORDER BY timestamp"
        with self._connect() as conn:
            return list(conn.execute(query, params))

    def fetch_recent_samples(self, limit: int = 300) -> list[sqlite3.Row]:
        with self._connect() as conn:
            rows = list(
                conn.execute(
                    "SELECT * FROM samples ORDER BY timestamp DESC LIMIT ?",
                    (limit,),
                )
            )
        rows.reverse()
        return rows

    def fetch_recent_notes(self, limit: int = 20) -> list[sqlite3.Row]:
        with self._connect() as conn:
            rows = list(
                conn.execute(
                    "SELECT * FROM notes ORDER BY timestamp DESC LIMIT ?",
                    (limit,),
                )
            )
        rows.reverse()
        return rows

    def fetch_session(self, session_id: int) -> sqlite3.Row | None:
        with self._connect() as conn:
            return conn.execute("SELECT * FROM sessions WHERE id = ?", (session_id,)).fetchone()

    def fetch_active_session(self) -> sqlite3.Row | None:
        with self._connect() as conn:
            return conn.execute(
                "SELECT * FROM sessions WHERE active = 1 ORDER BY started_at DESC LIMIT 1"
            ).fetchone()
