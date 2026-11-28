import random
from datetime import UTC, datetime, timedelta

import pytest
from cluster_eval import Counts, count, end_to_end, suggest
from make_cluster_pairs import BINS, stratify
from test_cluster import _doc, vec

from aitracker.db import Conn


def test_count_i_metrike() -> None:
    c = count([(True, True), (True, False), (False, True), (False, False)])
    assert c == Counts(tp=1, fp=1, fn=1)
    assert (c.precision, c.recall) == (0.5, 0.5)
    assert Counts().precision is None


def test_suggest_bira_najveci_odziv_uz_preciznost_od_90() -> None:
    labels = [True, True, True, False, False]
    sims = [0.95, 0.92, 0.86, 0.88, 0.80]
    # 0,86: P = 3/4; od 0,89 naviše: P = 1, R = 2/3; najniži takav prag je 0,89.
    assert suggest(labels, sims) == 0.89
    assert suggest([False, False], [0.99, 0.98]) is None


def test_stratify_uzima_iz_svih_slojeva_i_dopunjuje_manjak() -> None:
    rng = random.Random(1)
    pairs = [(i, i + 1, 0.76 + 0.002 * i) for i in range(120)]  # 0,76 … 0,998
    picked = stratify(pairs, 30, rng)
    assert len(picked) == len(set(picked)) == 30
    for lo, hi in BINS:
        assert any(lo <= p[2] < hi for p in picked)
    assert len(stratify(pairs[:10], 30, rng)) == 10  # manje parova nego što se traži


@pytest.mark.db
def test_end_to_end_meri_stvarno_grupisanje_i_ponistava_izmene(conn: Conn) -> None:
    t0 = datetime(2026, 11, 20, tzinfo=UTC)
    a = _doc(conn, 1, vec(1, 0.1), t0)
    b = _doc(conn, 2, vec(1, 0.2), t0 + timedelta(hours=1))
    c = _doc(conn, 3, vec(0, 1), t0 + timedelta(hours=2))
    counts = end_to_end(conn, [(a, b, True), (a, c, False), (b, c, True)], 0.9)
    assert counts == Counts(tp=1, fp=0, fn=1)
    assert conn.execute("SELECT count(*) FROM events").fetchone() == (0,)
