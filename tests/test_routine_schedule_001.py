from datetime import date, datetime, time, timezone
import pytest
from app.services.routine_schedule_service import available_masters, build_routine, preview_calendar
from app.services.scheduling_rules import WIB, SchedulingRuleError
from tools.preview_routine_schedule_001 import demo_masters, select_routine, parse_ids


def test_active_master_only():
    # REV006 permits local windows shorter than 24h, not overnight or 24h.
    masters=demo_masters()+[dict(id=4,name='Panjang',start_time=time(0),end_time=time(23,59),is_active=True),dict(id=5,name='Nonaktif',start_time=time(7),end_time=time(8),is_active=False),dict(id=6,name='Lintas hari',start_time=time(22),end_time=time(6),is_active=True),dict(id=7,name='Sehari penuh',start_time=time(0),end_time='24:00',is_active=True)]
    assert [x['id'] for x in available_masters(masters)]==[4,1,2,3]


def test_days_and_sort():
    result=build_routine({1:[2,1],6:[1]},demo_masters())
    assert [(x.weekday,x.shift_id) for x in result]==[(1,1),(1,2),(6,1)]


@pytest.mark.parametrize('selection',[{}, {1:[]},{0:[1]},{8:[1]},{True:[1]},{1:[True]},{1:[999]},{1:[1,1]}])
def test_invalid_selection(selection):
    with pytest.raises(SchedulingRuleError): build_routine(selection,demo_masters())


@pytest.mark.parametrize('start',[time(11,59),time(12),time(12,29)])
def test_overlap_and_gap(start):
    m=demo_masters();m[1]['start_time']=start
    with pytest.raises(SchedulingRuleError): build_routine({1:[1,2]},m)


def test_gap_only_same_day():
    m=demo_masters();m[1]['start_time']=time(12)
    assert len(build_routine({1:[1],2:[2]},m))==2


def test_all_three_exact_gap():
    assert len(build_routine({1:[1,2,3]},demo_masters()))==3


def test_master_duplicate():
    with pytest.raises(SchedulingRuleError): available_masters(demo_masters()+demo_masters())


def test_preview_boundary():
    routine=build_routine({4:[1,3]},demo_masters())
    now=datetime(2026,11,26,4,tzinfo=WIB)
    rows=preview_calendar(date(2026,11,26),routine,now=now)
    assert [r.state for r in rows]==['CALON_WAKTU','CALON_WAKTU']
    later=datetime(2026,11,26,4,1,tzinfo=WIB)
    assert [r.state for r in preview_calendar(date(2026,11,26),routine,now=later)]==['LEWAT_H3','CALON_WAKTU']


def test_past_and_next_week():
    routine=build_routine({1:[1]},demo_masters())
    now=datetime(2026,11,25,20,tzinfo=WIB)
    assert preview_calendar(date(2026,11,26),routine,now=now)[0].state=='LEWAT_TANGGAL'
    row=preview_calendar(date(2026,12,1),routine,now=now)[0]
    assert (row.day,row.state)==(date(2026,11,30),'CALON_WAKTU')


def test_naive_now_refused():
    with pytest.raises(SchedulingRuleError): preview_calendar(date(2026,11,26),(),now=datetime(2026,11,25))


def test_wib_conversion():
    rows=preview_calendar(date(2026,11,26),build_routine({4:[1]},demo_masters()),now=datetime(2026,11,25,16,tzinfo=timezone.utc))
    assert rows[0].state=='CALON_WAKTU'


def test_cli_adjust_saturday_and_clear_day():
    answers=iter(['1,2,3,4,5','1,2','6','1','5','',''])
    result=select_routine(demo_masters(),ask=lambda _:next(answers),show=lambda _:None)
    assert len(result)==9
    assert [(r.weekday,r.shift_id) for r in result if r.weekday>=5]==[(6,1)]


def test_cli_invalid_adjustment_preserves_previous():
    answers=iter(['1','1','1','999',''])
    result=select_routine(demo_masters(),ask=lambda _:next(answers),show=lambda _:None)
    assert [(r.weekday,r.shift_id) for r in result]==[(1,1)]


def test_parse_ids():
    assert parse_ids(' 1, 3 ')==(1,3)
    assert parse_ids('')==()
