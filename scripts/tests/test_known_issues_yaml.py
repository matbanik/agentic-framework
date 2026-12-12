"""The framework known-issues register loads as YAML and passes its schema (MEU-1198).

``core/tools/issue_triage.py`` reads ``.agent/context/known-issues.yaml`` with
``yaml.safe_load`` and then checks the schema. A hand edit that leaves ``": "`` inside a
plain scalar stops every reader of the file with a ``ScannerError``. These tests read the
committed file the same way, so a parse error or a schema error fails here first.
"""

from __future__ import annotations

import importlib.util
from pathlib import Path

import pytest
import yaml

REPO = Path(__file__).resolve().parents[2]
KNOWN_ISSUES_YAML = REPO / ".agent" / "context" / "known-issues.yaml"
MODEL = REPO / "core" / "tools" / "issue_triage" / "model.py"

# Load the schema module by path, under a name of its own, so no other ``tools`` package
# in the same pytest session can shadow it (test_fleet_usb.py loads its module the same way).
_spec = importlib.util.spec_from_file_location("known_issues_triage_model", MODEL)
assert _spec is not None and _spec.loader is not None, f"cannot load {MODEL}"
triage_model = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(triage_model)


def load_register() -> dict:
    """Return the parsed register, read the way issue_triage reads it.

    A parse error fails the calling test with the scanner message, so each test is red
    (not an error) while the file does not load.
    """
    try:
        with KNOWN_ISSUES_YAML.open("r", encoding="utf-8") as handle:
            data = yaml.safe_load(handle)
    except yaml.YAMLError as exc:
        pytest.fail(f"{KNOWN_ISSUES_YAML.name} does not parse: {exc}")
    assert isinstance(data, dict), f"{KNOWN_ISSUES_YAML} is not a mapping"
    return data


def test_the_register_parses_with_safe_load() -> None:
    issues = load_register().get("issues")
    assert isinstance(issues, list) and issues, "the register has no issues list"


def test_the_register_passes_the_issue_triage_schema() -> None:
    assert triage_model.validate(load_register()) == []


def test_each_issue_id_is_unique() -> None:
    ids = [issue.get("id") for issue in load_register()["issues"]]
    assert all(isinstance(value, str) and value for value in ids), "an issue has no id"
    assert sorted({value for value in ids if ids.count(value) > 1}) == []
