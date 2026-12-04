"""
Tests for tools/aggregate_reflections.py — Instruction Coverage Aggregator.

Red-phase tests: written BEFORE the implementation.
Each test maps to an Acceptance Criterion (AC-3.x) from the implementation plan.

These tests use synthetic reflection data and a minimal registry to validate
the aggregator's core behaviors.
"""

from __future__ import annotations

import json
import math
from collections import Counter
from pathlib import Path

import pytest
import yaml

import tools.aggregate_reflections as agg

#: The CLI paths that the framework aggregator requires (no default).
_REQUIRED_ARGS = ["--input", "in", "--registry", "registry.yaml", "--output", "out"]


# ---------------------------------------------------------------------------
# Fixtures
# ---------------------------------------------------------------------------


@pytest.fixture
def tmp_dir(tmp_path: Path) -> Path:
    """Create a temporary directory for test reflections."""
    return tmp_path


@pytest.fixture
def minimal_registry(tmp_dir: Path) -> Path:
    """Create a minimal registry.yaml with P0 and P2 sections."""
    registry = {
        "sections": [
            {
                "section_id": "p0_safety",
                "priority": "P0",
                "safety": True,
                "auto_prune": False,
            },
            {
                "section_id": "p1_quality",
                "priority": "P1",
                "safety": False,
                "auto_prune": False,
            },
            {
                "section_id": "p2_workflow",
                "priority": "P2",
                "safety": False,
                "auto_prune": True,
            },
            {
                "section_id": "p3_convenience",
                "priority": "P3",
                "safety": False,
                "auto_prune": True,
            },
        ]
    }
    path = tmp_dir / "registry.yaml"
    path.write_text(yaml.dump(registry), encoding="utf-8")
    return path


def _write_reflection(directory: Path, name: str, data: dict) -> Path:
    """Write a reflection YAML file to the given directory."""
    path = directory / name
    path.write_text(yaml.dump(data), encoding="utf-8")
    return path


def _make_reflection(
    sections: list[dict] | None = None,
    decisive_rules: list[str] | None = None,
    conflicts: list[str] | None = None,
) -> dict:
    """Create a synthetic reflection document."""
    return {
        "schema": "v1",
        "session": {
            "id": "test-session-001",
            "task_class": "tdd",
            "outcome": "success",
        },
        "sections": sections or [],
        "loaded": {"workflows": [], "roles": [], "skills": [], "refs": []},
        "decisive_rules": decisive_rules or [],
        "conflicts": conflicts or [],
        "note": "test reflection",
    }


# ---------------------------------------------------------------------------
# AC-3.1: Script reads all .yaml files from a configurable reflections directory
# ---------------------------------------------------------------------------


class TestAC31ReadReflections:
    """AC-3.1: Script reads all .yaml files from a configurable directory."""

    def test_reads_yaml_files_from_directory(self, tmp_dir: Path):
        """Multiple .yaml files in the directory are all loaded."""
        reflections_dir = tmp_dir / "reflections"
        reflections_dir.mkdir()
        for i in range(3):
            _write_reflection(
                reflections_dir,
                f"SESSION_{i:03d}.yaml",
                _make_reflection(
                    sections=[{"id": "p2_workflow", "cited": True, "influence": 2}]
                ),
            )
        result = agg.load_reflections(str(reflections_dir))
        assert len(result) == 3

    def test_reads_arbitrarily_named_yaml_files(self, tmp_dir: Path):
        """F2: Files not matching SESSION_*.yaml must also be loaded (AC-3.1)."""
        reflections_dir = tmp_dir / "reflections"
        reflections_dir.mkdir()
        _write_reflection(
            reflections_dir,
            "arbitrary_name.yaml",
            _make_reflection(
                sections=[{"id": "p2_workflow", "cited": True, "influence": 1}]
            ),
        )
        result = agg.load_reflections(str(reflections_dir))
        assert len(result) == 1

    def test_empty_directory_returns_empty_list(self, tmp_dir: Path):
        """Empty directory returns an empty list (graceful exit)."""
        empty_dir = tmp_dir / "empty"
        empty_dir.mkdir()
        result = agg.load_reflections(str(empty_dir))
        assert result == []


