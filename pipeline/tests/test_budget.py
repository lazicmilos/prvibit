"""Mesečni budžet LLM-a (NFR-C-001): granica meseca i granica limita.

Nastalo iz mutacionog testiranja: test_llm.py je proveravao budžet samo sa pokretanjem u istom
trenutku kao `now`, pa su preživeli mutanti koji brišu `day=1` (budžet bi se resetovao svaki
dan) ili pomeraju početak meseca za sat, minut, sekundu ili mikrosekundu.
Tehnike: BVA (trotačkasto oko početka meseca i oko praga LIMIT − RESERVE), EP (prošli mesec,
tekući mesec).
"""

from datetime import UTC, datetime, timedelta
from decimal import Decimal

import pytest

from aitracker.budget import LIMIT_USD, RESERVE_USD, Budget, BudgetExceeded
from aitracker.db import Conn

pytestmark = pytest.mark.db

# Sat, minut, sekund i mikrosekund nisu nula: inače je `replace(minute=0, …)` prazna operacija
# i njeno brisanje nijedan test ne vidi (drugi krug mutmut-a).
NOW = datetime(2026, 11, 15, 5, 17, 42, 123456, tzinfo=UTC)
MONTH_START = datetime(2026, 11, 1, tzinfo=UTC)
TICK = timedelta(microseconds=1)
THRESHOLD = LIMIT_USD - RESERVE_USD


def _run(conn: Conn, started_at: datetime, cost: Decimal = Decimal("0")) -> int:
    row = conn.execute("INSERT INTO runs (started_at, cost_usd) VALUES (%s, %s) RETURNING id",
                       (started_at, cost)).fetchone()
    assert row is not None
    return int(row[0])


def _budget(conn: Conn) -> Budget:
    return Budget(conn, _run(conn, NOW), NOW)


@pytest.mark.parametrize("started_at, counted", [
    pytest.param(MONTH_START - TICK, False, id="BVA-mikrosekund-pre-pocetka-meseca"),
    pytest.param(MONTH_START, True, id="BVA-tacno-pocetak-meseca"),
    pytest.param(MONTH_START + TICK, True, id="BVA-mikrosekund-posle-pocetka"),
    pytest.param(NOW - timedelta(days=1), True, id="EP-ranije-u-tekucem-mesecu"),
])
def test_spent_broji_samo_pokretanja_od_pocetka_meseca_po_utc(
    conn: Conn, started_at: datetime, counted: bool
) -> None:
    budget = _budget(conn)
    _run(conn, started_at, Decimal("1.25"))

    spent = budget.spent()

    assert spent == (Decimal("1.25") if counted else Decimal("0"))


def test_spent_bez_pokretanja_sa_troskom_vraca_nulu_kao_decimal(conn: Conn) -> None:
    spent = _budget(conn).spent()

    assert spent == Decimal("0")
    assert isinstance(spent, Decimal)


@pytest.mark.parametrize("cost", [
    pytest.param(THRESHOLD - Decimal("0.00000001"), id="BVA-tik-ispod-praga"),
    pytest.param(Decimal("0"), id="EP-nista-potroseno"),
])
def test_check_ispod_praga_dozvoljava_poziv(conn: Conn, cost: Decimal) -> None:
    budget = _budget(conn)
    _run(conn, NOW, cost)

    budget.check()  # ne baca izuzetak


@pytest.mark.parametrize("cost", [
    pytest.param(THRESHOLD, id="BVA-tacno-prag"),
    pytest.param(LIMIT_USD + 1, id="EP-preko-limita"),
])
def test_check_na_ili_iznad_praga_baca_budget_exceeded(conn: Conn, cost: Decimal) -> None:
    budget = _budget(conn)
    _run(conn, NOW, cost)

    with pytest.raises(BudgetExceeded, match=f"potrošeno {cost} od {LIMIT_USD} USD"):
        budget.check()


def test_charge_dodaje_trosak_i_broji_poziv_samo_tekucem_pokretanju(conn: Conn) -> None:
    other = _run(conn, NOW)
    budget = _budget(conn)

    budget.charge(Decimal("0.01"))
    budget.charge(Decimal("0.02"))

    assert budget.calls() == 2
    assert budget.spent() == Decimal("0.03")
    assert Budget(conn, other, NOW).calls() == 0
