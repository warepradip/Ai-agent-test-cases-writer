"""
UserStore — persists per-user configuration (Figma API key, etc.)
across bot sessions using a local JSON file.

Keys are stored by Slack user ID, never logged or exposed.
"""

import json
import threading
from datetime import datetime
from pathlib import Path
from typing import Any, Dict, Optional

_STORE_PATH = Path(__file__).parent.parent / "user_store.json"
_lock = threading.Lock()


def _load() -> Dict[str, Any]:
    if not _STORE_PATH.exists():
        return {}
    try:
        with open(_STORE_PATH, "r") as f:
            return json.load(f)
    except Exception:
        return {}


def _save(data: Dict[str, Any]) -> None:
    with open(_STORE_PATH, "w") as f:
        json.dump(data, f, indent=2)


def get_figma_key(user_id: str) -> Optional[str]:
    """Return the saved Figma API key for a user, or None."""
    with _lock:
        return _load().get(user_id, {}).get("figma_api_key")


def save_figma_key(user_id: str, api_key: str, display_name: str = "") -> None:
    """Persist a verified Figma API key for a user, keyed by Slack member ID."""
    with _lock:
        data = _load()
        data.setdefault(user_id, {})
        data[user_id]["figma_api_key"] = api_key
        data[user_id]["saved_at"] = datetime.utcnow().isoformat()
        if display_name:
            data[user_id]["slack_name"] = display_name
        _save(data)


def clear_figma_key(user_id: str) -> None:
    """Remove a user's saved Figma API key."""
    with _lock:
        data = _load()
        if user_id in data:
            data[user_id].pop("figma_api_key", None)
            _save(data)
