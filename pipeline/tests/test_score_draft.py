"""Draft command, using a recorded model response."""

import json
from pathlib import Path

import pytest
import yaml

from pipeline.score import draft, draft_model, prompt_payload

_FIXTURE = Path(__file__).parent / "fixtures" / "draft_acme.json"
_RECORDED = _FIXTURE.read_text(encoding="utf-8")
_URL = "https://acme.example"
_TEAM = "https://acme.example/team"


def _row() -> dict:
    return {
        "slug": "acme",
        "name": "Acme GmbH",
        "city_registered": "Leipzig",
        "one_liner_en": "Software for a named legal workflow.",
        "sectors": ["legal-ai"],
        "headcount": 2,
        "evidence": [
            {"url": _URL, "retrieved_on": "2026-12-09", "quote": "named legal workflow"},
            {"url": _TEAM, "retrieved_on": "2026-12-09", "quote": "Ada Lovelace, CTO"},
            {"url": "https://acme.example/sitemap.xml", "retrieved_on": "2026-12-09", "quote": "sitemap"},
        ],
    }


def _root(tmp_path: Path) -> Path:
    data = tmp_path / "data"
    data.mkdir()
    (data / "enriched.jsonl").write_text(json.dumps(_row()) + "\n", encoding="utf-8")
    return tmp_path


def _complete(payload: dict, model: str) -> str:
    assert model == "openai-gpt-54-mini"
    assert set(payload) == {"one_liner", "sectors", "evidence_quotes"}
    encoded = json.dumps(payload)
    assert "Acme GmbH" not in encoded
    assert "Leipzig" not in encoded
    assert "headcount" not in encoded
    return _RECORDED


def test_valid_recorded_response_writes_analyst_file(tmp_path: Path):
    path = draft("acme", root=_root(tmp_path), complete=_complete)
    written = yaml.safe_load(path.read_text(encoding="utf-8"))
    assert written["slug"] == "acme"
    assert written["drafted_by"] == "openai-gpt-54-mini"
    assert written["drafted_on"]
    assert written["reviewed"] is False
    assert written["reviewed_on"] is None
    for name in ("team", "wedge", "timing_score", "distribution", "defensibility_score", "fit"):
        assert written[name]["justification"]
        assert written[name]["evidence_url"] in {_URL, _TEAM}
    for name in ("htgf_fit", "timing", "defensibility", "risk"):
        assert written[name]["justification"]
        assert written[name]["evidence_url"] in {_URL, _TEAM}
        assert written[name]["grade"] in "ABCDE"
    assert written["defensibility_score"]["wrapper"] is False
    assert written["fazit"] == "beobachten"


def test_draft_model_default_when_unset(monkeypatch):
    monkeypatch.delenv("DRAFT_MODEL", raising=False)
    assert draft_model() == "openai-gpt-54-mini"


def test_draft_model_env_overrides_default(monkeypatch, tmp_path: Path):
    monkeypatch.setenv("DRAFT_MODEL", "env-draft-model")
    assert draft_model() == "env-draft-model"

    def complete(_payload: dict, model: str) -> str:
        assert model == "env-draft-model"
        return _RECORDED

    path = draft("acme", root=_root(tmp_path), complete=complete)
    written = yaml.safe_load(path.read_text(encoding="utf-8"))
    assert written["drafted_by"] == "env-draft-model"


def test_prompt_payload_is_only_the_three_fields():
    payload = prompt_payload(_row())
    assert payload == {
        "one_liner": "Software for a named legal workflow.",
        "sectors": ["legal-ai"],
        "evidence_quotes": [
            {"quote": "named legal workflow", "url": _URL},
            {"quote": "Ada Lovelace, CTO", "url": _TEAM},
            {"quote": "sitemap", "url": "https://acme.example/sitemap.xml"},
        ],
    }


@pytest.mark.parametrize("raw", ["not json", "{", "[]", '{"team": "nope"}'])
def test_malformed_output_raises(tmp_path: Path, raw: str):
    root = _root(tmp_path)

    def complete(_payload: dict, _model: str) -> str:
        return raw

    with pytest.raises(ValueError):
        draft("acme", root=root, complete=complete)
    assert not (root / "data" / "analyst" / "acme.yml").exists()


def test_existing_file_is_not_overwritten_without_force(tmp_path: Path):
    root = _root(tmp_path)
    destination = root / "data" / "analyst" / "acme.yml"
    destination.parent.mkdir()
    destination.write_text("keep\n", encoding="utf-8")

    def complete(_payload: dict, _model: str) -> str:
        raise AssertionError("model should not be called")

    with pytest.raises(FileExistsError):
        draft("acme", root=root, complete=complete)
    assert destination.read_text(encoding="utf-8") == "keep\n"

    draft("acme", root=root, force=True, complete=_complete)
    assert yaml.safe_load(destination.read_text(encoding="utf-8"))["reviewed"] is False
