"""Podrazumevane vrednosti i ključevi koje sajt koristi za „Kako radi“ prate config.py.

`web/src/lib/pipeline-config.ts` proverava iste yaml fajlove kao Pydantic šeme; ključeve i
podrazumevane vrednosti čita iz `pipeline-defaults.json`, pa ovde ne sme da odluta.
"""

import json
from typing import Any

from aitracker.config import (
    PIPELINE_ROOT,
    FeedConfig,
    LlmFile,
    ModelChoice,
    RankingFile,
    SourceConfig,
    SourcesFile,
)

DEFAULTS: dict[str, Any] = json.loads(
    (PIPELINE_ROOT.parent / "web" / "src" / "lib" / "pipeline-defaults.json").read_text())


def test_kljucevi() -> None:
    assert sorted(DEFAULTS["sources_file_keys"]) == sorted(SourcesFile.model_fields)
    assert sorted(DEFAULTS["source_keys"]) == sorted(SourceConfig.model_fields)
    assert sorted(DEFAULTS["ranking_file_keys"]) == sorted(RankingFile.model_fields)
    assert sorted(DEFAULTS["feed"]) == sorted(FeedConfig.model_fields)
    assert sorted(DEFAULTS["llm_file_keys"]) == sorted(LlmFile.model_fields)
    assert sorted(DEFAULTS["llm_choice_keys"]) == sorted(ModelChoice.model_fields)


def test_podrazumevane_vrednosti() -> None:
    assert DEFAULTS["feed"] == FeedConfig().model_dump()
    fields = SourceConfig.model_fields
    assert DEFAULTS["source"] == {"weight": fields["weight"].default,
                                  "enabled": fields["enabled"].default}
    llm = LlmFile()
    assert DEFAULTS["llm"] == {"summary": llm.summary.model, "judge": llm.judge.model}
