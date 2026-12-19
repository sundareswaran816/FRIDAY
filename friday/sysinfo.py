"""Machine vitals via psutil (shared by the system skill and /api/status)."""

from __future__ import annotations

import os
from typing import Any

try:  # psutil is a hard dependency, but keep the module import-safe.
    import psutil
except Exception:  # pragma: no cover
    psutil = None  # type: ignore[assignment]


def system_vitals(blocking: bool = False) -> dict[str, Any]:
    """Return CPU / memory / disk / battery readings.

    ``blocking=True`` takes a short fresh CPU sample (used by the voice skill);
    ``blocking=False`` is instant and good for frequent status polling.
    """
    result: dict[str, Any] = {
        "cpu_percent": 0.0,
        "cpu_count": 0,
        "mem_percent": 0.0,
        "mem_used_gb": 0.0,
        "mem_total_gb": 0.0,
        "disk_percent": None,
        "disk_free_gb": None,
        "disk_total_gb": None,
        "battery": None,
    }
    if psutil is None:
        return result

    try:
        result["cpu_percent"] = round(float(psutil.cpu_percent(interval=0.15 if blocking else None)), 1)
        result["cpu_count"] = int(psutil.cpu_count(logical=True) or 0)
    except Exception:
        pass

    try:
        vm = psutil.virtual_memory()
        result["mem_percent"] = round(float(vm.percent), 1)
        result["mem_used_gb"] = round(vm.used / 1e9, 1)
        result["mem_total_gb"] = round(vm.total / 1e9, 1)
    except Exception:
        pass

    try:
        root = (os.environ.get("SystemDrive", "C:") + os.sep) if os.name == "nt" else "/"
        du = psutil.disk_usage(root)
        result["disk_percent"] = round(float(du.percent), 1)
        result["disk_free_gb"] = round(du.free / 1e9, 1)
        result["disk_total_gb"] = round(du.total / 1e9, 1)
    except Exception:
        pass

    try:
        bat = psutil.sensors_battery()
        if bat is not None:
            secs = None
            try:
                if bat.secsleft not in (psutil.POWER_TIME_UNLIMITED, psutil.POWER_TIME_UNKNOWN):
                    secs = int(bat.secsleft)
            except Exception:
                secs = None
            result["battery"] = {
                "percent": int(round(float(bat.percent))),
                "plugged": bool(bat.power_plugged),
                "secsleft": secs,
            }
    except Exception:
        pass

    return result
