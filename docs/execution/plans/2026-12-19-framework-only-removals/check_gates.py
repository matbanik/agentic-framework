"""Checks of this plan. Plan-local; not shipped.

    python check_gates.py save <folder>               write the baseline of the package gates
    python check_gates.py collect <folder>            write the tests that exist before the edits
    python check_gates.py apply WP-2|WP-3|WP-4        apply one part of the reviewed patch
    python check_gates.py post WP-2|WP-3|WP-4|all     each file holds exactly the reviewed text
    python check_gates.py leaks <folder> before|after run the leak test; it names only the planned files
    python check_gates.py tests <folder> readers|full run the tests; each one passes or is a known exception
    python check_gates.py compare <folder>            no new gate finding, and no file of another owner changed
    python check_gates.py handoff open|closed         each AC has a result; "open" lets AC-6 wait for C4
    python check_gates.py approved <c2-state.json>    this receipt of C2, and the ledger, the verdict and the
                                                      review file beside it, approve this patch
    python check_gates.py freeze                      after a correction: write patch and digests again
    python check_gates.py metrics                     one complete metrics row exists
    python check_gates.py final                       both plan files are closed and no row is open
    python check_gates.py commit plan|land            HEAD has the right author, message and paths

Exit 0: the check passes. Exit 1: it refuses. Exit 2: wrong use. ``<folder>`` is the baseline
folder in the receipts folder of the plan. The files of each package and their reviewed text (as digests) are in
``artifacts/expected.json``; nothing else lists them.
"""

from __future__ import annotations

import hashlib
import json
import os
import re
import subprocess
import sys
from collections import Counter
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[3]
PATCH = HERE / "artifacts" / "removals.patch"
EXPECTED = json.loads((HERE / "artifacts" / "expected.json").read_text(encoding="utf-8"))
PACKAGES: dict[str, dict[str, dict[str, str]]] = EXPECTED["packages"]
FILES = {name: pair for package in PACKAGES.values() for name, pair in package.items()}
SLUG = "2026-12-19-framework-only-removals"
HANDOFFS = ROOT / ".agent/context/handoffs"
MAX_REVIEW_ROUNDS = 6
METRICS = "docs/execution/metrics.md"
SUBJECTS = {
    "plan": "docs(plans): add the framework-only removals plan",
    "land": "docs(core): remove origin-product text from the package",
}

#: gate -> (command, pattern of the last part of a complete report)
GATES = {
    "refcheck": (["scripts/refcheck.py"], r"UNCLASSIFIED: +\d+\s+={20,}\s*\Z"),
    "sanitize": (["scripts/sanitize.py", "--verify"], r"mode: +VERIFY[\s\S]*={20,}\s*\Z"),
    "agent-files": (["core/tools/validate_agent_files.py"], r"Agent files check complete: \d+/\d+[^\n]*(\n[^\n]*FAILED)?\s*\Z"),
}
#: Counters of the reports that move when text goes, totals whose items are compared one by
#: one, and lines that report success.
NOISE = re.compile(
    r"^(=+|-+|PASS: .*|Checking .*|mode: .*|files scanned: .*|files changed: .*|replacements: .*"
    r"|Agent files check complete: .*"
    r"|(markdown files scanned|path references found|resolved to shipped file|MANIFEST EXCLUDED"
    r"|EXCLUDED \+ disclosed|adopter-created files|runtime-created \(trees\)|filename pattern/shape"
    r"|not-a-promise \(exempt\)|distinct tools/ commands|shipped by this package|registry-home"
    r"|source-repo-only|adopter-supplied|not-shipped|UNRESOLVED|UNCLASSIFIED): +\d+"
    r"|VERIFY FAILED: +(reference integrity|tool commands): \d+ failure\(s\):)$"
)
#: The records of this plan: its folder, reviews, handoff and reflection. A reference finding that
#: only they cause is shown and does not count. They change while the plan runs.
RECORDS = (
    f".agent/context/handoffs/{SLUG}-",
    f"docs/execution/plans/{SLUG}/",
    f"docs/execution/reflections/{SLUG}-",
)