# ---------------------------------------------------------------------------
# AC-3.2: Outputs a frequency heatmap (section_id × citation_count)
# ---------------------------------------------------------------------------


class TestAC32FrequencyHeatmap:
    """AC-3.2: Frequency heatmap with citation rates and influence distribution."""

    def test_frequency_heatmap_structure(self):
        """Heatmap returns cite_rate, citation_count, and avg_influence per section."""
        refs = [
            _make_reflection(
                sections=[
                    {"id": "p0_safety", "cited": True, "influence": 3},
                    {"id": "p2_workflow", "cited": False, "influence": 0},
                ]
            ),
            _make_reflection(
                sections=[
                    {"id": "p0_safety", "cited": True, "influence": 2},
                    {"id": "p2_workflow", "cited": True, "influence": 1},
                ]
            ),
        ]
        heatmap = agg.frequency_heatmap(refs)
        assert "p0_safety" in heatmap
        assert heatmap["p0_safety"]["cite_rate"] == 1.0  # cited in 2/2 sessions
        assert heatmap["p0_safety"]["citation_count"] == 2  # F5: explicit count
        assert heatmap["p2_workflow"]["cite_rate"] == 0.5  # cited in 1/2 sessions
        assert heatmap["p2_workflow"]["citation_count"] == 1  # F5: explicit count
        assert "influence_distribution" in heatmap["p0_safety"]


# ---------------------------------------------------------------------------
# AC-3.3: Identifies silent guards (influence>=1 but cited=false)
# ---------------------------------------------------------------------------


class TestAC33SilentGuards:
    """AC-3.3: Silent guard detection — influence>=1 but cited=false."""

    def test_detects_silent_guard(self):
        """Section with influence>=1 and cited=false is flagged as silent guard."""
        refs = [
            _make_reflection(
                sections=[
                    {"id": "p0_safety", "cited": False, "influence": 2},
                ]
            )
        ] * 10
        silent = agg.silent_guards(refs)
        assert "p0_safety" in silent
        assert silent["p0_safety"]["silent_rate"] > 0

    def test_detects_silent_guard_single_session(self):
        """F4: Silent guard detected even with a single session (no hidden threshold)."""
        refs = [
            _make_reflection(
                sections=[
                    {"id": "p0_safety", "cited": False, "influence": 2},
                ]
            )
        ]
        silent = agg.silent_guards(refs)
        assert "p0_safety" in silent
        assert silent["p0_safety"]["silent_rate"] == 1.0

    def test_no_silent_guard_when_cited(self):
        """Section that is always cited is not a silent guard."""
        refs = [
            _make_reflection(
                sections=[
                    {"id": "p0_safety", "cited": True, "influence": 3},
                ]
            )
        ] * 10
        silent = agg.silent_guards(refs)
        # Either not present or silent_rate == 0
        if "p0_safety" in silent:
            assert silent["p0_safety"]["silent_rate"] == 0


# ---------------------------------------------------------------------------
# AC-3.4: Routes P0 sections to KEEP_ALWAYS regardless of frequency
# ---------------------------------------------------------------------------


class TestAC34P0NeverPruned:
    """AC-3.4: P0 sections route to KEEP_ALWAYS per plan contract."""

    def test_p0_section_routes_to_keep_always(self, minimal_registry: Path):
        """F1: P0 section with 0 citations → KEEP_ALWAYS (not ABLATION_TEST_REQUIRED)."""
        registry = yaml.safe_load(minimal_registry.read_text(encoding="utf-8"))
        sect_meta = {s["section_id"]: s for s in registry["sections"]}
        registry_dict = {"sections": sect_meta}

        freq = {
            "p0_safety": {
                "cite_rate": 0.0,
                "avg_influence": 0.0,
                "citation_count": 0,
                "influence_distribution": {0: 10},
                "n_sessions": 10,
            },
        }
        decay = {}
        silent = {}
        candidates = agg.pruning_candidates(freq, decay, silent, registry_dict)
        actions = {c["id"]: c["action"] for c in candidates}
        # P0 must never be PRUNING_CANDIDATE
        assert actions.get("p0_safety") != "PRUNING_CANDIDATE"
        # It must be KEEP_ALWAYS per AC-3.4 plan contract
        assert actions.get("p0_safety") == "KEEP_ALWAYS"


