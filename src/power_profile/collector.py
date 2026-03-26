from __future__ import annotations

import json
from typing import Any

from power_profile.backends.sysfs import SysfsBackend
from power_profile.models import TelemetrySample, utc_now


def collect_sample(
    backend: SysfsBackend,
    *,
    source: str,
    session_id: int | None,
    preset_name: str | None,
) -> TelemetrySample:
    state = backend.current_state()
    metrics = backend.read_hwmon_metrics()
    thermal_zones = backend.read_thermal_zones()
    loadavg = backend.read_loadavg() or (None, None, None)
    return TelemetrySample(
        timestamp=utc_now(),
        source=source,
        session_id=session_id,
        preset_name=preset_name,
        platform_profile=state.platform_profile,
        epp=state.epp,
        governor=state.governor,
        boost=state.boost,
        ac_online=backend.read_ac_online(),
        battery_status=backend.read_battery_status(),
        load1=loadavg[0],
        load5=loadavg[1],
        load15=loadavg[2],
        cpu_temp_c=metrics.get("cpu_temp_c"),
        gpu_temp_c=metrics.get("gpu_temp_c"),
        gpu_power_w=metrics.get("gpu_power_w"),
        gpu_freq_mhz=metrics.get("gpu_freq_mhz"),
        cpu_cur_freq_mhz=state.cpu_current_freq_mhz,
        cpu_max_freq_mhz=state.cpu_max_freq_mhz,
        nvme_composite_c=metrics.get("nvme_composite_c"),
        nvme_sensor1_c=metrics.get("nvme_sensor_1_c"),
        nvme_sensor2_c=metrics.get("nvme_sensor_2_c"),
        thermal_zones_json=json.dumps(thermal_zones, sort_keys=True),
        raw_state_json=json.dumps(
            {
                **state.to_dict(),
                "metrics": metrics,
                "thermal_zones": thermal_zones,
            },
            sort_keys=True,
        ),
    )


def summarize_live_state(
    backend: SysfsBackend,
    preset_name: str | None,
) -> dict[str, Any]:
    sample = collect_sample(backend, source="live", session_id=None, preset_name=preset_name)
    return {
        "timestamp": sample.timestamp.isoformat(),
        "preset_name": sample.preset_name,
        "platform_profile": sample.platform_profile,
        "epp": sample.epp,
        "governor": sample.governor,
        "boost": sample.boost,
        "ac_online": sample.ac_online,
        "battery_status": sample.battery_status,
        "loadavg": [sample.load1, sample.load5, sample.load15],
        "cpu_temp_c": sample.cpu_temp_c,
        "gpu_temp_c": sample.gpu_temp_c,
        "gpu_power_w": sample.gpu_power_w,
        "gpu_freq_mhz": sample.gpu_freq_mhz,
        "cpu_cur_freq_mhz": sample.cpu_cur_freq_mhz,
        "cpu_max_freq_mhz": sample.cpu_max_freq_mhz,
        "nvme_composite_c": sample.nvme_composite_c,
        "nvme_sensor1_c": sample.nvme_sensor1_c,
        "nvme_sensor2_c": sample.nvme_sensor2_c,
        "thermal_zones": json.loads(sample.thermal_zones_json),
    }
