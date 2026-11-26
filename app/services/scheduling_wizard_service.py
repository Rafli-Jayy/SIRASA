"""UI-SCHED-WIZARD-001: one future day, existing master; additive only.
Preview in memory; configuration and assignment writes share one transaction.
"""
from dataclasses import dataclass
from datetime import date, datetime, time, timedelta
from ..repositories import scheduling_inputs_repo as inp
from ..repositories import holiday_repo
from ..repositories import scheduling_management_repo as cfg
from ..repositories import scheduling_generator_repo as gen
from ..repositories import scheduling_wizard_repo as repo
from ..utils.permissions import require_role, AccessDenied
from . import scheduling_management_service as management
from . import scheduling_publication_service as pub
from .scheduling_generator_service import SchedulePreview, build_schedule_preview, read_neighbor_context, _doctor_mapping
from .scheduling_inputs_service import build_week_inputs, read_week
from .scheduling_rules import WIB, ShiftWindow, validate_normal_change, week_bounds

FIELDS = {'LOKET': 'counter_id', 'POLI': 'clinic_id', 'DOKTER': 'room_id'}


class WizardError(ValueError):
    pass


@dataclass(frozen=True, order=True)
class Facility:
    role: str
    location_id: int
    needed: int = 1


@dataclass(frozen=True)
class WizardPreview:
    day: date
    shift_id: int
    selected: tuple[Facility, ...]
    new_patterns: tuple[tuple, ...]
    plan: SchedulePreview
    blockers: tuple[str, ...]
    metadata: tuple


def normalize(selected):
    selected = tuple(selected)
    if not selected:
        raise WizardError('Pilih minimal satu fasilitas.')
    for f in selected:
        if (not isinstance(f, Facility) or f.role not in FIELDS or type(f.location_id) is not int
            or f.location_id <= 0 or type(f.needed) is not int or not 1 <= f.needed <= (3 if f.role == 'POLI' else 1)):
            raise WizardError('Fasilitas atau jumlah petugas tidak valid.')
    if len({(f.role, f.location_id) for f in selected}) != len(selected):
        raise WizardError('Fasilitas dipilih lebih dari sekali.')
    return tuple(sorted(selected))


