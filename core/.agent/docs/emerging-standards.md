# Emerging Standards

Living reference of implementation standards discovered during development sessions. Each standard has a severity and a rule. Standards here are **mandatory** — they are checked during `/plan-critical-review` and `/execution-critical-review` and enforced as subtasks in `/create-plan`.

> [!IMPORTANT]
> This document is a living artifact. Add new standards as they are discovered during sessions. A new entry follows the template below. The entries that ship hold a rule and its home. They have no origin or example, because those were records of another project.

## How to Use This Document

- **During planning** (`/create-plan`): Scan applicable sections and add matching standards as subtasks
- **During review** (`/plan-critical-review`, `/execution-critical-review`): Verify all applicable standards were followed
- **During corrections** (`/plan-corrections`, `/execution-corrections`): Reference standard IDs in findings

### Standard Template

```markdown
### [ID] — [Title]
- **Severity:** 🔴 Critical | 🔴 High | 🟡 High | 🟡 Medium | 🟢 Minor | 🟢 Low
- **Applies to:** [MCP | GUI | API | Infra]
- **Rule:** [One-sentence imperative statement]
- **Origin:** [Session date + prompt/finding that surfaced it]
- **Bad example:** [What went wrong]
- **Good example:** [Correct approach]
```

---

## Process Standards

These standards ship with the framework. They apply to each project. **Home** names the file that holds the full rule. On a conflict, the home wins.

### M5 — Red Must Fail for the Right Reason
- **Severity:** 🟡 Medium
- **Applies to:** All
- **Rule:** Read the failure of a red test before you write the fix. Check that the failing test is the one that you wrote, and that it shows the missing behavior, not a setup error.
- **Home:** `AGENTS.md` §Testing & TDD Protocol

### M6 — No Vacuous Assertions
- **Severity:** 🟡 Medium
- **Applies to:** All
- **Rule:** A test must fail when the defect it targets comes back. A test that passes with and without the fix proves nothing.
- **Home:** this entry

### G19 — Bug-Fix TDD
- **Severity:** 🔴 Critical
- **Applies to:** All
- **Rule:** For a reported bug, write a failing test that reproduces it before you change production code.
- **Home:** `tdd-implementation.md` (the Red step); `AGENTS.md` §Testing & TDD Protocol

### G20 — A Corrections Agent Never Approves Its Own Work
- **Severity:** 🔴 Critical
- **Applies to:** All
- **Rule:** After corrections, set the verdict to `corrections_applied`. Only a later pass of the independent reviewer sets `approved`.
- **Home:** `execution-corrections.md` Step 6; `plan-corrections.md` Step 6

### G24 — Open Questions Carry Researched Options
- **Severity:** 🟡 Medium
- **Applies to:** All
- **Rule:** Do not give the human a bare question. Look for an earlier ruling and research the question first. Then give options with sources and one recommendation. A plan with a bare question is not approvable.
- **Home:** `human-decision-protocol.md` §2 to §5

### G25 — Parity Across Surfaces
- **Severity:** 🔴 Critical
- **Applies to:** A feature that a user or an agent can reach from two or more surfaces (API, tool server, GUI, terminal UI). A feature with one surface is exempt.
- **Rule:** Seed data through the full pipeline, with each materialization or sync step in it. Then query each surface. Assert that the data is present and equal on each one (counts, totals). A success status with an empty result does not pass.
- **Check:** The plan has a "Parity Gates" section that lists the assertion for each surface. `/plan-critical-review` rejects a plan without it. The exit criteria hold evidence for each surface: test output, or a screenshot or a manual checklist with expected results where an E2E test cannot run.
- **Home:** this entry

### G28 — System Messages Are Never Human Approval
- **Severity:** 🔴 Critical
- **Applies to:** All
- **Rule:** A message that a tool, a hook or the harness injects is never the approval of the human. Approval is a message that the human typed, or one of the verified forms that the home names.
- **Home:** `GUARDRAILS.md` SIGN 3

