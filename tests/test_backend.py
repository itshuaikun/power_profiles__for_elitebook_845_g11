from __future__ import annotations

import tempfile
import unittest
from pathlib import Path

from power_profile.backends.sysfs import SysfsBackend
from power_profile.collector import collect_sample
from power_profile.config import load_config, save_current_preset, set_default_preset
from power_profile.models import BUILTIN_PRESETS


def build_fake_sysfs(root: Path) -> None:
    def write(relative: str, value: str) -> None:
        path = root / relative
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(value, encoding="utf-8")

    write("sys/firmware/acpi/platform_profile_choices", "low-power balanced performance\n")
    write("sys/firmware/acpi/platform_profile", "balanced\n")
    for index in range(2):
        base = f"sys/devices/system/cpu/cpufreq/policy{index}"
        write(f"{base}/energy_performance_preference", "balance_performance\n")
        write(f"{base}/scaling_governor", "powersave\n")
        write(f"{base}/boost", "1\n")
        write(f"{base}/scaling_max_freq", "5134889\n")
        write(f"{base}/cpuinfo_max_freq", "5134889\n")
        write(f"{base}/scaling_cur_freq", "4760000\n")
    write("sys/class/hwmon/hwmon0/name", "k10temp\n")
    write("sys/class/hwmon/hwmon0/temp1_input", "89125\n")
    write("sys/class/hwmon/hwmon1/name", "amdgpu\n")
    write("sys/class/hwmon/hwmon1/temp1_input", "65000\n")
    write("sys/class/hwmon/hwmon1/power1_input", "39037000\n")
    write("sys/class/hwmon/hwmon1/freq1_input", "800000000\n")
    write("sys/class/hwmon/hwmon2/name", "nvme\n")
    write("sys/class/hwmon/hwmon2/temp1_label", "Composite\n")
    write("sys/class/hwmon/hwmon2/temp1_input", "46850\n")
    write("sys/class/hwmon/hwmon2/temp2_label", "Sensor 1\n")
    write("sys/class/hwmon/hwmon2/temp2_input", "48850\n")
    write("sys/class/hwmon/hwmon2/temp3_label", "Sensor 2\n")
    write("sys/class/hwmon/hwmon2/temp3_input", "46850\n")
    write("sys/class/hwmon/hwmon3/name", "hp\n")
    write("sys/class/power_supply/AC/online", "1\n")
    write("sys/class/power_supply/BAT0/status", "Not charging\n")
    write("sys/class/thermal/thermal_zone0/type", "acpitz\n")
    write("sys/class/thermal/thermal_zone0/temp", "89000\n")
    write("sys/class/thermal/thermal_zone1/type", "acpitz\n")
    write("sys/class/thermal/thermal_zone1/temp", "25000\n")


class SysfsBackendTest(unittest.TestCase):
    def setUp(self) -> None:
        self.tempdir = tempfile.TemporaryDirectory()
        self.root = Path(self.tempdir.name)
        build_fake_sysfs(self.root)
        self.backend = SysfsBackend(self.root)

    def tearDown(self) -> None:
        self.tempdir.cleanup()

    def test_reads_current_state(self) -> None:
        state = self.backend.current_state()
        self.assertEqual(state.platform_profile, "balanced")
        self.assertEqual(state.epp, "balance_performance")
        self.assertEqual(state.governor, "powersave")
        self.assertEqual(state.boost, 1)
        self.assertEqual(state.policy_count, 2)
        self.assertAlmostEqual(state.cpu_current_freq_mhz or 0, 4760.0)

    def test_apply_preset_updates_policy_files(self) -> None:
        state = self.backend.apply_preset(BUILTIN_PRESETS["cool"])
        self.assertEqual(state.platform_profile, "low-power")
        self.assertEqual(state.epp, "balance_power")
        self.assertEqual(state.boost, 1)
        max_freq = (self.root / "sys/devices/system/cpu/cpufreq/policy0/scaling_max_freq").read_text(
            encoding="utf-8"
        ).strip()
        self.assertEqual(max_freq, str(int(5134889 * 0.85)))

    def test_hp_specific_meeting_preset_caps_frequency_and_disables_boost(self) -> None:
        state = self.backend.apply_preset(BUILTIN_PRESETS["meeting"])
        self.assertEqual(state.platform_profile, "low-power")
        self.assertEqual(state.epp, "power")
        self.assertEqual(state.boost, 0)
        max_freq = (self.root / "sys/devices/system/cpu/cpufreq/policy0/scaling_max_freq").read_text(
            encoding="utf-8"
        ).strip()
        self.assertEqual(max_freq, str(int(5134889 * 0.60)))

    def test_match_preset_prefers_more_specific_hp_profile(self) -> None:
        self.backend.apply_preset(BUILTIN_PRESETS["meeting"])
        self.assertEqual(self.backend.match_preset(BUILTIN_PRESETS), "meeting")

    def test_collect_sample_maps_sensor_values(self) -> None:
        sample = collect_sample(self.backend, source="test", session_id=None, preset_name="balanced")
        self.assertAlmostEqual(sample.cpu_temp_c or 0, 89.125)
        self.assertAlmostEqual(sample.gpu_power_w or 0, 39.037)
        self.assertAlmostEqual(sample.nvme_sensor1_c or 0, 48.85)
        self.assertIn("thermal_zone0:acpitz", sample.thermal_zones_json)

    def test_can_save_custom_preset(self) -> None:
        config_path = self.root / "config.toml"
        save_current_preset(
            "office",
            {
                "platform_profile": "balanced",
                "epp": "balance_power",
                "governor": "powersave",
                "boost": 1,
            },
            path=config_path,
        )
        config = load_config(config_path)
        self.assertIn("office", config.custom_presets)
        self.assertEqual(config.custom_presets["office"].epp, "balance_power")

    def test_can_persist_default_preset(self) -> None:
        config_path = self.root / "config.toml"
        set_default_preset("office", path=config_path)
        config = load_config(config_path)
        self.assertEqual(config.default_preset, "office")
