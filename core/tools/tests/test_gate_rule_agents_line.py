"""The ``core/AGENTS.md`` gate-rule line in the D6 wording (MEU-1036, AC-1036.7, D-4).

Line 46 of ``core/AGENTS.md`` stated the old rule: one fresh full gate before the final
implementation review. The D6 rule runs the static and targeted checks inside the review
rounds and one fresh full gate once, after approval. This line changes only through its own
diff, after the user approves the exact text. ``AG_NEW_SHA256`` is the fingerprint of that
text, so a change to the constant fails this test. Do not skip, only, or early-return (G36).
"""

from __future__ import annotations

import hashlib
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
AGENTS = ROOT / "AGENTS.md"

#: The line 46 at the framework pin (the old rule).
AG_OLD = (
    "- Before final implementation review, run one fresh full gate on the final review state. "
    "Bind evidence to relevant code, tests, config, environment and external inputs. Changes "
    "invalidate affected evidence; rerun full when that state changes. Cached/snapshot-only "
    "evidence cannot satisfy this gate."
)
#: The new line 46 (the D6 rule), the exact text that the user approves.
AG_NEW = (
    "- Inside the review rounds, run static and targeted checks only. After the final "
    "implementation review approves, run one fresh D6 full gate once on the approved state. "
    "Bind evidence to relevant code, tests, config, environment and external inputs. A change "
    "after approval invalidates the approval and its evidence: run a new review round, then "
    "the full gate again. Cached/snapshot-only evidence cannot satisfy this gate."
)
AG_NEW_SHA256 = "9e7415d0d441499667406fedda50f6563981b49bcc0a45ccd2b03726efe6d1fe"  # pragma: allowlist secret


def _lines() -> list[str]:
    """The lines of ``core/AGENTS.md`` without line ends."""
    return AGENTS.read_text(encoding="utf-8").splitlines()


def test_f2p_ag_new_constant_hash() -> None:
    """The ``AG_NEW`` constant is the exact text whose sha256 the user approves."""
    digest = hashlib.sha256(AG_NEW.encode("utf-8")).hexdigest()
    assert digest == AG_NEW_SHA256, f"AG_NEW sha256 {digest} is not AG_NEW_SHA256"
    assert AGENTS.is_file(), f"missing {AGENTS}"
    lines = _lines()
    assert lines.count(AG_NEW) == 1, f"core/AGENTS.md holds AG_NEW {lines.count(AG_NEW)} times, not 1"


def test_f2p_ag_old_line_gone() -> None:
    """``core/AGENTS.md`` no longer holds the old rule line, and ``AG_NEW`` replaced it."""
    lines = _lines()
    assert lines.count(AG_OLD) == 0, f"core/AGENTS.md still holds AG_OLD {lines.count(AG_OLD)} times"
    assert AG_NEW in lines, "core/AGENTS.md does not hold AG_NEW"
