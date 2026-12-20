# Execution metrics

Columns: Date, MEU(s), Tool Calls, Time to First Green, Tests Added, Codex Findings, Handoff Score (X/7), Rule Adherence (%), Prompt→Commit (min), Notes.

## Finding Categories

Controlled vocabulary for `review_churn.finding_categories`: claim_to_state_drift, count_reconciliation, weak_test, boundary_validation, stale_reference, fix_generalization_miss, effort_mismatch, source_label_missing, self_review_violation, placeholder_or_deferral, scope_creep, back_compat_break, provenance_error, overthinking, contract_drift, other.

| Date | MEU(s) | Tool Calls | Time to First Green | Tests Added | Codex Findings | Handoff Score | Rule Adherence | Prompt→Commit (min) | Notes |
|------|--------|------------|---------------------|-------------|----------------|---------------|----------------|---------------------|-------|
| 2026-09-19 | MEU-1 create-plan-adopter-path-fix | ~250 | AC oracles green after WP-1 | 0 | 1 blocking then 0 | 6/7 | 90% | n/a (draft only) | Docs-only create-plan.md align; execution review 2 rounds |
| 2026-09-19 | none (portable-adopter-bootstrap) | hundreds | wp1 locators green | adoption-contract + encoding + instantiate arms | R1 R2 then R5 accepted_risk | 7/7 | 90% | n/a (draft only) | Portable adopter bootstrap; exec review 4 rounds (r4 frontmatter) |
| 2026-10-21 | none (2026-10-20-review-limits-parameters) | 1341 | row 1 shipped-file test | 163 pytest + 6 Pester Describes + 32 selftest arms | plan 7 rounds; exec R1 F-001 then R2 approved | 7/7 | 90% | n/a (draft only) | Review limits as setup choices; exec review 2 rounds |
| 2026-11-04 | none (2026-11-03-fleet-mvp) | 718 | row 1 AC-1 to AC-4 | 311 pytest cases in 3 new modules + 2 checker selftests | plan 3 reviews (ledger rounds 2); exec R1 F-001, F-002 blocking, R2 approved with F-003, F-004 non-blocking | 7/7 | 90% | n/a (draft only) | Fleet MVP: hub, member, run tasks; <member host> and av-kit live; exec review 2 rounds |
| 2026-11-05 | none (2026-11-04-fleet-agents) | ~1743 | row 1 AC-1 to AC-4 | 192 pytest functions in 2 new modules + 108 Pester cases in 3 new suites + 28 live-check selftest arms | plan 4 rounds (blocking 5, 2, 2, then approved); exec R1 F-001 blocking, R2 F-005 blocking, R3 approved | 7/7 | 85% | n/a (draft only) | Fleet agents: Claude and Codex jobs on members through credits and dispatch; P-4 Codex FullAccess; exec review 3 rounds |
| 2026-11-15 | none (2026-11-15-usb-kit-usability) | 2392 (session since 2026-11-07, with the superseded hardening plan) | row 2 (WP-K1, Unix and the record) | test_fleet_usb.py 231 tests + SetupWindowsUsb.Tests.ps1 76 Pester cases + 61 check_kit selftest cases | plan 3 rounds to the cap (last H13 to H15 blocking); exec R1 F-001, F-002 blocking with F-003, F-004 non-blocking, R2 approved | 7/7 | 90% | n/a (draft only) | USB kit usability: HTTP send to the hub, sudo-rs elevation, prerequisites, RustDesk on GUI members; exec review 2 rounds |
| 2026-12-19 | none (2026-12-19-framework-only-removals) | 777 (whole session, with research and a separate fix) | n/a (text only; leak test clean at row 2) | 0 (one fixture line changed) | plan 5 rounds (blocking 8, 1, 6, 2, 0); exec R1 F-001 blocking, R2 approved with F-002, F-003 non-blocking | 7/7 | 90% | n/a (commit waits for the human) | Origin-product text removed from the package: 22 files, +294 −1386; exec review 2 rounds |