#: Red before this plan. A name is added only by an amendment that a reviewer approves.
KNOWN_FAILURES = {
    "scripts/tests/test_fleet_agent.py::test_ac38_the_skills_hold_the_member_route_and_the_billing_rule",
    "scripts/tests/test_instantiate_credits_nonwin.py::test_no_retained_python_file_needs_a_removed_tool",
    "scripts/tests/test_instantiate_credits_nonwin.py::test_retained_python_tests_collect",
}
#: Tests that do not run on Windows, the host of this plan. A name is added in the same way.
KNOWN_SKIPS: set[str] = {
    "core/tools/tests/test_ref_guard.py::test_ac784_15_install_on_posix_is_not_installed",
    "scripts/tests/test_fleet_proof.py::test_ac1026_10_a_file_link_out_of_the_slot_gives_result_outside_slot",
    "scripts/tests/test_fleet_run.py::test_ac29_posix_a_real_group_that_ignores_sigterm_is_killed",
    "scripts/tests/test_fleet_unix_member.py::test_ac1026_12_posix_a_real_group_gets_the_shard_env_and_is_killed",
}
#: Test files that pytest cannot collect, because they are programs: the arguments of each
#: run. The cases `hd03` and `wp7` of the first file are left out: they read only old
#: receipts of another plan and no file of this package.
PROGRAMS: dict[str, list[list[str]]] = {
    "scripts/tests/test_adoption_contract.py": [
        ["--case", c] for c in ("wp1", "templates-installed", "d9-no", "d6", "profile-permissions", "lane-gate")
    ],
    "scripts/tests/test_ps1_encoding.py": [[]],
}
#: A program that is red at the base. Its output must stay the same.
KNOWN_RED_PROGRAMS = {"scripts/tests/test_ps1_encoding.py"}
LEAK_TEST = "core/tools/tests/test_credits_port.py::test_added_lines_hold_no_project_leak"
LEAK = re.compile(
    r"^E\s+(?:AssertionError: )?(core/\S+): "
    r"(local drive path|user profile path|source project name|model slug): (.*)$",
    re.M,
)
#: A deliberate line that a human keeps uncommitted in the main tree. It is the only
#: finding that is allowed, and only with this exact text.
PLANTED = ("core/AGENTS.md", "model slug", "planted-pin: claude-fable-5-2")  # <!-- model-slug-ok: the text of the planted line, not a routing pin -->
LEAKS = {
    "before": {
        "core/.agent/roles/orchestrator.md",
        "core/.agent/workflows/execution-session.md",
        "core/tools/tests/test_orch_store.py",
    },
    "after": set(),
}
SCOPES = {
    "readers": (HERE / "artifacts" / "readers.txt").read_text(encoding="utf-8").split(),
    "full": ["core/tools/tests", "scripts/tests"],
}
ENV = {**os.environ, "PYTHONIOENCODING": "utf-8", "PYTHONDONTWRITEBYTECODE": "1"}


def digest(path: Path) -> str:
    """The digest of a file with LF line ends, so that the checkout setting does not matter."""
    if not path.is_file():
        return "absent"
    return hashlib.sha256(path.read_bytes().replace(b"\r\n", b"\n")).hexdigest()


# --- the reviewed text ---------------------------------------------------------------------


def wrong_files(names: list[str], state: str) -> list[str]:
    errors = []
    if digest(PATCH) != EXPECTED["patch"]:
        errors.append("the patch is not the reviewed patch")
    errors += [f"{n}: not the reviewed text ({state})" for n in names if digest(ROOT / n) != FILES[n][state]]
    return errors


def apply(package: str) -> list[str]:
    names = list(PACKAGES[package])
    errors = wrong_files(names, "before")
    if errors:
        return errors
    argv = ["git", "apply", *(f"--include={n}" for n in names), str(PATCH)]
    done = subprocess.run(argv, cwd=ROOT, capture_output=True, text=True)
    return [done.stderr.strip()] if done.returncode else wrong_files(names, "after")


def freeze() -> list[str]:
    """After an approved correction: write the patch and the digests from this tree again."""
    argv = ["git", "-c", "core.safecrlf=false", "diff", "--no-ext-diff", "--no-color", EXPECTED["base"], "--", *FILES]
    patch = subprocess.run(argv, cwd=ROOT, capture_output=True, check=True).stdout.replace(b"\r\n", b"\n")
    PATCH.write_bytes(patch)
    for package in PACKAGES.values():
        for name, pair in package.items():
            pair["after"] = digest(ROOT / name)
    EXPECTED["patch"] = digest(PATCH)
    (HERE / "artifacts" / "expected.json").write_text(json.dumps(EXPECTED, indent=1), encoding="utf-8", newline="\n")
    print(f"patch digest: {EXPECTED['patch']}")
    return []


