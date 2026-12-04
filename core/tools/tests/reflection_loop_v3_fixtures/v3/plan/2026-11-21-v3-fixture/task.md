---
project: "2026-11-21-v3-fixture"
status: "in_progress"
---

# Task

| # | Task | Owner | Deliverable | Validation | Status |
|---|---|---|---|---|---|
| S0 | Start the run | orchestrator | the clone | `rows.sh S0` | [x] |
| 1-R | Red tests | coder | the tests | `rows.sh 1-R` | [x] |
| H1-2 | The gate | tester | the gate run | the gate run `gate-runs/20261121T100000Z-444-dddddddd/gate.json` | [x] |
| H2-1 | Read the template | orchestrator | the source read | `rows.sh H2-1` | [x] |
| H2-2 | The reflection | orchestrator | the reflection | `rows.sh H2-2` | [ ] |
| H2-3d | The residue | orchestrator | the ledger | `rows.sh H2-3d` | [ ] |
| H2-4 | The checks | tester | the closeout chain | `rows.sh H2-4` | [ ] |
| COMMIT | The commit | orchestrator | the commits | `rows.sh COMMIT` | [ ] |
| H2-6 | Finalize | orchestrator | the finalize commit | `rows.sh H2-6` | [ ] |
