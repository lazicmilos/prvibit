"""Skor događaja i izbor dnevnog feeda (SPEC 10.3)."""

import math
from collections import Counter
from datetime import date, datetime, timedelta

from aitracker.config import FeedConfig
from aitracker.db import Conn

# Posle 7 · tau faktor starosti je exp(−7) ≈ 0,0009: za `min_score` 0,3 osnova skora bi morala
# biti ≥ ~330. Stariji neobjavljeni događaji dobijaju 0 jednom, umesto da se svaki run računaju
# ponovo (gomilaju se zauvek, jer većina nikad ne uđe u feed).
HORIZON_TAUS = 7
# Ključ za pg_advisory_xact_lock: dva pokretanja nad istom bazom ne biraju feed istovremeno.
FEED_LOCK = 0x5EED


def score(n_sources: int, mean_weight: float, hn_points_max: int, age_hours: float,
          tau_hours: float) -> float:
    """n_sources × mean_weight × (1 + log10(1 + hn_points_max)) × exp(−age_hours / tau_hours)."""
    return (n_sources * mean_weight * (1 + math.log10(1 + hn_points_max))
            * math.exp(-max(age_hours, 0) / tau_hours))


def score_events(conn: Conn, params: FeedConfig, now: datetime) -> int:
    """Računa `events.score` za neobjavljene događaje u horizontu; vraća broj izračunatih.

    Objavljen događaj zadržava skor iz dana objave (arhiva pokazuje ono što je izabrano).
    Neobjavljen događaj stariji od `HORIZON_TAUS · tau` dobija 0.
    """
    horizon = now - timedelta(hours=HORIZON_TAUS * params.tau_hours)
    # Jedan red po (događaj, izvor): `n_sources` broji izvore, ne dokumente, a prosek težine je
    # prosek izvora (SPEC 10.3). LEFT JOIN: događaj bez dokumenata dobija skor 0, umesto da
    # zadrži skor iz ranijeg dana koji više ne opada.
    rows = conn.execute(
        """
        SELECT e.id, count(x.source_id), coalesce(avg(x.weight), 0), coalesce(max(x.hn), 0),
               extract(epoch FROM %s - e.first_seen) / 3600
        FROM events e
        LEFT JOIN (SELECT ed.event_id, d.source_id, s.weight, max(d.hn_points) AS hn
              FROM event_documents ed
              JOIN documents d ON d.id = ed.document_id
              JOIN sources s ON s.id = d.source_id
              GROUP BY ed.event_id, d.source_id, s.weight) x ON x.event_id = e.id
        WHERE e.feed_date IS NULL AND e.first_seen >= %s
        GROUP BY e.id, e.first_seen
        """,
        (now, horizon),
    ).fetchall()
    with conn.transaction():
        conn.execute("UPDATE events SET score = 0 "
                     "WHERE feed_date IS NULL AND first_seen < %s AND score <> 0", (horizon,))
        conn.cursor().executemany(
            "UPDATE events SET score = %s WHERE id = %s",
            [(score(n_sources, float(mean_weight), int(hn_max), float(age), params.tau_hours),
              event_id) for event_id, n_sources, mean_weight, hn_max, age in rows])
    return len(rows)


def select_feed(conn: Conn, params: FeedConfig, day: date) -> list[int]:
    """Bira događaje za feed dana `day` i upisuje im `feed_date`; vraća nove izabrane.

    Ponovno pokretanje istog dana dopunjuje feed do ograničenja, ne bira ga iznova.
    Kandidati su događaji sa sažetkom i kategorijom (SPEC 10.3: bez kategorije nema feeda),
    koji još nisu bili u feedu i imaju skor ≥ `min_score`. Sažetak mora biti aktuelan
    (ADR-002, isto pravilo kao `summarize.pending`): događaj kome je posle sažetka pridružen
    dokument, a nije ponovo sažet (limit, greška provajdera, bez LLM-a), čeka sledeći run.

    Čitanje i upis su jedna transakcija pod zaključavanjem: run iz GitHub Actions-a i ručni run
    nad istom bazom bi inače videli isti `taken` i zajedno prešli `max_per_day`.
    """
    with conn.transaction():
        conn.execute("SELECT pg_advisory_xact_lock(%s)", (FEED_LOCK,))
        taken = Counter(c for (c,) in conn.execute(
            "SELECT category FROM events WHERE feed_date = %s", (day,)))
        candidates = conn.execute(
            """
            SELECT id, category FROM events
            WHERE feed_date IS NULL AND category IS NOT NULL AND title_sr IS NOT NULL
              AND summarized_at >= updated_at AND score >= %s
            ORDER BY score DESC, id
            """,
            (params.min_score,),
        ).fetchall()
        picked: list[int] = []
        for event_id, category in candidates:
            if sum(taken.values()) >= params.max_per_day:
                break
            if taken[category] >= params.max_per_category:
                continue
            taken[category] += 1
            picked.append(event_id)
        if picked:
            conn.execute("UPDATE events SET feed_date = %s WHERE id = ANY(%s)", (day, picked))
    return picked