# --- the package gates ---------------------------------------------------------------------


def others() -> dict[str, str]:
    """The raw bytes of every file that this plan does not own, tracked or not, as digests.

    Left out: the files of the patch, the records of this plan, the metrics table that row C3
    extends, and what git ignores (caches, logs, local settings).
    """
    argv = ["git", "ls-files", "-z", "--cached", "--others", "--exclude-standard"]
    out = subprocess.run(argv, cwd=ROOT, capture_output=True, check=True).stdout.decode("utf-8")
    owned = {*FILES, METRICS}
    held = {}
    for name in sorted(set(out.split("\0")) - owned - {""}):
        if not name.startswith(RECORDS):
            path = ROOT / name
            held[name] = hashlib.sha256(path.read_bytes()).hexdigest() if path.is_file() else "absent"
    return held


def in_records(line: str) -> bool:
    """True when only the records of this plan (plan, reviews, handoff, reflection) hold the reference."""
    if line.startswith("UNRESOLVED "):
        return line.split()[1].startswith(RECORDS)
    if not line.startswith("UNCLASSIFIED-TOOL "):
        return False
    argv = ["git", "grep", "-l", "--untracked", "-F", line.split()[1], "--", "*.md"]
    names = subprocess.run(argv, cwd=ROOT, capture_output=True).stdout.decode("utf-8").split("\n")
    return all(name.startswith(RECORDS) for name in names if name)


def findings(text: str) -> Counter[str]:
    """Each line of a report that is not a counter, with its number of hits.

    A line number is removed, because it moves when text goes. A hit count becomes the weight
    of its line, so that more hits are new and fewer hits are not.
    """
    found: Counter[str] = Counter()
    for raw in text.splitlines():
        line = raw.strip()
        if not line or NOISE.match(line):
            continue
        if in_records(line):
            print(f"  note: {line[:200]}")
            continue
        line = re.sub(r"(\.\w+):\d+(?=\s|\)|$)", r"\1:#", line)
        line = re.sub(r"(\(\d+ site\(s\)), e\.g\. .*\)", r"\1)", line)
        hits = re.search(r"(\d+)(?= (?:site|hit|failure|check|file)\(s\))|(?<=: )\s*(\d+)$|^(\d+)(?= )", line)
        weight = 1
        if hits:
            weight = int(hits.group(0))
            line = line[: hits.start()] + "#" + line[hits.end():]
        found[line] += weight
    return found


def gate(name: str) -> str:
    command, end = GATES[name]
    done = subprocess.run([sys.executable, *command], cwd=ROOT, env=ENV, capture_output=True)
    text = (done.stdout + done.stderr).decode("utf-8", "replace").replace("\r\n", "\n")
    return f"exit {done.returncode}\n{text}"


def gate_errors(name: str, old: str, new: str) -> list[str]:
    errors = []
    for label, report in (("baseline", old), ("new report", new)):
        if not re.search(GATES[name][1], report):
            errors.append(f"{name}: the {label} is not complete")
    before, after = old.partition("\n"), new.partition("\n")
    if after[0] not in ("exit 0", before[0]):
        errors.append(f"{name}: {before[0]} became {after[0]}")
    more = findings(after[2]) - findings(before[2])
    return errors + [f"{name}: NEW x{count} {line[:240]}" for line, count in sorted(more.items())]


def save(folder: Path) -> list[str]:
    errors = wrong_files(list(FILES), "before")
    if errors:
        return errors
    for name in GATES:
        report = gate(name)
        if not re.search(GATES[name][1], report) or "registry_not_found" in report:
            errors.append(f"{name}: the report is not complete (is AGENT_MODEL_REGISTRY_HOME set?)")
        (folder / f"gate-{name}.txt").write_text(report, encoding="utf-8")
        print(f"saved {name}: {report.partition(chr(10))[0]}")
    held = others()
    print(f"saved {len(held)} files of other owners")
    (folder / "others.json").write_text(json.dumps(held, indent=1), encoding="utf-8")
    return errors


def compare(folder: Path) -> list[str]:
    errors = wrong_files(list(FILES), "after")
    for name in GATES:
        errors += gate_errors(name, (folder / f"gate-{name}.txt").read_text(encoding="utf-8"), gate(name))
    held, now = json.loads((folder / "others.json").read_text(encoding="utf-8")), others()
    errors += [f"{n}: changed, and this plan does not own it" for n in sorted(held.keys() | now.keys())
               if held.get(n) != now.get(n)]
    return errors