# ---------------------------------------------------------------------------
# AC-3.5: Routes low-frequency non-P0 sections to PRUNING_CANDIDATE
# ---------------------------------------------------------------------------


class TestAC35PruningCandidates:
    """AC-3.5: Low-frequency non-P0 sections are PRUNING_CANDIDATE."""

    def test_low_freq_non_p0_is_pruning_candidate(self, minimal_registry: Path):
        """F1: Non-P0 section with low frequency → PRUNING_CANDIDATE (not PRUNE_CANDIDATE)."""
        registry = yaml.safe_load(minimal_registry.read_text(encoding="utf-8"))
        sect_meta = {s["section_id"]: s for s in registry["sections"]}
        registry_dict = {"sections": sect_meta}

        freq = {
            "p3_convenience": {
                "cite_rate": 0.01,
                "avg_influence": 0.1,
                "citation_count": 0,
                "influence_distribution": {0: 9, 1: 1},
                "n_sessions": 10,
                "observed": 10,
            },
        }
        decay = {}
        silent = {}
        # min_section_sample=1: this test isolates the classification logic, which
        # is orthogonal to the EI3 statistical-power floor (tested in
        # TestEI3StatPowerGuard). Opt out of the floor so a synthetic single-section
        # fixture still exercises the PRUNING_CANDIDATE branch.
        candidates = agg.pruning_candidates(
            freq, decay, silent, registry_dict, min_section_sample=1
        )
        actions = {c["id"]: c["action"] for c in candidates}
        assert actions.get("p3_convenience") == "PRUNING_CANDIDATE"


# ---------------------------------------------------------------------------
# AC-3.6: Routes influence>=2 but cited<5% to RAREBUT_DECISIVE
# ---------------------------------------------------------------------------


class TestAC36RareButDecisive:
    """AC-3.6: Sections with high influence but low citation are RAREBUT_DECISIVE."""

    def test_rare_but_decisive(self, minimal_registry: Path):
        """Section with low cite rate but high avg influence is RAREBUT_DECISIVE."""
        registry = yaml.safe_load(minimal_registry.read_text(encoding="utf-8"))
        sect_meta = {s["section_id"]: s for s in registry["sections"]}
        registry_dict = {"sections": sect_meta}

        freq = {
            "p2_workflow": {
                "cite_rate": 0.03,
                "avg_influence": 2.5,
                "citation_count": 0,
                "influence_distribution": {3: 1, 0: 9},
                "n_sessions": 10,
                "observed": 10,
            },
        }
        decay = {}
        silent = {}
        # min_section_sample=1: isolate the RAREBUT_DECISIVE classification from the
        # EI3 statistical-power floor (see TestEI3StatPowerGuard for the floor).
        candidates = agg.pruning_candidates(
            freq, decay, silent, registry_dict, min_section_sample=1
        )
        actions = {c["id"]: c["action"] for c in candidates}
        assert actions.get("p2_workflow") == "RAREBUT_DECISIVE"


# ---------------------------------------------------------------------------
# AC-3.7: Loads registry.yaml for priority/safety tags
# ---------------------------------------------------------------------------


class TestAC37LoadsRegistry:
    """AC-3.7: Loads registry.yaml and uses priority/safety tags."""

    def test_loads_registry_from_path(self, minimal_registry: Path):
        """Registry loads successfully from a given path."""
        registry = agg.load_registry(str(minimal_registry))
        assert "sections" in registry
        sect = registry["sections"]
        assert len(sect) > 0

    def test_missing_registry_raises_error(self, tmp_dir: Path):
        """F3: Missing registry → FileNotFoundError (not silent empty dict)."""
        with pytest.raises(FileNotFoundError):
            agg.load_registry(str(tmp_dir / "nonexistent.yaml"))


# ---------------------------------------------------------------------------
# AC-3.8: Outputs JSON report to stdout or configurable output file
# ---------------------------------------------------------------------------


