"""Učitava konfiguraciju iz env promenljivih i YAML fajlova i podešava JSON logovanje."""

import json
import logging
import os
from pathlib import Path
from typing import Literal

import yaml
from pydantic import BaseModel, Field

# ponytail: putanje se računaju od izvornog stabla, pa paket radi samo iz kloniranog repoa
# (uv sync ga instalira kao editable). Prebaciti u package data ako se ikad bude pakovao.
PIPELINE_ROOT = Path(__file__).resolve().parents[2]
REPO_URL = "https://github.com/lazicmilos/vesti"


class ConfigError(Exception):
    """Konfiguracija nedostaje ili je neispravna."""


class SourceConfig(BaseModel):
    name: str
    kind: Literal["api", "rss"]
    role: Literal["tracker", "news", "signal", "both"]
    url: str
    weight: float = Field(default=1.0, ge=0.5, le=1.5)
    enabled: bool = True
    min_points: int = 20  # samo za Hacker News
    min_likes: int = 1000  # samo za Hugging Face
    fulltext: bool = False  # preuzmi pun tekst stranice za nove dokumente (RSS laboratorija)


class SourcesFile(BaseModel):
    lookback_hours: int = 72
    org_aliases: dict[str, str] = {}
    sources: list[SourceConfig]


def load_sources(path: Path = PIPELINE_ROOT / "config" / "sources.yaml") -> SourcesFile:
    return SourcesFile.model_validate(yaml.safe_load(path.read_text(encoding="utf-8")))


class ClusterConfig(BaseModel):
    # Podrazumevano isključeno, da ga ne uključi fajl bez ove sekcije; vrednost je u
    # config/ranking.yaml. Dokument koji uđe u događaj se više ne grupiše.
    enabled: bool = False
    window_hours: int = Field(default=72, gt=0)
    similarity: float = Field(default=0.85, gt=0, le=1)


class FeedConfig(BaseModel):
    """Skor i izbor feeda (SPEC 10.3)."""

    tau_hours: float = Field(default=24, gt=0)
    max_per_day: int = Field(default=10, gt=0)
    max_per_category: int = Field(default=4, gt=0)
    # Isto kao ranking.yaml: bez granice feed popunjavaju vesti stare 2–3 dana (eval/README).
    min_score: float = Field(default=0.3, ge=0)


class RankingFile(BaseModel):
    cluster: ClusterConfig = ClusterConfig()
    feed: FeedConfig = FeedConfig()


class ModelChoice(BaseModel):
    model: str = Field(min_length=1)
    reasoning_effort: Literal["none", "minimal", "low", "medium", "high"] = "none"


class LlmFile(BaseModel):
    """Modeli za sažetke i njihovu proveru (config/llm.yaml, ADR-003)."""

    summary: ModelChoice = ModelChoice(model="openai/gpt-6-luna-pro")
    judge: ModelChoice = ModelChoice(model="google/gemini-4-carbon", reasoning_effort="low")


def load_llm(path: Path = PIPELINE_ROOT / "config" / "llm.yaml") -> LlmFile:
    return LlmFile.model_validate(yaml.safe_load(path.read_text(encoding="utf-8")))


def load_ranking(path: Path = PIPELINE_ROOT / "config" / "ranking.yaml") -> RankingFile:
    return RankingFile.model_validate(yaml.safe_load(path.read_text(encoding="utf-8")))


def database_url() -> str:
    url = os.environ.get("DATABASE_URL")
    if not url:
        raise ConfigError("DATABASE_URL nije postavljen (videti .env.example)")
    return url


def llm_settings() -> tuple[str, str]:
    """Vraća (model, API ključ). Jedini podržani provajder je OpenRouter (SPEC 11.1)."""
    provider = os.environ.get("LLM_PROVIDER", "openrouter")
    if provider != "openrouter":
        raise ConfigError(f"LLM_PROVIDER={provider} nije podržan; podržan je samo openrouter")
    model, key = os.environ.get("LLM_MODEL"), os.environ.get("OPENROUTER_API_KEY")
    if not model or not key:
        raise ConfigError("LLM_MODEL i OPENROUTER_API_KEY moraju biti postavljeni")
    return model, key


class JsonFormatter(logging.Formatter):
    """Jedan JSON objekat po liniji; dodatna polja idu kroz `extra={"data": {...}}`."""

    def format(self, record: logging.LogRecord) -> str:
        line = {
            "ts": self.formatTime(record),
            "level": record.levelname,
            "logger": record.name,
            "msg": record.getMessage(),
            **getattr(record, "data", {}),
        }
        return json.dumps(line, ensure_ascii=False, default=str)


def setup_logging() -> None:
    handler = logging.StreamHandler()
    handler.setFormatter(JsonFormatter())
    logging.basicConfig(level=logging.INFO, handlers=[handler], force=True)
    logging.getLogger("httpx").setLevel(logging.WARNING)
