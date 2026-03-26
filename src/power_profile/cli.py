from __future__ import annotations

import argparse
import json
import os
import signal
import subprocess
import sys
import time
from pathlib import Path
from typing import Sequence

from power_profile.analysis import compare_rows, hotspot_rows, parse_since, render_table, session_report, summarize_rows
from power_profile.backends.sysfs import SysfsBackend, SysfsError
from power_profile.collector import collect_sample, summarize_live_state
from power_profile.config import load_config, save_current_preset, set_default_preset
from power_profile.models import BUILTIN_PRESETS, PresetDefinition, utc_now
from power_profile.paths import PROJECT_ROOT, RECORDING_STATE_PATH, ensure_runtime_dirs
from power_profile.storage.db import TelemetryStore


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="power-profile")
    sub = parser.add_subparsers(dest="command", required=True)

    sub.add_parser("status")
    sub.add_parser("list")

    set_parser = sub.add_parser("set")
    set_sub = set_parser.add_subparsers(dest="set_command", required=True)
    set_temp = set_sub.add_parser("temporary")
    set_temp.add_argument("preset")
    set_persistent = set_sub.add_parser("persistent")
    set_persistent.add_argument("preset")

    default_parser = sub.add_parser("default")
    default_sub = default_parser.add_subparsers(dest="default_command", required=True)
    default_sub.add_parser("get")
    default_set = default_sub.add_parser("set")
    default_set.add_argument("preset")
    default_sub.add_parser("apply")

    apply_parser = sub.add_parser("apply")
    apply_parser.add_argument("preset")

    save_current = sub.add_parser("save-current")
    save_current.add_argument("name")

    diff_parser = sub.add_parser("diff")
    diff_parser.add_argument("preset_a")
    diff_parser.add_argument("preset_b")

    record = sub.add_parser("record")
    record_sub = record.add_subparsers(dest="record_command", required=True)
    record_start = record_sub.add_parser("start")
    record_start.add_argument("--tag", default="manual")
    record_start.add_argument("--interval", type=int, default=1)
    record_sub.add_parser("stop")

    daemon = sub.add_parser("daemon")
    daemon_sub = daemon.add_subparsers(dest="daemon_command", required=True)
    daemon_sub.add_parser("install")
    daemon_sub.add_parser("enable")
    daemon_sub.add_parser("disable")

    note = sub.add_parser("note")
    note_sub = note.add_subparsers(dest="note_command", required=True)
    note_add = note_sub.add_parser("add")
    note_add.add_argument("text")

    analyze = sub.add_parser("analyze")
    analyze_sub = analyze.add_subparsers(dest="analyze_command", required=True)
    summary = analyze_sub.add_parser("summary")
    summary.add_argument("--since", default="24h")
    compare = analyze_sub.add_parser("compare")
    compare.add_argument("--since", default="7d")
    compare.add_argument("--group-by", default="preset_name")
    hotspots = analyze_sub.add_parser("hotspots")
    hotspots.add_argument("--since", default="24h")
    hotspots.add_argument("--max-load", type=float, default=3.0)
    hotspots.add_argument("--min-cpu-temp", type=float, default=85.0)
    session = analyze_sub.add_parser("session")
    session.add_argument("session_id", type=int)

    sub.add_parser("tui")

    sample_once = sub.add_parser("sample-once")
    sample_once.add_argument("--source", default="manual")
    sample_once.add_argument("--session-id", type=int)

    sampler = sub.add_parser("_sample-loop")
    sampler.add_argument("--interval", type=int, required=True)
    sampler.add_argument("--session-id", type=int, required=True)
    sampler.add_argument("--source", default="record")
    return parser


