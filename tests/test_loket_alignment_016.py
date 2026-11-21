"""Regresi perataan daftar antrean berikutnya pada renderer Loket."""
import pytest
from prompt_toolkit.utils import get_cwidth
from app.ui.loket_workspace import card_lines, info_rows, _card_rows


def fixture(numbers=('011','012','006')):
    return [('class:warning', f'1.  {numbers[0]}  ·  PRIORITAS'),
            ('class:warning', f'2.  {numbers[1]}  ·  PRIORITAS'),
            ('class:number', f'3.  {numbers[2]}  ·  REGULER'),
            ('class:muted', 'Perkiraan · seluruh Loket')]


@pytest.mark.parametrize('width', [26, 30, 35, 44, 54])
@pytest.mark.parametrize('numbers', [('011','012','006'), ('099','1000','006')])
def test_queue_columns(width, numbers):
    lines = fixture(numbers)
    rows = _card_rows('ANTREAN SELANJUTNYA', lines, width)
    texts = [''.join(t for _, t in row) for row in rows]
    assert all(get_cwidth(t) == width for t in texts)
    entries = texts[2:5]
    assert len({t.index(f'{i}.') for i,t in enumerate(entries, 1)}) == 1
    assert len({t.index(n) for t,n in zip(entries,numbers)}) == 1
    assert len({t.index('·') for t in entries}) == 1
    assert len({t.index(c) for t,c in zip(entries,['PRIORITAS','PRIORITAS','REGULER'])}) == 1
    assert rows[2][2][0] == 'class:warning' and rows[4][2][0] == 'class:number'
    assert rows[-2][2][1] == lines[-1][1] or width < 29


@pytest.mark.parametrize('width',[8, 16, 20, 22, 23])
def test_narrow_card_still_wraps(width):
    rows = _card_rows('ANTREAN SELANJUTNYA', fixture(), width)
    assert all(get_cwidth(''.join(t for _,t in row)) == width for row in rows)


@pytest.mark.parametrize('width',[35,72,90])
def test_dashboard_pair_and_single_card(width):
    lines = card_lines('NOMOR AKTIF DI LOKET INI',[('class:number','009')]) + card_lines('ANTREAN SELANJUTNYA',fixture())
    rows = info_rows(lines,width)
    texts = [''.join(t for _,t in row) for row in rows]
    assert all(get_cwidth(t)<=width for t in texts)
    entries = [next(t for t in texts if f'{i}.  ' in t) for i in range(1,4)]
    assert len({t.index(f'{i}.') for i,t in enumerate(entries,1)}) == 1


def test_other_cards_unchanged():
    rows = _card_rows('CARD LAIN',fixture(),44)
    texts = [''.join(t for _,t in row) for row in rows]
    assert texts[4].index('3.') > texts[2].index('1.')
