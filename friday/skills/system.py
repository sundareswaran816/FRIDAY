"""Instant system vitals: CPU, memory, disk, battery and a combined report."""

from __future__ import annotations

import re

from friday.skills.base import SkillContext, SkillResult
from friday.sysinfo import system_vitals

_ALL_RE = re.compile(
    r"^(?:system (?:status|stats|statistics|report|check)|status report|vitals|full status|"
    r"check (?:the )?system|how(?:'s| is) (?:the |my )?(?:system|pc|computer|machine)"
    r"(?: doing| holding up| looking)?)$"
)
_BATTERY_RE = re.compile(
    r"^(?:what(?:'s| is)? (?:the |my )?battery(?: level| percentage| status)?|"
    r"battery(?: level| percentage| status)?|how(?:'s| is) (?:the |my )?battery(?: doing)?|"
    r"check (?:the )?battery|how much battery(?: do i have| is left)?|battery left)$"
)
_CPU_RE = re.compile(
    r"^(?:what(?:'s| is)? (?:the |my )?cpu(?: usage| load| status)?|cpu(?: usage| load| status)?|"
    r"how(?:'s| is) (?:the )?cpu(?: doing)?|how busy is (?:the )?cpu|processor (?:usage|load)|"
    r"check (?:the )?cpu)$"
)
_MEM_RE = re.compile(
    r"^(?:what(?:'s| is)? (?:the |my )?(?:ram|memory)(?: usage| use)?|(?:ram|memory)(?: usage| use)?|"
    r"how(?:'s| is) (?:the |my )?(?:ram|memory)(?: doing)?|"
    r"how much (?:ram|memory)(?: is| are| do i have| have i got)?(?: i)?(?: using| used| free| left)?|"
    r"check (?:the )?(?:ram|memory))$"
)
_DISK_RE = re.compile(
    r"^(?:what(?:'s| is)? (?:the |my )?(?:disk|storage)(?: space| usage)?|disk(?: space| usage)?|"
    r"how much (?:disk|storage|hard drive space|space)(?: is| do i have)?(?: free| left| available)?|"
    r"check (?:the )?disk|free (?:disk|storage|space))$"
)


def _battery_phrase(vitals: dict) -> str:
    bat = vitals.get("battery")
    if not bat:
        return "No battery on this machine, boss — it's on mains power."
    state = "and charging" if bat["plugged"] else "and running on battery"
    return f"Battery's at {bat['percent']} percent {state}."


def handle_system(clean: str, lower: str, ctx: SkillContext) -> SkillResult | None:
    if _ALL_RE.match(lower):
        v = system_vitals(blocking=True)
        parts = [
            f"CPU's at {round(v['cpu_percent'])} percent",
            f"memory at {round(v['mem_percent'])} percent",
        ]
        if v.get("disk_percent") is not None:
            parts.append(f"disk {round(v['disk_percent'])} percent full")
        bat = v.get("battery")
        if bat:
            parts.append(f"battery at {bat['percent']} percent {'and charging' if bat['plugged'] else 'and on battery'}")
            speech = "Right now: " + ", ".join(parts) + "."
        else:
            speech = "Right now: " + ", ".join(parts) + ", and no battery — it's on mains power."
        return SkillResult("system_status", speech, {"vitals": v})

    if _BATTERY_RE.match(lower):
        v = system_vitals(blocking=False)
        return SkillResult("battery", _battery_phrase(v), {"battery": v.get("battery")})

    if _CPU_RE.match(lower):
        v = system_vitals(blocking=True)
        return SkillResult(
            "cpu",
            f"CPU's sitting at {round(v['cpu_percent'])} percent, boss.",
            {"cpu_percent": v["cpu_percent"], "cpu_count": v["cpu_count"]},
        )

    if _MEM_RE.match(lower):
        v = system_vitals(blocking=False)
        return SkillResult(
            "memory",
            f"Memory's at {round(v['mem_percent'])} percent — about {v['mem_used_gb']} of "
            f"{v['mem_total_gb']} gigabytes in use.",
            {k: v[k] for k in ("mem_percent", "mem_used_gb", "mem_total_gb")},
        )

    if _DISK_RE.match(lower):
        v = system_vitals(blocking=False)
        if v.get("disk_percent") is None:
            return SkillResult("disk", "I couldn't read the disk stats, boss.")
        return SkillResult(
            "disk",
            f"Disk's {round(v['disk_percent'])} percent full — {v['disk_free_gb']} gigabytes free "
            f"out of {v['disk_total_gb']}.",
            {k: v[k] for k in ("disk_percent", "disk_free_gb", "disk_total_gb")},
        )

    return None
