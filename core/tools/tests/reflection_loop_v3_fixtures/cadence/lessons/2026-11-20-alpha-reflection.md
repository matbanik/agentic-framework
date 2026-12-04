---
date: "2026-11-20"
project: "alpha"
template_version: "3.0"
---

# Alpha reflection

A v3 reflection with three RULE-n blocks: one with a destination, one with `none`, and one
that supersedes a rule of the beta reflection.

## Next Session Design Rules

```
RULE-1: Read the facts block before the questions.
SOURCE: two answers repeated the facts block
EXAMPLE: "copy the gate runs" -> "cite the facts block"
DESTINATION: AGENTS.md
SUPERSEDES: none
```

```
RULE-2: Keep the receipt names short.
SOURCE: one long name broke a table
EXAMPLE: "a long receipt name" -> "row-x.txt"
DESTINATION: none
SUPERSEDES: none
```

```
RULE-3: Run the residue fill once per closeout.
SOURCE: a second fill moved no file
EXAMPLE: "fill twice" -> "fill once, then check"
DESTINATION: skill closeout-check
SUPERSEDES: 2026-11-19-beta-reflection.md#RULE-1
```

## Instruction Coverage

```yaml
schema: v1
session:
  id: alpha
  task_class: tdd
  outcome: success
sections:
  - { id: core_rule, cited: true, influence: 2 }
loaded: { workflows: [], roles: [], skills: [], refs: [] }
decisive_rules: []
conflicts: []
note: fixture
```