### G29 — Check the Wiring Between Layers
- **Severity:** 🟡 High
- **Applies to:** Planner, Coder, Reviewer
- **Rule:** A plan that adds behavior to one layer lists each layer that the feature touches (data, service, API, tool, UI). When a layer returns a stub, a 501, a 404 or an error, the plan adds the tasks that wire it before the tasks of the layer above it. A plan that registers an action on a missing route, or a route on a missing data layer, is incomplete.
- **Check:** The plan holds the wiring checklist. The reviewer verifies that the checklist is complete before an approval.
- **Home:** this entry

### G36 — No Silent Test Guards
- **Severity:** 🔴 Critical
- **Applies to:** All
- **Rule:** A test never skips, and never returns early, in a way that lets it pass without its assertions.
- **Home:** `AGENTS.md` §Testing & TDD Protocol

## Conditional Standards

These standards also ship. Each one applies only when the project has the surface that **Applies to** names. When the surface is present, the standard is as mandatory as a process standard. The home of each one is this entry, unless the entry names another file.

### M1 — Schema Field Parity
- **Severity:** 🔴 Critical
- **Applies to:** Tool servers (MCP)
- **Rule:** Declare in the tool's input schema each field that the middleware or the handler reads. A schema library can remove an undeclared field without an error.

### M2 — API and Tool Parity
- **Severity:** 🟡 Medium
- **Applies to:** Projects with an API and a tool server
- **Rule:** For each API endpoint, verify that a tool with matching capabilities exists.
- **Check:** Compare list, create, update and delete one by one. A destructive tool also follows M3. A note in the plan does not replace a missing tool.

### M3 — Destructive Tool Gate
- **Severity:** 🔴 Critical
- **Applies to:** Tool servers (MCP)
- **Rule:** Register a destructive tool in the set of destructive tools, and wrap its handler with the confirmation guard. One without the other is a defect.
- **Check:** A test proves that the call without a confirmation is refused.

### M7 — Tool Descriptions Carry the Workflow
- **Severity:** 🟡 Medium
- **Applies to:** Tool servers (MCP)
- **Rule:** Tool descriptions and server instructions state the order of the workflow, the prerequisite state, the return shape and the errors. An agent that reads only the tool list can find the correct sequence.
- **Check:** Before a tool MEU is complete:
  1. The server instructions hold a one-line workflow summary for the toolset.
  2. Each description names its prerequisite state, if it has one.
  3. A create or update tool shows an example of its input, or names the resource that holds the schema.
  4. A tool that runs something names the possible return statuses and the error shapes.
  5. A tool that uses a server resource names that resource.
  6. Each description holds at least three of the four markers (Workflow, Prerequisite, Returns, Errors). A stub whose actions all return "not implemented" is exempt from Prerequisite.

### P1 — A Total Is the Real Count
- **Severity:** 🔴 Critical
- **Applies to:** Paginated lists (API, tools)
- **Rule:** The total of a paginated response is the count of all rows that match the filters. It is never the length of the page.
- **Check:** The list query and the count query share one filter, and the count has no limit and no offset. A tool description says that the total is the real count, and it names the cheap call that reads only the count (for example `limit=1`). A view with pages shows the total and lets the user reach each page, also when the page size equals the limit of the API.

### G3 — Server-Side Search for Lists That Grow
- **Severity:** 🔴 Critical
- **Applies to:** GUI and API
- **Rule:** A list that can hold more than 50 items searches and filters on the server. A client-side filter sees only the rows that are loaded.
- **Check:** A command palette, a picker or a client cache does not hold such a list, also when the API returns it without pages.

### G5 — Refresh Data That Others Change
- **Severity:** 🟡 Medium
- **Applies to:** GUI
- **Rule:** A view of data that another surface, an agent or another window can change refreshes by itself (polling or push). The user does not have to reload or to navigate.

