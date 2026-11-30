"""Konfiguracija: env promenljive (tabela odlučivanja), YAML šeme (granice) i JSON log.

Tehnike: EP = klase ekvivalencije, BVA = granične vrednosti, DT = tabela odlučivanja,
EG = pogađanje grešaka. Oznaka tehnike je u `id` svakog parametrizovanog slučaja.
"""

import json
import logging
from collections.abc import Callable, Iterator
from datetime import date
from pathlib import Path

import pytest
from pydantic import ValidationError

from aitracker.config import (
    ClusterConfig,
    ConfigError,
    JsonFormatter,
    LlmFile,
    ModelChoice,
    SourceConfig,
    database_url,
    llm_settings,
    load_llm,
    load_ranking,
    setup_logging,
)

DB_URL = "postgresql://u:p@localhost:5432/db"
MODEL = "openai/gpt-6-luna"
KEY = "sk-or-test"


@pytest.fixture
def clean_env(monkeypatch: pytest.MonkeyPatch) -> pytest.MonkeyPatch:
    """Okruženje bez promenljivih koje čita config, nezavisno od .env programera."""
    for name in ("DATABASE_URL", "LLM_PROVIDER", "LLM_MODEL", "OPENROUTER_API_KEY"):
        monkeypatch.delenv(name, raising=False)
    return monkeypatch


# --- database_url ---------------------------------------------------------------------------


def test_database_url_postavljena_vraca_vrednost(clean_env: pytest.MonkeyPatch) -> None:
    clean_env.setenv("DATABASE_URL", DB_URL)

    assert database_url() == DB_URL


@pytest.mark.parametrize("value", [
    pytest.param(None, id="EP-nevazeca-nije-postavljena"),
    pytest.param("", id="BVA-nevazeca-prazan-string"),
])
def test_database_url_bez_vrednosti_baca_config_error(
    clean_env: pytest.MonkeyPatch, value: str | None
) -> None:
    if value is not None:
        clean_env.setenv("DATABASE_URL", value)

    with pytest.raises(ConfigError, match="DATABASE_URL nije postavljen"):
        database_url()


# --- llm_settings: tabela odlučivanja -------------------------------------------------------
#
# | kolona | LLM_PROVIDER     | LLM_MODEL | OPENROUTER_API_KEY | ishod                     |
# | DT-1   | nije postavljen  | da        | da                 | (model, ključ)            |
# | DT-2   | openrouter       | da        | da                 | (model, ključ)            |
# | DT-3   | drugi            | –         | –                  | greška: provajder         |
# | DT-4   | openrouter/nije  | ne        | da                 | greška: oba moraju        |
# | DT-5   | openrouter/nije  | da        | ne                 | greška: oba moraju        |
# | DT-6   | openrouter/nije  | ne        | ne                 | greška: oba moraju        |


@pytest.mark.parametrize("provider", [
    pytest.param(None, id="DT-1-podrazumevani-provajder"),
    pytest.param("openrouter", id="DT-2-eksplicitno-openrouter"),
])
def test_llm_settings_openrouter_sa_modelom_i_kljucem_vraca_par(
    clean_env: pytest.MonkeyPatch, provider: str | None
) -> None:
    if provider is not None:
        clean_env.setenv("LLM_PROVIDER", provider)
    clean_env.setenv("LLM_MODEL", MODEL)
    clean_env.setenv("OPENROUTER_API_KEY", KEY)

    assert llm_settings() == (MODEL, KEY)


@pytest.mark.parametrize("provider", [
    pytest.param("openai", id="DT-3-drugi-provajder"),
    pytest.param("OpenRouter", id="EG-veliko-slovo-nije-isto"),
    pytest.param("", id="EG-prazan-provajder"),
])
def test_llm_settings_nepodrzan_provajder_baca_gresku_i_kad_su_model_i_kljuc_tu(
    clean_env: pytest.MonkeyPatch, provider: str
) -> None:
    clean_env.setenv("LLM_PROVIDER", provider)
    clean_env.setenv("LLM_MODEL", MODEL)
    clean_env.setenv("OPENROUTER_API_KEY", KEY)

    with pytest.raises(ConfigError, match=f"LLM_PROVIDER={provider} nije podržan"):
        llm_settings()


@pytest.mark.parametrize("model, key", [
    pytest.param(None, KEY, id="DT-4-bez-modela"),
    pytest.param(MODEL, None, id="DT-5-bez-kljuca"),
    pytest.param(None, None, id="DT-6-bez-oba"),
    pytest.param("", KEY, id="BVA-prazan-model"),
    pytest.param(MODEL, "", id="BVA-prazan-kljuc"),
])
def test_llm_settings_bez_modela_ili_kljuca_baca_config_error(
    clean_env: pytest.MonkeyPatch, model: str | None, key: str | None
) -> None:
    for name, value in (("LLM_MODEL", model), ("OPENROUTER_API_KEY", key)):
        if value is not None:
            clean_env.setenv(name, value)

    with pytest.raises(ConfigError, match="moraju biti postavljeni"):
        llm_settings()


# --- load_llm / ModelChoice -----------------------------------------------------------------


def test_load_llm_repo_konfiguracija_je_ispravna_i_sudija_nije_model_za_sazetke() -> None:
    llm = load_llm()

    # ADR-003: sudija iz druge porodice; isti model ne bi uhvatio sopstvene greške.
    assert llm.summary.model != llm.judge.model