# --- the tests -----------------------------------------------------------------------------


class Recorder:
    """A pytest plugin. It records what pytest did, so that no output has to be read."""

    def __init__(self) -> None:
        self.data: dict = {"collected": [], "deselected": [], "collect_errors": [], "collect_skips": [], "outcomes": {}, "leak": ""}

    def pytest_collection_finish(self, session) -> None:
        self.data["collected"] = [item.nodeid for item in session.items]

    def pytest_deselected(self, items) -> None:
        self.data["deselected"] += [item.nodeid for item in items]

    def pytest_collectreport(self, report) -> None:
        if report.failed:
            self.data["collect_errors"].append(report.nodeid)
        elif report.skipped:
            self.data["collect_skips"].append(report.nodeid)

    def pytest_runtest_logreport(self, report) -> None:
        outcomes = self.data["outcomes"]
        if report.failed:
            outcomes[report.nodeid] = "failed"
            if report.nodeid == LEAK_TEST:
                self.data["leak"] += report.longreprtext
        elif hasattr(report, "wasxfail"):
            outcomes.setdefault(report.nodeid, "xfailed" if report.skipped else "xpassed")
        elif report.skipped:
            outcomes.setdefault(report.nodeid, "skipped")
        elif report.when == "call":
            outcomes.setdefault(report.nodeid, "passed")


def pytest_child(out: str, args: list[str]) -> int:
    import pytest

    sys.path.insert(0, str(ROOT))
    recorder = Recorder()
    code = int(pytest.main([*args, "-q", "-p", "no:cacheprovider", "-o", "addopts="], plugins=[recorder]))
    Path(out).write_text(json.dumps({"exit": code, **recorder.data}, indent=1), encoding="utf-8")
    return 0


def pytest_run(folder: Path, label: str, args: list[str]) -> dict:
    """Run pytest in a child, and write its output and its record into the receipts folder."""
    record, log = folder / f"{label}.json", folder / f"{label}.log"
    record.unlink(missing_ok=True)
    env = {k: v for k, v in ENV.items() if k != "PYTEST_ADDOPTS"}
    with log.open("wb") as stream:
        subprocess.run([sys.executable, __file__, "_pytest", str(record), *args],
                       cwd=ROOT, env=env, stdout=stream, stderr=subprocess.STDOUT)
    return json.loads(record.read_text(encoding="utf-8")) if record.is_file() else {}


def incomplete(run: dict) -> list[str]:
    """Why a run does not prove anything: pytest stopped, or left a test out."""
    if not run:
        return ["pytest wrote no record"]
    errors = [] if run["exit"] in (0, 1) else [f"pytest stopped with exit {run['exit']}"]
    errors += [f"collection error: {n}" for n in run["collect_errors"]]
    errors += [f"not collected, skipped: {n}" for n in run["collect_skips"]]
    errors += [f"deselected: {n}" for n in run["deselected"]]
    errors += [f"no outcome: {n}" for n in run["collected"] if n not in run["outcomes"]]
    return errors if run["collected"] else [*errors, "no test was collected"]


def leak_errors(run: dict, when: str) -> list[str]:
    if run["outcomes"].get(LEAK_TEST) not in ("passed", "failed"):
        return ["the leak test did not run"]
    found = {(f, label, text.strip()) for f, label, text in LEAK.findall(run["leak"])}
    if run["outcomes"][LEAK_TEST] == "failed" and not found:
        return ["the leak test failed and names no file"]
    files = {f for f, label, text in found if (f, label, text) != PLANTED}
    return [] if files == LEAKS[when] else [f"the leak test names {sorted(files)}, not {sorted(LEAKS[when])}"]


def leaks(folder: Path, when: str) -> list[str]:
    run = pytest_run(folder, f"leaks-{when}", [LEAK_TEST])
    return incomplete(run) or leak_errors(run, when)


def program_files(scope: str) -> list[str]:
    """The test files of a scope, by the name pattern of pytest, with a folder opened."""
    files = []
    for target in SCOPES[scope]:
        path = ROOT / target
        found = [path] if path.is_file() else [p for pattern in ("test_*.py", "*_test.py") for p in path.rglob(pattern)]
        files += [p.relative_to(ROOT).as_posix() for p in found]
    return sorted(set(files))


