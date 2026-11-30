"""Shared manual checkout policy. Read server snapshots, never client clock.

An absent/invalid time or pending count is not permission to check out.
The executor retains its separate SQL countdown contract.
"""
from datetime import datetime


def checkout_block(ended, pending):
    """Return a human-readable reason, or None when eligible."""
    if ended is False:
        return 'Check-out belum tersedia: tunggu sampai jam shift berakhir.'
    if ended is not True:
        return 'Check-out belum tersedia: waktu akhir shift belum terverifikasi.'
    if type(pending) is not int or pending < 0:
        return 'Check-out belum tersedia: kewajiban shift belum terverifikasi.'
    if pending > 0:
        return f'Check-out belum tersedia: masih ada kewajiban pelayanan shift ({pending}).'
    return None


def clinical_checkout_block(duty):
    """Clinical snapshots carry timezone-aware server now/effective ends_at."""
    now, end = duty.get('now'), duty.get('ends_at')
    ended = None
    if (isinstance(now, datetime) and isinstance(end, datetime)
            and now.utcoffset() is not None and end.utcoffset() is not None):
        ended = now >= end
    return checkout_block(ended, duty.get('pending'))
