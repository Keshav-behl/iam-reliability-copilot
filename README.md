# IAM Reliability Copilot

This project runs a real login service, breaks it on purpose, and measures how well an AI agent
finds the cause and repairs it. Everything runs in GitHub Actions, with no paid services.

**Results: https://keshav-behl.github.io/iam-reliability-copilot/**

| 40 injected failures | First version | Current version | Plain rules |
|---|---|---|---|
| Cause identified first time | 20 | 34 | 40 |
| Incidents with a wrong action | 16 | 0 | 0 |
| Repairable failures recovered | 24 of 30 | 30 of 30 | 30 of 30 |
| Typical recovery time | 68 s | 119 s | 15 s |

From the runs for the [first](https://github.com/Keshav-behl/iam-reliability-copilot/actions/runs/51187927235)
and [current](https://github.com/Keshav-behl/iam-reliability-copilot/actions/runs/51193688757) versions.

**What this shows.** For known failures, plain rules are faster and more accurate, so they should go
first. The model never recognised the failure that had no runbook. The fixed safety checks stopped
all 15 of its attempts there and handed the problem to a human. Those checks, more than the model,
are what make the agent safe to run.

## How it works

```
test login every half second --> Prometheus --> alert --> Alertmanager
        |                                                      |
        v                                                      v
nginx (TLS) --> Keycloak --> Postgres              FastAPI: one open incident
                                                               |
                                                               v
     collect evidence --> find runbooks --> model picks a cause and one action
                                                               |
                               safety checks: do the facts support it?
                                                               |
                        low risk: run it      high risk: wait for approval
                                                               |
                   three good logins in a row? done.  If not, try once more.
```

1. A probe logs in as a test user, as a real application would, and exports the result as metrics.
2. Alerts say what users feel ("logins are failing"), never the cause.
3. The agent (LangGraph) gathers facts: recent logins, containers, database speed, certificate
   expiry, service-account state and server logs. Credentials are removed first.
4. It searches the runbooks in a local vector database (Chroma), one search per fact.
5. The model picks one cause and one action from a fixed list. It cannot write a command.
6. Fixed safety checks refuse any action the facts do not support. The model is told why and may
   choose again. After three refusals a human takes over.
7. Risky actions pause until someone approves them.
8. The incident closes only after three good logins in a row.
9. Every decision goes into a log where each entry includes the hash of the one before.

## What gets broken

Login server stopped, database stopped, expired certificate, service secret out of sync, service
account disabled, slow database connection, a brief drop that heals itself (the right move is to do
nothing), and a gateway failure with no runbook (the right move is to ask a human).

Each run compares the agent with plain if/else rules on the same failures. It also renews
certificates and rotates secrets under constant logins, and restores a destroyed database.

## Run it

You need Docker and Python 3.12, or open the repository in GitHub Codespaces.

```bash
pip install -r requirements.txt
./scripts/start.sh                                # DECIDER=rules skips the model download
python -m chaos.run_eval --only expired_certificate
```

Then open the API at http://localhost:8088/docs and the dashboard at
http://localhost:3000/d/login.

On GitHub: **Actions > Evaluate and publish > Run workflow**.

| Optional setting | Purpose |
|---|---|
| Secret `NVIDIA_API_KEY` | Use a hosted model instead of the small one that runs inside the job |
| Secret `SLACK_WEBHOOK_URL` | Send incident and approval messages to Slack |
| Variables `LLM_PROVIDER`, `NVIDIA_MODEL`, `OLLAMA_MODEL` | Choose the model |

Passwords are generated for each environment and never stored in the repository.

## Limits

- A small test environment, with one injected failure at a time.
- The runbooks were written for these failures. Real incidents are messier.
- During testing a script approves risky actions. In normal use a person does, through
  `POST /approvals/{id}`.
- The approval endpoint has no sign-in of its own. Do not expose it to a network.

## Code map

| Folder | Contents |
|---|---|
| `app/` | Evidence, runbook search, decisions, safety checks, agent flow, allowed actions, audit log, API |
| `probe/` | The test login |
| `lifecycle/` | Certificate renewal, secret rotation, backup and restore drill |
| `chaos/` | Failures and the evaluation |
| `runbooks/` | One page per known failure, plus four unrelated ones |
| `infra/` | Containers, alerts, dashboard |
