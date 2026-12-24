"""The times an owner's yes names for scheduled checks.

They are the four values F50's scheduler starts with: how often the health check runs, the local time
of the daily import, and the weekday and local time of the weekly report. The same four values are
written inside the N02 approval record as one id, `schedule:15m:0700:mon:0900`, so a yes that does not
name the times can never register a job and a job can only run the times the person approved.
"""
from __future__ import annotations

import re
from datetime import datetime, timezone

from owner import local, shapes

WEEKDAYS = ("mon", "tue", "wed", "thu", "fri", "sat", "sun")
CLOCK_RE = re.compile(r"^([01][0-9]|2[0-3]):[0-5][0-9]$")
ID_RE = re.compile(
    r"^schedule:([0-9]{1,3})m:([01][0-9])([0-5][0-9]):(mon|tue|wed|thu|fri|sat|sun):([01][0-9])([0-5][0-9])$")

DEFAULT_TIMES = {
    "health_check_minutes": 15,
    "import_time": "07:00",
    "report_weekday": "mon",
    "report_time": "09:00",
}
KEYS = tuple(DEFAULT_TIMES)


def check_times(times=None):
    """The four settings, checked. None gives F50's starting times. Raises Refusal, returns a copy."""
    if times is None:
        return dict(DEFAULT_TIMES)
    if not isinstance(times, dict):
        raise shapes.Refusal("the times must be an object")
    extra = sorted(set(times) - set(KEYS))
    missing = [key for key in KEYS if key not in times]
    if extra:
        raise shapes.Refusal("the times have fields they may not have: " + ", ".join(extra))
    if missing:
        raise shapes.Refusal("the times are missing: " + ", ".join(missing))
    minutes = times["health_check_minutes"]
    if not isinstance(minutes, int) or isinstance(minutes, bool) or not 1 <= minutes <= 59:
        raise shapes.Refusal("health_check_minutes must be a whole number from 1 to 59")
    for name in ("import_time", "report_time"):
        value = times[name]
        if not isinstance(value, str) or not CLOCK_RE.match(value):
            raise shapes.Refusal(f"{name} must be a local time written 07:00")
    if times["report_weekday"] not in WEEKDAYS:
        raise shapes.Refusal("report_weekday must be one of " + ", ".join(WEEKDAYS))
    return {key: times[key] for key in KEYS}


def encode_times(times=None):
    """The one id that names these times inside the N02 approval record."""
    value = check_times(times)
    return "schedule:{}m:{}{}:{}:{}{}".format(
        value["health_check_minutes"],
        value["import_time"][:2], value["import_time"][3:],
        value["report_weekday"],
        value["report_time"][:2], value["report_time"][3:])


def parse_times_id(value):
    """The times an id names, or None when it names no schedule's times."""
    if not isinstance(value, str):
        return None
    match = ID_RE.match(value)
    if not match:
        return None
    minutes, import_h, import_m, weekday, report_h, report_m = match.groups()
    result = {
        "health_check_minutes": int(minutes),
        "import_time": f"{import_h}:{import_m}",
        "report_weekday": weekday,
        "report_time": f"{report_h}:{report_m}",
    }
    if not 1 <= result["health_check_minutes"] <= 59:
        return None
    return result


def describe_times(times=None):
    """The times in plain words."""
    value = check_times(times)
    return (f"every {value['health_check_minutes']} minutes, daily import at {value['import_time']}, "
            f"weekly report on {value['report_weekday']} at {value['report_time']}")


def parse_time_text(text):
    return datetime.strptime(text, "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=timezone.utc)


def window_text(timestamp):
    return local.time_text(datetime.fromtimestamp(timestamp, tz=timezone.utc))