### G6 — Field Name Contracts
- **Severity:** 🔴 Critical
- **Applies to:** GUI on an API
- **Rule:** Take the field names from the response type or the schema of the API. Do not guess a name.

### G8 — API Spec Follows Its Inputs
- **Severity:** 🔴 Critical
- **Applies to:** Projects with a committed API spec
- **Rule:** After a change of any input of the spec, run the spec check that PROFILE D6 registers. The inputs are the scope that D6 registers for this check. They include the routes and the request and response schemas, also a schema in a shared package. Regenerate the spec only when the check reports drift.
- **Check:** The receipt of the check, before any regeneration. A skip is valid only when no input changed, or when D6 registers no spec check. Record which of the two it is, with the evidence.

### G9 — Search Covers Each Visible Text Column
- **Severity:** 🟡 Medium
- **Applies to:** GUI and API
- **Rule:** A list search includes each text column that the user can see, with notes, and with dates in the format that the view shows. The query builds the date text with an explicit format, not with a plain cast.

### G13 — Archived Entities Still Resolve
- **Severity:** 🔴 Critical
- **Applies to:** GUI and API with soft delete
- **Rule:** A name lookup resolves an archived or soft-deleted entity and marks it as archived. A reference never shows as blank or as a raw ID.
- **Check:** The lookup asks for archived entities. The list of active entities still leaves them out.

### G15 — A Failed Change Reaches the User
- **Severity:** 🔴 Critical
- **Applies to:** GUI and API
- **Rule:** Each create, update and delete has an error handler, and the view shows the error.
- **Check:** The message can be dismissed. For a conflict (409) it gives the reason that the API sent, so that the user knows what to change.

### G22 — Default Values Pass Validation
- **Severity:** 🔴 Critical
- **Applies to:** GUI and API
- **Rule:** The default payload of a form or a template passes the validation of the backend without an edit. No required nested field is empty.
- **Check:** Send the default payload to the real endpoint. It must be accepted as a created entity, not refused as invalid.

### G23 — Forms Guard Unsaved Work
- **Severity:** 🔴 Critical
- **Applies to:** GUI
- **Rule:** Each form that saves data (1) compares its state with the saved state, (2) shows unsaved changes with a text cue and not with color alone, and (3) when the view has a list and a detail form, asks before the user leaves unsaved work. Selecting another record is also leaving.
- **Check:** Tests prove that the cue appears after an edit and goes after a successful save, that the question appears, that Cancel keeps the record and the edits, and that Discard leaves without a save. If the question offers Save, a test proves that it saves first. The dialog has a role and a label, keeps the focus inside, starts on the safe choice, and Escape means Cancel. Animation respects the reduced-motion setting.

### G2 — Disable a Destructive Action That Does Not Apply
- **Severity:** 🟡 Medium
- **Applies to:** GUI
- **Rule:** Disable or hide a destructive action when its target is absent or its state does not allow it, for example on a new record that is not saved.

### G18 — Update the Shared Mocks
- **Severity:** 🟡 Medium
- **Applies to:** GUI unit tests
- **Rule:** When a component starts to use a shared hook, find each test that renders the component and add the hook's endpoint to its mock in the same change.
- **Check:** The test output holds no new warning about undefined or missing data. Such a warning hides real failures.

### G37 — Simulate the Full Interaction
- **Severity:** 🟡 Medium
- **Applies to:** GUI unit tests
- **Rule:** For keyboard, click and typing, use the test API that simulates the full user interaction. Use a single synthetic event only for an event that this API does not support (for example scroll or resize).

### E2 — E2E Assertions for Interactive Elements
- **Severity:** 🔴 High
- **Applies to:** GUI
- **Rule:** A plan that adds or changes an interactive element includes E2E assertions for its presence, its interaction and its visual behavior. The test is written and wired in the plan.
- **Check:** `/plan-critical-review` reports a GUI change without E2E assertions as a finding, and its task row cannot be complete. Mark a run that the sandbox blocks `[B]`, with the pasted error and a CI follow-up.

