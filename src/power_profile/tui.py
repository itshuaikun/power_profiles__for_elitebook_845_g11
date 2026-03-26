from __future__ import annotations

import json
import os
from typing import Any

from power_profile.analysis import render_table
from power_profile.backends.sysfs import SysfsBackend, SysfsError
from power_profile.collector import summarize_live_state
from power_profile.models import PresetDefinition
from power_profile.storage.db import TelemetryStore


def _sparkline(values: list[float]) -> str:
    if not values:
        return ""
    ticks = "▁▂▃▄▅▆▇█"
    lo = min(values)
    hi = max(values)
    if hi == lo:
        return ticks[0] * min(len(values), 20)
    chars = []
    for value in values[-20:]:
        idx = int((value - lo) / (hi - lo) * (len(ticks) - 1))
        chars.append(ticks[idx])
    return "".join(chars)


def _build_preset_button_map(presets: dict[str, PresetDefinition]) -> dict[str, str]:
    return {f"preset_{index}": name for index, name in enumerate(presets, start=1)}


def run_tui(
    *,
    backend: SysfsBackend,
    store: TelemetryStore,
    presets: dict[str, PresetDefinition],
) -> int:
    try:
        from textual.app import App, ComposeResult
        from textual.containers import Horizontal, Vertical
        from textual.widgets import Button, Footer, Header, Static
    except ModuleNotFoundError as exc:  # pragma: no cover - exercised manually after install
        print(
            "textual is not installed. Run `uv sync` in the project first, then retry `power-profile tui`.",
        )
        return 1

    preset_buttons = _build_preset_button_map(presets)

    class PowerProfileApp(App[None]):
        CSS = """
        Screen {
            layout: vertical;
        }
        #grid {
            height: 1fr;
        }
        #grid .panel {
            width: 1fr;
            height: 1fr;
        }
        .panel {
            border: solid $primary;
            padding: 1 2;
            margin: 0 1 1 1;
        }
        #presets {
            height: auto;
            padding: 1;
        }
        #preset-buttons {
            height: auto;
        }
        #preset-buttons Button {
            margin-right: 1;
        }
        #messages {
            height: 1;
        }
        """

        BINDINGS = [
            ("q", "quit", "Quit"),
            ("r", "refresh", "Refresh"),
        ]

        def compose(self) -> ComposeResult:
            yield Header(show_clock=True)
            with Horizontal(id="grid"):
                with Vertical(classes="panel"):
                    yield Static(id="current-state")
                    yield Static(id="live-metrics")
                with Vertical(classes="panel"):
                    yield Static(id="recent-trends")
                    yield Static(id="recent-notes")
            with Vertical(id="presets", classes="panel"):
                yield Static("Preset shortcuts")
                with Horizontal(id="preset-buttons"):
                    for button_id, preset_name in preset_buttons.items():
                        yield Button(preset_name, id=button_id)
                yield Static(id="messages")
            yield Footer()

        def on_mount(self) -> None:
            self.refresh_view()
            self.set_interval(1.0, self.refresh_view)

        def action_refresh(self) -> None:
            self.refresh_view()

        def refresh_view(self) -> None:
            current_name = backend.match_preset(presets)
            live = summarize_live_state(backend, current_name)
            recent = store.fetch_recent_samples(limit=300)
            notes = store.fetch_recent_notes(limit=8)

            current_lines = [
                f"Preset: {live.get('preset_name') or 'unknown'}",
                f"Platform profile: {live.get('platform_profile') or '-'}",
                f"EPP: {live.get('epp') or '-'}",
                f"Governor: {live.get('governor') or '-'}",
                f"Boost: {live.get('boost') if live.get('boost') is not None else '-'}",
                f"AC online: {live.get('ac_online')}",
                f"Battery: {live.get('battery_status') or '-'}",
            ]
            self.query_one("#current-state", Static).update("\n".join(current_lines))

            metrics_lines = [
                f"CPU temp: {live.get('cpu_temp_c')} C",
                f"GPU temp: {live.get('gpu_temp_c')} C",
                f"GPU power: {live.get('gpu_power_w')} W",
                f"GPU freq: {live.get('gpu_freq_mhz')} MHz",
                f"CPU freq: {live.get('cpu_cur_freq_mhz')} / {live.get('cpu_max_freq_mhz')} MHz",
                f"Load avg: {live.get('loadavg')}",
                "",
                "Thermal zones:",
            ]
            for key, value in sorted((live.get("thermal_zones") or {}).items()):
                metrics_lines.append(f"  {key}: {value} C")
            self.query_one("#live-metrics", Static).update("\n".join(metrics_lines))

            cpu_values = [float(row["cpu_temp_c"]) for row in recent if row["cpu_temp_c"] is not None]
            gpu_power_values = [float(row["gpu_power_w"]) for row in recent if row["gpu_power_w"] is not None]
            load_values = [float(row["load1"]) for row in recent if row["load1"] is not None]
            trend_lines = [
                "Recent trend (last 5 min-ish)",
                f"CPU temp : {_sparkline(cpu_values)}",
                f"GPU power: {_sparkline(gpu_power_values)}",
                f"Load avg : {_sparkline(load_values)}",
            ]
            if recent:
                tail = recent[-1]
                trend_lines.extend(
                    [
                        "",
                        "Latest stored sample:",
                        render_table(
                            [
                                {
                                    "timestamp": tail["timestamp"],
                                    "preset": tail["preset_name"] or "unknown",
                                    "cpu_temp": tail["cpu_temp_c"],
                                    "gpu_power": tail["gpu_power_w"],
                                    "load1": tail["load1"],
                                }
                            ]
                        ),
                    ]
                )
            self.query_one("#recent-trends", Static).update("\n".join(trend_lines))

            note_lines = ["Recent notes/events"]
            if notes:
                for row in notes[-6:]:
                    note_lines.append(f"{row['timestamp']}  {row['note']}")
            else:
                note_lines.append("No notes yet.")
            self.query_one("#recent-notes", Static).update("\n".join(note_lines))

        def on_button_pressed(self, event: Button.Pressed) -> None:
            button_id = event.button.id or ""
            preset_name = preset_buttons.get(button_id)
            if preset_name is None:
                return
            message = self.query_one("#messages", Static)
            if os.geteuid() != 0:
                message.update(f"Preset {preset_name!r} requires sudo. Run `sudo power-profile apply {preset_name}`.")
                return
            try:
                backend.apply_preset(presets[preset_name])
            except SysfsError as exc:
                message.update(f"Apply failed: {exc}")
            else:
                message.update(f"Applied preset {preset_name!r}.")
                self.refresh_view()

    app = PowerProfileApp()
    app.run()
    return 0