class TestAC38OutputReport:
    """AC-3.8: Outputs JSON report."""

    def test_outputs_json_report(self, tmp_dir: Path, minimal_registry: Path):
        """End-to-end: reads reflections, outputs JSON with expected keys."""
        reflections_dir = tmp_dir / "reflections"
        reflections_dir.mkdir()

        for i in range(5):
            _write_reflection(
                reflections_dir,
                f"SESSION_{i:03d}.yaml",
                _make_reflection(
                    sections=[
                        {"id": "p0_safety", "cited": True, "influence": 3},
                        {"id": "p2_workflow", "cited": False, "influence": 0},
                    ]
                ),
            )

        output_dir = tmp_dir / "output"
        output_dir.mkdir()

        result = agg.run_analysis(
            reflections_dir=str(reflections_dir),
            registry_path=str(minimal_registry),
            output_dir=str(output_dir),
        )

        assert result is not None
        assert "frequency" in result
        assert "candidates" in result
        assert "n_sessions" in result
        assert result["n_sessions"] == 5

    def test_json_output_is_strict_json(self, tmp_dir: Path, minimal_registry: Path):
        """F6: JSON output contains no NaN/Infinity — strict JSON parsers must accept it."""
        reflections_dir = tmp_dir / "reflections"
        reflections_dir.mkdir()

        _write_reflection(
            reflections_dir,
            "SESSION_001.yaml",
            _make_reflection(
                sections=[
                    {"id": "p0_safety", "cited": True, "influence": 3},
                ]
            ),
        )

        result = agg.run_analysis(
            reflections_dir=str(reflections_dir),
            registry_path=str(minimal_registry),
        )

        assert result is not None
        # Serialize and re-parse with strict decoder — must not raise
        json_str = json.dumps(result, default=str)
        parsed = json.loads(json_str)
        assert isinstance(parsed, dict)

        # Additionally verify no NaN values exist in decay data
        for sid, decay_data in parsed.get("decay", {}).items():
            ratio = decay_data.get("ratio")
            if isinstance(ratio, float):
                assert not math.isnan(ratio), f"NaN found in decay ratio for {sid}"
                assert not math.isinf(ratio), f"Infinity found in decay ratio for {sid}"


# ===========================================================================
# WS1 — Reconnect the telemetry pipeline (Option A: embedded-YAML parsing)
# Project: 2026-06-13-reflection-telemetry-hardening
# The framework port keeps the synthetic tests only: the framework has no
# reflection corpus, no AGENTS.md H2 set and no registry sync tool.
# ===========================================================================



# ---------------------------------------------------------------------------
# AC-1.1: aggregator parses the embedded ```yaml coverage block from
#         docs/execution/reflections/*.md (Option A — single source)
# ---------------------------------------------------------------------------


class TestEmbeddedYamlExtraction:
    """AC-1.1: extract the coverage block (schema: v1) from markdown text."""

    def test_extracts_coverage_block_among_multiple_fences(self):
        """The coverage block is selected even when other yaml fences exist."""
        md = (
            "# Reflection\n\n"
            "```yaml\n"
            "some_other: true\n"
            "```\n\n"
            "prose\n\n"
            "```yaml\n"
            "schema: v1\n"
            "session:\n"
            "  id: abc-123\n"
            "sections:\n"
            "  - id: testing_tdd_protocol\n"
            "    cited: true\n"
            "    influence: 3\n"
            "```\n"
        )
        doc = agg.extract_embedded_yaml(md)
        assert doc is not None
        assert doc["schema"] == "v1"
        assert doc["session"]["id"] == "abc-123"

    def test_returns_none_when_no_yaml_fence(self):
        """A reflection with no yaml fence yields None (skip candidate)."""
        assert agg.extract_embedded_yaml("# Reflection\n\nNo yaml here.\n") is None

    def test_ignores_noncoverage_yaml_fence(self):
        """A yaml fence without `schema: v1` is not treated as a coverage block."""
        assert agg.extract_embedded_yaml("```yaml\nfoo: bar\n```\n") is None


# ---------------------------------------------------------------------------
# AC-1.4: section_id vocabulary enforcement (normalize aliases, flag unknowns)
# ---------------------------------------------------------------------------