def _write(tmp_path: Path, text: str) -> Path:
    path = tmp_path / "llm.yaml"
    path.write_text(text, encoding="utf-8")
    return path


def test_load_llm_bez_sekcije_judge_koristi_podrazumevanog_sudiju(tmp_path: Path) -> None:
    llm = load_llm(_write(tmp_path, "summary:\n  model: x/y\n"))

    assert llm.summary == ModelChoice(model="x/y", reasoning_effort="none")
    assert llm.judge == LlmFile().judge


@pytest.mark.parametrize("text", [
    pytest.param("summary:\n  model: ''\n", id="BVA-prazno-ime-modela"),
    pytest.param("summary:\n  model: x/y\n  reasoning_effort: max\n",
                 id="EP-nevazeca-vrednost-rezonovanja"),
    pytest.param("", id="EG-prazan-fajl"),
])
def test_load_llm_neispravan_fajl_baca_validation_error(tmp_path: Path, text: str) -> None:
    with pytest.raises(ValidationError):
        load_llm(_write(tmp_path, text))


def test_load_llm_nepostojeci_fajl_baca_file_not_found(tmp_path: Path) -> None:
    with pytest.raises(FileNotFoundError):
        load_llm(tmp_path / "nema.yaml")


# --- granice šema ---------------------------------------------------------------------------


@pytest.mark.parametrize("similarity, valid", [
    pytest.param(0.0, False, id="BVA-donja-granica-iskljucena"),
    pytest.param(0.01, True, id="BVA-iznad-donje"),
    pytest.param(1.0, True, id="BVA-gornja-granica-ukljucena"),
    pytest.param(1.01, False, id="BVA-iznad-gornje"),
])
def test_cluster_config_similarity_granice(similarity: float, valid: bool) -> None:
    accepted = _accepts(lambda: ClusterConfig(similarity=similarity))

    assert accepted is valid


@pytest.mark.parametrize("hours, valid", [
    pytest.param(0, False, id="BVA-nula-sati"),
    pytest.param(1, True, id="BVA-jedan-sat"),
    pytest.param(-1, False, id="EP-nevazeca-negativno"),
])
def test_cluster_config_window_hours_granice(hours: int, valid: bool) -> None:
    accepted = _accepts(lambda: ClusterConfig(window_hours=hours))

    assert accepted is valid


@pytest.mark.parametrize("weight, valid", [
    pytest.param(0.49, False, id="BVA-ispod-donje"),
    pytest.param(0.5, True, id="BVA-donja"),
    pytest.param(1.5, True, id="BVA-gornja"),
    pytest.param(1.51, False, id="BVA-iznad-gornje"),
])
def test_source_config_weight_granice(weight: float, valid: bool) -> None:
    accepted = _accepts(lambda: SourceConfig(name="s", kind="rss", role="news", url="u",
                                             weight=weight))

    assert accepted is valid


def _accepts(build: Callable[[], object]) -> bool:
    try:
        build()
    except ValidationError:
        return False
    return True


def test_load_ranking_fajl_bez_sekcije_cluster_ostavlja_grupisanje_iskljuceno(
    tmp_path: Path,
) -> None:
    path = tmp_path / "ranking.yaml"
    path.write_text("{}\n", encoding="utf-8")

    assert load_ranking(path).cluster.enabled is False


# --- JSON logovanje -------------------------------------------------------------------------


def _record(msg: str, data: dict[str, object] | None = None) -> logging.LogRecord:
    record = logging.LogRecord("aitracker.test", logging.WARNING, __file__, 1, msg, None, None)
    if data is not None:
        record.data = data
    return record


def test_json_formatter_jedna_linija_sa_osnovnim_poljima() -> None:
    line = JsonFormatter().format(_record("izvor pao"))

    parsed = json.loads(line)
    assert "\n" not in line
    assert (parsed["level"], parsed["logger"], parsed["msg"]) == (
        "WARNING", "aitracker.test", "izvor pao")
    assert "ts" in parsed


def test_json_formatter_dodatna_polja_iz_data_su_na_vrhu_objekta() -> None:
    line = JsonFormatter().format(_record("x", {"source": "hackernews", "count": 3}))

    parsed = json.loads(line)
    assert (parsed["source"], parsed["count"]) == ("hackernews", 3)


def test_json_formatter_srpska_slova_ostaju_citljiva() -> None:
    line = JsonFormatter().format(_record("Šabac, Čačak, Đurđevdan"))

    assert "Šabac, Čačak, Đurđevdan" in line


def test_json_formatter_vrednost_koja_nije_json_ide_kao_tekst() -> None:
    line = JsonFormatter().format(_record("x", {"day": date(2026, 11, 30)}))

    assert json.loads(line)["day"] == "2026-11-30"


@pytest.fixture
def restore_logging() -> Iterator[None]:
    root, httpx_logger = logging.getLogger(), logging.getLogger("httpx")
    handlers, root_level, httpx_level = root.handlers[:], root.level, httpx_logger.level
    yield
    root.handlers[:] = handlers
    root.setLevel(root_level)
    httpx_logger.setLevel(httpx_level)


@pytest.mark.usefixtures("restore_logging")
def test_setup_logging_koren_pise_json_a_httpx_samo_upozorenja() -> None:
    setup_logging()

    root = logging.getLogger()
    assert [type(h.formatter) for h in root.handlers] == [JsonFormatter]
    assert root.level == logging.INFO
    assert logging.getLogger("httpx").level == logging.WARNING
