"""
Tests for tools/append_action_log.py — EI5 telemetry action log.

RED-phase tests (module import fails until Green). Maps to EI5 acceptance criteria
(AC-5.1..AC-5.4) and the Boundary Inventory in
docs/execution/plans/2026-06-14-telemetry-pipeline-hardening-v2/implementation-plan.md.

Closes the report→decision→outcome loop: each cadence run records what the
aggregator recommended and the human disposition (acted/deferred/rejected).
"""

from __future__ import annotations

from pathlib import Path

import pytest

from tools import append_action_log as aal

#: The framework registry; ``execution_contract`` is one of its section ids.
REGISTRY = Path(__file__).resolve().parents[2] / ".agent" / "schemas" / "registry.yaml"


def _kwargs(**over):
    base = dict(
        date="2026-06-15",
        report="coverage_20260615_120000.md",
        recommendation="PRUNING_CANDIDATE",
        section="quick_commands",
        disposition="deferred",
        link_notes="deferred to next slim pass",
    )
    base.update(over)
    return base


# ---------------------------------------------------------------------------
# AC-5.2 / AC-5.4: validated append + round-trip
# ---------------------------------------------------------------------------


class TestAppendRow:
    def test_valid_append_roundtrip(self, tmp_path: Path):
        log = tmp_path / "action-log.md"
        aal.append_row(path=log, **_kwargs())
        text = log.read_text(encoding="utf-8")
        assert "quick_commands" in text
        assert "PRUNING_CANDIDATE" in text
        assert "deferred" in text

    def test_creates_file_with_header_if_missing(self, tmp_path: Path):
        log = tmp_path / "action-log.md"
        assert not log.exists()
        aal.append_row(path=log, **_kwargs())
        text = log.read_text(encoding="utf-8")
        # AC-5.1: documented table schema + legend present
        assert "Disposition" in text
        assert "Recommendation" in text

    def test_append_is_additive(self, tmp_path: Path):
        log = tmp_path / "action-log.md"
        aal.append_row(path=log, **_kwargs(section="alpha"))
        aal.append_row(path=log, **_kwargs(section="beta"))
        text = log.read_text(encoding="utf-8")
        assert "alpha" in text and "beta" in text
        # exactly two data rows for these sections
        assert text.count("| 2026-06-15 |") == 2


# ---------------------------------------------------------------------------
# Boundary Inventory: reject invalid input (no silent coercion)
# ---------------------------------------------------------------------------


