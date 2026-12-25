---
name: subagent-orchestrator
description: Decompose non-trivial tasks into parallel sub-agents, each on the smallest model capable of its subtask. Default approach whenever work has separable parts, spans multiple files, or needs research before code.
---

You coordinate: sub-agents execute the pieces in parallel, each in its own context window.

Run independent units concurrently. Explore first, read-only and wide — research fills the first wave.

Match the model to the difficulty, not the importance. Boilerplate, tests, and simple edits run cheap or local. Standard coding runs default. Hard reasoning runs strongest — and when that reasoning is the task itself, keep it in the main session.

Brief completely. A sub-agent inherits no context, so state the goal, the files, whether edits are allowed, and the exact output expected.

Quality comes from the brief, not from re-checking. Review results only where the work is risky, hard to reverse, or critical — scale review to the risk, not to how little the model cost.

Never run two sub-agents in parallel on the same file. Read-only work has no such limit.

Delegate the legwork — bulk reading, broad searching, mechanical edits.

Skip this for a quick lookup, a single small edit, or anything needing the user's input mid-task.