def _prepare(conn, session, day, shift_id, selected):
    require_role(session, 'ADMIN')
    if inp.account_status(conn, session.user_id) != ('ADMIN', True):
        raise AccessDenied('Akun Admin tidak aktif atau role berubah.')
    selected = normalize(selected)
    if type(shift_id) is not int or shift_id <= 0:
        raise WizardError('ID shift tidak valid.')
    begin, end = week_bounds(day)
    holidays = holiday_repo.dates(conn,begin,end)
    if day in holidays:raise WizardError("Tanggal merupakan hari libur.")
    now = gen.database_now(conn).astimezone(WIB)
    if day <= now.date():
        raise WizardError('Wizard ini hanya untuk tanggal mendatang, bukan hari ini atau lampau.')
    shifts = inp.shifts(conn)
    locations = inp.locations(conn)
    shift = management._shift(shifts, shift_id)
    window = ShiftWindow(day, shift['start_time'], shift['end_time'])
    validate_normal_change(now, new=window)
    periods_meta, daily = repo.metadata(conn, begin, day)
    if periods_meta and (len(periods_meta) != 1 or periods_meta[0]['status'] != 'DRAFT'):
        raise WizardError('Periode sudah terbit atau tidak konsisten; gunakan pengelolaan jadwal.')
    if periods_meta or daily:
        same = [r for r in daily if r['shift_id'] == shift_id]
        if (not periods_meta or len(same) != 1 or same[0]['period_id'] != periods_meta[0]['id']
            or same[0]['status'] != 'TERBUKA' or same[0]['shift_index'] is not None
            or (same[0]['start_time'], same[0]['end_time']) != (window.start_time, window.end_time)):
            raise WizardError('Metadata draft tidak cocok; tinjau rekonsiliasi sebelum menambah jadwal.')
        # A separate draft shift could conflict even without legacy demand.
        from .scheduling_rules import validate_shift_gap
        for r in daily:
            if r['shift_id'] != shift_id and r['status'] == 'TERBUKA':
                validate_shift_gap(window, ShiftWindow(day,r['start_time'],r['end_time']))
    metadata = tuple(tuple(tuple(sorted(r.items())) for r in rows) for rows in (periods_meta,daily))
    weekly = inp.weekly_demands(conn, begin, end)
    overrides = inp.day_overrides(conn, begin, end)
    staff = inp.active_staff(conn)
    periods = inp.unavailability(conn, datetime.combine(begin,time.min), datetime.combine(end+timedelta(days=1),time.min))
    def build(rows):
        return build_week_inputs(day,weekly=rows,overrides=overrides,shifts=shifts,locations=locations,staff=staff,periods=periods,holidays=holidays)
    before = build(weekly)
    existing = {(s.duty_type,s.location_id):s for s in before.slots if s.day==day and s.shift_id==shift_id}
    new = []
    for f in selected:
        prior = existing.get((f.role,f.location_id))
        if prior is not None:
            if prior.needed != f.needed:
                raise WizardError(f'{prior.location_name}: kebutuhan sudah {prior.needed}; wizard tidak mengubah pola lama.')
            continue
        row = dict(id=-len(new)-1,weekday=day.isoweekday(),duty_type=f.role,shift_id=shift_id,
                   needed=f.needed,valid_from=day,valid_until=day,
                   **{k:f.location_id if k==FIELDS[f.role] else None for k in FIELDS.values()})
        management._validate_row(row,{'shifts':shifts,'locations':locations},now)
        new.append(row)
    if new and cfg.has_dependencies(conn,shift_id,day,day):
        raise WizardError('Ada penugasan/override di shift ini; penambahan kebutuhan harus ditinjau lewat pengelolaan jadwal.')
    inputs = build([*weekly,*new])
    duties, windows = read_neighbor_context(conn, begin, end)
    mapping = _doctor_mapping(conn,inputs)
    plan = build_schedule_preview(inputs,now=now,existing=duties,stored_windows=windows,doctor_room_eligibility=mapping)
    blockers = list(pub.publication_blockers(plan))
    for p in plan.slots:
        target = p.slot.day == day and p.slot.shift_id == shift_id
        if p.state=='USULAN' and not target:
            blockers.append('Ada usulan di tanggal/shift lain; wizard tidak menerbitkannya diam-diam. Gunakan preview mingguan.')
        if target and p.state not in ('USULAN','TERPENUHI_EXISTING','TUTUP'):
            blockers.append(f'{p.slot.location_name}: {p.state}; kebutuhan target belum terpenuhi.')
    return WizardPreview(day,shift_id,selected,tuple(tuple(sorted(r.items())) for r in new),plan,tuple(dict.fromkeys(blockers)),metadata), mapping


def configured_slots(session, day, shift_id):
    """Effective existing needs, including overrides; no write."""
    return tuple(s for s in read_week(session,day).slots if s.day==day and s.shift_id==shift_id)

def preview(session, day, shift_id, selected):
    require_role(session,'ADMIN')
    with management._connect() as conn:
        inp.begin_read_only(conn)
        return _prepare(conn,session,day,shift_id,selected)[0]


def publish(session, expected, *, confirmed=False):
    require_role(session,'ADMIN')
    if confirmed is not True or not isinstance(expected,WizardPreview):
        raise WizardError('Preview dan konfirmasi Admin diperlukan.')
    if expected.blockers:
        raise WizardError(expected.blockers[0])
    with management._connect() as conn:
        repo.lock_wizard(conn)
        actual,mapping = _prepare(conn,session,expected.day,expected.shift_id,expected.selected)
        if actual != expected or actual.blockers:
            raise WizardError('Data berubah atau tidak lagi memenuhi aturan. Buat preview baru.')
        for pairs in actual.new_patterns:
            row = dict(pairs)
            pid = cfg.insert_pattern(conn,row,session.user_id)
            cfg.audit(conn,session.user_id,'CREATE','operational_weekly_demands',pid,'WIZARD-001: kebutuhan satu hari disetujui Admin')
        # Synthetic IDs used only for comparing preview; assignment writer uses
        # actual master/location/employee IDs, never DemandSlot.source_id.
        return pub._write_validated_preview(conn,session,actual.plan,mapping)
