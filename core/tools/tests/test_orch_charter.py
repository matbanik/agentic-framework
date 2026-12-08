"""MEU-929 the campaign charter: AC-929.1 to AC-929.6 (plan 2026-11-05-ao3-charter-ledger-store).

Row 929-R writes these tests before ``tools/orch_charter.py``, the charter schema and the
two run-parameters functions exist, so they fail first (RED). Each test reaches a new symbol
inside its body (``getattr`` or the command line), so the file collects on the tree without
them (G19). Do not skip, only, or early-return (G36).

The contract these tests fix:

* ``tools/orch_charter.py`` has ``load(path)``, ``check(repo, path, session, message)``,
  ``grouping_digest(text)`` and ``PROGRESS_HEADING``. ``tools/run_parameters.py`` has
  ``CHARTER_LINE_RE``, ``charter_authority(repo, session, message, path)`` and
  ``charter_allowance(repo, charter, groupings)``. ``repo`` is an ``_open_repo`` handle and
  ``path`` is an absolute path of a file in the repository.
* A refusal is an exception whose message, ``reason`` or ``<reason>:<detail>`` is the exact
  words of the plan (``charter_bad:<reason>`` or ``charter_widens:<key>``). A schema refusal
  is ``charter_bad:schema:<json pointer>`` with the pointer of the bad value. The plan does
  not name the pointer of an extra or a missing key, so those tests fix the prefix only.
* ``check`` returns the limits as a mapping or as an object with the same names.

Every fixture is a real repository with real carriers, transcripts and an authority store
under ``tmp_path`` (``tools/tests/run_parameters_fixtures/build_fixture.py``); no flag is patched.
"""

from __future__ import annotations

import ast
import copy
import hashlib
import importlib
import json
import uuid
from collections.abc import Callable, Mapping
from pathlib import Path
from types import ModuleType
from typing import Any

import pytest
import yaml

from tools.tests.run_parameters_fixtures import build_fixture as bf

pytestmark = pytest.mark.integration

ROOT = Path(__file__).resolve().parents[2]
CHARTER_MODULE = ROOT / "tools" / "orch_charter.py"
CHARTER_SCHEMA = ROOT / ".agent" / "schemas" / "campaign-charter.v1.json"
GROUPING_REL = f".agent/context/grouping/{bf.GROUPING}.md"
PROGRESS_HEADING = "## Session Progress"
#: A day after every clock that a test can see (the fixture clock and the real clock).
FAR = "2099-12-31T23:59:59Z"
#: One second before the fixture clock (``bf.FIXTURE_CLOCK``), so it is past on each clock.
PAST = "2026-10-17T14:59:59Z"
#: One hour after the fixture clock: open on the store clock, past on the real clock.
STORE_CLOCK_OPEN = "2026-10-17T16:00:00Z"
TOP_KEYS = {
    "charter",
    "id",
    "sessions",
    "order_rule",
    "expires",
    "groupings",
    "backends",
    "concurrency",
    "decisions",
    "quota",
    "routing_policy",
    "commits",
    "push",
}
LIMIT_KEYS = (
    "max_claude_workers",
    "max_codex_reviews",
    "restarts_per_hour",
    "resume_after_usage_limit",
    "tier_b",
    "expires",
)
TIER_C_KEYS = (
    "merge",
    "tag",
    "release",
    "deploy",
    "data_loss",
    "permissions",
    "test_assertions",
)
#: The stdlib modules are not listed: these are the only other imports of the module.
CHARTER_IMPORTS = {"yaml", "jsonschema", "run_parameters"}


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------


def _charter_module() -> ModuleType:
    """``tools.orch_charter``, after a plain check that the file is there."""
    assert CHARTER_MODULE.is_file(), "tools/orch_charter.py is absent"
    return importlib.import_module("tools.orch_charter")


def _charter_fn(name: str) -> Callable[..., Any]:
    """The public function ``name`` of ``tools.orch_charter``."""
    value = getattr(_charter_module(), name, None)
    assert callable(value), f"tools.orch_charter has no function {name}"
    return value


def _rp() -> ModuleType:
    return importlib.import_module("tools.run_parameters")


def _rp_fn(name: str) -> Callable[..., Any]:
    """The public function ``name`` of ``tools.run_parameters``."""
    value = getattr(_rp(), name, None)
    assert callable(value), f"tools.run_parameters has no function {name}"
    return value


def _words(exc: BaseException) -> set[str]:
    """Each form of a refusal's words: the message, the reason, the reason and detail."""
    words = {str(exc)}
    reason = getattr(exc, "reason", None)
    if isinstance(reason, str):
        words.add(reason)
        detail = getattr(exc, "detail", None)
        if isinstance(detail, str) and detail:
            words.add(f"{reason}:{detail}")
    return words


def _refused(call: Callable[[], object], expected: str) -> None:
    """``call`` raises a refusal whose words are exactly ``expected``."""
    words = _refusal_words(call)
    assert expected in words, (expected, words)


def _refused_prefix(call: Callable[[], object], prefix: str) -> None:
    """``call`` raises a refusal whose words start with ``prefix``."""
    words = _refusal_words(call)
    assert any(word.startswith(prefix) for word in words), (prefix, words)


def _refusal_words(call: Callable[[], object]) -> set[str]:
    """The words of the exception that ``call`` raises."""
    try:
        result = call()
    except Exception as exc:  # noqa: BLE001 - the class of a refusal is not fixed
        return _words(exc)
    raise AssertionError(f"no refusal: {result!r}")


def _limit(result: object, name: str) -> Any:
    """One verified limit of a ``check`` result."""
    if isinstance(result, Mapping):
        assert name in result, (name, result)
        return result[name]
    assert hasattr(result, name), (name, result)
    return getattr(result, name)


def _limits(result: object) -> dict[str, Any]:
    """The named limits of a ``check`` result."""
    return {name: _limit(result, name) for name in LIMIT_KEYS}


