# Long test runs on a second computer

This guide is for a project that runs a long test on a second computer. The second computer does the
test, and the main computer stays free for other work. Read the six lessons before the first run.
Then use the steps in [Steps for each run](#steps-for-each-run).

The numbers come from one project with one second computer. They are examples. Measure your own
numbers before you use them. In this guide, "full gate" is the complete test that a project requires
after the code review.

- [1. Do a real run before the code review](#1-do-a-real-run-before-the-code-review)
- [2. Measure the number of workers](#2-measure-the-number-of-workers)
- [3. Keep run files outside the work tree](#3-keep-run-files-outside-the-work-tree)
- [4. Check the tools before the run](#4-check-the-tools-before-the-run)
- [5. Clean up after each run](#5-clean-up-after-each-run)
- [6. Repeat a failed run on the main computer](#6-repeat-a-failed-run-on-the-main-computer)
- [Steps for each run](#steps-for-each-run)
- [What the evidence does not show](#what-the-evidence-does-not-show)

## 1. Do a real run before the code review

**Do:** Run the complete test on the second computer before you ask for the code review of the new
route. Use the real test, not a short sample. This early run tests the route only. It never replaces
the one full gate after approval.

**Why:** In the example project, the first real run came after three review rounds. It failed 4 of 15
required checks, and the reviews had not found the causes. The first four real runs did not pass.

**Check:** The review request names the early run, its result and its log.

## 2. Measure the number of workers

**Do:** Measure the number of parallel test workers on the second computer itself. Do not copy the
number from the main computer. Do the real run at normal priority for processor, disk and memory, and
measure at the same priority. Change one thing at a time.

**Why:** Both values can change the time. In the example project, 12 slow test files took 101 seconds
at normal priority and 1,249 seconds at low disk priority. In a different measurement on the same
processor cores, 8 workers took 154 seconds and 16 workers took 125 seconds. With 28 workers, the test
took 131 seconds and 1 test failed.

**Check:** For each measurement, record the worker count, the priority, the time and the highest memory
use. Two measurements that you compare differ in one value only.

## 3. Keep run files outside the work tree

**Do:** Put logs, temporary files and test output in a folder outside every git work tree on the second
computer.

**Why:** A test can look for a parent git folder and find the wrong one. In the example project, one
run had 53 failed Python tests. For 52 of them, the cause was a run folder inside a work tree.

**Check:** Run `git rev-parse --show-toplevel` in the run folder. The command must fail.

## 4. Check the tools before the run

**Do:** Compare the installed tools with the list that the test needs, immediately before each run.
Stop before the first test if a tool is missing or has a wrong version. For a computer that the fleet
of this framework manages, `fleet.py check --project <project>` does a part of this check. If a tool is
missing, it names the tool and exits with code 6. The fleet setup guide uses it at setup only.

**Why:** A missing tool can fail late in a long run. In the example project, a passing run takes about
50 minutes.

**Check:** The log shows the tool check and its result before the first test.

## 5. Clean up after each run

**Do:** Give each run its own folder. Keep the folder for some days as evidence, then delete it. Before
the first automatic deletion, make a list of the folders that the rule selects and read it. Never use
a shared log folder as the folder to clean.

**Why:** In the example project, one failed run left 5.1 to 5.5 GiB on the disk. These files can also
disturb a later run. In one comparison, 17 test workers crashed when the old files were there, and all
70 tests passed without them. That project keeps a folder for 3 days after the last change in it. A
marker file protects a folder that must stay longer.

**Check:** Record the free disk space after each run. The value must stay almost the same from week to
week.

## 6. Repeat a failed run on the main computer

**Do:** If a run on the second computer fails, repeat the same state of the code on the main computer.
Keep the log of the failed run, and find its cause.

**Why:** The repeat shows whether the failure follows the code or the computer. In the example project,
one run failed 1 test, and the same code passed on the main computer. The recorded cause was a fault in
the test: it needed two different clock values and got the same value twice.

**Check:** The report names both runs, both results and the cause. It keeps the failed run also after a
pass on the main computer.

## Steps for each run

1. Check the input: the code state, the approval and each file that the run command names. In the
   example project, one run stopped before the first test because the command named the wrong file.
2. Check the tools, as in lesson 4.
3. Write one line at the start: the code state, the computer and the time.
4. Hold changes to the main branch during the run, if your process compares that branch before and after
   the run. Leave the main computer free for all other work.
5. Start the run at the measured worker count and priority.
6. Write one line at the end: the result, the time and the log.
7. End the hold after each run, also after a failed or stopped run.
8. Count the result as the full gate only if the run used the operating system that your project
   requires. To compare one test stage on two computers, use `tools/fleet_stage_compare.py`. Its result
   never counts as the full gate.

## What the evidence does not show

- The example project counted 12 starts of the full gate on one second computer. Two of them were for
  diagnosis. Four runs passed, seven runs did not pass, and one start stopped before the first test.
  These counts are too small for a failure rate.
- The worker measurement used a part of the tests. No two full runs differed only in the worker count.
  No worker count here is a recommendation.
- There is one paired, passing timing comparison with the same code. The run took 3,035 seconds on the
  second computer and 2,779 seconds on the main computer. Your computers can give a different result.
- All 12 starts used the same type of computer and the same operating system.
