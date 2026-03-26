from __future__ import annotations

import tomllib
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from power_profile.models import BUILTIN_PRESETS, PresetDefinition
from power_profile.paths import CONFIG_PATH


@dataclass(slots=True)
class AppConfig:
    default_preset: str | None = None
    sample_interval_seconds: int = 10
    retention_days: int = 30
    custom_presets: dict[str, PresetDefinition] = field(default_factory=dict)

    def all_presets(self) -> dict[str, PresetDefinition]:
        presets = dict(BUILTIN_PRESETS)
        presets.update(self.custom_presets)
        return presets


def default_config() -> AppConfig:
    return AppConfig()


def load_config(path: Path = CONFIG_PATH) -> AppConfig:
    if not path.exists():
        return default_config()
    data = tomllib.loads(path.read_text(encoding="utf-8"))
    general = data.get("general", {})
    sampling = data.get("sampling", {})
    raw_presets = data.get("presets", {})
    custom_section = raw_presets.get("custom", {})
    custom_presets = {
        name: PresetDefinition.from_mapping(name, mapping)
        for name, mapping in custom_section.items()
    }
    return AppConfig(
        default_preset=general.get("default_preset"),
        sample_interval_seconds=int(sampling.get("interval_seconds", 10)),
        retention_days=int(sampling.get("retention_days", 30)),
        custom_presets=custom_presets,
    )


def _render_toml_value(value: Any) -> str:
    if isinstance(value, bool):
        return "true" if value else "false"
    if isinstance(value, (int, float)):
        return str(value)
    return '"' + str(value).replace("\\", "\\\\").replace('"', '\\"') + '"'


def save_config(config: AppConfig, path: Path = CONFIG_PATH) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    lines = [
        "[general]",
        f"default_preset = {_render_toml_value(config.default_preset)}",
        "",
        "[sampling]",
        f"interval_seconds = {config.sample_interval_seconds}",
        f"retention_days = {config.retention_days}",
        "",
    ]
    for name, preset in sorted(config.custom_presets.items()):
        lines.append(f"[presets.custom.{name}]")
        for key, value in preset.to_dict().items():
            if key == "name":
                continue
            lines.append(f"{key} = {_render_toml_value(value)}")
        lines.append("")
    path.write_text("\n".join(lines).rstrip() + "\n", encoding="utf-8")


def save_current_preset(
    name: str,
    mapping: dict[str, Any],
    path: Path = CONFIG_PATH,
) -> AppConfig:
    config = load_config(path)
    config.custom_presets[name] = PresetDefinition.from_mapping(name, mapping)
    save_config(config, path)
    return config


def set_default_preset(name: str | None, path: Path = CONFIG_PATH) -> AppConfig:
    config = load_config(path)
    config.default_preset = name
    save_config(config, path)
    return config
