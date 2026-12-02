"""Identitet modela (SPEC 10.1): normalizacija imena i odluka postojeći / sličan / novi."""

import re
import unicodedata
from dataclasses import dataclass, field
from typing import Literal

from rapidfuzz import fuzz

SIMILARITY_THRESHOLD = 90
_MMDD = r"(?:0[1-9]|1[0-2])(?:0[1-9]|[12]\d|3[01])"
# Redom: -YYYY-MM-DD, -YYYYMMDD, -YYYY-MM, -MMDD; samo na kraju imena.
_DATE_SUFFIX = re.compile(rf"-(?:\d{{4}}-\d{{2}}-\d{{2}}|\d{{4}}{_MMDD}|\d{{4}}-\d{{2}}|{_MMDD})$")
_SEPARATORS = re.compile(r"[_\s]+")
_DASHES = re.compile(r"-{2,}")
# Slug je ime fajla izvoza i deo URL-a (`/modeli/[slug]`, SPEC 12.1); važi i u Postgresu (`~`).
SLUG_PATTERN = r"^[a-z0-9][a-z0-9._-]*$"
_NOT_SLUG = re.compile(r"[^a-z0-9._-]+")
# Rezervni slug kad od imena ne ostane nijedan ASCII znak.
SLUG_FALLBACK = "model"


def normalize(name: str) -> str:
    """Ime bez prefiksa organizacije i datumskog sufiksa, malim slovima, sa crticama."""
    text = name.strip().lower().rsplit("/", 1)[-1]
    text = _DASHES.sub("-", _SEPARATORS.sub("-", text))
    return _DATE_SUFFIX.sub("", text)


def slugify(name: str) -> str:
    """`normalize` sveden na znake bezbedne za ime fajla i URL (`SLUG_PATTERN`).

    Ne zamenjuje `normalize`: alias ostaje ključ za identitet, slug je samo adresa.
    Ista pravila ponavlja migracija 004_safe_slugs.sql; menjati ih zajedno.
    """
    ascii_ = unicodedata.normalize("NFKD", normalize(name)).encode("ascii", "ignore").decode()
    text = _DASHES.sub("-", _NOT_SLUG.sub("-", ascii_.lower())).strip("._-")
    return text or SLUG_FALLBACK


def org_key(org: str | None, aliases: dict[str, str]) -> str | None:
    """Ključ za poređenje organizacija: isti lab se u izvorima zove različito."""
    if not org:
        return None
    key = org.strip().lower()
    return aliases.get(key, key)


@dataclass
class Registry:
    """Poznati aliasi (alias_norm → model_id) i organizacija svakog modela."""

    aliases: dict[str, int] = field(default_factory=dict)
    orgs: dict[int, str | None] = field(default_factory=dict)


@dataclass(frozen=True)
class Match:
    kind: Literal["existing", "similar", "new"]
    model_id: int | None = None


def resolve(names: list[str], org: str | None, registry: Registry) -> Match:
    """Primenjuje pravila 1–3 iz SPEC 10.1; `names[0]` je glavno ime, ostalo su aliasi izvora."""
    normalized = [normalize(name) for name in names]
    for alias in normalized:
        if alias in registry.aliases:
            return Match("existing", registry.aliases[alias])
    if org is not None:
        for alias, model_id in registry.aliases.items():
            same_org = registry.orgs.get(model_id) == org
            if same_org and fuzz.ratio(normalized[0], alias) >= SIMILARITY_THRESHOLD:
                return Match("similar", model_id)
    return Match("new")
