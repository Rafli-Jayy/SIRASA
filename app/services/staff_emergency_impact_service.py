"""01F3B1: pemeriksaan dampak read-only, bukan otorisasi penggantian."""
from dataclasses import dataclass
from datetime import datetime
from ..repositories import staff_emergency_impact_repo as repo
from ..repositories import scheduling_inputs_repo as inputs
from ..repositories import scheduling_generator_repo as gen
from ..utils.permissions import require_role
from . import staff_availability_service as leave
from .scheduling_rules import WIB, ShiftWindow


@dataclass(frozen=True)
class Impact:
    assignment_id: int
    staff_name: str
    role: str
    location: str
    shift_name: str
    starts_at: datetime
    ends_at: datetime
    observed_at: datetime
    assignment_status: str
    staff_active: bool
    attendance_status: str
    availability: str | None
    phase: str
    counter_active: int
    exam_active: int
    own_calls: int
    facility_claims: int
    clinic_visits: int
    sessions: int

    @property
    def decision(self):
        if self.counter_active or self.exam_active or self.own_calls:
            return 'TUGAS PASIEN AKTIF'
        if self.facility_claims or self.clinic_visits:
            return 'BEBAN FASILITAS BELUM SELESAI'
        if self.attendance_status == 'CHECK-IN TERBUKA':
            return 'KEHADIRAN MASIH TERBUKA'
        if self.sessions:
            return 'SESI POLI SUDAH TERBENTUK'
        return 'PERLU REVIEW MANUAL'


def _build(row, counts, now):
    window = ShiftWindow(row['work_date'], row['start_time'], row['end_time'])
    start, end = window.starts_at, window.ends_at
    phase = ('SEBELUM SHIFT' if now < start else
             'SHIFT BERLANGSUNG' if now < end else 'SHIFT BERAKHIR')
    attendance = ('BELUM CHECK-IN' if row['attendance_id'] is None else
                  'CHECK-IN TERBUKA' if row['checked_out_at'] is None else 'SUDAH CHECK-OUT')
    return Impact(row['id'], row['full_name'], row['duty_type'], row['location'],
                  row['shift_name'], start, end, now, row['status'], row['staff_active'],
                  attendance, row['availability'], phase,
                  *(int(counts[key]) for key in ('counter_active','exam_active','own_calls',
                                                'facility_claims','clinic_visits','sessions')))


def options(session):
    require_role(session, 'ADMIN')
    with leave._connect() as conn:
        inputs.begin_read_only(conn)
        leave._authorize(conn, session)
        now = gen.database_now(conn).astimezone(WIB)
        return tuple((r['id'], f"#{r['id']} · {r['full_name']} · {r['work_date']} · {r['duty_type']}")
                     for r in repo.duties(conn, now.replace(tzinfo=None)))


def inspect(session, assignment_id):
    require_role(session, 'ADMIN')
    if type(assignment_id) is not int or assignment_id <= 0:
        raise leave.AvailabilityError('Pilih penugasan yang valid.')
    with leave._connect() as conn:
        inputs.begin_read_only(conn)
        leave._authorize(conn, session)
        now = gen.database_now(conn).astimezone(WIB)
        row = next((r for r in repo.duties(conn, now.replace(tzinfo=None))
                    if r['id'] == assignment_id), None)
        if row is None:
            raise leave.AvailabilityError('Penugasan tidak lagi tersedia untuk pemeriksaan; ulangi daftar.')
        return _build(row, repo.obligations(conn, row), now)
