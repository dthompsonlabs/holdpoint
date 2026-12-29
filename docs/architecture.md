# How it is built, and why

One Python process serves the web page, the API and a worker. Everything is saved in one SQLite file.

## The life of a run

```mermaid
stateDiagram-v2
  [*] --> Queued
  Queued --> Running: a worker takes it
  Running --> Waiting: hold point reached
  Running --> Failed: a step can't finish
  Failed --> Queued: try again, finished steps are kept
  Waiting --> Queued: you approve
  Waiting --> Stopped: you refuse
  Running --> Done: the approved action is done once
  Done --> [*]
  Stopped --> [*]
```

1. A worker takes the run and holds a 10-second lease, which it renews while it works.
2. Each step's result is saved before the next one starts. After a crash, finished steps aren't repeated.
3. The last step proposes an action. Its details get a SHA-256 fingerprint, and the run stops.
4. Your approval stores that fingerprint. Changing any detail makes a new request.
5. The worker checks the fingerprint again. The action, its receipt and the end of the run are then saved in one transaction, so all three happen or none do.

## Where things are

| File | Job |
|---|---|
| [`workflows.py`](../src/holdpoint/workflows.py) | The three workflows, their prompts and the checks on what the AI wrote |
| [`engine.py`](../src/holdpoint/engine.py) | The worker, limits and schedules |
| [`store.py`](../src/holdpoint/store.py) | Every change of state: leases, hold points, approvals and receipts |
| [`numbers.py`](../src/holdpoint/numbers.py) | Reads numbers written as digits or words |
| [`security.py`](../src/holdpoint/security.py) | Refuses other hosts, other websites and oversized requests |
| [`web/src`](../web/src) | The interface |

## Decisions

**Plain steps, not an agent that picks its own.** Each workflow is a short list in code. The AI fills in some of the steps and never chooses the next one, so a tricked model has nothing to act with.

**About 500 lines of my own instead of LangGraph or Temporal.** Both can save progress and wait for a person. For one computer they add a large dependency or a server. Writing the state changes as SQL transactions also makes the main promise easy to test. With many workers or outside systems, I would use Temporal.

**Tests that really end the process.** A test starts the engine in a separate process and ends it just before or after a save, then starts again and counts the tickets. Pretending to crash would miss what the operating system does.

**The AI never sees the weekly figures.** It writes sentences with placeholders, such as `{opened}`, and code fills them in. It can't get a number wrong that it never writes.

**A person's edits are checked too.** They go through the same rules as the AI's answer and need their own approval.