def not_run(scope: str, run: dict) -> list[str]:
    """A test file that gave no test to pytest and is not a registered program."""
    seen = {n.split("::")[0] for n in run["collected"]}
    return [f"{scope}: no test of this file runs: {f}" for f in program_files(scope) if f not in seen and f not in PROGRAMS]


def programs(folder: Path, label: str, scope: str) -> dict[str, dict]:
    """Run the registered programs of a scope, and write each exit code and output as a receipt."""
    result = {}
    for name in program_files(scope):
        for args in PROGRAMS.get(name, []):
            done = subprocess.run([sys.executable, name, *args], cwd=ROOT, env=ENV, capture_output=True)
            result[" ".join([name, *args])] = {"exit": done.returncode, "output": done.stdout.decode("utf-8", "replace")}
    (folder / f"programs-{label}.json").write_text(json.dumps(result, indent=1), encoding="utf-8")
    return result


def program_errors(base: dict[str, dict], now: dict[str, dict]) -> list[str]:
    errors = [f"the program did not run: {n}" for n in base if n not in now]
    for name, run in now.items():
        red_at_base = name in KNOWN_RED_PROGRAMS and run == base.get(name)
        if run["exit"] != 0 and not red_at_base:
            errors.append(f"program exit {run['exit']}: {name}: {run['output'][:200].strip()}")
    return errors


def collect(folder: Path) -> list[str]:
    errors = []
    for scope, targets in SCOPES.items():
        run = pytest_run(folder, f"collect-{scope}", [*targets, "--collect-only"])
        if not run or run["exit"] != 0 or run["collect_errors"] or run["collect_skips"] or not run["collected"]:
            errors.append(f"{scope}: the collection failed")
        else:
            print(f"{scope}: {len(run['collected'])} tests")
            errors += not_run(scope, run)
            base = programs(folder, f"collect-{scope}", scope)
            errors += program_errors({}, {n: r for n, r in base.items() if n not in KNOWN_RED_PROGRAMS})
            print(f"{scope}: {len(base)} program runs")
    return errors


def tests(folder: Path, scope: str) -> list[str]:
    errors = wrong_files(list(FILES), "after")
    base = json.loads((folder / f"collect-{scope}.json").read_text(encoding="utf-8"))["collected"]
    run = pytest_run(folder, f"tests-{scope}", SCOPES[scope])
    stopped = incomplete(run)
    if stopped:
        return errors + stopped
    errors += [f"the test is gone: {n}" for n in base if n not in run["outcomes"]]
    errors += not_run(scope, run)
    before = json.loads((folder / f"programs-collect-{scope}.json").read_text(encoding="utf-8"))
    after = programs(folder, f"tests-{scope}", scope)
    errors += program_errors(before, after)
    print(f"{scope}: program runs {dict(Counter('passed' if r['exit'] == 0 else 'failed' for r in after.values()))}")
    red = {n for n, outcome in run["outcomes"].items() if outcome == "failed"}
    if LEAK_TEST in red:
        errors += leak_errors(run, "after")
        red.discard(LEAK_TEST)
    errors += [f"unknown failure: {n}" for n in sorted(red - KNOWN_FAILURES)]
    errors += [f"{outcome}, so it proves nothing: {n}" for n, outcome in sorted(run["outcomes"].items())
               if outcome not in ("passed", "failed") and not (outcome == "skipped" and n in KNOWN_SKIPS)]
    print(f"{scope}: {dict(Counter(run['outcomes'].values()))}, known failures: {len(red & KNOWN_FAILURES)}")
    return errors


# --- closeout ------------------------------------------------------------------------------


def header(path: Path) -> dict[str, str]:
    """The frontmatter of a markdown file, without comments and quotes."""
    block = path.read_text(encoding="utf-8").split("---", 2)[1] if path.is_file() else ""
    pairs = re.findall(r"^(\w+):[ \t]*\"?([^\"#\n]*?)\"?[ \t]*(?:#.*)?$", block, re.M)
    return {key: value.strip() for key, value in pairs}


def validator():
    """The closeout validator of the package, so that its parsing is not written a second time."""
    sys.dont_write_bytecode = True
    sys.path[:0] = [str(ROOT / "core"), str(ROOT / "core" / "tools")]
    import validate_closeout_artifacts

    return validate_closeout_artifacts