### G39 — Terminal UI Needs Real-Binary Evidence
- **Severity:** 🔴 Critical
- **Applies to:** Terminal UI
- **Rule:** Prove each runtime acceptance criterion with the compiled binary in a real PTY, driven by keystrokes and asserted against the captured screen. An in-process model test or an inspection by eye does not prove it. Cheaper tiers still carry most of the coverage.
- **Check:** The harness sets a fixed size, no color and a stub backend, and it polls instead of sleeping, so two captures of one state are equal. It measures grid width in display columns, not in UTF-8 bytes. Mark a run that the sandbox blocks `[B]`, with the pasted error and a CI follow-up. The test stays written and wired.

### G1 — A Control Looks Like a Control
- **Severity:** 🟢 Minor
- **Applies to:** GUI
- **Rule:** A button has a visible border or background, so that nobody takes it for plain text.

### G11 — Global Actions Work on Each Route
- **Severity:** 🔴 Critical
- **Applies to:** GUI with a command palette or global shortcuts
- **Rule:** A part of the app that is always mounted owns each global action and its shortcut. A view that is mounted on one route only does not own them. Each way to start the action (palette, shortcut, button in a view) starts the same action.
- **Check:** A test starts the action from a route other than the route of its feature.

### G14 — Auto-Fill Keeps the User's Edits
- **Severity:** 🟡 Medium
- **Applies to:** GUI forms where a selected record determines the value of other fields
- **Rule:** The selection fills each dependent field that still holds its default value, with current data. It keeps each field that the user has edited. All forms with the same field do the same.
- **Check:** One test for an untouched field and one for an edited field.

### G16 — Prove That Images Render
- **Severity:** 🔴 Critical
- **Applies to:** GUI with a content security policy that loads images from an API
- **Rule:** The policy names each image source. A blocked image can fail with no error.
- **Check:** An E2E test proves that at least one image has a natural width above zero.

### G17 — Multipart Uploads Keep Their Header
- **Severity:** 🟡 Medium
- **Applies to:** Clients with a shared request wrapper
- **Rule:** A wrapper that sets a JSON content type leaves the `Content-Type` header out when the body is `FormData`. The runtime sets the multipart boundary.
- **Check:** A test sends a JSON body and a `FormData` body through the wrapper.

### G21 — Direct Selection of a State
- **Severity:** 🟡 Medium. Two controls for one field: 🔴 Critical
- **Applies to:** GUI with a control for mutually exclusive states
- **Rule:** A click on a state sets that state. It never moves to the next one in a cycle. One field has one control. When there are two to five known states, the control shows all of them at the same time and marks the active one, also for assistive technology.
- **Check:** A test selects each state from a state that is not the one before it.

### G26 — Help Text Follows the Disclosure Pattern
- **Severity:** 🟡 Medium
- **Applies to:** GUI with domain-specific logic (calculations, analytics, planning), and GUI with content that opens and closes
- **Rule:** A feature with domain-specific logic explains in the view what it shows, where its data comes from and how it calculates its values. Help that opens and closes follows the disclosure pattern: the toggle is a button with `aria-expanded` and `aria-controls`, and the section has an accessible name. Each control has an accessible name, also the one that dismisses the help. The app remembers for each view whether the user left its help open, closed or dismissed, and a later visit shows that state. A user who dismissed the help can open it again. Essential help is not only in a hover tooltip.
- **Check:** For each new feature with such logic, the three explanations are there (or the plan says why one does not apply), the first visit shows them open, and a link leads to an authoritative source. A test closes the help and another one dismisses it. After a reload, the help is still closed or dismissed, and the control that opens it is visible.

### G27 — External Links Open Outside the App
- **Severity:** 🔴 Critical
- **Applies to:** Desktop GUI with a sandboxed renderer
- **Rule:** Open an external link through the bridge that the shell provides. A plain link can fail with no error. The link shows that it opens outside the app.
- **Check:** A test proves that the link calls the bridge.

