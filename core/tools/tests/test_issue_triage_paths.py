"""Tests for the issue-triage path fixes (MEU-907, session RX6).

Known issues covered (KI_IDS): DISCOVER-SCANS-IGNORED-TREES and
TRIAGE-VERIFY-PROSE-RESOLUTION-PATH.

- discover must skip the IGNORED_TREE_NAMES directories (.venv-build, .serena,
  _inspiration, .tmp, out) at any depth and files with the PICKLE_SUFFIX
  (.pkl, any case): AC-1, AC-2, AC-5.
- verify --deep must check only a PATH_LIKE resolution_path and must still
  report a real missing path: AC-3, AC-4, AC-6.

Every fixture tree lives under pytest's tmp_path; no test reads the real
repository tree.
"""

from __future__ import annotations

import importlib.util
import re
from pathlib import Path
from types import ModuleType
from typing import Any

import pytest

from tools.issue_triage import verify as verify_mod
from tools.issue_triage.discover import scan_todos
from tools.issue_triage.model import save

# One comment line that the scanner reports in any source file.
MARKER_LINE = "# TODO: rx6 fixture marker\n"  # noqa: placeholder

# implementation-plan.md §Named Statements: IGNORED_TREE_NAMES at the top
# level and nested (ui/out), as relative POSIX paths of one marker file each.
IGNORED_TREE_FILES = (
    ".venv-build/lib/site.py",
    ".serena/cache/memo.py",
    "_inspiration/notes/idea.py",
    ".tmp/scratch.py",
    "out/bundle.py",
    "ui/out/main.py",
)

# Names that only share a prefix or a stem with an ignored name: they must
# still be scanned (an exact segment match, not a prefix match).
CONTROL_FILES = (
    "src/keep.py",
    "outputs/keep.py",
    "inspiration/keep.py",
    "out_of_tree/keep.py",
)

PICKLE_FILES = ("pickles/a.pkl", "pickles/B.PKL")
PICKLE_SIBLING = "pickles/a.py"

_CLI_PATH = Path(__file__).resolve().parents[2] / "tools" / "issue_triage.py"
_CANDIDATE_LINE_RE = re.compile(r"^\s+[A-Z]+ (?P<path>\S+):\d+ -- ")


# ─── Helpers ──────────────────────────────────────────────────────────────


def _write(root: Path, rel: str, text: str = MARKER_LINE) -> None:
    """Write one fixture file at root/rel, creating its parent folders."""
    target = root / rel
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(text, encoding="utf-8")


def _build_discover_tree(root: Path) -> None:
    """Write the marker into every ignored tree, every control and the pickles."""
    for rel in IGNORED_TREE_FILES + CONTROL_FILES + PICKLE_FILES + (PICKLE_SIBLING,):
        _write(root, rel)


def _found_paths(root: Path) -> set[str]:
    """The POSIX file_path set that scan_todos reports for root."""
    return {
        str(finding["file_path"]).replace("\\", "/") for finding in scan_todos(root)
    }


def _load_cli() -> ModuleType:
    """Load tools/issue_triage.py as a module (the CLI is a script, not a package)."""
    spec = importlib.util.spec_from_file_location("issue_triage_cli_rx6", _CLI_PATH)
    assert spec is not None
    assert spec.loader is not None
    cli = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(cli)
    return cli


def _issue(issue_id: str, resolution_path: str) -> dict[str, Any]:
    """A minimal valid open issue with the given resolution_path."""
    return {
        "id": issue_id,
        "title": f"RX6 fixture {issue_id}",
        "severity": "low",
        "component": "core",
        "status": "open",
        "discovered": "2026-11-05",
        "root_cause": "",
        "blast_radius": "",
        "resolution_path": resolution_path,
    }


PROSE_VALUE = (
    "Run the E2E suite on a host with a display; the sandbox has none, so the "
    "row stays blocked until CI runs it"
)
MISSING_VALUE = "packages/core/missing_b.py"
PRESENT_VALUE = "packages/core/present_c.py"


def _verify_issues(root: Path) -> list[dict[str, Any]]:
    """Issues A (prose), B (path-like, missing), C (path-like, present), D (padded, present)."""
    _write(root, PRESENT_VALUE, "x = 1\n")
    return [
        _issue("RX6-A", PROSE_VALUE),
        _issue("RX6-B", MISSING_VALUE),
        _issue("RX6-C", PRESENT_VALUE),
        _issue("RX6-D", f"  {PRESENT_VALUE}  "),
    ]


# ─── discover (AC-1, AC-2, AC-5) ──────────────────────────────────────────


