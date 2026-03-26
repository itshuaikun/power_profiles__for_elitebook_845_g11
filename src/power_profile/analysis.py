from __future__ import annotations

import math
import sqlite3
from datetime import datetime, timedelta, timezone
from typing import Any, Iterable

from power_profile.storage.db import TelemetryStore


def parse_since(spec: str) -> str:
    unit = spec[-1]
    amount = int(spec[:-1])
    now = datetime.now(tz=timezone.utc)
    delta_map = {
        "m": timedelta(minutes=amount),
        "h": timedelta(hours=amount),
        "d": timedelta(days=amount),
    }
    if unit not in delta_map:
        raise ValueError(f"unsupported time spec {spec!r}; use Xm/Xh/Xd")
    return (now - delta_map[unit]).isoformat()


def percentile(values: list[float], pct: float) -> float | None:
    if not values:
        return None
    ordered = sorted(values)
    index = max(0, min(len(ordered) - 1, math.ceil((pct / 100.0) * len(ordered)) - 1))
    return ordered[index]


def summarize_rows(rows: Iterable[sqlite3.Row]) -> list[dict[str, Any]]:
    metrics = {
        "cpu_temp_c": "CPU temp",
        "gpu_temp_c": "GPU temp",
        "gpu_power_w": "GPU power",
        "cpu_cur_freq_mhz": "CPU freq",
        "load1": "Load(1m)",
    }
    rows = list(rows)
    summary: list[dict[str, Any]] = []
    for key, label in metrics.items():
        values = [float(row[key]) for row in rows if row[key] is not None]
        if not values:
            continue
        summary.append(
            {
                "metric": label,
                "samples": len(values),
                "p50": round(percentile(values, 50) or 0, 2),
                "p95": round(percentile(values, 95) or 0, 2),
                "max": round(max(values), 2),
            }
        )
    return summary


def compare_rows(rows: Iterable[sqlite3.Row], group_by: str = "preset_name") -> list[dict[str, Any]]:
    grouped: dict[str, list[sqlite3.Row]] = {}
    for row in rows:
        key = row[group_by] or "unknown"
        grouped.setdefault(key, []).append(row)
    report: list[dict[str, Any]] = []
    for key, grouped_rows in sorted(grouped.items()):
        cpu_values = [float(row["cpu_temp_c"]) for row in grouped_rows if row["cpu_temp_c"] is not None]
        gpu_values = [float(row["gpu_power_w"]) for row in grouped_rows if row["gpu_power_w"] is not None]
        load_values = [float(row["load1"]) for row in grouped_rows if row["load1"] is not None]
        report.append(
            {
                "group": key,
                "samples": len(grouped_rows),
                "cpu_temp_p95": round(percentile(cpu_values, 95) or 0, 2),
                "gpu_power_p95": round(percentile(gpu_values, 95) or 0, 2),
                "load_p95": round(percentile(load_values, 95) or 0, 2),
            }
        )
    return report


def hotspot_rows(
    rows: Iterable[sqlite3.Row],
    *,
    max_load: float = 3.0,
    min_cpu_temp: float = 85.0,
) -> list[dict[str, Any]]:
    hotspots = []
    for row in rows:
        if row["load1"] is None or row["cpu_temp_c"] is None:
            continue
        if float(row["load1"]) < max_load and float(row["cpu_temp_c"]) >= min_cpu_temp:
            hotspots.append(
                {
                    "timestamp": row["timestamp"],
                    "preset": row["preset_name"] or "unknown",
                    "cpu_temp_c": round(float(row["cpu_temp_c"]), 2),
                    "load1": round(float(row["load1"]), 2),
                    "gpu_power_w": round(float(row["gpu_power_w"] or 0), 2),
                }
            )
    return hotspots


def session_report(store: TelemetryStore, session_id: int) -> dict[str, Any]:
    session = store.fetch_session(session_id)
    if session is None:
        raise ValueError(f"unknown session id {session_id}")
    rows = store.fetch_samples(session_id=session_id)
    notes = [dict(row) for row in store.fetch_recent_notes(limit=200) if row["session_id"] == session_id]
    return {
        "session": dict(session),
        "summary": summarize_rows(rows),
        "hotspots": hotspot_rows(rows),
        "notes": notes,
    }


def render_table(rows: list[dict[str, Any]]) -> str:
    if not rows:
        return "No data."
    columns = list(rows[0].keys())
    widths = {
        column: max(len(column), *(len(str(row.get(column, ""))) for row in rows))
        for column in columns
    }
    header = " | ".join(column.ljust(widths[column]) for column in columns)
    divider = "-+-".join("-" * widths[column] for column in columns)
    lines = [header, divider]
    for row in rows:
        lines.append(" | ".join(str(row.get(column, "")).ljust(widths[column]) for column in columns))
    return "\n".join(lines)