def approved(receipt: Path) -> list[str]:
    """One approval, of this patch, in four records: receipt of C2, ledger, verdict and review file."""
    errors = wrong_files(list(FILES), "after")
    tool = validator()
    name = f".agent/context/handoffs/{SLUG}-implementation-critical-review.md"
    plan = f"docs/execution/plans/{SLUG}/implementation-plan.md"
    folder = receipt.parent
    ledger = folder / "review-ledger" / f"exec-{SLUG}.json"
    missing = [f"no {p.name}" for p in (receipt, ledger, ROOT / name) if not p.is_file()]
    if missing:
        return errors + missing
    text = (ROOT / name).read_text(encoding="utf-8")
    state = json.loads(receipt.read_text(encoding="utf-8"))
    try:
        tool.check_approved_state(text, name, state, "execution", plan, MAX_REVIEW_ROUNDS)
    except (tool.Refuse, KeyError) as refusal:
        return [*errors, f"the receipt of C2 does not approve the current review file: {refusal}"]
    number = state["rounds"]
    rounds = json.loads(ledger.read_text(encoding="utf-8"))["rounds"]
    last = rounds[-1] if rounds else {}
    if (last.get("verdict"), last.get("intent_achieved"), last.get("blocking")) != ("approved", "yes", 0):
        errors.append("the last ledger round is not an approval")
    if last.get("round") != number:
        errors.append(f"the review file is at round {number}, and the ledger at round {last.get('round')}")
    answer = folder / "dispatch" / f"exec-review-r{number}" / "final.json"
    words = answer.read_text(encoding="utf-8") if answer.is_file() else "{}"
    verdict = json.loads(words)
    if (verdict.get("loop_id"), verdict.get("round"), verdict.get("verdict")) != (f"exec-{SLUG}", number, "approved"):
        errors.append(f"the reviewer's own verdict of round {number} is missing or is not an approval")
    section = tool.RECHECK_HEADING.split(text)[-1]
    errors += [f"{where} does not name the digest of this patch"
               for where, held in (("the reviewer's verdict", words), ("the last round of the review file", section))
               if EXPECTED["patch"] not in held]
    return errors


def handoff(state: str) -> list[str]:
    """Each AC of the plan has one row with a passing record, and the human ruled D-1."""
    path = HANDOFFS / f"{SLUG}-handoff.md"
    if not path.is_file():
        return [f"no handoff {path.name}"]
    tool, text = validator(), path.read_text(encoding="utf-8")
    plan = (HERE / "implementation-plan.md").read_text(encoding="utf-8")
    wanted = re.findall(r"^\| (AC-\d+) \|", plan, re.M)
    rows = {cells[0].strip("`* "): cells for cells in tool.table_cells(text, "## Acceptance Criteria")}
    errors = [] if wanted and sorted(rows) == sorted(wanted) else [f"the AC table holds {sorted(rows)}, not {wanted}"]
    records = [json.loads(block) for block in re.findall(r"^```json\n(.*?)^```", text, re.M | re.S)]
    passed = {r["check_id"] for r in records if r.get("result") == "pass" and r.get("exit_code") in (0, None)}
    for ac, cells in rows.items():
        if ac == "AC-6" and state == "open" and cells[-1] == "awaiting C4":
            continue
        cited = set(re.findall(r"`([^`]+)`", cells[-2]))
        if cells[-1] != "✅":
            errors.append(f"{ac}: the status is {cells[-1]!r}, not ✅")
        if not cited or cited - passed:
            errors.append(f"{ac}: no passing evidence record for {sorted(cited) or 'any check'}")
    ruling = re.search(r"^  - id: D-1\n((?:    .*\n)+)", text, re.M)
    if not ruling or not re.search(r"^    resolution: human$", ruling[1], re.M) or not re.search(
            r"^    chosen: \"?[AC]\b", ruling[1], re.M):
        errors.append("the Decision Log does not hold a ruling of the human on D-1 that this patch serves: A, or C with "
                      "A as the interim text. B stops this plan and needs another patch and another review")
    return errors


def metrics() -> list[str]:
    text = (ROOT / METRICS).read_text(encoding="utf-8")
    rows = [line for line in text.splitlines() if line.startswith("| 2") and SLUG[11:] in line]
    cells = [c.strip() for c in rows[0].strip().strip("|").split("|")] if len(rows) == 1 else []
    return [] if len(cells) == 10 and all(cells) else ["metrics.md needs one row of this plan with ten filled cells"]