class TestDiscoverIgnoredTrees:
    """scan_todos and the discover CLI skip IGNORED_TREE_NAMES and PICKLE_SUFFIX."""

    @pytest.mark.parametrize("ignored", IGNORED_TREE_FILES)
    def test_ac1_ignored_tree_is_not_scanned(
        self, tmp_path: Path, ignored: str
    ) -> None:
        """AC-1: no finding under an ignored tree; every control is still reported."""
        _build_discover_tree(tmp_path)
        found = _found_paths(tmp_path)
        missing_controls = [c for c in CONTROL_FILES if c not in found]
        assert not missing_controls, f"controls not reported: {missing_controls}"
        assert ignored not in found, f"ignored tree scanned: {ignored}"

    @pytest.mark.parametrize("pickle_file", PICKLE_FILES)
    def test_ac2_pickle_file_is_not_read(
        self, tmp_path: Path, pickle_file: str
    ) -> None:
        """AC-2: a .pkl file is not read in either case; its .py sibling is."""
        _build_discover_tree(tmp_path)
        found = _found_paths(tmp_path)
        assert PICKLE_SIBLING in found, (
            "the .py sibling with the same bytes was not reported"
        )
        assert pickle_file not in found, f"pickle file read: {pickle_file}"

    def test_ac5_cli_discover_dry_run_skips_ignored_paths(
        self, tmp_path: Path, capsys: pytest.CaptureFixture[str]
    ) -> None:
        """AC-5: discover --dry-run prints the control and no ignored or pickle path."""
        tree = tmp_path / "tree"
        _build_discover_tree(tree)
        yaml_path = tmp_path / "known-issues.yaml"
        save({"version": 1, "issues": []}, yaml_path)
        before = yaml_path.read_bytes()

        rc = _load_cli().main(
            ["--yaml", str(yaml_path), "discover", "--root", str(tree), "--dry-run"]
        )

        out = capsys.readouterr().out
        printed = {
            m.group("path").replace("\\", "/")
            for m in (_CANDIDATE_LINE_RE.match(line) for line in out.splitlines())
            if m is not None
        }
        assert rc == 0
        assert yaml_path.read_bytes() == before, "--dry-run changed the YAML"
        assert "src/keep.py" in printed, f"control not printed: {sorted(printed)}"
        leaked = sorted(
            p for p in printed if p in IGNORED_TREE_FILES or p.lower().endswith(".pkl")
        )
        assert not leaked, f"ignored paths printed: {leaked}"


# ─── verify --deep (AC-3, AC-4, AC-6) ─────────────────────────────────────


class TestVerifyPathLike:
    """verify_deep checks only a PATH_LIKE resolution_path."""

    @pytest.mark.parametrize(
        "value",
        [
            "packages/core/nonexistent.py",
            "nonexistent/file.py",
            "tools\\x.py",
            "README.md",
            "  ui/a.tsx  ",
        ],
    )
    def test_ac3_path_like_values(self, value: str) -> None:
        """AC-3: path values are PATH_LIKE."""
        assert verify_mod._is_path_like(value) is True

    @pytest.mark.parametrize(
        "value",
        [
            "",
            "   ",
            PROSE_VALUE,
            "https://example.com/a",
            "MEU-123",
            "deferred",
        ],
    )
    def test_ac3_prose_values_are_not_path_like(self, value: str) -> None:
        """AC-3 negative: empty, prose, URL and bare words are not PATH_LIKE."""
        assert verify_mod._is_path_like(value) is False

    def test_ac4_verify_deep_reports_only_the_missing_path(
        self, tmp_path: Path
    ) -> None:
        """AC-4: one file_missing finding, for B; none for prose A or present C and D."""
        issues = _verify_issues(tmp_path)

        findings = verify_mod.verify_deep(
            {"version": 1, "issues": issues}, project_root=tmp_path
        )

        missing = [f for f in findings if f["type"] == "file_missing"]
        assert [f["issue_id"] for f in missing] == ["RX6-B"], missing
        assert missing[0]["evidence_path"] == str(tmp_path / MISSING_VALUE)

    def test_ac6_cli_verify_deep_skips_prose(
        self,
        tmp_path: Path,
        monkeypatch: pytest.MonkeyPatch,
        capsys: pytest.CaptureFixture[str],
    ) -> None:
        """AC-6: verify --deep prints file_missing for B only and exits 1."""
        issues = _verify_issues(tmp_path)
        yaml_path = tmp_path / "known-issues.yaml"
        save({"version": 1, "issues": issues}, yaml_path)
        monkeypatch.chdir(tmp_path)

        rc = _load_cli().main(["--yaml", str(yaml_path), "verify", "--deep"])

        lines = capsys.readouterr().out.splitlines()
        missing_lines = [ln for ln in lines if "file_missing" in ln]
        assert rc == 1
        assert any("RX6-B" in ln for ln in missing_lines), lines
        reported = [
            i
            for i in ("RX6-A", "RX6-C", "RX6-D")
            if any(i in ln for ln in missing_lines)
        ]
        assert not reported, f"file_missing printed for: {reported}"