def _sha256(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _digest(text: str) -> str:
    """The digest of a grouping text without its ``## Session Progress`` section."""
    kept: list[str] = []
    inside = False
    for line in text.splitlines(keepends=True):
        if line.startswith("## "):
            inside = line.strip() == PROGRESS_HEADING
        if not inside:
            kept.append(line)
    return f"sha256:{_sha256(''.join(kept).encode('utf-8'))}"


def _data(**over: Any) -> dict[str, Any]:
    """A full valid charter for the sessions of the fixture grouping."""
    data: dict[str, Any] = {
        "charter": "campaign-charter/1",
        "id": "fixture-campaign",
        "sessions": ["FX1", "FX2"],
        "order_rule": "advice only",
        "expires": FAR,
        "groupings": [{"path": GROUPING_REL, "sha256": _digest("")}],
        "backends": {
            "default": "subscription-p",
            "allowed": ["subscription-p", "vscode-attended"],
        },
        "concurrency": {"max_claude_workers": 2, "max_codex_reviews": 5},
        "decisions": {
            "mode": "hdp",
            "tier_b": {"M-5": "off", "M-6": "shadow", "M-8": "on"},
            "max_tier_b_rulings_per_day": 3,
            "pause_tier_b_on_any_overturn": True,
        },
        "quota": {"resume_after_usage_limit": True, "restarts_per_hour": 2},
        "routing_policy": None,
        "commits": "none",
        "push": "never",
    }
    data.update(over)
    return data


def _set(pointer: str, value: Any) -> dict[str, Any]:
    """A full charter with the value at ``pointer`` (``/a/b``) replaced or added."""
    data = copy.deepcopy(_data())
    *parents, last = pointer.lstrip("/").split("/")
    node: Any = data
    for part in parents:
        node = node[int(part)] if isinstance(node, list) else node[part]
    if isinstance(node, list):
        node[int(last)] = value
    else:
        node[last] = value
    return data


def _dump(data: Mapping[str, Any]) -> str:
    """The YAML text of a charter; a string that YAML reads as another type is quoted."""
    return yaml.safe_dump(dict(data), sort_keys=False, allow_unicode=True)


def _file(tmp_path: Path, text: str | bytes) -> Path:
    """One charter file for the tests that only ``load`` it."""
    path = tmp_path / "c.charter.yaml"
    path.write_bytes(text if isinstance(text, bytes) else text.encode("utf-8"))
    return path


def _load(tmp_path: Path, data: Mapping[str, Any]) -> Any:
    """``load`` of a file that holds ``data``."""
    return _charter_fn("load")(_file(tmp_path, _dump(data)))


def _build(tmp_path: Path) -> bf.Fixture:
    """A fixture repository whose grouping also has a Session Progress section."""
    fx = bf.build(tmp_path / "fx", ROOT)
    _add_sections(fx)
    return fx


def _add_sections(fx: bf.Fixture) -> None:
    """Add a Session Progress section and one section after it to the fixture grouping."""
    text = fx.grouping_path.read_text(encoding="utf-8")
    extra = [
        "",
        PROGRESS_HEADING,
        "",
        "| Session | Status | Plan folder | Completed | Notes |",
        "|---------|--------|-------------|-----------|-------|",
        "| FX1 | pending | — | — | n |",
        "| FX2 | pending | — | — | n |",
        "",
        "### Cursor",
        "",
        "Global cursor: none",
        "",
        "## Session Ownership",
        "",
        "```yaml",
        "sessions:",
        *(line for sid in ("FX1", "FX2") for line in _ownership(sid)),
        "```",
        "",
    ]
    fx.grouping_path.write_bytes((text + "\n".join(extra)).encode("utf-8"))


def _ownership(sid: str) -> list[str]:
    """The Session Ownership lines of one session that owns no file."""
    return [
        f"  {sid}:",
        "    tier: 1",
        "    owns: []",
        "    after: []",
        "    size: small",
        "    vm: false",
        "    e2e: false",
        "    hold: null",
    ]


def _recarry(fx: bf.Fixture, block: Mapping[str, Any], **over: Any) -> None:
    """Rewrite the carriers of the fixture plan and the sections of its grouping."""
    fx.write_carrier(block, **over)
    _add_sections(fx)


def _grouping_ref(fx: bf.Fixture) -> dict[str, str]:
    """The charter entry of the fixture grouping as it is now."""
    text = fx.grouping_path.read_bytes().decode("utf-8")
    return {"path": GROUPING_REL, "sha256": _digest(text)}


def _charter_rel(name: str) -> str:
    return f".agent/context/orchestration/{name}.charter.yaml"


def _write(fx: bf.Fixture, name: str = "fixture-campaign", **over: Any) -> Path:
    """Write a charter over the grouping as it is now; return its absolute path."""
    over.setdefault("groupings", [_grouping_ref(fx)])
    return fx.write_text(_charter_rel(name), _dump(_data(id=name, **over)))


def _line(fx: bf.Fixture, path: Path) -> str:
    """The typed line for the charter bytes now."""
    rel = path.relative_to(fx.repo).as_posix()
    return f"orchestrate start {rel} sha256:{_sha256(path.read_bytes())}"


def _typed(fx: bf.Fixture, path: Path) -> str:
    """Type the line of ``path`` in the fixture session; return the message uuid."""
    return fx.add_human(_line(fx, path))


def _check(
    fx: bf.Fixture, path: Path, message: str, session: str | None = None
) -> object:
    """``orch_charter.check`` in the fixture environment."""
    check = _charter_fn("check")
    with bf.patched_environ(fx.env()):
        repo = _rp()._open_repo(fx.repo)
        return check(repo, path, session or fx.session, message)


def _authority(
    fx: bf.Fixture, path: Path, message: str, session: str | None = None
) -> object:
    """``run_parameters.charter_authority`` in the fixture environment."""
    authority = _rp_fn("charter_authority")
    with bf.patched_environ(fx.env()):
        repo = _rp()._open_repo(fx.repo)
        return authority(repo, session or fx.session, message, path)


def _allowance(
    fx: bf.Fixture, data: Mapping[str, Any], groupings: Mapping[str, str]
) -> object:
    """``run_parameters.charter_allowance`` in the fixture environment."""
    allowance = _rp_fn("charter_allowance")
    with bf.patched_environ(fx.env()):
        repo = _rp()._open_repo(fx.repo)
        return allowance(repo, data, groupings)


def _check_new(fx: bf.Fixture, **over: Any) -> object:
    """Write a charter, type its line and check it."""
    path = _write(fx, **over)
    return _check(fx, path, _typed(fx, path))


def _standing_grant(fx: bf.Fixture) -> str:
    """Record a typed standing commit grant in the fixture store."""
    uid = fx.add_human("/standing-commit-grant")
    code, out = fx.run("standing", "--session", fx.session, "--message-uuid", uid)
    assert code == 0, out
    return uid


def _p_record(fx: bf.Fixture, session: str, text: str) -> str:
    """Add the user record that a headless ``-p`` run writes (no origin, an sdk turn)."""
    return fx.add_record(
        {
            "type": "user",
            "uuid": str(uuid.uuid4()),
            "parentUuid": None,
            "sessionId": session,
            "isSidechain": False,
            "timestamp": bf.FIXTURE_CLOCK,
            "cwd": fx.display,
            "version": "fixture",
            "userType": "external",
            "entrypoint": "sdk-cli",
            "turnOrigin": "sdk",
            "promptSource": "sdk",
            "promptId": str(uuid.uuid4()),
            "message": {"role": "user", "content": text},
        },
        session,
    )


def _orch(fx: bf.Fixture, *argv: str) -> int:
    """``orch.main`` in the fixture environment."""
    orch = importlib.import_module("tools.orch")
    with bf.patched_environ(fx.env()):
        return int(orch.main(list(argv)))


# ---------------------------------------------------------------------------
# AC-929.1 — the typed line
# ---------------------------------------------------------------------------


def test_f2p_ac929_1_typed_line_grants(tmp_path: Path) -> None:
    """A typed line with the path and the full sha gives the message uuid and the limits."""
    fx = _build(tmp_path)
    path = _write(fx)
    uid = _typed(fx, path)
    assert _authority(fx, path, uid) == uid
    result = _check(fx, path, uid)
    assert _limits(result) == {
        "max_claude_workers": 2,
        "max_codex_reviews": 5,
        "restarts_per_hour": 2,
        "resume_after_usage_limit": True,
        "tier_b": {"M-5": "off", "M-6": "shadow", "M-8": "on"},
        "expires": FAR,
    }
    values = (
        list(result.values())
        if isinstance(result, Mapping)
        else [*vars(result).values()]
    )
    sha = _sha256(path.read_bytes())
    assert any(isinstance(value, str) and sha in value for value in values), values
    padded = fx.add_human(f"\n  {_line(fx, path)}  \n")
    assert _authority(fx, path, padded) == padded


def test_f2p_ac929_1_line_form() -> None:
    """``CHARTER_LINE_RE`` takes the whole line: a path and 64 lower-case hex digits."""
    pattern = getattr(_rp(), "CHARTER_LINE_RE", None)
    assert pattern is not None, "tools.run_parameters has no CHARTER_LINE_RE"
    sha = _sha256(b"charter")
    match = pattern.fullmatch(f"orchestrate start a/b.charter.yaml sha256:{sha}")
    assert match is not None
    assert match.groups() == ("a/b.charter.yaml", sha)
    for line in (
        f"orchestrate start a b sha256:{sha}",
        f"orchestrate start a sha256:{sha.upper()}",
        f"orchestrate start a sha256:{sha[:-1]}",
        f"orchestrate start a sha256:{sha}0",
        f"orchestrate start a {sha}",
        f"please orchestrate start a sha256:{sha}",
        f"orchestrate start a sha256:{sha} now",
    ):
        assert pattern.fullmatch(line) is None, line


def test_f2p_ac929_1_p_transcript_refused(tmp_path: Path) -> None:
    """The line in a headless ``-p`` transcript is not typed; the same typed line grants."""
    fx = _build(tmp_path)
    path = _write(fx)
    headless = str(uuid.uuid4())
    uid = _p_record(fx, headless, _line(fx, path))
    _refused(lambda: _authority(fx, path, uid, headless), "charter_bad:not_typed")
    _refused(lambda: _check(fx, path, uid, headless), "charter_bad:not_typed")
    here = _p_record(fx, fx.session, _line(fx, path))
    _refused(lambda: _check(fx, path, here), "charter_bad:not_typed")
    typed = fx.add_human(
        _line(fx, path),
        promptSource="sdk",
        message={
            "role": "user",
            "content": [{"type": "text", "text": _line(fx, path)}],
        },
    )
    assert _authority(fx, path, typed) == typed


def test_f2p_ac929_1_not_a_typed_record_refused(tmp_path: Path) -> None:
    """A line that no human typed as a turn is ``charter_bad:not_typed``."""
    fx = _build(tmp_path)
    path = _write(fx)
    line = _line(fx, path)
    records = {
        "assistant": fx.add_assistant(line),
        "tool_result": fx.add_tool_result(line),
        "notification": fx.add_human(line, origin={"kind": "task-notification"}),
        "compact_summary": fx.add_human(line, isCompactSummary=True),
        "meta": fx.add_human(line, isMeta=True),
        "sidechain": fx.add_human(line, isSidechain=True),
        "unknown": str(uuid.uuid4()),
    }
    for name, uid in records.items():
        words = _refusal_words(lambda uid=uid: _authority(fx, path, uid))
        assert "charter_bad:not_typed" in words, (name, words)


def test_f2p_ac929_1_not_a_charter_line_refused(tmp_path: Path) -> None:
    """The whole stripped message must be the line."""
    fx = _build(tmp_path)
    path = _write(fx)
    line = _line(fx, path)
    for text in (
        "proceed",
        f"{line} now",
        f"Please {line}",
        f"{line}\n{line}",
        line.replace("orchestrate start", "orchestrate stop"),
        line.replace(" sha256:", " "),
    ):
        uid = fx.add_human(text)
        words = _refusal_words(lambda uid=uid: _authority(fx, path, uid))
        assert "charter_bad:not_a_charter_line" in words, (text, words)


def test_f2p_ac929_1_path_mismatch_refused(tmp_path: Path) -> None:
    """The line must name the repository-relative path of the checked charter."""
    fx = _build(tmp_path)
    path = _write(fx)
    sha = _sha256(path.read_bytes())
    other = fx.write_text(_charter_rel("other-name"), path.read_text(encoding="utf-8"))
    for named in (
        _charter_rel("other-name"),
        path.name,
        path.as_posix(),
        f"./{_charter_rel('fixture-campaign')}",
    ):
        if " " in named:
            named = named.replace(" ", "-")
        uid = fx.add_human(f"orchestrate start {named} sha256:{sha}")
        words = _refusal_words(lambda uid=uid: _authority(fx, path, uid))
        assert "charter_bad:charter_path_mismatch" in words, (named, words)
    uid = _typed(fx, path)
    _refused(lambda: _check(fx, other, uid), "charter_bad:charter_path_mismatch")


def test_f2p_ac929_1_edit_ends_authority(tmp_path: Path) -> None:
    """Any edit of the charter bytes ends the authority of the line."""
    fx = _build(tmp_path)
    path = _write(fx)
    uid = _typed(fx, path)
    _check(fx, path, uid)
    before = path.read_bytes()
    for after in (before + b"# a comment\n", before + b"\n", before[:-1]):
        path.write_bytes(after)
        _refused(lambda: _check(fx, path, uid), "charter_bad:charter_sha_mismatch")
        _refused(lambda: _authority(fx, path, uid), "charter_bad:charter_sha_mismatch")
    path.write_bytes(before)
    assert _authority(fx, path, uid) == uid


def test_f2p_ac929_1_short_sha_refused(tmp_path: Path) -> None:
    """A short or an edited sha is ``charter_bad:charter_sha_mismatch``."""
    fx = _build(tmp_path)
    path = _write(fx)
    sha = _sha256(path.read_bytes())
    rel = _charter_rel("fixture-campaign")
    edited = ("1" if sha[0] == "0" else "0") + sha[1:]
    for value in (sha[:8], sha[:12], sha[:-1], edited):
        uid = fx.add_human(f"orchestrate start {rel} sha256:{value}")
        words = _refusal_words(lambda uid=uid: _authority(fx, path, uid))
        assert "charter_bad:charter_sha_mismatch" in words, (value, words)
        words = _refusal_words(lambda uid=uid: _check(fx, path, uid))
        assert "charter_bad:charter_sha_mismatch" in words, (value, words)


# ---------------------------------------------------------------------------
# AC-929.2 — the schema
# ---------------------------------------------------------------------------


def _object_nodes(node: object) -> list[dict[str, Any]]:
    """Each schema object that describes a JSON object."""
    found: list[dict[str, Any]] = []
    if isinstance(node, dict):
        if "properties" in node:
            found.append(node)
        for value in node.values():
            found += _object_nodes(value)
    elif isinstance(node, list):
        for value in node:
            found += _object_nodes(value)
    return found


def test_f2p_ac929_2_schema_accepts_full_charter(tmp_path: Path) -> None:
    """The schema has the plan's keys, closes every level and takes each allowed value."""
    data = _data()
    assert _load(tmp_path, data) == data
    policy = {"path": "a/policy.yaml", "sha256": _digest("policy")}
    wide = _data(
        id="0a-9",
        routing_policy=policy,
        commits="standing-grant",
        backends={"default": "vscode-attended", "allowed": ["vscode-attended"]},
        concurrency={"max_claude_workers": 4, "max_codex_reviews": 14},
        decisions={
            "mode": "hdp",
            "tier_b": {"M-5": "on", "M-6": "off", "M-8": "shadow"},
            "max_tier_b_rulings_per_day": 10,
            "pause_tier_b_on_any_overturn": True,
        },
        quota={"resume_after_usage_limit": False, "restarts_per_hour": 3},
    )
    assert _load(tmp_path, wide) == wide
    low = _data(
        concurrency={"max_claude_workers": 1, "max_codex_reviews": 1},
        quota={"resume_after_usage_limit": False, "restarts_per_hour": 0},
    )
    low["decisions"]["max_tier_b_rulings_per_day"] = 0
    assert _load(tmp_path, low) == low
    assert CHARTER_SCHEMA.is_file(), "the charter schema is absent"
    schema = json.loads(CHARTER_SCHEMA.read_text(encoding="utf-8"))
    assert schema["$schema"] == "https://json-schema.org/draft/2020-12/schema"
    assert set(schema["properties"]) == TOP_KEYS
    nodes = _object_nodes(schema)
    assert len(nodes) >= 7, (
        "top, grouping, backends, concurrency, decisions, tier_b, quota"
    )
    for node in nodes:
        assert node.get("additionalProperties") is False, sorted(node["properties"])


@pytest.mark.parametrize(
    "pointer",
    [
        "/extra",
        "/groupings/0/extra",
        "/backends/extra",
        "/concurrency/extra",
        "/decisions/extra",
        "/decisions/tier_b/M-7",
        "/quota/extra",
    ],
    ids=["top", "grouping", "backends", "conc", "decisions", "tier_b", "quota"],
)
def test_f2p_ac929_2_extra_key_refused(tmp_path: Path, pointer: str) -> None:
    """An unknown key is refused at every level."""
    load = _charter_fn("load")
    load(_file(tmp_path, _dump(_data())))
    path = _file(tmp_path, _dump(_set(pointer, "off")))
    _refused_prefix(lambda: load(path), "charter_bad:schema:")


@pytest.mark.parametrize("key", sorted(TOP_KEYS))
def test_f2p_ac929_2_missing_key_refused(tmp_path: Path, key: str) -> None:
    """Each key of the charter is required."""
    load = _charter_fn("load")
    data = _data()
    del data[key]
    path = _file(tmp_path, _dump(data))
    _refused_prefix(lambda: load(path), "charter_bad:schema:")


@pytest.mark.parametrize("key", ["executors_per_lane", "borrow"])
def test_f2p_ac929_2_lane_keys_retired(tmp_path: Path, key: str) -> None:
    """AG-D1 retires the lane keys: they are not keys at any level of the schema."""
    load = _charter_fn("load")
    for pointer in (f"/{key}", f"/concurrency/{key}"):
        path = _file(tmp_path, _dump(_set(pointer, 1)))
        _refused_prefix(lambda path=path: load(path), "charter_bad:schema:")
    assert CHARTER_SCHEMA.is_file(), "the charter schema is absent"
    schema = json.loads(CHARTER_SCHEMA.read_text(encoding="utf-8"))
    for node in _object_nodes(schema):
        assert key not in node["properties"]


def test_f2p_ac929_2_order_rule_advisory(tmp_path: Path) -> None:
    """``order_rule`` is free text that changes no verified limit."""
    fx = _build(tmp_path)
    first = _check_new(fx, order_rule="FX1 before FX2")
    second = _check_new(fx, order_rule="any words: FX2 first, 9 workers")
    assert _limits(first) == _limits(second)
    path = _file(tmp_path, _dump(_data(order_rule=["FX2", "FX1"])))
    _refused(lambda: _charter_fn("load")(path), "charter_bad:schema:/order_rule")


def test_f2p_ac929_2_reviews_above_start_value_accepted(tmp_path: Path) -> None:
    """D-17: 14 is a start value, so a charter can set more reviews."""
    fx = _build(tmp_path)
    for reviews in (14, 15, 50):
        conc = {"max_claude_workers": 1, "max_codex_reviews": reviews}
        result = _check_new(fx, concurrency=conc)
        assert _limit(result, "max_codex_reviews") == reviews


def test_f2p_ac929_2_reviews_zero_refused(tmp_path: Path) -> None:
    """Zero reviews, a negative number and a non-integer are refused."""
    load = _charter_fn("load")
    for value in (0, -1, 1.5, "1", True):
        path = _file(tmp_path, _dump(_set("/concurrency/max_codex_reviews", value)))
        _refused(
            lambda path=path: load(path),
            "charter_bad:schema:/concurrency/max_codex_reviews",
        )


@pytest.mark.parametrize(
    ("pointer", "values"),
    [
        ("/charter", ("campaign-charter/2", 1)),
        ("/id", ("", "Upper", "-a", "a_b", "a" * 65)),
        ("/sessions", ([], ["FX1", "FX1"])),
        ("/expires", ("2099-12-31", "2099-12-31T23:59:59+00:00", "none")),
        ("/groupings/0/sha256", ("sha256:ab", "none")),
        ("/backends/default", ("api-key",)),
        ("/backends/allowed/1", ("api-key",)),
        ("/concurrency/max_claude_workers", (0, 5, True)),
        ("/decisions/mode", ("human-all", "auto")),
        ("/decisions/tier_b/M-5", ("maybe",)),
        ("/decisions/max_tier_b_rulings_per_day", (-1, 11)),
        ("/decisions/pause_tier_b_on_any_overturn", (False,)),
        ("/quota/resume_after_usage_limit", ("yes",)),
        ("/quota/restarts_per_hour", (-1, 4)),
        ("/commits", ("invocation",)),
        ("/push", ("ask", "standing-grant")),
    ],
    ids=lambda value: value[1:].replace("/", ".") if isinstance(value, str) else "v",
)
def test_f2p_ac929_2_bounds_refused(
    tmp_path: Path, pointer: str, values: tuple[Any, ...]
) -> None:
    """A value outside its bound is refused with its JSON pointer."""
    load = _charter_fn("load")
    for value in values:
        path = _file(tmp_path, _dump(_set(pointer, value)))
        _refused(lambda path=path: load(path), f"charter_bad:schema:{pointer}")


def test_f2p_ac929_2_unquoted_yaml_values_refused(tmp_path: Path) -> None:
    """A bare ``off`` is a YAML boolean and a bare time is a YAML timestamp: both refused."""
    load = _charter_fn("load")
    text = _dump(_data())
    bare_off = text.replace("M-5: 'off'", "M-5: off")
    bare_time = text.replace(f"expires: '{FAR}'", f"expires: {FAR}")
    assert bare_off != text and bare_time != text
    for changed, pointer in (
        (bare_off, "/decisions/tier_b/M-5"),
        (bare_time, "/expires"),
    ):
        path = _file(tmp_path, changed)
        _refused(lambda path=path: load(path), f"charter_bad:schema:{pointer}")


@pytest.mark.parametrize(
    "content",
    [b"", b"- a\n- b\n", b"a: [1\n", b"\xff\xfe\x00", b"!!python/object:x.Y {}\n"],
    ids=["empty", "list", "syntax", "bytes", "tag"],
)
def test_f2p_ac929_2_malformed_file_refused(tmp_path: Path, content: bytes) -> None:
    """A file that is not a YAML mapping is a ``charter_bad`` refusal, never a traceback."""
    load = _charter_fn("load")
    path = _file(tmp_path, content)
    _refused_prefix(lambda: load(path), "charter_bad:")
    _refused_prefix(lambda: load(tmp_path / "absent.charter.yaml"), "charter_bad:")


# ---------------------------------------------------------------------------
# AC-929.3 — the charter only tightens
# ---------------------------------------------------------------------------


def _widen_decisions(fx: bf.Fixture) -> dict[str, Any]:
    tight = {**fx.block, "decisions": "human-all", "tightened_from": "grouping"}
    _recarry(fx, tight)
    return {}


def _widen_commits_no_grant(_fx: bf.Fixture) -> dict[str, Any]:
    return {"commits": "standing-grant"}


def _widen_commits_manual(fx: bf.Fixture) -> dict[str, Any]:
    _standing_grant(fx)
    _recarry(fx, {**fx.block, "authorization": {"schema": "manual"}})
    return {"commits": "standing-grant"}


def _widen_commits_block(fx: bf.Fixture) -> dict[str, Any]:
    _standing_grant(fx)
    tight = {**fx.block, "commit_exec": False, "tightened_from": "grouping"}
    _recarry(fx, tight, task_block=tight, grouping_values=fx.block)
    return {"commits": "standing-grant"}


def _widen_commits_line(fx: bf.Fixture) -> dict[str, Any]:
    _standing_grant(fx)
    _recarry(fx, fx.block, grouping_values={**fx.block, "commit_exec": False})
    return {"commits": "standing-grant"}


def _scoped_grant(fx: bf.Fixture) -> None:
    """Put a grouping-scoped standing grant that ends on 2099-12-30 in the plan's block."""
    offer = fx.standing_offer([bf.PLAN, bf.PLAN_B], expires="2099-12-30")
    _recarry(fx, fx.present_and_accept(values=offer))


def _widen_expires(fx: bf.Fixture) -> dict[str, Any]:
    _scoped_grant(fx)
    return {"expires": "2099-12-31T00:00:00Z"}


def _widen_backend_enum(_fx: bf.Fixture) -> dict[str, Any]:
    return {
        "backends": {
            "default": "subscription-p",
            "allowed": ["subscription-p", "api-key"],
        }
    }


def _widen_backend_default(_fx: bf.Fixture) -> dict[str, Any]:
    return {
        "backends": {"default": "vscode-attended", "allowed": ["subscription-p"]},
    }


@pytest.mark.parametrize(
    ("prepare", "reason"),
    [
        (_widen_decisions, "charter_widens:decisions"),
        (_widen_commits_no_grant, "charter_widens:commits"),
        # D-9: the framework refuses each manual plan as ``charter_widens:decisions``.
        (_widen_commits_manual, "charter_widens:decisions"),
        (_widen_commits_block, "charter_widens:commits"),
        (_widen_commits_line, "charter_widens:commits"),
        (_widen_expires, "charter_widens:expires"),
        (_widen_backend_enum, "charter_bad:schema:/backends/allowed/1"),
        (_widen_backend_default, "charter_bad:backend_default_not_allowed"),
    ],
    ids=[
        "decisions",
        "commits-no-grant",
        "commits-manual",
        "commits-block",
        "commits-line",
        "expires",
        "backend-enum",
        "backend-default",
    ],
)
def test_f2p_ac929_3_widening_refused(
    tmp_path: Path, prepare: Callable[[bf.Fixture], dict[str, Any]], reason: str
) -> None:
    """Each widening is refused, although the line for the charter is typed."""
    fx = _build(tmp_path)
    over = prepare(fx)
    path = _write(fx, **over)
    uid = _typed(fx, path)
    _refused(lambda: _check(fx, path, uid), reason)


def test_f2p_ac929_3_within_ceiling_accepted(tmp_path: Path) -> None:
    """A charter at its ceiling is accepted: a live grant, and the last second of the day."""
    fx = _build(tmp_path)
    result = _check_new(fx, commits="none")
    assert _limit(result, "expires") == FAR
    _standing_grant(fx)
    _check_new(fx, commits="standing-grant")
    _scoped_grant(fx)
    last = "2099-12-30T23:59:59Z"
    assert _limit(_check_new(fx, expires=last), "expires") == last


def test_f2p_ac929_3_commits_none_over_manual_plan(tmp_path: Path) -> None:
    """A manual plan is refused as ``charter_widens:decisions``, also with ``commits: none``.

    D-9: in the framework a manual plan grants no decision authority, so every charter
    over it widens the decisions.
    """
    fx = _build(tmp_path)
    _recarry(fx, {**fx.block, "authorization": {"schema": "manual"}})
    words = _refusal_words(lambda: _check_new(fx, commits="none"))
    assert "charter_widens:decisions" in words, words


def test_f2p_ac929_3_no_line_no_grouping_ceiling(tmp_path: Path) -> None:
    """A plan with no line, no block or no ``task.md`` gives its session no ceiling."""
    fx = _build(tmp_path)
    _recarry(fx, fx.block, plan=bf.PLAN_B, grouping_line=False)
    legacy, absent = "2026-10-17-legacy-plan", "2026-10-17-absent-plan"
    fx.write_text(f"docs/execution/plans/{legacy}/task.md", f"# Task: {legacy}\n")
    second = ".agent/context/grouping/second-session-grouping.md"
    text = "\n".join(
        [
            "# Second grouping",
            "",
            f"### Session GX1 — {legacy}",
            "",
            f"### Session GX2 — {absent}",
            "",
        ]
    )
    fx.write_text(second, text)
    refs = [_grouping_ref(fx), {"path": second, "sha256": _digest(text)}]
    for sessions in (["FX2"], ["GX1"], ["GX2"], ["FX1", "FX2", "GX1", "GX2"]):
        result = _check_new(fx, sessions=sessions, groupings=refs)
        assert _limit(result, "expires") == FAR


def _drop_carriers(fx: bf.Fixture, plan: str) -> None:
    """Remove both carriers of ``plan``, as before its plan session."""
    for name in ("task.md", "implementation-plan.md"):
        (fx.repo / "docs" / "execution" / "plans" / plan / name).unlink()


def _tighten_task(fx: bf.Fixture) -> dict[str, Any]:
    tight = {**fx.block, "decisions": "human-all", "tightened_from": "grouping"}
    _recarry(fx, fx.block, task_block=tight, grouping_values=fx.block)
    return {}


def _tighten_plan(fx: bf.Fixture) -> dict[str, Any]:
    tight = {**fx.block, "decisions": "human-all", "tightened_from": "grouping"}
    _recarry(fx, tight, task_block=fx.block, grouping_values=fx.block)
    return {}


def _tighten_block_no_line(fx: bf.Fixture) -> dict[str, Any]:
    tight = {**fx.block, "decisions": "human-all", "tightened_from": "grouping"}
    _recarry(fx, tight, plan=bf.PLAN_B, grouping_line=False)
    return {"sessions": ["FX2"]}


def _line_human_all_no_carrier(fx: bf.Fixture) -> dict[str, Any]:
    tight = {**fx.block, "decisions": "human-all", "tightened_from": "grouping"}
    _recarry(fx, tight)
    _drop_carriers(fx, bf.PLAN)
    return {}


def _line_no_commits_no_carrier(fx: bf.Fixture) -> dict[str, Any]:
    _standing_grant(fx)
    _recarry(fx, fx.block, grouping_values={**fx.block, "commit_exec": False})
    _drop_carriers(fx, bf.PLAN)
    return {"commits": "standing-grant"}


@pytest.mark.parametrize(
    ("prepare", "reason"),
    [
        (_tighten_task, "charter_widens:decisions"),
        (_tighten_plan, "charter_widens:decisions"),
        (_tighten_block_no_line, "charter_widens:decisions"),
        (_line_human_all_no_carrier, "charter_widens:decisions"),
        (_line_no_commits_no_carrier, "charter_widens:commits"),
    ],
    ids=[
        "task-under-hdp-line",
        "plan-under-hdp-line",
        "block-without-line",
        "line-without-carrier",
        "commits-line-without-carrier",
    ],
)
def test_f2p_ac929_3_effective_restrictions_bind(
    tmp_path: Path, prepare: Callable[[bf.Fixture], dict[str, Any]], reason: str
) -> None:
    """A tighter carrier binds, and a grouping line binds before the plan has a carrier."""
    fx = _build(tmp_path)
    over = prepare(fx)
    path = _write(fx, **over)
    uid = _typed(fx, path)
    _refused(lambda: _check(fx, path, uid), reason)


def test_f2p_ac929_3_line_without_carrier_accepted(tmp_path: Path) -> None:
    """A line that the charter does not widen is accepted before the plan has a carrier."""
    fx = _build(tmp_path)
    _drop_carriers(fx, bf.PLAN)
    result = _check_new(fx)
    assert _limit(result, "expires") == FAR
    bad = fx.grouping_path.read_bytes().decode("utf-8").replace("push=never", "push=x")
    _refused_prefix(
        lambda: _allowance(fx, _data(), {GROUPING_REL: bad}),
        "charter_bad:grouping_line:",
    )


def test_f2p_ac929_3_session_not_in_grouping_refused(tmp_path: Path) -> None:
    """A session that no charter grouping, or that two of them, name is refused."""
    fx = _build(tmp_path)
    text = fx.grouping_path.read_bytes().decode("utf-8")
    data = _data(sessions=["FX1", "FX9"], groupings=[_grouping_ref(fx)])
    _refused(
        lambda: _allowance(fx, data, {GROUPING_REL: text}),
        "charter_bad:session_not_in_grouping:FX9",
    )
    path = _write(fx, sessions=["FX1", "FX9"])
    uid = _typed(fx, path)
    _refused(lambda: _check(fx, path, uid), "charter_bad:session_not_in_grouping:FX9")
    second = ".agent/context/grouping/second-session-grouping.md"
    again = f"# Second grouping\n\n### Session FX1 — {bf.PLAN}\n"
    fx.write_text(second, again)
    refs = [_grouping_ref(fx), {"path": second, "sha256": _digest(again)}]
    path = _write(fx, sessions=["FX1"], groupings=refs)
    uid = _typed(fx, path)
    _refused(lambda: _check(fx, path, uid), "charter_bad:session_not_in_grouping:FX1")
    assert _allowance(fx, _data(sessions=["FX1"]), {GROUPING_REL: text}) is None


def test_f2p_ac929_3_grouping_line_refusal_passed_on(tmp_path: Path) -> None:
    """A line that ``grouping_line_sigma`` refuses is ``charter_bad:grouping_line:``."""
    fx = _build(tmp_path)
    text = fx.grouping_path.read_bytes().decode("utf-8")
    _refused_prefix(
        lambda: _allowance(
            fx, _data(), {GROUPING_REL: text.replace("push=never", "push=now")}
        ),
        "charter_bad:grouping_line:",
    )
    auth = fx.block["authorization"]
    stale = text.replace(str(auth["message_uuid"]), str(uuid.uuid4()))
    assert stale != text
    _refused_prefix(
        lambda: _allowance(fx, _data(), {GROUPING_REL: stale}),
        "charter_bad:grouping_line:",
    )


def test_f2p_ac929_3_never_authorizes_tier_c(tmp_path: Path) -> None:
    """No key names a tier C act, push is never, and a check grants and writes nothing."""
    fx = _build(tmp_path)
    load = _charter_fn("load")
    for key in TIER_C_KEYS:
        for value in ("allowed", True):
            path = _file(tmp_path, _dump(_set(f"/{key}", value)))
            _refused_prefix(lambda path=path: load(path), "charter_bad:schema:")
    for value in ("allowed", "ask", "standing-grant", True, None):
        path = _file(tmp_path, _dump(_set("/push", value)))
        _refused(lambda path=path: load(path), "charter_bad:schema:/push")
    path = _write(fx, push="allowed")
    uid = _typed(fx, path)
    _refused(lambda: _check(fx, path, uid), "charter_bad:schema:/push")
    before = fx.store_snapshot()
    path = _write(fx)
    uid = _typed(fx, path)
    result = _check(fx, path, uid)
    names = set(result) if isinstance(result, Mapping) else set(vars(result))
    assert not names & ({"push"} | set(TIER_C_KEYS))
    assert fx.store_snapshot() == before
    code, out = fx.run("standing", "--session", fx.session, "--message-uuid", uid)
    assert (code, out.get("result")) == (1, "refused"), out


def test_p2p_ac929_3_fixture_carriers_are_real(tmp_path: Path) -> None:
    """The fixture's line, grants and opt-outs are data that run-parameters accepts today."""
    fx = _build(tmp_path)
    rp = _rp()
    text = fx.grouping_path.read_bytes().decode("utf-8")
    auth = fx.block["authorization"]
    sigma = rp.grouping_line_sigma(text, bf.PLAN, auth)
    assert sigma is not None and sigma["decisions"] == "hdp"
    assert rp.grouping_line_sigma(text, bf.PLAN_B, auth) is None
    with bf.patched_environ(fx.env()):
        repo = rp._open_repo(fx.repo)
        assert rp.standing_authority(repo, bf.PLAN, "exec_commit") is None
    uid = _standing_grant(fx)
    with bf.patched_environ(fx.env()):
        repo = rp._open_repo(fx.repo)
        for plan in (bf.PLAN, bf.PLAN_B):
            live = rp.standing_authority(repo, plan, "exec_commit")
            assert live is not None and live["message_uuid"] == uid
    _scoped_grant(fx)
    text = fx.grouping_path.read_bytes().decode("utf-8")
    task = fx.task_path().read_text(encoding="utf-8")
    block = yaml.safe_load(task.split("---\n")[1])["run_parameters"]
    assert str(block["authorization"]["expires"]) == "2099-12-30"
    assert rp.grouping_line_sigma(text, bf.PLAN, block["authorization"]) is not None
    _recarry(fx, {**fx.block, "authorization": {"schema": "manual"}})
    with bf.patched_environ(fx.env()):
        repo = rp._open_repo(fx.repo)
        with pytest.raises(rp.Refusal) as info:
            rp.standing_authority(repo, bf.PLAN, "exec_commit")
    assert (info.value.reason, info.value.detail) == ("standing_opt_out", "manual")


# ---------------------------------------------------------------------------
# AC-929.4 — the grouping hash and the expiry
# ---------------------------------------------------------------------------


def test_f2p_ac929_4_grouping_sha_mismatch_refused(tmp_path: Path) -> None:
    """A grouping edit outside Session Progress, or a missing grouping, fails the check."""
    fx = _build(tmp_path)
    path = _write(fx)
    uid = _typed(fx, path)
    _check(fx, path, uid)
    before = fx.grouping_path.read_bytes()
    progress = before.replace(b"| FX1 | pending |", b"| FX1 | done |")
    assert progress != before
    fx.grouping_path.write_bytes(progress)
    _check(fx, path, uid)
    reason = f"charter_bad:grouping_sha:{GROUPING_REL}"
    fx.grouping_path.write_bytes(before.replace(b"Routing: fixture", b"Routing: other"))
    _refused(lambda: _check(fx, path, uid), reason)
    fx.grouping_path.unlink()
    _refused_prefix(lambda: _check(fx, path, uid), "charter_bad:")
    fx.grouping_path.write_bytes(before)
    _check(fx, path, uid)


def test_f2p_ac929_4_each_grouping_is_hashed(tmp_path: Path) -> None:
    """The second grouping of a charter is hashed too, and the refusal names it."""
    fx = _build(tmp_path)
    second = ".agent/context/grouping/second-session-grouping.md"
    fx.write_text(second, "# Second grouping\n")
    wrong = {"path": second, "sha256": _digest("# Another text\n")}
    path = _write(fx, groupings=[_grouping_ref(fx), wrong])
    uid = _typed(fx, path)
    _refused(lambda: _check(fx, path, uid), f"charter_bad:grouping_sha:{second}")


def test_f2p_ac929_4_expired_refused(tmp_path: Path) -> None:
    """A passed ``expires`` is refused; the clock is the store clock."""
    fx = _build(tmp_path)
    path = _write(fx, expires=PAST)
    uid = _typed(fx, path)
    _refused(lambda: _check(fx, path, uid), "charter_bad:expired")
    result = _check_new(fx, expires=STORE_CLOCK_OPEN)
    assert _limit(result, "expires") == STORE_CLOCK_OPEN


def test_f2p_ac929_4_impossible_date_refused(tmp_path: Path) -> None:
    """An ``expires`` with the right shape that is no date is refused, with no traceback."""
    fx = _build(tmp_path)
    path = _write(fx, expires="2099-02-31T00:00:00Z")
    uid = _typed(fx, path)
    _refused_prefix(lambda: _check(fx, path, uid), "charter_bad:")


def test_f2p_ac929_4_check_order(tmp_path: Path) -> None:
    """The order is schema, typed line, grouping hash, expiry, then the ceiling."""
    fx = _build(tmp_path)
    wrong = {"path": GROUPING_REL, "sha256": _digest("another text")}
    bad: dict[str, Any] = {
        "push": "allowed",
        "groupings": [wrong],
        "expires": PAST,
        "commits": "standing-grant",
    }
    stale = fx.add_human("proceed")
    path = _write(fx, **bad)
    _refused(lambda: _check(fx, path, stale), "charter_bad:schema:/push")
    del bad["push"]
    path = _write(fx, **bad)
    _refused(lambda: _check(fx, path, stale), "charter_bad:not_a_charter_line")
    uid = _typed(fx, path)
    _refused(lambda: _check(fx, path, uid), f"charter_bad:grouping_sha:{GROUPING_REL}")
    del bad["groupings"]
    path = _write(fx, **bad)
    uid = _typed(fx, path)
    _refused(lambda: _check(fx, path, uid), "charter_bad:expired")
    del bad["expires"]
    path = _write(fx, **bad)
    uid = _typed(fx, path)
    _refused(lambda: _check(fx, path, uid), "charter_widens:commits")


def _sections(progress: str, tail: str = "end", intro: str = "intro") -> str:
    """A grouping text with a Session Progress section between two others."""
    return (
        f"# Grouping\n\n## Intro\n\n{intro}\n\n"
        f"{PROGRESS_HEADING}\n\n{progress}\n\n## Tail\n\n{tail}\n"
    )


def test_f2p_ac929_4_hash_excludes_session_progress() -> None:
    """The section from its heading up to the next ``## `` heading is not hashed."""
    digest = _charter_fn("grouping_digest")
    base = digest(_sections("| FX1 | pending |"))
    assert base == _digest(_sections("| FX1 | pending |"))
    assert base == digest(_sections("| FX1 | done |"))
    assert base == digest(_sections("### Cursor\n\n#### Deep\n\nFX2"))
    at_end = f"# Grouping\n\n{PROGRESS_HEADING}\n"
    assert digest(f"{at_end}\n| FX1 | pending |\n") == digest(f"{at_end}\n### More\n")
    plain = "# Grouping\n\nno progress — none\n"
    assert digest(plain) == f"sha256:{_sha256(plain.encode('utf-8'))}"
    fixture = "\n".join(["# G", "", PROGRESS_HEADING, "", "x", "", "## T", "", "y", ""])
    kept = "# G\n\n## T\n\ny\n"
    assert digest(fixture) == f"sha256:{_sha256(kept.encode('utf-8'))}"


def test_f2p_ac929_4_edit_outside_progress_changes_hash() -> None:
    """An edit before or after the section, or in a section like it, changes the hash."""
    digest = _charter_fn("grouping_digest")
    base = digest(_sections("p"))
    changed = {
        digest(_sections("p", tail="other")),
        digest(_sections("p", intro="other")),
        digest(_sections("p").replace("# Grouping", "# Groupings", 1)),
        digest(_sections("p").replace("## Tail", "## Other")),
    }
    assert base not in changed and len(changed) == 4
    like = "# Grouping\n\n## Session Progress Notes\n\nnote\n"
    assert digest(like) != digest(like.replace("note", "other"))
    deeper = "# Grouping\n\n### Session Progress\n\nnote\n"
    assert digest(deeper) != digest(deeper.replace("note", "other"))


def test_f2p_ac929_4_progress_heading_matches_orch() -> None:
    """Both tools use one heading, and ``orch_charter`` runs without ``orch`` (R1-F6)."""
    module = _charter_module()
    orch = importlib.import_module("tools.orch")
    assert getattr(module, "PROGRESS_HEADING", None) == orch.PROGRESS_HEADING
    assert orch.PROGRESS_HEADING == PROGRESS_HEADING
    names: set[str] = set()
    for node in ast.walk(ast.parse(CHARTER_MODULE.read_text(encoding="utf-8"))):
        if isinstance(node, ast.Import):
            names |= {alias.name for alias in node.names}
        elif isinstance(node, ast.ImportFrom):
            base = node.module or ""
            if node.level or base == "tools":
                prefix = f"{base}." if base and base != "tools" else ""
                names |= {f"{prefix}{alias.name}" for alias in node.names}
            else:
                names.add(base)
    allowed = CHARTER_IMPORTS | {f"tools.{name}" for name in CHARTER_IMPORTS}
    stdlib = set(importlib.import_module("sys").stdlib_module_names)
    other = {
        name
        for name in names
        if name not in allowed and name.split(".")[0] not in allowed | stdlib
    }
    assert not other, sorted(other)


# ---------------------------------------------------------------------------
# AC-929.5 — a change needs a new typed line
# ---------------------------------------------------------------------------


def test_f2p_ac929_5_new_charter_needs_new_line(tmp_path: Path) -> None:
    """The line of one charter does not authorize another one."""
    fx = _build(tmp_path)
    first = _write(fx)
    uid = _typed(fx, first)
    _check(fx, first, uid)
    second = _write(fx, name="second-campaign")
    _refused(lambda: _check(fx, second, uid), "charter_bad:charter_path_mismatch")
    _check(fx, second, _typed(fx, second))
    _check(fx, first, uid)


def test_f2p_ac929_5_extended_expiry_needs_new_line(tmp_path: Path) -> None:
    """A later ``expires`` ends the authority of the old line."""
    fx = _build(tmp_path)
    path = _write(fx, expires="2099-12-30T00:00:00Z")
    uid = _typed(fx, path)
    _check(fx, path, uid)
    path = _write(fx, expires=FAR)
    _refused(lambda: _check(fx, path, uid), "charter_bad:charter_sha_mismatch")
    result = _check(fx, path, _typed(fx, path))
    assert _limit(result, "expires") == FAR


@pytest.mark.parametrize("key", ["M-5", "M-6", "M-8"])
def test_f2p_ac929_5_tier_b_change_needs_new_line(tmp_path: Path, key: str) -> None:
    """Each tier B change, a tighter one too, ends the authority of the old line."""
    fx = _build(tmp_path)
    path = _write(fx)
    uid = _typed(fx, path)
    _check(fx, path, uid)
    decisions = copy.deepcopy(_data()["decisions"])
    old = decisions["tier_b"][key]
    for value in {"off", "shadow", "on"} - {old}:
        decisions["tier_b"][key] = value
        path = _write(fx, decisions=decisions)
        _refused(lambda: _check(fx, path, uid), "charter_bad:charter_sha_mismatch")
    result = _check(fx, path, _typed(fx, path))
    assert _limit(result, "tier_b") == decisions["tier_b"]


# ---------------------------------------------------------------------------
# AC-929.4 and AC-929.6 — the command line (row 929-G2)
# ---------------------------------------------------------------------------


def _argv(fx: bf.Fixture, uid: str, session: str | None = None) -> list[str]:
    return ["--session", session or fx.session, "--message", uid]


def test_f2p_ac929_6_cli_charter_check_ok(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    """``charter check`` prints ``charter_ok``, the id, the sha and the limits, exit 0."""
    fx = _build(tmp_path)
    path = _write(fx)
    uid = _typed(fx, path)
    monkeypatch.chdir(fx.repo)
    rel = _charter_rel("fixture-campaign")
    capsys.readouterr()
    code = _orch(fx, "charter", "check", rel, *_argv(fx, uid))
    out, err = capsys.readouterr()
    assert code == 0, (out, err)
    sha = _sha256(path.read_bytes())
    lines = [line.strip() for line in out.splitlines()]
    assert f"charter_ok fixture-campaign sha256:{sha}" in lines, out
    for name in LIMIT_KEYS:
        assert name in out, (name, out)
    code = _orch(fx, "charter", "check", rel, "--session", fx.session)
    assert code == 2
    code = _orch(fx, "charter", "check", rel, "--message", uid)
    assert code == 2


@pytest.mark.parametrize(
    ("case", "reason"),
    [
        ("headless", "charter_bad:not_typed"),
        ("words", "charter_bad:not_a_charter_line"),
        ("edited", "charter_bad:charter_sha_mismatch"),
        ("grouping", f"charter_bad:grouping_sha:{GROUPING_REL}"),
        ("expired", "charter_bad:expired"),
        ("push", "charter_bad:schema:/push"),
        ("widens", "charter_widens:commits"),
        ("absent", "charter_bad:"),
    ],
    ids=lambda value: value if ":" not in value else "",
)
def test_f2p_ac929_6_cli_refusal_exits_2_and_starts_nothing(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    case: str,
    reason: str,
) -> None:
    """Both verbs print the reason and exit 2; ``eligible`` then lists no session."""
    fx = _build(tmp_path)
    over: dict[str, Any] = {
        "expired": {"expires": PAST},
        "push": {"push": "allowed"},
        "widens": {"commits": "standing-grant"},
    }.get(case, {})
    path = _write(fx, **over)
    session = fx.session
    uid = _typed(fx, path)
    if case == "headless":
        session = str(uuid.uuid4())
        uid = _p_record(fx, session, _line(fx, path))
    elif case == "words":
        uid = fx.add_human("proceed")
    elif case == "edited":
        path.write_bytes(path.read_bytes() + b"# edited\n")
    elif case == "grouping":
        data = fx.grouping_path.read_bytes()
        fx.grouping_path.write_bytes(data.replace(b"Routing: fixture", b"Routing: x"))
    elif case == "absent":
        path.unlink()
    monkeypatch.chdir(fx.repo)
    capsys.readouterr()
    code = _orch(fx, "charter", "check", str(path), *_argv(fx, uid, session))
    out, err = capsys.readouterr()
    assert reason in out, (out, err)
    assert code == 2 and "charter_ok" not in out and "Traceback" not in err, (out, err)
    for extra in ((), ("--json",)):
        code = _orch(
            fx,
            "eligible",
            "--grouping",
            str(fx.grouping_path),
            "--repo",
            str(fx.repo),
            "--cards-dir",
            str(tmp_path / "no-cards"),
            "--charter",
            str(path),
            *_argv(fx, uid, session),
            *extra,
        )
        out, err = capsys.readouterr()
        assert reason in out, (out, err)
        assert code == 2 and "Traceback" not in err, (out, err)
        assert "eligible:" not in out and '"eligible"' not in out, out
        assert "FX1" not in out and "FX2" not in out, out


def test_f2p_ac929_6_cli_version_refusal_record(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    """A wrong charter version exits 2 and logs ``charter_refused`` with the four fields."""
    fx = _build(tmp_path)
    path = _write(fx, charter="campaign-charter/2")
    uid = _typed(fx, path)
    monkeypatch.chdir(fx.repo)
    capsys.readouterr()
    code = _orch(fx, "charter", "check", str(path), *_argv(fx, uid))
    out, err = capsys.readouterr()
    assert "charter_bad:schema:/charter" in out, (out, err)
    assert code == 2
    records: list[dict[str, Any]] = []
    for line in (out + "\n" + err).splitlines():
        if line.strip().startswith("{"):
            value = json.loads(line)
            if "charter_refused" in value.values():
                records.append(value)
    assert len(records) == 1, (out, err)
    record = records[0]
    assert isinstance(record["limit_name"], str) and record["limit_name"]
    assert record["configured_value"] == "campaign-charter/1"
    assert record["observed_value"] == "campaign-charter/2"
    assert record["window"] == "per call"