class TestAC14SectionIdVocabulary:
    """AC-1.4: non-registry ids are normalized (known alias) or flagged."""

    def _registry(self) -> dict:
        return {
            "sections": {
                "priority_0_system_constraints_non_negotiable": {"priority": "P0"},
                "testing_tdd_protocol": {"priority": "P1"},
            }
        }

    def test_alias_normalized_to_canonical(self):
        """`p0_terminal` normalizes to the canonical P0 section id."""
        sid, status = agg.normalize_section_id("p0_terminal", self._registry())
        assert sid == "priority_0_system_constraints_non_negotiable"
        assert status == "aliased"

    def test_canonical_id_is_known(self):
        sid, status = agg.normalize_section_id("testing_tdd_protocol", self._registry())
        assert sid == "testing_tdd_protocol"
        assert status == "known"

    def test_unknown_id_flagged(self):
        sid, status = agg.normalize_section_id("totally_made_up", self._registry())
        assert status == "unknown"
        assert sid == "totally_made_up"  # passthrough, not silently dropped

    def test_audit_reports_unknown_and_normalized(self):
        registry = self._registry()
        refs = [
            _make_reflection(
                sections=[
                    {"id": "p0_terminal", "cited": True, "influence": 3},  # alias
                    {"id": "made_up_rule", "cited": True, "influence": 1},  # unknown
                    {"id": "testing_tdd_protocol", "cited": True, "influence": 2},
                ]
            )
        ]
        audit = agg.audit_section_ids(refs, registry)
        assert audit["normalized"]["p0_terminal"] == (
            "priority_0_system_constraints_non_negotiable"
        )
        assert "made_up_rule" in audit["unknown"]
        assert audit["counts"]["known"] == 1
        assert audit["counts"]["aliased"] == 1
        assert audit["counts"]["unknown"] == 1


# ===========================================================================
# WS2 — Structured signals (finding categories, churn, effort/work-class)
# ===========================================================================


def _reflection_with_dispatch(models_used: list[dict]) -> dict:
    """A reflection carrying a dispatch_log.models_used list."""
    r = _make_reflection(sections=[])
    r["dispatch_log"] = {"models_used": models_used}
    return r


# ---------------------------------------------------------------------------
# AC-2.1: controlled finding_categories enum + aggregator tally + table
# ---------------------------------------------------------------------------


class TestAC21FindingCategories:
    """AC-2.1: free-text findings bucket into the controlled enum."""

    def test_enum_pinned_and_has_other(self):
        assert "other" in agg.FINDING_CATEGORIES
        assert len(agg.FINDING_CATEGORIES) >= 10

    def test_free_text_buckets_to_other(self):
        assert agg.normalize_finding_category("some_random_thing") == "other"

    def test_alias_normalized_to_canonical(self):
        assert agg.normalize_finding_category("claim-to-state-drift") == (
            "claim_to_state_drift"
        )
        assert agg.normalize_finding_category("stale_counts") == "count_reconciliation"

    def test_aggregator_buckets_findings_by_enum(self):
        """The aggregator tallies by the controlled enum; unknown → other."""
        refs = [
            _reflection_with_dispatch(
                [
                    {
                        "model": "model-a",
                        "finding_categories": {
                            "claim-to-state-drift": 2,
                            "weird_freetext": 1,
                        },
                    }
                ]
            )
        ]
        tally = agg.finding_category_tally(refs)
        assert tally["claim_to_state_drift"] == 2
        assert tally["other"] == 1

    def test_aggregator_reads_review_churn_finding_categories(self):
        """Post-dispatch_log home: review_churn.finding_categories is tallied."""
        ref = _make_reflection(sections=[])
        ref["review_churn"] = {
            "rounds_to_approval": {"plan": 1, "execution": 2},
            "churned_findings": 0,
            "finding_categories": {"weak-test": 3, "weird_freetext": 1},
        }
        tally = agg.finding_category_tally([ref])
        assert tally["weak_test"] == 3
        assert tally["other"] == 1

    def test_aggregator_sums_legacy_and_churn_categories(self):
        """Legacy dispatch_log tallies and new review_churn tallies combine."""
        legacy = _reflection_with_dispatch(
            [{"model": "model-a", "finding_categories": {"weak_test": 1}}]
        )
        modern = _make_reflection(sections=[])
        modern["review_churn"] = {
            "rounds_to_approval": {"plan": 0, "execution": 1},
            "churned_findings": 0,
            "finding_categories": {"weak_test": 2},
        }
        tally = agg.finding_category_tally([legacy, modern])
        assert tally["weak_test"] == 3

    def test_report_contains_category_table(
        self, tmp_dir: Path, minimal_registry: Path
    ):
        """run_analysis emits a finding-category table in the written report."""
        reflections_dir = tmp_dir / "refl"
        reflections_dir.mkdir()
        ref = _reflection_with_dispatch(
            [{"model": "model-a", "finding_categories": {"weak-test": 3}}]
        )
        ref["sections"] = [{"id": "p2_workflow", "cited": True, "influence": 1}]
        _write_reflection(reflections_dir, "SESSION_001.yaml", ref)
        out_dir = tmp_dir / "out"
        out_dir.mkdir()
        agg.run_analysis(
            reflections_dir=str(reflections_dir),
            registry_path=str(minimal_registry),
            output_dir=str(out_dir),
        )
        report = next(out_dir.glob("coverage_*.md")).read_text(encoding="utf-8")
        assert "Finding categories" in report
        assert "weak_test" in report


