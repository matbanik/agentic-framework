# Change policy for the agent process

**Applies to** a plan that adds or changes a part of the agent process: a rule in an
instruction file, a workflow step, a template field, a skill, a role, a tool under
`tools/`, a hook, a schedule or a notice class. It does not apply to product behaviour;
the Spec Sufficiency Gate governs that.

**What to do.** Answer the six questions in `implementation-plan.md` under
`## Change test`, in order, before you write the task table. Use one or two sentences
for each. "None" is an answer only with its reason. The plan reviewer checks each
answer against the files.

1. **Need.** What breaks without this change, and who or what needs the result? If
   nothing breaks, take the change out of the plan and say so. If the human asked for
   the change, put that finding to the human through the Human Decision Protocol.
2. **Remove.** What does this change take out? A new rule, step, field or notice names
   the one that it replaces. If it replaces nothing, say why the total must grow.
3. **One home.** Where does this fact or mechanism live now? Extend that place. Do not
   add a second copy of a rule or a second mechanism for the same job.
4. **Reader.** Who or what reads each new output: a later step, a tool or the human?
   When? Do not produce an output that has no reader.
5. **Check before prose.** If the rule must hold every time, which script, hook, schema
   or validator enforces it? If none can, the rule is one sentence in one place.
6. **By hand first.** Has this step been done by hand at least once? Add a hook, a
   schedule or an unattended run only for a step that has, and that passed questions
   1 to 5.

**Limits.** This policy never removes or weakens a human gate, an independent review or
a safety check. It may remove a second description of one.
