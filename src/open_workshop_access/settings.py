from __future__ import annotations

import os


def _read(name: str, default: object = None) -> object:
    return os.environ.get(name, default)


def _read_str(name: str, default: str = "") -> str:
    value = _read(name=name, default=default)
    if value is None:
        return default
    return str(value)


def _read_int(name: str, default: int) -> int:
    value = _read(name=name, default=default)
    try:
        if isinstance(value, (int, float, str, bytes, bytearray)):
            return int(value)
    except (TypeError, ValueError):
        pass
    return default


def _read_float(name: str, default: float) -> float:
    value = _read(name=name, default=default)
    try:
        if isinstance(value, (int, float, str, bytes, bytearray)):
            return float(value)
    except (TypeError, ValueError):
        pass
    return default


MANAGER_URL = _read_str("MANAGER_URL", "http://127.0.0.1:7776")
ACCESS_CALLBACK_TOKEN = _read_str("ACCESS_CALLBACK_TOKEN", "")
REQUEST_TIMEOUT_SECONDS = _read_int("REQUEST_TIMEOUT_SECONDS", 30)
MANAGER_CONTEXT_CACHE_TTL_SECONDS = _read_float(
    "MANAGER_CONTEXT_CACHE_TTL_SECONDS",
    1.0,
)
MANAGER_CONTEXT_CACHE_MAX_ENTRIES = _read_int("MANAGER_CONTEXT_CACHE_MAX_ENTRIES", 128)
MANAGER_CONTEXT_CACHE_MAX_BYTES = _read_int("MANAGER_CONTEXT_CACHE_MAX_BYTES", 2 * 1024 * 1024)
MANAGER_CONTEXT_MAX_INFLIGHT = _read_int("MANAGER_CONTEXT_MAX_INFLIGHT", 64)
LOG_LEVEL = _read_str("LOG_LEVEL", "INFO")