# ---------------------------------------------------------------------------
# AC-2.2: review-round-churn fields + churn report
# ---------------------------------------------------------------------------


class TestAC22ReviewChurn:
    """AC-2.2: churn report renders rounds_to_approval + churned_findings."""

    def test_churn_report_renders_from_sample(self):
        refs = [
            {
                "session": {"id": "s1"},
                "review_churn": {
                    "rounds_to_approval": {"plan": 3, "execution": 2},
                    "churned_findings": 4,
                },
            },
            {
                "session": {"id": "s2"},
                "review_churn": {
                    "rounds_to_approval": {"plan": 1, "execution": 1},
                    "churned_findings": 0,
                },
            },
            {"session": {"id": "s3-no-churn-data"}},  # back-compat: omitted block
        ]
        report = agg.churn_report(refs)
        assert report["n_with_churn_data"] == 2
        assert report["total_churned_findings"] == 4
        assert report["avg_plan_rounds"] == 2.0
        sessions = {row["session"]: row for row in report["sessions"]}
        assert sessions["s1"]["churned_findings"] == 4
        assert sessions["s1"]["plan_rounds"] == 3

    def test_empty_churn_when_no_data(self):
        report = agg.churn_report([_make_reflection(sections=[])])
        assert report["n_with_churn_data"] == 0
        assert report["avg_plan_rounds"] is None


# ---------------------------------------------------------------------------
# AC-2.3: effort/work-class capture + effort/delegation report
# ---------------------------------------------------------------------------


class TestAC23EffortReport:
    """AC-2.3: effort-appropriateness + delegation-candidate report renders."""

    def test_effort_report_renders_from_dispatch_log(self):
        refs = [
            {
                "session": {"id": "s1"},
                "dispatch_log": {
                    "models_used": [
                        {
                            "model": "model-a",
                            "effort_appropriate": {"over": 1, "right": 2, "under": 0},
                        }
                    ],
                    "pre_catchable_findings": 3,
                },
                "meu_work_classes": ["mechanical", "mechanical", "correctness"],
            }
        ]
        report = agg.effort_report(refs)
        assert report["effort_appropriateness"]["right"] == 2
        assert report["effort_appropriateness"]["over"] == 1
        assert report["pre_catchable_findings"] == 3
        assert report["work_class"]["mechanical"] == 2
        # mechanical work = delegation candidate (cheaper-model routing)
        assert report["delegation_candidates"] == 2

    def test_effort_report_tolerates_missing_fields(self):
        report = agg.effort_report([_make_reflection(sections=[])])
        assert report["effort_appropriateness"] == {}
        assert report["delegation_candidates"] == 0


