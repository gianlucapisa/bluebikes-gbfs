"""Day calendar: holidays, school flag, tuning and test days (PLAN.md Section 5, D2, D10, D21).

Holidays = US federal holidays + Patriots' Day (Massachusetts, 3rd Monday of April, Marathon day)
+ the day after Thanksgiving. They are removed from the forecast data and never used as
tuning/test days (D10).

Note: build_daily.py's `is_holiday` column uses federal holidays only. Model code should use
`is_holiday()` / `day_table()` from here instead.

Usage (from the repo root):  python -m model.calendar     # prints the checks
"""
from datetime import date, timedelta

import pandas as pd
from pandas.tseries.holiday import USFederalHolidayCalendar

from model import config


def _patriots_day(year: int) -> date:
    """Third Monday of April."""
    d = date(year, 4, 1)
    first_monday = d + timedelta(days=(0 - d.weekday()) % 7)
    return first_monday + timedelta(weeks=2)


def holidays(start: date, end: date) -> set[date]:
    """All holidays between start and end, inclusive."""
    fed = {ts.date() for ts in USFederalHolidayCalendar().holidays(start, end)}
    extra = {_patriots_day(y) for y in range(start.year, end.year + 1)}
    extra |= set(config.EXTRA_HOLIDAYS)
    return {d for d in fed | extra if start <= d <= end}


_HOLIDAYS = holidays(date(2025, 1, 1), date(2027, 12, 31))


def is_holiday(d: date) -> bool:
    return d in _HOLIDAYS


def is_weekday(d: date) -> bool:
    return d.weekday() < 5


def is_model_day(d: date) -> bool:
    """A day the model covers: a weekday that is not a holiday (D2, D10)."""
    return is_weekday(d) and not is_holiday(d)


def school_flag(d: date) -> int:
    """1 on weekdays inside a school term, else 0 (D21)."""
    if not is_weekday(d):
        return 0
    return int(any(a <= d <= b for a, b in config.SCHOOL_TERMS))


def day_table(start: date, end: date) -> pd.DataFrame:
    """One row per calendar day: dow, weekend/holiday flags, school flag, model day, role."""
    tuning, test = set(config.TUNING_DAYS), set(config.TEST_DAYS)
    rows = []
    d = start
    while d <= end:
        rows.append({
            "date": d,
            "dow": d.weekday(),                      # 0 = Monday
            "is_weekend": not is_weekday(d),
            "is_holiday": is_holiday(d),
            "school": school_flag(d),
            "is_model_day": is_model_day(d),
            "role": "tuning" if d in tuning else "test" if d in test else "",
        })
        d += timedelta(days=1)
    return pd.DataFrame(rows)


def check_eval_days() -> None:
    """Fail loudly if a tuning/test day is a weekend or a holiday, or the two lists overlap."""
    for name, days in [("tuning", config.TUNING_DAYS), ("test", config.TEST_DAYS)]:
        bad = [d for d in days if not is_model_day(d)]
        assert not bad, f"{name} days that are weekends/holidays: {bad}"
    overlap = set(config.TUNING_DAYS) & set(config.TEST_DAYS)
    assert not overlap, f"days in both tuning and test: {overlap}"


if __name__ == "__main__":
    check_eval_days()
    t = day_table(date(2025, 11, 1), date(2026, 12, 31))
    print("Holidays Nov 2025 -> Dec 2026:")
    for d in sorted(t.loc[t.is_holiday, "date"]):
        print(f"  {d} {d:%a}")
    hist = t[(t.date <= date(2026, 10, 31))]
    print(f"\nModel days in the trip period (Nov 2025 -> Oct 2026): {hist.is_model_day.sum()}"
          f" ({(hist.is_model_day & (hist.school == 1)).sum()} with school = 1)")
    print("\nTuning:", ", ".join(f"{d:%a %b %d}" for d in config.TUNING_DAYS))
    print("Test:  ", ", ".join(f"{d:%a %b %d}" for d in config.TEST_DAYS))
    print(f"\nOK: {len(config.TUNING_DAYS)} tuning + {len(config.TEST_DAYS)} test days, all non-holiday weekdays.")
