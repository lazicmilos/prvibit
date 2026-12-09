"""Fixture sajta (`web/fixtures/data`) mora biti izvoz koji `export.py` može da napravi.

Sajt se u CI-ju gradi nad fixture-om, pa bi fixture koji odstupa od formata 12.1 sakrio
neslaganje tipova u `web/src/lib/types.ts` sa stvarnim izvozom.
"""

from pathlib import Path
from typing import cast

import pytest
from pydantic import BaseModel, TypeAdapter

from aitracker.config import PIPELINE_ROOT
from aitracker.export import FeedEvent, Meta, ModelFile, ModelListItem, _dump

FIXTURES = PIPELINE_ROOT.parent / "web" / "fixtures" / "data"


def _files() -> list[Path]:
    return sorted(p for p in FIXTURES.rglob("*.json"))


def _schema(name: str) -> TypeAdapter[object]:
    if name == "meta.json":
        return TypeAdapter(Meta)
    if name == "models.json":
        return TypeAdapter(list[ModelListItem])
    if name == "feed/index.json":
        return TypeAdapter(list[str])
    if name.startswith("models/"):
        return TypeAdapter(ModelFile)
    return TypeAdapter(list[FeedEvent])


def test_fixture_postoji() -> None:
    assert {"meta.json", "models.json", "feed/index.json"} <= {
        p.relative_to(FIXTURES).as_posix() for p in _files()}


@pytest.mark.parametrize("path", _files(), ids=lambda p: p.relative_to(FIXTURES).as_posix())
def test_fixture_je_izvoz(path: Path) -> None:
    name = path.relative_to(FIXTURES).as_posix()
    data = _schema(name).validate_json(path.read_bytes())
    # Isti bajtovi kao `_dump`: redosled ključeva, uvlačenje i zapis brojeva kao u izvozu.
    assert path.read_bytes() == _dump(cast(BaseModel | list[BaseModel] | list[str], data))


def test_fixture_je_povezan() -> None:
    models = TypeAdapter(list[ModelListItem]).validate_json((FIXTURES / "models.json").read_bytes())
    dates = TypeAdapter(list[str]).validate_json((FIXTURES / "feed/index.json").read_bytes())
    assert sorted(dates, reverse=True) == dates
    # Indeks navodi tačno one dane za koje postoji fajl feeda (izvoz piše oba iz istih podataka).
    assert set(dates) == {p.stem for p in (FIXTURES / "feed").glob("*.json")} - {"index"}
    assert {f"models/{m.slug}.json" for m in models} == {
        p.relative_to(FIXTURES).as_posix() for p in (FIXTURES / "models").glob("*.json")}
    for model in models:
        full = ModelFile.model_validate_json((FIXTURES / f"models/{model.slug}.json").read_bytes())
        listed = full.model_dump(include=set(ModelListItem.model_fields))
        assert ModelListItem.model_validate(listed) == model
        assert all(e.date.isoformat() in dates for e in full.events)
