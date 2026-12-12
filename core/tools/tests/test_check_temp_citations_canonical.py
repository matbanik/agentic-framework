"""Tests for ``canonical_baseline_bytes`` of ``tools/check_temp_citations.py`` (AC-1184.3).

The helper gives the bytes that ``write_baseline`` writes: sorted keys, ``indent=2``, LF line
ends, one final newline and UTF-8. It refuses a value that is not a mapping with
``TypeError``. Each test works on values in memory only.
"""

from __future__ import annotations

import json
from collections import OrderedDict
from typing import Any

import pytest

from tools.check_temp_citations import canonical_baseline_bytes

COUNTS = {"tools/b.py": 2, "a.md": 1, "docs/c.md": 3}


def test_f2p_1184_3_keys_are_sorted() -> None:
    text = canonical_baseline_bytes(COUNTS).decode("utf-8")
    keys = [line.split('"')[1] for line in text.splitlines() if line.startswith('  "')]
    assert keys == sorted(COUNTS)


def test_f2p_1184_3_indent_is_two_spaces() -> None:
    text = canonical_baseline_bytes({"a.md": 1}).decode("utf-8")
    assert text == '{\n  "a.md": 1\n}\n'


def test_f2p_1184_3_lf_only_and_one_final_newline() -> None:
    data = canonical_baseline_bytes(COUNTS)
    assert b"\r" not in data
    assert data.endswith(b"}\n")
    assert not data.endswith(b"\n\n")


def test_f2p_1184_3_utf8_bytes() -> None:
    data = canonical_baseline_bytes({"docs/été.md": 4})
    assert isinstance(data, bytes)
    assert data == (json.dumps({"docs/été.md": 4}, indent=2) + "\n").encode(
        "utf-8"
    )
    assert json.loads(data.decode("utf-8")) == {"docs/été.md": 4}


def test_f2p_1184_3_mapping_input_of_any_order() -> None:
    ordered = OrderedDict([("z.md", 1), ("a.md", 2)])
    assert canonical_baseline_bytes(ordered) == canonical_baseline_bytes(
        {"a.md": 2, "z.md": 1}
    )


@pytest.mark.parametrize("value", [[("a.md", 1)], "a.md", 3, None])
def test_f2p_1184_3_non_mapping_is_type_error(value: Any) -> None:
    with pytest.raises(TypeError):
        canonical_baseline_bytes(value)


def test_f2p_1184_3_round_trip_is_the_sorted_input() -> None:
    parsed = json.loads(canonical_baseline_bytes(COUNTS).decode("utf-8"))
    assert parsed == dict(sorted(COUNTS.items()))
    assert list(parsed) == sorted(COUNTS)