class TestEI3StatPowerGuard:
    """EI3: prune/relocate verdicts on thin per-section samples → INSUFFICIENT_DATA.

    Adopts the metrics.md "≥20 dispatches per row before adjusting" discipline
    (MIN_SECTION_SAMPLE=20). KEEP_ALWAYS (P0) and INVESTIGATE_DECAY are unaffected.
    """

    @staticmethod
    def _freq(
        sid: str, cite_rate: float, avg_infl: float, n: int = 54, observed: int = 54
    ) -> dict:
        return {
            sid: {
                "cite_rate": cite_rate,
                "citation_count": int(cite_rate * n),
                "avg_influence": avg_infl,
                "influence_distribution": {},
                "n_sessions": n,
                "observed": observed,
            }
        }

    @staticmethod
    def _silent(sid: str, n: int, rate: float = 0.0) -> dict:
        return {sid: {"silent_rate": rate, "silent_count": int(rate * n), "n": n}}

    def _actions(self, cands: list[dict]) -> dict[str, str]:
        return {c["id"]: c["action"] for c in cands}

    def test_low_sample_prune_becomes_insufficient(self):
        sid = "some_section"
        cands = agg.pruning_candidates(
            self._freq(sid, 0.02, 0.0, observed=2),  # low_freq+low_infl, 2 sessions
            {},
            self._silent(sid, n=2),
            {"sections": {sid: {"priority": "P2"}}},
            min_section_sample=20,
        )
        assert self._actions(cands)[sid] == "INSUFFICIENT_DATA"

    def test_sufficient_sample_still_prunes(self):
        sid = "some_section"
        cands = agg.pruning_candidates(
            self._freq(sid, 0.02, 0.0, observed=25),  # ≥ floor
            {},
            self._silent(sid, n=25),
            {"sections": {sid: {"priority": "P2"}}},
            min_section_sample=20,
        )
        assert self._actions(cands)[sid] == "PRUNING_CANDIDATE"

    def test_rarebut_decisive_low_sample_insufficient(self):
        sid = "rare_section"
        cands = agg.pruning_candidates(
            self._freq(sid, 0.02, 2.0, observed=3),  # low_freq+high_infl, 3 sessions
            {},
            self._silent(sid, n=3),
            {"sections": {sid: {"priority": "P2"}}},
            min_section_sample=20,
        )
        assert self._actions(cands)[sid] == "INSUFFICIENT_DATA"

    def test_p0_low_sample_still_keep_always(self):
        sid = "priority_0_system_constraints_non_negotiable"
        cands = agg.pruning_candidates(
            self._freq(sid, 0.02, 0.0, observed=2),
            {},
            self._silent(sid, n=2),
            {"sections": {sid: {"priority": "P0", "safety": True}}},
            min_section_sample=20,
        )
        assert self._actions(cands)[sid] == "KEEP_ALWAYS"

    def test_decay_unaffected_by_floor(self):
        sid = "decaying_section"
        cands = agg.pruning_candidates(
            self._freq(sid, 0.02, 0.0, observed=2),
            {sid: {"decaying": True}},
            self._silent(sid, n=2),
            {"sections": {sid: {"priority": "P2"}}},
            min_section_sample=20,
        )
        assert self._actions(cands)[sid] == "INVESTIGATE_DECAY"

    def test_min_section_sample_override(self):
        sid = "some_section"
        cands = agg.pruning_candidates(
            self._freq(sid, 0.02, 0.0, observed=10),
            {},
            self._silent(sid, n=10),
            {"sections": {sid: {"priority": "P2"}}},
            min_section_sample=5,  # lowered floor → 10 is sufficient
        )
        assert self._actions(cands)[sid] == "PRUNING_CANDIDATE"

    def test_default_floor_is_twenty(self):
        assert agg.MIN_SECTION_SAMPLE == 20

    def test_observed_dedupes_duplicate_section_within_one_reflection(self):
        """F2: a section listed twice in ONE reflection counts as 1 observed
        session (not 2) — so duplicates/alias-merges can't inflate the floor."""
        refs = [
            {
                "session": {"id": "s1"},
                "sections": [
                    {"id": "dup_section", "cited": True, "influence": 2},
                    {"id": "dup_section", "cited": False, "influence": 1},
                ],
            }
        ]
        freq = agg.frequency_heatmap(refs)
        assert freq["dup_section"]["observed"] == 1
        assert freq["dup_section"]["observed"] <= freq["dup_section"]["n_sessions"]

    def test_cli_rejects_invalid_min_section_sample(self):
        with pytest.raises(SystemExit):
            agg.main([*_REQUIRED_ARGS, "--min-section-sample", "0", "--json-stdout"])
        with pytest.raises(SystemExit):
            agg.main([*_REQUIRED_ARGS, "--min-section-sample", "-5", "--json-stdout"])
        with pytest.raises(SystemExit):
            agg.main([*_REQUIRED_ARGS, "--min-section-sample", "abc", "--json-stdout"])


