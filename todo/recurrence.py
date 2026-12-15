import re
from datetime import date, timedelta


def parse_pattern(pattern: str) -> timedelta:
    """Return the period length as a timedelta."""
    if pattern == "daily":
        return timedelta(days=1)
    if pattern == "weekly":
        return timedelta(weeks=1)
    m = re.fullmatch(r"(\d+)d", pattern)
    if m:
        return timedelta(days=int(m.group(1)))
    raise ValueError(f"Unknown recurrence pattern: {pattern!r}. Use 'daily', 'weekly', or '<N>d'.")


def next_period(period_start: date, period_end: date, pattern: str) -> tuple[date, date]:
    """Return (new_period_start, new_period_end) for the period immediately after the given one."""
    delta = parse_pattern(pattern)
    new_start = period_end + timedelta(days=1)
    new_end = new_start + delta - timedelta(days=1)
    return new_start, new_end


def advance_to_current(period_end: date, pattern: str, today: date) -> tuple[date, date]:
    """
    Given an overdue period_end, fast-forward past all missed periods
    to the first period that covers today or is in the future.
    """
    delta = parse_pattern(pattern)
    overdue_days = (today - period_end).days
    if overdue_days <= 0:
        raise ValueError("Period is not overdue")
    periods_missed = overdue_days // delta.days
    new_start = period_end + timedelta(days=1) + timedelta(days=periods_missed * delta.days)
    new_end = new_start + delta - timedelta(days=1)
    # Guard: ensure new_end >= today
    while new_end < today:
        new_start += delta
        new_end += delta
    return new_start, new_end


def pattern_to_rrule(pattern: str) -> str:
    """Convert a recurrence pattern string to a Google Calendar RRULE."""
    if pattern == "daily":
        return "RRULE:FREQ=DAILY"
    if pattern == "weekly":
        return "RRULE:FREQ=WEEKLY"
    m = re.fullmatch(r"(\d+)d", pattern)
    if m:
        return f"RRULE:FREQ=DAILY;INTERVAL={m.group(1)}"
    raise ValueError(f"Cannot map pattern {pattern!r} to RRULE")
