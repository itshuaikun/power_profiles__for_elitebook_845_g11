from __future__ import annotations

import json
import tempfile
import unittest
from datetime import timedelta
from pathlib import Path

from power_profile.analysis import compare_rows, hotspot_rows, session_report, summarize_rows
from power_profile.models import TelemetrySample, utc_now
from power_profile.storage.db import TelemetryStore


def make_sample(
    *,
    cpu_temp_c: float,
    load1: float,
    preset_name: str,
    session_id: int | None = None,
) -> TelemetrySample:
    now = utc_now() - timedelta(minutes=5)
    return TelemetrySample(
        timestamp=now,
        source="test",
        session_id=session_id,
        preset_name=preset_name,
        platform_profile="balanced",
        epp="balance_power",
        governor="powersave",
        boost=1,
        ac_online=1,
        battery_status="Not charging",
        load1=load1,
        load5=load1,
        load15=load1,
        cpu_temp_c=cpu_temp_c,
        gpu_temp_c=66.0,
        gpu_power_w=25.0,
        gpu_freq_mhz=800.0,
        cpu_cur_freq_mhz=4200.0,
        cpu_max_freq_mhz=5134.0,
        nvme_composite_c=48.0,
        nvme_sensor1_c=49.0,
        nvme_sensor2_c=47.0,
        thermal_zones_json=json.dumps({"thermal_zone0:acpitz": 89.0}),
        raw_state_json=json.dumps({"preset": preset_name}),
    )


class AnalysisTest(unittest.TestCase):
    def setUp(self) -> None:
        self.tempdir = tempfile.TemporaryDirectory()
        self.db_path = Path(self.tempdir.name) / "telemetry.db"
        self.store = TelemetryStore(self.db_path)

    def tearDown(self) -> None:
        self.tempdir.cleanup()

    def test_summary_and_compare(self) -> None:
        self.store.insert_sample(make_sample(cpu_temp_c=90.0, load1=2.0, preset_name="balanced"))
        self.store.insert_sample(make_sample(cpu_temp_c=75.0, load1=4.0, preset_name="performance"))
        rows = self.store.fetch_samples()
        summary = summarize_rows(rows)
        compare = compare_rows(rows, group_by="preset_name")
        self.assertTrue(any(row["metric"] == "CPU temp" for row in summary))
        self.assertEqual({row["group"] for row in compare}, {"balanced", "performance"})

    def test_hotspots_and_session_report(self) -> None:
        session_id = self.store.start_session(tag="compile", interval_seconds=1, source="manual")
        self.store.insert_sample(make_sample(cpu_temp_c=91.0, load1=1.8, preset_name="balanced", session_id=session_id))
        self.store.insert_sample(make_sample(cpu_temp_c=78.0, load1=5.0, preset_name="performance", session_id=session_id))
        self.store.add_note("fan got loud", session_id=session_id)
        self.store.stop_session(session_id)

        rows = self.store.fetch_samples(session_id=session_id)
        hotspots = hotspot_rows(rows)
        report = session_report(self.store, session_id)

        self.assertEqual(len(hotspots), 1)
        self.assertEqual(hotspots[0]["preset"], "balanced")
        self.assertEqual(report["session"]["tag"], "compile")
        self.assertEqual(len(report["notes"]), 1)
