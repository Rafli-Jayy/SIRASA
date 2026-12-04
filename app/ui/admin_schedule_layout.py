"""Opt-in presentation rules for Admin scheduling. No business decisions here."""
from ..services.scheduling_rules import format_shift_clock
import re

CONTENT_WIDTH = 84


def schedule_page(title, **kwargs):
    """Reuse the existing Page and renderer with a consistent scheduling layout."""
    from .admin_workspace import Page
    kwargs.setdefault("compact", True)
    return Page(title, schedule_compact=True, **kwargs)


def menu_label(key, title, count):
    """A single owner of numbering; checkboxes and navigation are not actions."""
    title = re.sub(r'^\d{2}\s+', '', title)
    if title.startswith(('[ ] ', '[x] ', '[X] ')):
        return '', title, count
    if key in ('back', 'logout', 'prev', 'next') or (
            isinstance(key, tuple) and key and key[0] == 'page'):
        return '     ', title, count
    count += 1
    return f'{count:02d}   ', title, count


WEEK_COLUMNS = [
    ('day', 'Hari', 8, 6, False),
    ('date', 'Tanggal', 8, 5, False),
    ('shifts', 'Shift pelayanan', 22, 10, False),
    ('status', 'Status', 24, 12, False),
]
DAY_COLUMNS = [
    ('shift', 'Shift', 20, 8, False),
    ('hours', 'Jam pelayanan', 13, 11, False),
    ('loket', 'Loket', 5, 5, False),
    ('poli', 'Poli', 4, 4, False),
    ('dokter', 'Dokter', 6, 6, False),
    ('status', 'Status', 16, 9, False),
]


def schedule_table_widths(spec, width, digits):
    """Expand the last column to the same content boundary as the menu."""
    if not spec:
        return spec
    free = width - (sum(n for _, _, n in spec) + 3 * len(spec) + 4 + digits)
    key, label, size = spec[-1]
    return [*spec[:-1], (key, label, size + max(0, free))]


def schedule_status_style(value):
    """Only explicit display statuses, never names or arbitrary text."""
    if value == 'Hari libur':return 'class:warning'
    if value == 'Terjadwal':
        return 'class:success'
    if value in ('Belum terjadwal', 'Perlu pemeriksaan jadwal', 'Belum ada petugas', 'Belum lengkap'):
        return 'class:warning'
    if value.startswith('Lewat') or value in ('Ditutup', 'Shift ditutup', 'Riwayat penugasan', 'Riwayat / belum ada petugas'):
        return 'class:muted'
    return ''


def week_table(report, day_status, days):
    rows = {}
    scheduled = total = missing = 0
    for i, day in enumerate(report.days, 1):
        active = [s for s in report.on(day) if s.status != 'DITUTUP' and s.active]
        status = day_status(report, day)
        scheduled += bool(active)
        total += len(active)
        missing += status == 'Belum terjadwal'
        if active and status != 'Hari libur':
            if day < report.observed_at.date():
                status = 'Lewat · terjadwal'
            elif all(s.is_complete for s in active):
                status = 'Terjadwal'
            else:
                status = 'Belum lengkap'
        rows[day] = (i, dict(day=days[day.weekday()], date=day.strftime('%d/%m'),
                            shifts=', '.join(s.name for s in active) or '—', status=status))
    return rows, [('Hari terjadwal', scheduled, 'class:number'),
                  ('Shift terjadwal', total, 'class:number'),
                  ('Belum terjadwal', missing, 'class:warning' if missing else 'class:muted')]


def day_table(shifts):
    rows = {}
    totals = [0, 0, 0]
    opened = 0
    for i, shift in enumerate(shifts, 1):
        counts = shift.counts
        if shift.status != 'DITUTUP' and shift.active:
            opened += 1
            totals = [a + b for a, b in zip(totals, counts)]
        rows[('shift', shift.shift_id)] = (i, dict(
            shift=shift.label, hours=f'{shift.start:%H:%M}–{format_shift_clock(shift.end, end=True)}',
            loket=str(counts[0]), poli=str(counts[1]), dokter=str(counts[2]),
            status=shift.display_status))
    # Counts are assignments, not distinct physical facilities.
    metrics = [('Shift terjadwal', opened, 'class:number'),
               ('Loket (tugas)', totals[0], 'class:number'),
               ('Poli (tugas)', totals[1], 'class:number'),
               ('Dokter (tugas)', totals[2], 'class:number')]
    return rows, metrics


def schedule_metric_card(title, metrics, notes, width, *, accent='class:rule'):
    """Compact metric cells, values above labels; wrap instead of clipping."""
    from prompt_toolkit.utils import get_cwidth
    from textwrap import wrap

    inner = max(2, width - 2)

    def split(value, size):
        result = []
        for line in wrap(str(value), max(1, size)) or ['']:
            # textwrap counts characters; terminals count display cells.
            part = ''
            for ch in line:
                if part and get_cwidth(part + ch) > size:
                    result.append(part)
                    part = ''
                part += ch
            if part or not line:
                result.append(part)
        return result

    def center(value, size):
        spare = max(0, size - get_cwidth(value))
        return ' ' * (spare // 2) + value + ' ' * (spare - spare // 2)

    def full(value, tone='class:muted'):
        return [(accent, '│'), (tone, center(value, inner)), (accent, '│')]

    rows = [[(accent, '┌' + '─' * inner + '┐')]]
    rows.extend(full(line) for line in split(title, inner))
    columns = min(len(metrics) or 1, max(1, (inner + 1) // 17))
    for i in range(0, len(metrics), columns):
        group = metrics[i:i + columns]
        base, extra = divmod(inner - len(group) + 1, len(group))
        sizes = [base + (j < extra) for j in range(len(group))]
        rows.append([(accent, '├' + '┬'.join('─' * n for n in sizes) + '┤')])
        cells = []
        for (label, value, tone), size in zip(group, sizes):
            cells.append([(tone, line) for line in split(value, size)] +
                         [('class:muted', line) for line in split(label, size)])
        for j in range(max(map(len, cells))):
            row = [(accent, '│')]
            for cell, size in zip(cells, sizes):
                tone, line = cell[j] if j < len(cell) else ('', '')
                row.extend([(tone, center(line, size)), (accent, '│')])
            rows.append(row)
        # close internal dividers before subsequent group/title notes
        rows.append([(accent, '├' + '┴'.join('─' * n for n in sizes) + '┤')])
    for note in notes:
        rows.extend(full(line) for line in split(note, inner))
    if rows[-1][0][1].startswith('├') and not notes:
        rows[-1] = [(accent, '└' + rows[-1][0][1][1:-1] + '┘')]
    else:
        rows.append([(accent, '└' + '─' * inner + '┘')])
    return rows