class TestTokenTrackingEliminated:
    """Token tracking is retired: no token roll-ups in reports or results."""

    def test_effort_report_has_no_token_fields(self):
        refs = [
            {
                "session": {"id": "s1"},
                "dispatch_log": {
                    "models_used": [
                        {
                            "model": "model-b",
                            "tokens": {"input": 39435, "output": 4},
                            "token_source": "claude",
                        }
                    ]
                },
            }
        ]
        report = agg.effort_report(refs)
        assert "dispatch_token_totals" not in report
        assert "dispatch_models_with_tokens" not in report
        assert "dispatch_models_na" not in report
        rendered = agg.render_report(refs, {}, {}, {}, Counter(), [], effort=report)
        assert "Per-dispatch token capture" not in rendered

    def test_run_analysis_result_has_no_token_coverage(
        self, tmp_dir: Path, minimal_registry: Path
    ):
        reflections_dir = tmp_dir / "refl"
        reflections_dir.mkdir()
        _write_reflection(
            reflections_dir,
            "SESSION_001.yaml",
            _make_reflection(
                sections=[{"id": "p2_workflow", "cited": True, "influence": 1}]
            ),
        )
        result = agg.run_analysis(
            reflections_dir=str(reflections_dir),
            registry_path=str(minimal_registry),
        )
        assert result is not None
        assert "token_coverage" not in result


# ===========================================================================
# AC-3.3: cadence report — dated report contains counts + WS2 tables
# ===========================================================================


class TestAC33CadenceReport:
    """AC-3.3: the dated report contains parsed/skipped counts + new tables."""

    def test_dated_report_contains_counts_and_all_tables(
        self, tmp_dir: Path, minimal_registry: Path
    ):
        reflections_dir = tmp_dir / "refl"
        reflections_dir.mkdir()
        # one fully-loaded reflection exercising every WS2 signal
        rich = _make_reflection(
            sections=[{"id": "p2_workflow", "cited": True, "influence": 2}]
        )
        rich["dispatch_log"] = {
            "models_used": [
                {
                    "model": "model-a",
                    "finding_categories": {"weak-test": 2, "stale_counts": 1},
                    "effort_appropriate": {"over": 1, "right": 1, "under": 0},
                }
            ],
            "pre_catchable_findings": 1,
        }
        rich["review_churn"] = {
            "rounds_to_approval": {"plan": 2, "execution": 1},
            "churned_findings": 1,
        }
        rich["meu_work_classes"] = ["mechanical", "correctness"]
        _write_reflection(reflections_dir, "SESSION_001.yaml", rich)

        out_dir = tmp_dir / "reports"
        out_dir.mkdir()
        agg.run_analysis(
            reflections_dir=str(reflections_dir),
            registry_path=str(minimal_registry),
            output_dir=str(out_dir),
        )
        report_path = next(out_dir.glob("coverage_*.md"))
        report = report_path.read_text(encoding="utf-8")

        # parsed/skipped counts present
        assert "## Corpus" in report
        assert "Discovered:" in report and "Parsed:" in report and "Skipped:" in report
        # all three WS2 tables present
        assert "Finding categories" in report
        assert "Review-round churn" in report
        assert "Effort appropriateness" in report
        # content sanity: normalized category + delegation candidate rendered
        assert "weak_test" in report
        assert "Delegation candidates" in report
