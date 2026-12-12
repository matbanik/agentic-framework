"""Tests for MEU Status SSOT — summary band ranges derived at render (MEU-874, PE6 BAND).

KI MEU-STATUS-P29-BAND-RANGE-STATIC: `summary_bands[].range` was static text, so a
band's range went stale when a MEU was registered. An all-numeric band now derives its
range from its registered members; a mixed band keeps its stored text.
"""

from __future__ import annotations

from pathlib import Path

import pytest

from tools.meu_status import model

FIXTURES_DIR = Path(__file__).parent / "fixtures"
GOLDEN_FIXTURE = FIXTURES_DIR / "golden_meu_status.yaml"


def _band_data(members: dict[str, list[str]], ranges: dict[str, str]) -> dict:
    """Build a minimal data dict: one summary band per key, one MEU per row key."""
    return {
        "summary_bands": [
            {"key": key, "label": f"{key} — Band", "range": text}
            for key, text in ranges.items()
        ],
        "meus": [
            {"row_key": row_key, "band": key, "status": "pending"}
            for key, row_keys in members.items()
            for row_key in row_keys
        ],
    }


@pytest.mark.unit
def test_derive_all_numeric_band_spans_numeric_min_to_max():
    """AC-3: the range runs from the numeric minimum to the numeric maximum."""
    data = _band_data({"B": ["MEU-9", "MEU-12", "MEU-5"]}, {"B": "MEU-1 → MEU-2"})
    assert model.derive_band_range(data, "B") == "MEU-5 → MEU-12"


@pytest.mark.unit
def test_derive_mixed_band_returns_none():
    """AC-3: a band with one non-numeric member id has no derived range."""
    data = _band_data(
        {"A": ["MEU-91", "MEU-95b"], "B": ["MEU-3", "MEU-PW1"]},
        {"A": "MEU-91 → MEU-95b", "B": "MEU-3 → MEU-PW1"},
    )
    assert model.derive_band_range(data, "A") is None
    assert model.derive_band_range(data, "B") is None


@pytest.mark.unit
def test_derive_band_without_members_returns_none():
    """AC-3: no member, or a member without a row_key, gives no derived range."""
    data = _band_data(
        {"A": ["MEU-1"]}, {"A": "MEU-1 → MEU-1", "EMPTY": "MEU-5 → MEU-6"}
    )
    assert model.derive_band_range(data, "EMPTY") is None
    no_key = {
        "summary_bands": [
            {"key": "P0", "label": "P0 — Domain", "range": "MEU-1 → MEU-1"}
        ],
        "meus": [{"band": "P0", "status": "approved"}],
    }
    assert model.derive_band_range(no_key, "P0") is None


@pytest.mark.unit
def test_refresh_band_ranges_changes_only_stale_numeric_bands():
    """AC-5: only a stale all-numeric band changes, and its key is returned."""
    data = _band_data(
        {
            "STALE": ["MEU-4", "MEU-10"],
            "MIXED": ["MEU-30", "MEU-PW2"],
            "SYNC": ["MEU-50", "MEU-51"],
        },
        {
            "STALE": "MEU-4 → MEU-8",
            "MIXED": "MEU-30 → MEU-31",
            "SYNC": "MEU-50 → MEU-51",
        },
    )
    changed = model.refresh_band_ranges(data)
    assert changed == ["STALE"]
    ranges = {band["key"]: band["range"] for band in data["summary_bands"]}
    assert ranges == {
        "STALE": "MEU-4 → MEU-10",
        "MIXED": "MEU-30 → MEU-31",
        "SYNC": "MEU-50 → MEU-51",
    }