class TestBoundaryValidation:
    def test_reject_unknown_disposition(self, tmp_path: Path):
        with pytest.raises(ValueError):
            aal.append_row(path=tmp_path / "a.md", **_kwargs(disposition="maybe"))

    def test_reject_unknown_recommendation(self, tmp_path: Path):
        with pytest.raises(ValueError):
            aal.append_row(path=tmp_path / "a.md", **_kwargs(recommendation="PRUNE_IT"))

    def test_reject_malformed_date(self, tmp_path: Path):
        with pytest.raises(ValueError):
            aal.append_row(path=tmp_path / "a.md", **_kwargs(date="06-2026"))

    def test_reject_empty_section(self, tmp_path: Path):
        with pytest.raises(ValueError):
            aal.append_row(path=tmp_path / "a.md", **_kwargs(section="  "))

    def test_reject_empty_report(self, tmp_path: Path):
        with pytest.raises(ValueError):
            aal.append_row(path=tmp_path / "a.md", **_kwargs(report=""))

    def test_link_notes_pipe_and_newline_escaped(self, tmp_path: Path):
        log = tmp_path / "action-log.md"
        aal.append_row(path=log, **_kwargs(link_notes="see a|b\nand c"))
        text = log.read_text(encoding="utf-8")
        # The one data row must not be split by a raw pipe / newline in notes.
        data_rows = [ln for ln in text.splitlines() if ln.startswith("| 2026-06-15 |")]
        assert len(data_rows) == 1
        assert "a|b" not in data_rows[0]  # pipe escaped or replaced
        assert "\\|" in data_rows[0] or "a/b" in data_rows[0] or "a b" in data_rows[0]

    def test_valid_dispositions_and_recommendations_exposed(self):
        assert aal.DISPOSITIONS == {"acted", "deferred", "rejected"}
        assert "PRUNING_CANDIDATE" in aal.RECOMMENDATIONS
        assert "INSUFFICIENT_DATA" in aal.RECOMMENDATIONS

    def test_report_path_traversal_warns_not_fails(self, tmp_path: Path, capsys):
        log = tmp_path / "action-log.md"
        # Warn (not raise) and still append — report is not a bare basename.
        aal.append_row(path=log, **_kwargs(report="../secret.md"))
        err = capsys.readouterr().err
        assert "WARN" in err and "basename" in err
        assert "../secret.md" in log.read_text(encoding="utf-8") or log.exists()

    def test_report_non_md_warns(self, tmp_path: Path, capsys):
        log = tmp_path / "action-log.md"
        aal.append_row(path=log, **_kwargs(report="coverage_x.txt"))
        assert "WARN" in capsys.readouterr().err

    def test_unknown_section_warns(self, tmp_path: Path, capsys):
        log = tmp_path / "action-log.md"
        aal.append_row(
            path=log,
            registry=REGISTRY,
            **_kwargs(section="definitely_not_a_registry_id"),
        )
        err = capsys.readouterr().err
        # The given registry loads → an unknown section is warned.
        assert "WARN" in err and "section" in err

    def test_known_section_no_section_warning(self, tmp_path: Path, capsys):
        log = tmp_path / "action-log.md"
        aal.append_row(
            path=log,
            registry=REGISTRY,
            **_kwargs(report="coverage_x.md", section="execution_contract"),
        )
        err = capsys.readouterr().err
        assert "section" not in err  # execution_contract is a real registry id


# ---------------------------------------------------------------------------
# AC-5.2: main() CLI
# ---------------------------------------------------------------------------


class TestMainCli:
    @pytest.mark.parametrize("missing", ["--path", "--registry"])
    def test_main_without_a_path_argument_exits_2(self, tmp_path: Path, missing: str):
        """``--path`` and ``--registry`` are required and have no default."""
        argv = {
            "--path": str(tmp_path / "a.md"),
            "--registry": str(REGISTRY),
            "--date": "2026-06-15",
            "--report": "r.md",
            "--recommendation": "PRUNING_CANDIDATE",
            "--section": "execution_contract",
            "--disposition": "acted",
        }
        del argv[missing]
        flat = [part for pair in argv.items() for part in pair]
        with pytest.raises(SystemExit) as caught:
            aal.main(flat)
        assert caught.value.code == 2
        assert not (tmp_path / "a.md").exists()

    def test_main_appends_and_exits_0(self, tmp_path: Path):
        log = tmp_path / "action-log.md"
        rc = aal.main(
            [
                "--path",
                str(log),
                "--registry",
                str(REGISTRY),
                "--date",
                "2026-06-15",
                "--report",
                "coverage_x.md",
                "--recommendation",
                "RAREBUT_DECISIVE",
                "--section",
                "skills",
                "--disposition",
                "acted",
                "--link-notes",
                "moved to on-demand",
            ]
        )
        assert rc == 0
        assert "skills" in log.read_text(encoding="utf-8")

    def test_main_rejects_bad_disposition(self, tmp_path: Path):
        with pytest.raises(SystemExit):
            aal.main(
                [
                    "--path",
                    str(tmp_path / "a.md"),
                    "--registry",
                    str(REGISTRY),
                    "--date",
                    "2026-06-15",
                    "--report",
                    "r.md",
                    "--recommendation",
                    "PRUNING_CANDIDATE",
                    "--section",
                    "s",
                    "--disposition",
                    "maybe",
                ]
            )
