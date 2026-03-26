from __future__ import annotations

import os
from pathlib import Path


PROJECT_ROOT = Path(__file__).resolve().parents[2]
CONFIG_HOME = Path(os.environ.get("XDG_CONFIG_HOME", Path.home() / ".config"))
DATA_HOME = Path(os.environ.get("XDG_DATA_HOME", Path.home() / ".local/share"))
STATE_HOME = Path(os.environ.get("XDG_STATE_HOME", Path.home() / ".local/state"))

APP_CONFIG_DIR = CONFIG_HOME / "power_profile"
APP_DATA_DIR = DATA_HOME / "power_profile"
APP_STATE_DIR = STATE_HOME / "power_profile"

CONFIG_PATH = APP_CONFIG_DIR / "config.toml"
DATABASE_PATH = APP_DATA_DIR / "telemetry.db"
LOG_PATH = APP_STATE_DIR / "power_profile.log"
RECORDING_STATE_PATH = APP_STATE_DIR / "recording.json"


def ensure_runtime_dirs() -> None:
    APP_CONFIG_DIR.mkdir(parents=True, exist_ok=True)
    APP_DATA_DIR.mkdir(parents=True, exist_ok=True)
    APP_STATE_DIR.mkdir(parents=True, exist_ok=True)
