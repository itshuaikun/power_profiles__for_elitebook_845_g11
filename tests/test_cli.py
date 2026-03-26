from __future__ import annotations

import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from power_profile.cli import cmd_apply, cmd_set, daemon_install
from power_profile.models import BUILTIN_PRESETS
from power_profile.storage.db import TelemetryStore


class FakeBackend:
    def __init__(self) -> None:
        self.applied = None

    def match_preset(self, presets):  # noqa: ANN001
        return "balanced"

    def current_state_dict(self):
        return {
            "platform_profile": "balanced",
            "epp": "balance_power",
            "governor": "powersave",
            "boost": 1,
        }

    def apply_preset(self, preset):
        self.applied = preset.name
        return None


class CliHelpersTest(unittest.TestCase):
    def test_cmd_apply_reexecs_with_sudo_when_non_root(self) -> None:
        backend = FakeBackend()
        with tempfile.TemporaryDirectory() as tempdir:
            store = TelemetryStore(Path(tempdir) / "telemetry.db")
            with patch("os.geteuid", return_value=1000), patch("subprocess.call", return_value=0) as call_mock:
                result = cmd_apply("balanced", backend, BUILTIN_PRESETS, store)
        self.assertEqual(result, 0)
        call_mock.assert_called_once()

    def test_daemon_install_renders_user_units(self) -> None:
        with tempfile.TemporaryDirectory() as tempdir:
            fake_home = Path(tempdir)
            unit_dir = fake_home / ".config/systemd/user"
            with patch("power_profile.cli.Path.home", return_value=fake_home), patch(
                "subprocess.call", return_value=0
            ):
                result = daemon_install()
                self.assertEqual(result, 0)
                self.assertTrue((unit_dir / "power-profile-sampler.service").exists())
                self.assertTrue((unit_dir / "power-profile-sampler.timer").exists())

    def test_cmd_set_persistent_updates_default_and_applies(self) -> None:
        backend = FakeBackend()
        args = type("Args", (), {"set_command": "persistent", "preset": "office"})()
        with patch("power_profile.cli.set_default_preset") as set_default_mock, patch(
            "power_profile.cli.cmd_apply", return_value=0
        ) as apply_mock:
            result = cmd_set(args, BUILTIN_PRESETS, backend, object())
        self.assertEqual(result, 0)
        set_default_mock.assert_called_once_with("office")
        apply_mock.assert_called_once()
