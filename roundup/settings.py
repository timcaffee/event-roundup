"""Per-user settings for the desktop app.

Stored in a private JSON file in the user's app-data folder:
  Windows: %APPDATA%\\Event Roundup\\settings.json
  Mac:     ~/Library/Application Support/Event Roundup/settings.json
Reports go to Documents/Event Roundup/.
"""
from __future__ import annotations

import copy
import json
import os
import sys
from pathlib import Path

from .pipeline import default_config

APP_NAME = "Event Roundup"
SECRET_KEYS = ("PCO_APP_ID", "PCO_SECRET", "GOOGLE_ICS_URLS", "MAILCHIMP_API_KEY")
MASK = "\u2022" * 8


def app_dir() -> Path:
    if sys.platform == "win32":
        base = Path(os.environ.get("APPDATA", Path.home() / "AppData" / "Roaming"))
    elif sys.platform == "darwin":
        base = Path.home() / "Library" / "Application Support"
    else:
        base = Path(os.environ.get("XDG_CONFIG_HOME", Path.home() / ".config"))
    d = base / APP_NAME
    d.mkdir(parents=True, exist_ok=True)
    return d


def reports_dir() -> Path:
    docs = Path.home() / "Documents"
    d = (docs if docs.exists() else Path.home()) / APP_NAME
    d.mkdir(parents=True, exist_ok=True)
    return d


def _merge(base: dict, over: dict) -> dict:
    out = copy.deepcopy(base)
    for k, v in (over or {}).items():
        if isinstance(v, dict) and isinstance(out.get(k), dict):
            out[k] = _merge(out[k], v)
        else:
            out[k] = v
    return out


def path() -> Path:
    return app_dir() / "settings.json"


def load() -> dict:
    stored = {}
    if path().exists():
        try:
            stored = json.loads(path().read_text(encoding="utf-8"))
        except (ValueError, OSError):
            stored = {}
    return {
        "config": _merge(default_config(), stored.get("config", {})),
        "secrets": {k: stored.get("secrets", {}).get(k, "") for k in SECRET_KEYS},
        "extra_words": stored.get("extra_words", []),
        "choices": stored.get("choices", {}),
        "asset_urls": stored.get("asset_urls", {}),
    }


def save(new: dict) -> dict:
    """Save settings from the UI. A masked secret means "unchanged"."""
    current = load()
    secrets = dict(current["secrets"])
    for k in SECRET_KEYS:
        v = (new.get("secrets") or {}).get(k)
        if v is not None and not v.startswith(MASK):
            secrets[k] = v.strip()
    data = {
        "config": _merge(current["config"], new.get("config") or {}),
        "secrets": secrets,
        "extra_words": [w.strip() for w in new.get("extra_words", current["extra_words"]) if w.strip()],
        "choices": new.get("choices", current["choices"]),
        "asset_urls": current["asset_urls"],
    }
    _write(data)
    return data


def save_choices(choices: dict) -> None:
    current = load()
    current["choices"] = choices
    _write(current)


def save_extra(key: str, value) -> None:
    current = load()
    current[key] = value
    _write(current)


def forget_choices() -> None:
    save_choices({})


def _write(data: dict) -> None:
    p = path()
    tmp = p.with_suffix(".tmp")
    tmp.write_text(json.dumps(data, indent=2), encoding="utf-8")
    try:
        os.chmod(tmp, 0o600)
    except OSError:
        pass
    os.replace(tmp, p)


def masked(settings: dict) -> dict:
    out = copy.deepcopy(settings)
    for k, v in out["secrets"].items():
        if v:
            out["secrets"][k] = MASK + (v[-4:] if len(v) > 8 else "")
    out["secrets_set"] = {k: bool(v) for k, v in settings["secrets"].items()}
    out["choices_count"] = len(settings.get("choices", {}))
    out.pop("choices", None)
    out.pop("asset_urls", None)
    return out
