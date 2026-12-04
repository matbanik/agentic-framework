---
date: "2026-11-19"
project: "beta"
template_version: "2.0"
---

# Beta reflection

A v2 reflection: its RULE-n block has no DESTINATION line.

## Next Session Design Rules

```
RULE-1: Fill the residue block by hand.
SOURCE: the residue tool did not exist yet
EXAMPLE: "no residue block" -> "a hand-written residue block"
```

## Instruction Coverage

```yaml
schema: v1
session:
  id: beta
  task_class: tdd
  outcome: success
sections:
  - { id: core_rule, cited: true, influence: 1 }
loaded: { workflows: [], roles: [], skills: [], refs: [] }
decisive_rules: []
conflicts: []
note: fixture
```
