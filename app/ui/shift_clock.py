"""Minute-precision shift form input; 24:00 is end-only."""
from ..services.scheduling_rules import parse_shift_clock, format_shift_clock, SchedulingRuleError


def parse_form_clock(value: str, *, end: bool = False):
    if not isinstance(value, str):
        raise SchedulingRuleError('Gunakan format HH:MM.')
    value = value.strip()
    parsed = parse_shift_clock(value, end=end)
    if format_shift_clock(parsed,end=end) != value:
        raise SchedulingRuleError('Gunakan format HH:MM.')
    return parsed