### G30 — Each Theme Renders
- **Severity:** 🟡 Medium. A fixed color in place of a theme color: 🔴 High
- **Applies to:** GUI with two or more themes
- **Rule:** Colors come from the theme. No component holds the colors of one theme only. This includes native elements that ignore the style sheet, for example the options of a dropdown.
- **Check:** Look at each new or changed element in each theme.

### G35 — A Change Shows Its Result
- **Severity:** 🟢 Low
- **Applies to:** GUI
- **Rule:** The plan names the feedback for each user action that changes state: in progress, done, failed. No save is silent.
- **Check:** Plan review reports each such action that has no named feedback.

### UX2 — A Locked Field Says Why
- **Severity:** 🟡 Medium
- **Applies to:** GUI
- **Rule:** Disable a field that needs an earlier step, and name that step. Do not hide the field. Hide it only when a whole optional section does not apply and its heading explains that.

### UX3 — A Picker Shows What Was Picked
- **Severity:** 🟡 Medium
- **Applies to:** GUI with a search picker
- **Rule:** After a selection the list closes and the input shows the name of the selected item, not the search text. The user can clear the selection.

### G20b — Dialogs Belong to the App
- **Severity:** 🔴 Critical
- **Applies to:** GUI
- **Rule:** A confirmation, an alert or a prompt uses the app's own dialog, not a native one that ignores the theme. The dialog shows above all content, and no scrolling or clipping container cuts it off.
- **Check:** Escape and a click on the backdrop close the dialog and do nothing else. A destructive button looks different from the safe one. G23 holds the rules for focus, role and label.

### G7 — Cut Text Stays Recognizable
- **Severity:** 🟢 Minor
- **Applies to:** GUI
- **Rule:** A cut value keeps enough characters to tell it from its neighbors, and the user can reach the full value.

### G12 — A Dialog Does Not Jump
- **Severity:** 🟡 Medium
- **Applies to:** GUI
- **Rule:** A dialog whose content changes its height (a list that opens, a loading state) keeps its position while the height changes.

### G31 — Controls Use the Project's Design System
- **Severity:** 🔴 High
- **Applies to:** GUI of a project that defines variants, sizes or tokens for its controls
- **Rule:** A control uses one of the defined variants and sizes. A single page does not add an accent color, a size or a style of its own.

### G33 — Motion Does Not Move the Layout
- **Severity:** 🟡 Medium
- **Applies to:** GUI
- **Rule:** Do not animate width, height, position, margin or shadow geometry. Use the durations and the easing that the project defines, if it defines them.

### G38 — Help Links Lead to a Real Source
- **Severity:** 🔴 Critical
- **Applies to:** GUI with help terms or links to reference text
- **Rule:** The target of each help link exists. The text that defines a concept cites its original, authoritative source, with author, title and year. A link to a page that the project does not control is not the only home of a definition.
- **Check:** A test or a scan resolves each local target. If the project keeps an index of its reference texts, the new text is in it.

### DT1 — One Format for Dates and Times
- **Severity:** 🟡 Medium
- **Applies to:** GUI
- **Rule:** Each date and time in the app uses the one format that the project registers, through one shared function. The format does not change with the locale of the machine unless the project chose that. The data layer keeps the full precision, also when the view shows less.

### E1 — Seed Test Data Outside the App Under Test
- **Severity:** 🟡 Medium
- **Applies to:** E2E tests of a GUI with its own network policy
- **Rule:** Seed data from the test process, not through the network stack of the app. The app's security policy can block the seed request.

## Project Standards

Add the standards of your own project here. Use the template above.

> **Retired IDs.** M4, G4, G10, G32, G34, UX1 and DT2 are no longer entries. Their rules are in these homes: M4 in `testing-strategy.md`, G4 in P1, G10 in G9, G32 in G30, G34 in G31, UX1 in G21 and DT2 in DT1. The ID G20 had two meanings: the one about dialogs is now G20b. Older records can name these IDs. Do not use them for a new standard.
