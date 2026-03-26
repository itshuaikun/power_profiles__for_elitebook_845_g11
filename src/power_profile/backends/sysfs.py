from __future__ import annotations

import json
import os
from collections import defaultdict
from pathlib import Path
from typing import Any

from power_profile.models import PresetDefinition, ProfileState


class SysfsError(RuntimeError):
    pass


class SysfsBackend:
    def __init__(self, root: Path | str = Path("/")) -> None:
        self.root = Path(root)

    def _path(self, relative: str) -> Path:
        return self.root / relative.lstrip("/")

    def _read_text(self, relative: str, default: str | None = None) -> str | None:
        path = self._path(relative)
        try:
            return path.read_text(encoding="utf-8").strip()
        except FileNotFoundError:
            return default
        except OSError as exc:
            raise SysfsError(f"failed to read {path}: {exc}") from exc

    def _write_text(self, relative: str, value: str) -> None:
        path = self._path(relative)
        try:
            path.write_text(str(value), encoding="utf-8")
        except FileNotFoundError as exc:
            raise SysfsError(f"missing sysfs path {path}") from exc
        except OSError as exc:
            raise SysfsError(f"failed to write {path}: {exc}") from exc

    def _read_int(self, relative: str, default: int | None = None) -> int | None:
        raw = self._read_text(relative)
        if raw is None or raw == "":
            return default
        return int(raw)

    def policy_dirs(self) -> list[Path]:
        base = self._path("/sys/devices/system/cpu/cpufreq")
        if not base.exists():
            return []
        return sorted(path for path in base.glob("policy*") if path.is_dir())

    def _read_policy_values(self, filename: str) -> list[str]:
        values: list[str] = []
        for policy in self.policy_dirs():
            path = policy / filename
            if path.exists():
                values.append(path.read_text(encoding="utf-8").strip())
        return values

    def _write_policy_values(self, filename: str, value: str) -> None:
        for policy in self.policy_dirs():
            path = policy / filename
            if path.exists():
                path.write_text(str(value), encoding="utf-8")

    def available_platform_profiles(self) -> list[str]:
        raw = self._read_text("/sys/firmware/acpi/platform_profile_choices", "")
        return [part for part in (raw or "").split() if part]

    def current_state(self) -> ProfileState:
        policy_dirs = self.policy_dirs()
        epp_values = self._read_policy_values("energy_performance_preference")
        governor_values = self._read_policy_values("scaling_governor")
        boost_values = self._read_policy_values("boost")
        scaling_max_values = self._read_policy_values("scaling_max_freq")
        cur_values = self._read_policy_values("scaling_cur_freq")
        hw_max_values = self._read_policy_values("cpuinfo_max_freq")
        platform_profile = self._read_text("/sys/firmware/acpi/platform_profile")
        cpu_cur_mhz = _average_khz_to_mhz(cur_values)
        cpu_max_mhz = _average_khz_to_mhz(scaling_max_values)
        return ProfileState(
            platform_profile=platform_profile,
            epp=_collapse_values(epp_values),
            governor=_collapse_values(governor_values),
            boost=_collapse_int_values(boost_values),
            scaling_max_freq_khz=_collapse_int_values(scaling_max_values),
            hardware_max_freq_khz=_collapse_int_values(hw_max_values),
            cpu_current_freq_mhz=cpu_cur_mhz,
            cpu_max_freq_mhz=cpu_max_mhz,
            available_platform_profiles=self.available_platform_profiles(),
            policy_count=len(policy_dirs),
        )

    def current_state_dict(self) -> dict[str, Any]:
        state = self.current_state().to_dict()
        state.update(
            {
                "ac_online": self.read_ac_online(),
                "battery_status": self.read_battery_status(),
                "loadavg": self.read_loadavg(),
                "hwmon": self.read_hwmon_metrics(),
                "thermal_zones": self.read_thermal_zones(),
            }
        )
        return state

    def apply_preset(self, preset: PresetDefinition) -> ProfileState:
        if preset.platform_profile is not None:
            supported = self.available_platform_profiles()
            if supported and preset.platform_profile not in supported:
                raise SysfsError(
                    f"platform profile {preset.platform_profile!r} not supported; choices={supported}"
                )
            self._write_text("/sys/firmware/acpi/platform_profile", preset.platform_profile)
        if preset.epp is not None:
            self._write_policy_values("energy_performance_preference", preset.epp)
        if preset.governor is not None:
            self._write_policy_values("scaling_governor", preset.governor)
        if preset.boost is not None:
            self._write_policy_values("boost", str(preset.boost))
        if preset.max_freq_ratio is not None:
            for policy in self.policy_dirs():
                cpuinfo_max = int((policy / "cpuinfo_max_freq").read_text(encoding="utf-8").strip())
                target = max(1, int(cpuinfo_max * preset.max_freq_ratio))
                (policy / "scaling_max_freq").write_text(str(target), encoding="utf-8")
        else:
            for policy in self.policy_dirs():
                cpuinfo = policy / "cpuinfo_max_freq"
                scaling = policy / "scaling_max_freq"
                if cpuinfo.exists() and scaling.exists():
                    scaling.write_text(cpuinfo.read_text(encoding="utf-8").strip(), encoding="utf-8")
        return self.current_state()

    def preset_from_current(self, name: str = "current") -> PresetDefinition:
        state = self.current_state()
        max_freq_ratio = None
        if state.scaling_max_freq_khz and state.hardware_max_freq_khz:
            if state.scaling_max_freq_khz != state.hardware_max_freq_khz:
                max_freq_ratio = state.scaling_max_freq_khz / state.hardware_max_freq_khz
        return PresetDefinition(
            name=name,
            platform_profile=state.platform_profile,
            epp=state.epp,
            governor=state.governor,
            boost=state.boost,
            max_freq_ratio=max_freq_ratio,
        )

    def read_loadavg(self) -> tuple[float, float, float] | None:
        try:
            return os.getloadavg()
        except OSError:
            return None

    def read_ac_online(self) -> int | None:
        for candidate in (
            "/sys/class/power_supply/AC/online",
            "/sys/class/power_supply/ADP0/online",
            "/sys/class/power_supply/ADP1/online",
        ):
            value = self._read_int(candidate)
            if value is not None:
                return value
        return None

    def read_battery_status(self) -> str | None:
        for candidate in (
            "/sys/class/power_supply/BAT0/status",
            "/sys/class/power_supply/BAT1/status",
        ):
            value = self._read_text(candidate)
            if value is not None:
                return value
        return None

    def discover_hwmon(self) -> dict[str, Path]:
        base = self._path("/sys/class/hwmon")
        mapping: dict[str, Path] = {}
        if not base.exists():
            return mapping
        for node in sorted(base.glob("hwmon*")):
            name_file = node / "name"
            if name_file.exists():
                mapping[name_file.read_text(encoding="utf-8").strip()] = node
        return mapping

    def read_hwmon_metrics(self) -> dict[str, Any]:
        metrics: dict[str, Any] = {}
        hwmons = self.discover_hwmon()
        k10temp = hwmons.get("k10temp")
        if k10temp:
            metrics["cpu_temp_c"] = _read_millideg(k10temp / "temp1_input")
        amdgpu = hwmons.get("amdgpu")
        if amdgpu:
            metrics["gpu_temp_c"] = _read_millideg(amdgpu / "temp1_input")
            metrics["gpu_power_w"] = _read_microwatt(amdgpu / "power1_input")
            metrics["gpu_freq_mhz"] = _read_hz(amdgpu / "freq1_input")
        nvme = hwmons.get("nvme")
        if nvme:
            labels = _labelled_inputs(nvme)
            for label, value in labels.items():
                metrics[f"nvme_{_slug(label)}_c"] = value
        hp = hwmons.get("hp")
        if hp:
            pwm = hp / "pwm1_enable"
            if pwm.exists():
                try:
                    metrics["fan_pwm_mode"] = pwm.read_text(encoding="utf-8").strip()
                except OSError:
                    metrics["fan_pwm_mode"] = None
        return metrics

    def read_thermal_zones(self) -> dict[str, float]:
        base = self._path("/sys/class/thermal")
        zones: dict[str, float] = {}
        if not base.exists():
            return zones
        for zone in sorted(base.glob("thermal_zone*")):
            zone_type = (zone / "type").read_text(encoding="utf-8").strip() if (zone / "type").exists() else zone.name
            temp_path = zone / "temp"
            if temp_path.exists():
                try:
                    zones[f"{zone.name}:{zone_type}"] = int(temp_path.read_text(encoding="utf-8").strip()) / 1000.0
                except ValueError:
                    continue
        return zones

    def match_preset(self, presets: dict[str, PresetDefinition]) -> str | None:
        state = self.current_state()
        ranked_presets = sorted(
            presets.items(),
            key=lambda item: _preset_specificity(item[1]),
            reverse=True,
        )
        for name, preset in ranked_presets:
            if preset.platform_profile is not None and preset.platform_profile != state.platform_profile:
                continue
            if preset.epp is not None and preset.epp != state.epp:
                continue
            if preset.governor is not None and preset.governor != state.governor:
                continue
            if preset.boost is not None and preset.boost != state.boost:
                continue
            if preset.max_freq_ratio is not None:
                if not state.scaling_max_freq_khz or not state.hardware_max_freq_khz:
                    continue
                actual = state.scaling_max_freq_khz / state.hardware_max_freq_khz
                if abs(actual - preset.max_freq_ratio) > 0.02:
                    continue
            return name
        return None


