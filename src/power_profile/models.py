from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Any


def utc_now() -> datetime:
    return datetime.now(tz=timezone.utc)


@dataclass(slots=True)
class PresetDefinition:
    name: str
    platform_profile: str | None = None
    epp: str | None = None
    governor: str | None = None
    boost: int | None = None
    max_freq_ratio: float | None = None
    description: str | None = None

    def to_dict(self) -> dict[str, Any]:
        data: dict[str, Any] = {"name": self.name}
        if self.platform_profile is not None:
            data["platform_profile"] = self.platform_profile
        if self.epp is not None:
            data["epp"] = self.epp
        if self.governor is not None:
            data["governor"] = self.governor
        if self.boost is not None:
            data["boost"] = self.boost
        if self.max_freq_ratio is not None:
            data["max_freq_ratio"] = self.max_freq_ratio
        if self.description:
            data["description"] = self.description
        return data

    @classmethod
    def from_mapping(cls, name: str, mapping: dict[str, Any]) -> "PresetDefinition":
        return cls(
            name=name,
            platform_profile=mapping.get("platform_profile"),
            epp=mapping.get("epp"),
            governor=mapping.get("governor"),
            boost=int(mapping["boost"]) if mapping.get("boost") is not None else None,
            max_freq_ratio=(
                float(mapping["max_freq_ratio"])
                if mapping.get("max_freq_ratio") is not None
                else None
            ),
            description=mapping.get("description"),
        )


@dataclass(slots=True)
class ProfileState:
    platform_profile: str | None
    epp: str | None
    governor: str | None
    boost: int | None
    scaling_max_freq_khz: int | None
    hardware_max_freq_khz: int | None
    cpu_current_freq_mhz: float | None
    cpu_max_freq_mhz: float | None
    available_platform_profiles: list[str] = field(default_factory=list)
    policy_count: int = 0

    def to_dict(self) -> dict[str, Any]:
        return {
            "platform_profile": self.platform_profile,
            "epp": self.epp,
            "governor": self.governor,
            "boost": self.boost,
            "scaling_max_freq_khz": self.scaling_max_freq_khz,
            "hardware_max_freq_khz": self.hardware_max_freq_khz,
            "cpu_current_freq_mhz": self.cpu_current_freq_mhz,
            "cpu_max_freq_mhz": self.cpu_max_freq_mhz,
            "available_platform_profiles": self.available_platform_profiles,
            "policy_count": self.policy_count,
        }


@dataclass(slots=True)
class TelemetrySample:
    timestamp: datetime
    source: str
    session_id: int | None
    preset_name: str | None
    platform_profile: str | None
    epp: str | None
    governor: str | None
    boost: int | None
    ac_online: int | None
    battery_status: str | None
    load1: float | None
    load5: float | None
    load15: float | None
    cpu_temp_c: float | None
    gpu_temp_c: float | None
    gpu_power_w: float | None
    gpu_freq_mhz: float | None
    cpu_cur_freq_mhz: float | None
    cpu_max_freq_mhz: float | None
    nvme_composite_c: float | None
    nvme_sensor1_c: float | None
    nvme_sensor2_c: float | None
    thermal_zones_json: str
    raw_state_json: str

    def to_db_tuple(self) -> tuple[Any, ...]:
        return (
            self.timestamp.isoformat(),
            self.source,
            self.session_id,
            self.preset_name,
            self.platform_profile,
            self.epp,
            self.governor,
            self.boost,
            self.ac_online,
            self.battery_status,
            self.load1,
            self.load5,
            self.load15,
            self.cpu_temp_c,
            self.gpu_temp_c,
            self.gpu_power_w,
            self.gpu_freq_mhz,
            self.cpu_cur_freq_mhz,
            self.cpu_max_freq_mhz,
            self.nvme_composite_c,
            self.nvme_sensor1_c,
            self.nvme_sensor2_c,
            self.thermal_zones_json,
            self.raw_state_json,
        )


BUILTIN_PRESETS: dict[str, PresetDefinition] = {
    "quiet": PresetDefinition(
        name="quiet",
        platform_profile="low-power",
        epp="power",
        governor="powersave",
        boost=0,
        description="Most conservative thermal profile.",
    ),
    "meeting": PresetDefinition(
        name="meeting",
        platform_profile="low-power",
        epp="power",
        governor="powersave",
        boost=0,
        max_freq_ratio=0.60,
        description="HP-friendly silent preset for calls and note taking.",
    ),
    "cool": PresetDefinition(
        name="cool",
        platform_profile="low-power",
        epp="balance_power",
        governor="powersave",
        boost=1,
        max_freq_ratio=0.85,
        description="Lower heat while keeping short boost bursts.",
    ),
    "office": PresetDefinition(
        name="office",
        platform_profile="balanced",
        epp="balance_power",
        governor="powersave",
        boost=1,
        max_freq_ratio=0.72,
        description="Daily office preset tuned to reduce fan spikes on the 8840HS.",
    ),
    "balanced": PresetDefinition(
        name="balanced",
        platform_profile="balanced",
        epp="balance_power",
        governor="powersave",
        boost=1,
        description="Everyday default for lower fan noise.",
    ),
    "coding": PresetDefinition(
        name="coding",
        platform_profile="balanced",
        epp="balance_power",
        governor="powersave",
        boost=1,
        max_freq_ratio=0.90,
        description="Interactive coding preset with less sustained heat than full performance.",
    ),
    "performance": PresetDefinition(
        name="performance",
        platform_profile="performance",
        epp="balance_performance",
        governor="powersave",
        boost=1,
        description="Keeps aggressive boosting enabled.",
    ),
    "compile": PresetDefinition(
        name="compile",
        platform_profile="performance",
        epp="balance_performance",
        governor="powersave",
        boost=1,
        max_freq_ratio=0.96,
        description="High throughput preset for builds without fully uncapped thermals.",
    ),
    "turbo": PresetDefinition(
        name="turbo",
        platform_profile="performance",
        epp="performance",
        governor="powersave",
        boost=1,
        description="Maximum responsiveness, expects high fan noise.",
    ),
}
