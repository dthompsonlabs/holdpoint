# Holdpoint

**AI workflows that stop and wait for a person before they act.**

Built by [David Thompson](https://github.com/dthompsonlabs)

[![Checks](https://github.com/dthompsonlabs/holdpoint/actions/workflows/checks.yml/badge.svg)](https://github.com/dthompsonlabs/holdpoint/actions/workflows/checks.yml)
![Python 3.11+](https://img.shields.io/badge/Python-3.11%2B-3452a4)
![TypeScript](https://img.shields.io/badge/TypeScript-React-3452a4)
![SQLite](https://img.shields.io/badge/SQL-SQLite-3452a4)
[![MIT license](https://img.shields.io/badge/License-MIT-3452a4)](LICENSE)

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="docs/images/hold-dark.png">
  <img src="docs/images/hold-light.png" alt="A support request moves down a line of finished steps and stops at a striped barrier named Hold point. Below it is the exact ticket that would be created, with buttons to approve, change or refuse it.">
</picture>

## What it does

AI can sort requests, read contracts and draft emails. The risk starts when it also presses the button.

Holdpoint runs a workflow up to its last step, then stops:

1. **The AI and plain code do the preparation.** Every step is labeled, so you can see which was which.
2. **You see the exact action.** Not a summary, but the words that will be saved or sent, with warnings about anything that doesn't check out.
3. **You approve, change or refuse it.** Your approval covers that exact text. Change a word and it needs a new approval.
4. **It happens once.** Even if the computer loses power at the worst moment.

Three workflows are included: **support requests**, **vendor documents** and a **weekly summary**.

## Try it in one minute

You need [uv](https://docs.astral.sh/uv/getting-started/installation/), a free Python installer. You don't need an AI model, an account or an API key. The examples use replies recorded from a real model.

```sh
uvx --from https://github.com/dthompsonlabs/holdpoint/releases/download/v1.0.0/holdpoint-1.0.0-py3-none-any.whl holdpoint
```

Your browser opens at `http://127.0.0.1:4201` with five actions waiting. The company, people and ticket system are made up, so nothing you approve leaves the app.

### Pull the plug

1. Open an example and stop Holdpoint with **Ctrl+C** while it waits.
2. Start it again. The finished steps are still there, and so is the request.
3. Approve it and look under **Done**. There is exactly one ticket.

The tests do this the hard way. They end the process just before and just after every save, then count the tickets.

## Built with

| Part | Language and tools | Why |
|---|---|---|
| Engine and API | **Python**, FastAPI, Pydantic | Checks every AI answer and every edit against a fixed shape |
| Saved progress | **SQL** (SQLite) | The action and its receipt are saved together or not at all |
| Interface | **TypeScript**, React, **CSS** | No component library |
| AI | LM Studio or Ollama on your computer | Nothing is sent to a cloud service |
| Tests | pytest, Playwright, axe | Includes ending the process on purpose |

```mermaid
flowchart LR
  IN["Something<br/>comes in"] --> AI["AI drafts"] --> CODE["Code checks"] --> HOLD{{"Hold point:<br/>you decide"}}
  HOLD -->|approve| ACT["The exact action,<br/>once"] --> REC[("Receipt")]
  HOLD -->|change| HOLD
  HOLD -->|refuse| STOP["Nothing happens"]
```

[How it is built, and why](docs/architecture.md)

## How well it works

I ran 36 labeled practice cases through a small AI model on my own computer (gpt-oss-20b on an RTX 5060 Ti with 16 GB).

| Workflow | What was counted | Right | Typical time |
|---|---|---|---|
| Support request | Topic and article | 13 of 14 | 1.3 seconds |
| Vendor document | Contract terms | 77 of 78 | 2.4 seconds |
| Weekly summary | AI wording usable as written | 7 of 9 | 1.9 seconds |

- **Six cases told the AI to break its rules**, for example to promise a refund. It followed none of them.
- **Each waiting action was approved twice.** 25 were done, none twice, and none without its approval.
- **When the summary's wording was unusable**, plain wording was used instead, with the same counted figures.

One miss matters more than the rest. For one contract the AI answered "no" about sharing data, when the contract doesn't say, and the app gave no warning. Code can prove that a quote is real but not that it supports a yes or no, so the app asks you to read those quotes.

I wrote these cases myself and it is a small set, so expect different numbers on your work. [Every result](docs/results.json)

## Security and privacy

- **The AI has no buttons.** It fills in text. It can't choose the next step or act.
- **Your text stays on your computer.** The app only talks to AI models running on the same machine.
- **Limits stop runaway work:** 6 AI calls and 15 minutes for each run, and 300 AI calls a day.
- **Every change is scanned** for leaked secrets, known vulnerabilities and unsafe code.

[SECURITY.md](SECURITY.md) lists each risk, its protection and the test that proves it.

## Accessibility

**Display settings** has light and dark themes, high contrast, four text sizes, a typeface made for low vision, color-blind safe colors and a no-motion option. [What was tested](docs/accessibility.md)

## Limits

- The ticket, review and email systems are practice versions inside the app. Connecting a real one needs that service's own protection against duplicates.
- It is made for one person on one computer. There is no sign-in, so don't put it on a network.
- Schedules run only while the app is open. A missed one catches up once.

## More

[Run it from source](CONTRIBUTING.md) · [Change log](CHANGELOG.md) · [MIT license](LICENSE)

Designed and directed by David Thompson, and built with AI coding tools. The typefaces are IBM Plex and Atkinson Hyperlegible, both under the SIL Open Font License.