def main(argv: Sequence[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    ensure_runtime_dirs()
    config = load_config()
    store = TelemetryStore()
    backend = SysfsBackend()
    presets = config.all_presets()

    try:
        if args.command == "status":
            return cmd_status(backend, presets, config.default_preset)
        if args.command == "list":
            return cmd_list(presets)
        if args.command == "set":
            return cmd_set(args, presets, backend, store)
        if args.command == "default":
            return cmd_default(args, config, presets, backend, store)
        if args.command == "apply":
            return cmd_apply(args.preset, backend, presets, store)
        if args.command == "save-current":
            return cmd_save_current(args.name, backend)
        if args.command == "diff":
            return cmd_diff(args.preset_a, args.preset_b, presets)
        if args.command == "record":
            return cmd_record(args, backend, presets, store)
        if args.command == "daemon":
            return cmd_daemon(args)
        if args.command == "note":
            return cmd_note(args, store)
        if args.command == "analyze":
            return cmd_analyze(args, store)
        if args.command == "tui":
            from power_profile.tui import run_tui

            return run_tui(backend=backend, store=store, presets=presets)
        if args.command == "sample-once":
            return cmd_sample_once(args, backend, presets, store)
        if args.command == "_sample-loop":
            return cmd_sample_loop(args, backend, presets, store)
    except SysfsError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 1
    except KeyboardInterrupt:
        return 130
    parser.error("unknown command")
    return 2


def cmd_status(
    backend: SysfsBackend,
    presets: dict[str, PresetDefinition],
    default_preset: str | None,
) -> int:
    current = summarize_live_state(backend, backend.match_preset(presets))
    current["configured_default_preset"] = default_preset
    print(json.dumps(current, indent=2, sort_keys=True))
    return 0


def cmd_list(presets: dict[str, PresetDefinition]) -> int:
    rows = []
    for name, preset in presets.items():
        rows.append(
            {
                "preset": name,
                "platform": preset.platform_profile or "",
                "epp": preset.epp or "",
                "governor": preset.governor or "",
                "boost": preset.boost if preset.boost is not None else "",
                "max_ratio": preset.max_freq_ratio or "",
            }
        )
    print(render_table(rows))
    return 0


def cmd_set(
    args: argparse.Namespace,
    presets: dict[str, PresetDefinition],
    backend: SysfsBackend,
    store: TelemetryStore,
) -> int:
    if args.set_command == "temporary":
        return cmd_apply(args.preset, backend, presets, store)
    if args.set_command == "persistent":
        if args.preset not in presets:
            raise SystemExit(f"unknown preset {args.preset!r}")
        set_default_preset(args.preset)
        return cmd_apply(args.preset, backend, presets, store)
    raise SystemExit("unsupported set command")


def cmd_default(
    args: argparse.Namespace,
    config,
    presets: dict[str, PresetDefinition],
    backend: SysfsBackend,
    store: TelemetryStore,
) -> int:
    if args.default_command == "get":
        print(config.default_preset or "")
        return 0
    if args.default_command == "set":
        if args.preset not in presets:
            raise SystemExit(f"unknown preset {args.preset!r}")
        set_default_preset(args.preset)
        print(f"default preset set to {args.preset!r}")
        return 0
    if args.default_command == "apply":
        if not config.default_preset:
            raise SystemExit("no default preset configured")
        return cmd_apply(config.default_preset, backend, presets, store)
    raise SystemExit("unsupported default command")


def cmd_apply(
    preset_name: str,
    backend: SysfsBackend,
    presets: dict[str, PresetDefinition],
    store: TelemetryStore,
) -> int:
    if preset_name not in presets:
        raise SystemExit(f"unknown preset {preset_name!r}")
    if os.geteuid() != 0 and os.environ.get("POWER_PROFILE_DISABLE_SUDO") != "1":
        print(f"re-running with sudo to apply preset {preset_name!r}", file=sys.stderr)
        return subprocess.call(["sudo", *sys.argv])
    before_preset = backend.match_preset(presets)
    before_state = backend.current_state_dict()
    error_message = None
    success = False
    after_state = before_state
    try:
        backend.apply_preset(presets[preset_name])
        after_state = backend.current_state_dict()
        success = True
        return_code = 0
    except Exception as exc:  # noqa: BLE001
        error_message = str(exc)
        return_code = 1
    store.log_profile_event(
        timestamp=utc_now().isoformat(),
        user_name=os.environ.get("USER"),
        action="apply",
        from_preset=before_preset,
        to_preset=preset_name,
        before_state=before_state,
        after_state=after_state,
        success=success,
        error_message=error_message,
    )
    if error_message:
        print(f"error: {error_message}", file=sys.stderr)
    else:
        print(json.dumps(after_state, indent=2, sort_keys=True))
    return return_code


def cmd_save_current(name: str, backend: SysfsBackend) -> int:
    current = backend.preset_from_current(name)
    save_current_preset(name, current.to_dict())
    print(f"saved current state as preset {name!r}")
    return 0


def cmd_diff(preset_a: str, preset_b: str, presets: dict[str, PresetDefinition]) -> int:
    try:
        a = presets[preset_a].to_dict()
        b = presets[preset_b].to_dict()
    except KeyError as exc:
        raise SystemExit(f"unknown preset {exc.args[0]!r}") from exc
    keys = sorted(set(a) | set(b))
    rows = []
    for key in keys:
        if key == "name":
            continue
        if a.get(key) != b.get(key):
            rows.append({"field": key, preset_a: a.get(key, ""), preset_b: b.get(key, "")})
    print(render_table(rows))
    return 0


def cmd_record(
    args: argparse.Namespace,
    backend: SysfsBackend,
    presets: dict[str, PresetDefinition],
    store: TelemetryStore,
) -> int:
    if args.record_command == "start":
        return record_start(args.tag, args.interval, store)
    if args.record_command == "stop":
        return record_stop(store)
    raise SystemExit("unsupported record command")


def record_start(tag: str, interval: int, store: TelemetryStore) -> int:
    state = _read_recording_state()
    if state and _pid_exists(state["pid"]):
        raise SystemExit(f"recording already active with pid {state['pid']}")
    session_id = store.start_session(tag=tag, interval_seconds=interval, source="record")
    cmd = [sys.executable, "-m", "power_profile", "_sample-loop", "--interval", str(interval), "--session-id", str(session_id)]
    env = os.environ.copy()
    src_path = str(PROJECT_ROOT / "src")
    env["PYTHONPATH"] = src_path if not env.get("PYTHONPATH") else f"{src_path}:{env['PYTHONPATH']}"
    process = subprocess.Popen(
        cmd,
        cwd=str(PROJECT_ROOT),
        env=env,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
        start_new_session=True,
    )
    store.attach_session_pid(session_id, process.pid)
    _write_recording_state(
        {
            "pid": process.pid,
            "session_id": session_id,
            "interval": interval,
            "tag": tag,
            "started_at": utc_now().isoformat(),
        }
    )
    print(json.dumps(_read_recording_state(), indent=2))
    return 0


def record_stop(store: TelemetryStore) -> int:
    state = _read_recording_state()
    if not state:
        raise SystemExit("no active recording")
    pid = int(state["pid"])
    session_id = int(state["session_id"])
    if _pid_exists(pid):
        os.kill(pid, signal.SIGTERM)
        for _ in range(20):
            if not _pid_exists(pid):
                break
            time.sleep(0.1)
    if _pid_exists(pid):
        os.kill(pid, signal.SIGKILL)
    store.stop_session(session_id)
    RECORDING_STATE_PATH.unlink(missing_ok=True)
    print(f"stopped recording session {session_id}")
    return 0


def cmd_daemon(args: argparse.Namespace) -> int:
    if args.daemon_command == "install":
        return daemon_install()
    if args.daemon_command == "enable":
        return subprocess.call(["systemctl", "--user", "enable", "--now", "power-profile-sampler.timer"])
    if args.daemon_command == "disable":
        return subprocess.call(["systemctl", "--user", "disable", "--now", "power-profile-sampler.timer"])
    raise SystemExit("unsupported daemon command")


def daemon_install() -> int:
    unit_dir = Path.home() / ".config/systemd/user"
    unit_dir.mkdir(parents=True, exist_ok=True)
    service_template = (PROJECT_ROOT / "systemd/power-profile-sampler.service").read_text(encoding="utf-8")
    timer_template = (PROJECT_ROOT / "systemd/power-profile-sampler.timer").read_text(encoding="utf-8")
    replacements = {
        "@PYTHON@": sys.executable,
        "@PROJECT_ROOT@": str(PROJECT_ROOT),
        "@SRC_ROOT@": str(PROJECT_ROOT / "src"),
    }
    for filename, template in (
        ("power-profile-sampler.service", service_template),
        ("power-profile-sampler.timer", timer_template),
    ):
        content = template
        for key, value in replacements.items():
            content = content.replace(key, value)
        (unit_dir / filename).write_text(content, encoding="utf-8")
    subprocess.call(["systemctl", "--user", "daemon-reload"])
    print(f"installed user units into {unit_dir}")
    return 0


def cmd_note(args: argparse.Namespace, store: TelemetryStore) -> int:
    if args.note_command != "add":
        raise SystemExit("unsupported note command")
    active = store.fetch_active_session()
    store.add_note(args.text, session_id=active["id"] if active else None)
    print("note saved")
    return 0


def cmd_analyze(args: argparse.Namespace, store: TelemetryStore) -> int:
    if args.analyze_command == "summary":
        rows = store.fetch_samples(since=parse_since(args.since))
        print(render_table(summarize_rows(rows)))
        return 0
    if args.analyze_command == "compare":
        rows = store.fetch_samples(since=parse_since(args.since))
        print(render_table(compare_rows(rows, group_by=args.group_by)))
        return 0
    if args.analyze_command == "hotspots":
        rows = store.fetch_samples(since=parse_since(args.since))
        print(render_table(hotspot_rows(rows, max_load=args.max_load, min_cpu_temp=args.min_cpu_temp)))
        return 0
    if args.analyze_command == "session":
        report = session_report(store, args.session_id)
        print(json.dumps(report, indent=2, default=str))
        return 0
    raise SystemExit("unsupported analyze command")


def cmd_sample_once(
    args: argparse.Namespace,
    backend: SysfsBackend,
    presets: dict[str, PresetDefinition],
    store: TelemetryStore,
) -> int:
    sample = collect_sample(
        backend,
        source=args.source,
        session_id=args.session_id,
        preset_name=backend.match_preset(presets),
    )
    store.insert_sample(sample)
    config = load_config()
    store.prune_old_samples(config.retention_days)
    print(json.dumps({"timestamp": sample.timestamp.isoformat(), "source": sample.source}, indent=2))
    return 0


def cmd_sample_loop(
    args: argparse.Namespace,
    backend: SysfsBackend,
    presets: dict[str, PresetDefinition],
    store: TelemetryStore,
) -> int:
    stop = {"requested": False}

    def handle_signal(signum: int, frame: object) -> None:  # noqa: ARG001
        stop["requested"] = True

    signal.signal(signal.SIGTERM, handle_signal)
    signal.signal(signal.SIGINT, handle_signal)
    while not stop["requested"]:
        sample = collect_sample(
            backend,
            source=args.source,
            session_id=args.session_id,
            preset_name=backend.match_preset(presets),
        )
        store.insert_sample(sample)
        time.sleep(max(1, args.interval))
    store.stop_session(args.session_id)
    RECORDING_STATE_PATH.unlink(missing_ok=True)
    return 0


def _write_recording_state(state: dict[str, object]) -> None:
    RECORDING_STATE_PATH.write_text(json.dumps(state, indent=2), encoding="utf-8")


def _read_recording_state() -> dict[str, object] | None:
    if not RECORDING_STATE_PATH.exists():
        return None
    return json.loads(RECORDING_STATE_PATH.read_text(encoding="utf-8"))


def _pid_exists(pid: int) -> bool:
    try:
        os.kill(pid, 0)
    except OSError:
        return False
    return True


if __name__ == "__main__":
    raise SystemExit(main())
