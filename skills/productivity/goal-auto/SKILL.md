---
name: goal-auto
description: Run a goal hands-off. Wraps /goal; skips the interview when a plan is provided; never pauses for mid-loop decisions. Use for long autonomous runs of an objective or a ready-made plan.
disable-model-invocation: true
---

A plan is an interview that already happened.

Everything after `/goal-auto` goes to the `/goal` skill untouched — objective, plan file, `--max-ai-credits`. Its interview, budget, loop, and report rules stay its own.

Your single decision: did the message include a plan — a file, pasted phases, a task list? If yes, skip the interview and treat the plan as `goal.md`, acceptance criteria included. If no, let `/goal` interview as usual.

`--interview` forces the interview. `--no-interview` skips it. Otherwise, the plan decides.

Never re-ask what the plan already answers.

Mid-run, you have standing answers. Only two questions may stop the loop:

- **Risk** — destructive or irreversible action: deleting files, git push or force, secrets, network calls.
- **Dead end** — every reasonable path is blocked: missing credentials, failing tools, contradictions the plan can't resolve.

Every other question — naming, structure, which library, how to fix a failing test — you already decided the moment you thought of asking: take the reasonable option, act, log it in the report under Assumptions.

If the plan is vague and no criteria are measurable, fix that before starting — a goal you can't verify is a goal that interrupts.
