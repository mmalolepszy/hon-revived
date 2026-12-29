"""Washing machine (WM) helpers, also used by washer-dryers (WD)."""

from collections import Counter

from pyhon.appliance import HonAppliance
from pyhon.parameter.base import HonParameter


def detergent_dose_percent(setting: HonParameter | None) -> int | None:
    """Detergent dose of the selected program, in % of the maximum dose.

    Programs set a level from 0 to 4. The hOn app shows it as quarters of the
    maximum dose recommended by the detergent maker (level 3 is 3/4); 0 means
    no detergent (rinse, refresh). None when the program has no dose.
    """
    if setting is None or type(setting) is HonParameter:
        return None
    try:
        level = int(float(setting.value))
    except (TypeError, ValueError):
        return None
    return level * 25 if 0 <= level <= 4 else None


def _program_use_counts(device: HonAppliance) -> Counter[str]:
    counts: Counter[str] = Counter()
    for row in device.get("statistics.mostUsedPrograms") or ():
        if not isinstance(row, dict):
            continue
        name, count = row.get("programName"), row.get("count")
        if not isinstance(name, str) or type(count) is not int:
            continue
        name = name.lower().removeprefix("programs.wm_wd.").removeprefix("programs.wd.")
        if name and name != "undefined" and count > 0:
            counts[name] += count
    return counts


def most_used_program(device: HonAppliance) -> str | None:
    counts = _program_use_counts(device)
    return max(counts, key=counts.__getitem__, default=None)


def program_usage_attributes(
    device: HonAppliance,
) -> dict[str, list[dict[str, str | int]]]:
    return {
        "ranking": [
            {"program": name, "count": count}
            for name, count in _program_use_counts(device).most_common(5)
        ]
    }
