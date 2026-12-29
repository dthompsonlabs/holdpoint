# Security

## Report a problem

Please use [private vulnerability reporting](https://github.com/dthompsonlabs/holdpoint/security/advisories/new) instead of a public issue. Only the latest release gets fixes.

## What is protected, and how

| Risk | Protection | Tested in |
|---|---|---|
| An action happens without approval | The action, its receipt and the approval are checked and saved in one database transaction | [`test_approval.py`](tests/test_approval.py) |
| The action changes after you approve it | An approval covers one SHA-256 fingerprint of the exact details. A changed detail needs a new approval. | [`test_approval.py`](tests/test_approval.py) |
| A crash makes it happen twice | One receipt is allowed for each run. Tests end the process just before and just after every save. | [`test_survival.py`](tests/test_survival.py) |
| Two copies of the app work on one run | A 10-second lease that only one can hold | [`test_survival.py`](tests/test_survival.py) |
| A message or document gives the AI orders | The AI can't choose steps or act. It only fills in text that you see before anything happens. | [`test_workflows.py`](tests/test_workflows.py) |
| The AI makes up an amount, link or address | Code compares the reply with the approved articles and warns you, including numbers written as words | [`test_workflows.py`](tests/test_workflows.py) |
| The screen shows something other than what is saved | Invisible and direction-changing characters are removed from AI answers and edits | [`test_workflows.py`](tests/test_workflows.py) |
| A run goes on forever | 6 AI calls and 15 minutes for each run, 300 AI calls a day | [`test_workflows.py`](tests/test_workflows.py) |
| Another website sends requests to the app | Host, Origin and Fetch Metadata checks before any other code runs | [`test_api.py`](tests/test_api.py) |

## Checked on every change

- [Gitleaks](https://github.com/gitleaks/gitleaks) scans the full history for secrets.
- pip-audit and pnpm audit look for known vulnerabilities in dependencies.
- Bandit and CodeQL look for unsafe code.
- Build steps are pinned to exact versions, and jobs get the least access they need.
- Each release carries a signed record of how it was built.

## Not covered

- **Outside systems.** "Exactly once" holds because the ticket and its receipt are saved in the same database. An email service or a real help desk can't join that transaction, so connecting one needs that service's own duplicate protection.
- **Whether you read it.** The app shows the exact action and its warnings. It can't stop someone from approving without looking.
- **Every wrong statement.** The reply check compares numbers, links and addresses. A wrong sentence without any of those can pass, which is why a person decides.
- **Whether a quote supports the answer.** Code proves that the words are in the document, and that a number in the answer is in its quote. It can't prove that "yes" or "no" is the right reading.
- **Other programs on your computer.** The records are a normal, unencrypted file in your user folder.
- There is no sign-in, so keep the app on `127.0.0.1`. There has been no outside security audit.