def final() -> list[str]:
    plan, task = header(HERE / "implementation-plan.md"), header(HERE / "task.md")
    errors = [] if plan.get("status") == "complete" else ["implementation-plan.md is not complete"]
    if (task.get("status"), task.get("stop_gate")) != ("complete", "released:done"):
        errors.append("the header of task.md is not closed")
    rows = re.findall(r"^\| (PC|\d|C\d) \|.*\| `\[(.)\]` \|$", (HERE / "task.md").read_text(encoding="utf-8"), re.M)
    errors += [f"row {name} is open" for name, mark in rows if mark != "x"]
    errors += handoff("closed")
    return errors if len(rows) == 13 else [*errors, f"task.md holds {len(rows)} rows, not 13"]


def commit(kind: str) -> list[str]:
    argv = ["git", "show", "--no-renames", "--name-only", "--format=%ae%n%ce%n%B%x00", "HEAD"]
    done = subprocess.run(argv, cwd=ROOT, capture_output=True, check=True).stdout.decode("utf-8")
    head, _, names = done.partition("\0")
    author, committer, message = head.split("\n", 2)
    paths = set(names.split())
    errors = [f"the address is not the noreply address ({who})" for who, address in
              (("author", author), ("committer", committer)) if not address.endswith("@users.noreply.github.com")]
    if re.search(r"co-authored-by|generated with", message, re.I):
        errors.append("the message holds an attribution trailer")
    if message.split("\n", 1)[0] != SUBJECTS[kind]:
        errors.append(f"the subject is not {SUBJECTS[kind]!r}")
    folder = f"docs/execution/plans/{SLUG}/"
    review = f".agent/context/handoffs/{SLUG}-"
    need = {folder + "implementation-plan.md", folder + "task.md"}
    if kind == "land":
        need |= {*FILES, METRICS, f"{review}handoff.md", f"{review}implementation-critical-review.md",
                 f"docs/execution/reflections/{SLUG}-reflection.md"}
    else:
        need |= {folder + "check_gates.py", f"{review}plan-critical-review.md",
                 *(f"{folder}artifacts/{n}" for n in ("expected.json", "removals.patch", "readers.txt"))}
    errors += [f"{n}: not a path of this commit" for n in sorted(paths - need) if not n.startswith(RECORDS)]
    errors += [f"{n}: not in the commit" for n in sorted(need - paths)]
    argv = ["git", "status", "--porcelain", "--untracked-files=all", "--", *(f":(glob){p}**" for p in RECORDS)]
    left = subprocess.run(argv, cwd=ROOT, capture_output=True, check=True).stdout.decode("utf-8").splitlines()
    errors += [f"{line[3:]}: a record of this plan that HEAD does not hold" for line in left]
    return errors if paths else [*errors, "the commit is empty"]


def main(argv: list[str]) -> int:
    sys.stdout.reconfigure(encoding="utf-8")
    match argv:
        case ["_pytest", out, *args]:
            return pytest_child(out, args)
        case ["apply", package] if package in PACKAGES:
            errors = apply(package)
        case ["post", "all"]:
            errors = wrong_files(list(FILES), "after")
        case ["post", package] if package in PACKAGES:
            errors = wrong_files(list(PACKAGES[package]), "after")
        case ["approved", name]:
            errors = approved(Path(name).resolve())
        case ["save" | "collect" | "compare" as mode, name]:
            Path(name).mkdir(parents=True, exist_ok=True)
            step = {"save": save, "collect": collect, "compare": compare}[mode]
            errors = step(Path(name).resolve())
        case ["handoff", "open" | "closed" as state]:
            errors = handoff(state)
        case ["metrics" | "final" | "freeze" as mode]:
            errors = {"metrics": metrics, "final": final, "freeze": freeze}[mode]()
        case ["commit", "plan" | "land" as kind]:
            errors = commit(kind)
        case ["leaks", name, "before" | "after" as when]:
            errors = leaks(Path(name).resolve(), when)
        case ["tests", name, scope] if scope in SCOPES:
            errors = tests(Path(name).resolve(), scope)
        case _:
            print(__doc__)
            return 2
    print("\n".join(f"REFUSE: {e}" for e in errors) or f"OK: {' '.join(argv[:1])}")
    return 1 if errors else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