def _read_millideg(path: Path) -> float | None:
    if not path.exists():
        return None
    return int(path.read_text(encoding="utf-8").strip()) / 1000.0


def _read_microwatt(path: Path) -> float | None:
    if not path.exists():
        return None
    return int(path.read_text(encoding="utf-8").strip()) / 1_000_000.0


def _read_hz(path: Path) -> float | None:
    if not path.exists():
        return None
    return int(path.read_text(encoding="utf-8").strip()) / 1_000_000.0


def _slug(value: str) -> str:
    return value.lower().replace(" ", "_")


def _labelled_inputs(hwmon_dir: Path) -> dict[str, float]:
    labels = defaultdict(str)
    values: dict[str, float] = {}
    for label_path in hwmon_dir.glob("*_label"):
        labels[label_path.stem.removesuffix("_label")] = label_path.read_text(encoding="utf-8").strip()
    for input_path in hwmon_dir.glob("*_input"):
        stem = input_path.stem.removesuffix("_input")
        label = labels.get(stem, stem)
        try:
            values[label] = int(input_path.read_text(encoding="utf-8").strip()) / 1000.0
        except ValueError:
            continue
    return values


def _collapse_values(values: list[str]) -> str | None:
    if not values:
        return None
    first = values[0]
    return first if all(item == first for item in values) else ",".join(values)


def _collapse_int_values(values: list[str]) -> int | None:
    if not values:
        return None
    ints = [int(value) for value in values]
    first = ints[0]
    return first if all(item == first for item in ints) else first


def _average_khz_to_mhz(values: list[str]) -> float | None:
    if not values:
        return None
    ints = [int(value) for value in values]
    return sum(ints) / len(ints) / 1000.0


def _preset_specificity(preset: PresetDefinition) -> int:
    score = 0
    for value in (
        preset.platform_profile,
        preset.epp,
        preset.governor,
        preset.boost,
        preset.max_freq_ratio,
    ):
        if value is not None:
            score += 1
    return score
