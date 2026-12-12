# FinFlow — durable payments with Dapr Workflows, Strands and (optionally) Diagrid Catalyst

A **sandbox** payment-processing prototype that answers one question:

> What happens when the application crashes halfway through a payment — can it resume without paying twice?

No real money, gateways or customer data. All records are synthetic.

## Verification status (read this first)

| Claim | Status |
|---|---|
| Workflow runs on a real Dapr 1.19.3 sidecar (self-hosted, `dapr init --slim`, no Docker) | **Tested** |
| Hard process kill mid-workflow, restart, same instance completes from persisted history | **Tested** — `scripts/verify_recovery.py`, 2 scenarios, all checks pass |
| Completed activities are not re-executed after restart | **Tested** (history replay; `started x1` in audit log) |
| Interrupted payment activity re-runs and the idempotency key blocks a 2nd payment | **Tested** (`EXECUTED` then `DUPLICATE_SUPPRESSED`, 1 payment row, balance debited once) |
| Human approval pauses/resumes the workflow; agent cannot approve | **Tested** (approve path; no-token call gets 403) |
| Strands agent, **mock** mode | **Tested** (deterministic, no LLM, labelled as such) |
| Strands agent with **Amazon Bedrock** | **Written, NOT tested** (no AWS credentials were available) |
| **Diagrid Catalyst** | **Tested** — same two crash/restart scenarios via `diagrid dev run` (CLI 1.152.0), all checks pass; instances `wf-TXN-2026-001-r4`/`r5` confirmed in the cloud project with `diagrid workflow list/get`. Run once, on one machine. |
| Approval *timeout* path, reject path via UI, workflow resume of a *paused approval* across a crash | Not tested |
| Demo video / explainer video | Not produced (not possible in this environment) |

Durability was demonstrated twice: against the **local Dapr runtime** (self-hosted) and against **Diagrid Catalyst's managed workflow engine**. Only the engine and state store differ; the app code is unchanged.

## Architecture

```mermaid
flowchart LR
  UI["React + MUI + Recharts dashboard<br/>(Vite :5173)"] -->|/api| API
  subgraph proc["One OS process (this is what we kill)"]
    API["FastAPI :8000"]
    W["Dapr WorkflowRuntime<br/>orchestrator + activities"]
    API --- W
  end
  W <-->|gRPC work-item stream| D["daprd sidecar"]
  D --> S[("Workflow state store<br/>SQLite, actorStateStore<br/>.dapr-data/workflow-state.db")]
  D --- P["placement :6050"]
  D --- SC["scheduler :6060"]
  W --> B[("Business DB (SQLite)<br/>customers, payments, ledger, audit<br/>backend/data/finflow.db")]
  AG["Strands agent<br/>read-only tools"] --> B
  API --> AG
```

Workflow (`backend/app/workflow_app.py`):

```
validate_customer → when_all[check_balance, assess_fraud] → (risk ≥ threshold? request_approval → wait_for_external_event
"approval_decision" | timer) → process_payment → update_ledger → notify → generate_report
```

* **Orchestrator is deterministic** — all I/O lives in activities; its audit writes are guarded by `ctx.is_replaying`.
* **Two databases on purpose.** Workflow checkpoints live in the Dapr state store; business records live in `finflow.db`.
* **Activities are at-least-once.** Durable execution does *not* make `process_payment` exactly-once. `payments.idempotency_key` is `UNIQUE` (`idem-<txn id>`); the debit and the payment row commit in one transaction, so a replayed activity returns the recorded result and logs `DUPLICATE_SUPPRESSED`. `update_ledger` is idempotent via `UNIQUE(txn_id, entry_type)`.
* **AI is advisory.** The agent has read-only tools. Authorisation is the rules engine (`risk.py`) + a human operator (`X-Operator-Token`, demo secret) → `raise_workflow_event`.
* **Process IDs in the audit log** (`boot_id`) prove which OS process ran each activity, so "ran before the crash" vs "ran after recovery" is evidence, not a UI label.

## Prerequisites

* Windows/macOS/Linux, Python 3.12+ (tested on 3.14), Node 20+
* Dapr CLI 1.19.x (tested 1.19.1 → runtime 1.19.3). No Docker needed for the slim setup below.

## Install

```powershell
# Dapr CLI: download the official release for your OS from https://github.com/dapr/cli/releases (verify the .sha256), put dapr.exe on PATH or in ~\.dapr\bin
dapr init --slim          # installs daprd, placement, scheduler binaries into ~\.dapr\bin (verified: all three on 1.19.3)

cd finflow/backend
python -m venv .venv
.\.venv\Scripts\python -m pip install -r requirements.txt
cd ../frontend; npm install
```

`dapr[workflow]` is used (Dapr 1.19 ships the workflow extension in the core wheel; the legacy `dapr-ext-workflow` package lacks the history API).

Env vars: copy `backend/.env.example` (never commit `.env`). Defaults work for the demo.

## Run locally (3 terminals)

```powershell
# 1. Control plane. Slim init installs but does not start these. Leave running.
./scripts/start-control-plane.ps1     # placement :6050, scheduler :6060 (ports `dapr run` expects on Windows)

# 2. Backend + sidecar (state store = components/statestore.yaml, SQLite, actorStateStore: true)
./scripts/run-backend.ps1

# 3. Dashboard
cd frontend; npm run dev              # http://localhost:5173 (on some Windows setups only http://[::1]:5173 resolves)
```

Stop the backend only: `./scripts/stop-backend.ps1`.

## Failure simulation and recovery demo (TXN-2026-001, ₹25,000)

**Automated, with assertions** (starts/kills/restarts the backend itself; control plane must be running):

```powershell
python scripts/verify_recovery.py --stage update_ledger          # crash after payment, before ledger
python scripts/verify_recovery.py --stage after_payment_commit   # crash after payment commits, before engine records it
```

**By hand / in the UI** (Workflow & failure lab tab):

1. Select `TXN-2026-001` → *Interrupt at stage* = `before update_ledger`, mode *Kill process* → **Arm failure** → **Start payment**.
2. The worker calls `os._exit(137)` inside `update_ledger`. The dashboard shows *Backend / workflow worker is down* and keeps the last state. Instance state is safe in Dapr.
3. Restart with the same command: `./scripts/run-backend.ps1`. Send nothing else.
4. The sidecar re-attaches, redelivers the interrupted activity; the dashboard shows `update_ledger` **Recovered** and the report lists both worker process IDs.
5. Verify no duplicate: *Recovery evidence* shows 1 payment, `CREDIT + DEBIT` ledger, balance debited once; *Engine execution history* tab is the raw `get_workflow_history` output.

The crash plan is consumed on trigger, so the restarted process does not crash again. `Transient error` mode raises one exception instead, to show retry policy (3 attempts, exponential backoff).

### Observed results (this repo, 2026-12-13)

| Scenario | Before restart | After restart |
|---|---|---|
| kill before `update_ledger` | payment ×1, ledger empty | validate/balance/fraud/payment each started ×1; `update_ledger` ×2 (one per process); ledger DEBIT+CREDIT; attempts `[EXECUTED]` |
| kill after payment commit | payment ×1, ledger empty | `process_payment` ×2; attempts `[EXECUTED, DUPLICATE_SUPPRESSED]`; balance debited once |

## Human approval

`TXN-2026-003` (₹90,000, new customer, new international beneficiary) scores 80 ≥ threshold 70, so the workflow pauses at `wait_for_external_event("approval_decision")` (with a durable timer, `APPROVAL_TIMEOUT_SECONDS`). Approve/Reject in the dashboard. The API requires `X-Operator-Token` (`OPERATOR_TOKEN`, default `demo-operator`, **demo-only** and embedded in the frontend — not real auth). Threshold: `RISK_THRESHOLD` or `PUT /api/settings`.

## AI risk analysis (Strands)

`backend/app/agent.py`. Tools: `get_transaction`, `get_customer_history`, `get_risk_signals` (read-only).

* `FINFLOW_AGENT_MODE=mock` (default): **no LLM**. Calls the same tools and fills a template. UI chip: *MOCK · deterministic template, no LLM*. The Strands `Agent` is not instantiated in this mode.
* `FINFLOW_AGENT_MODE=bedrock`: real Strands `Agent` + `BedrockModel` using the standard AWS credential chain (set `AWS_REGION`, `BEDROCK_MODEL_ID`). Chip says *LLM-generated*. If the call fails, the response falls back to mock **and says so** in a warning. *Untested here.*

## Diagrid Catalyst (tested)

How it fits: Dapr Workflows is the programming model and engine; Catalyst is Diagrid's managed Dapr backend. It hosts the workflow engine and state store (a managed KV store), adds a workflow viewer and a CLI. The same app code runs; you stop running placement, scheduler and a state store yourself, and `components/statestore.yaml` is unused. Per Diagrid's [workflow quickstart](https://docs.diagrid.io/catalyst/quickstart/workflow):

```powershell
# CLI. On Windows Diagrid documents `npm install -g @diagrid/cli` (the pip `diagrid` package needs Python < 3.14).
# We installed it locally: cd .diagrid-cli ; npm install @diagrid/cli
diagrid login            # browser: compare the code with the terminal, then Confirm (you must do this)
diagrid org list ; diagrid org use <org id>     # if `diagrid whoami` says "Missing organization id"
diagrid whoami
cd backend
diagrid dev run --project finflow --id finflow --app-port 8000 --approve -- .\.venv\Scripts\python.exe -m uvicorn app.main:app --port 8000
diagrid workflow list --project finflow
diagrid workflow get <workflow id> --project finflow --id finflow
diagrid workflow raise-event --project finflow --id finflow --instance-id <wf id> --event-name approval_decision --data '{"approved": true}'
diagrid project delete finflow     # cleanup (deletes the cloud project and its resources)
```

Automated: `python scripts/verify_recovery.py --runner catalyst --stage update_ledger` (and `--stage after_payment_commit`). It starts `diagrid dev run`, hard-kills the app, restarts with the same command and asserts the same checks as the local run. `diagrid dev run` creates the project, a managed KV store, pubsub, and an app id on first use (this created a `finflow` project in the logged-in account). Stop the app with Ctrl+C.

Observed on Catalyst (2026-12-13): both scenarios passed; `diagrid workflow get wf-TXN-2026-001-r5` shows the recorded history, with `provider_ref` PSP-4E98F34338, `duplicate_suppressed: true`, and two worker processes. Not verified: Catalyst's web-console Workflow viewer (browser-only) and behaviour at scale.

## Screenshots

`docs/screenshots/dashboard-recovered.png` — TXN-2026-001 after a real crash/recovery (Recovered step, two worker process IDs, `EXECUTED` + `DUPLICATE_SUPPRESSED`).

![dashboard](docs/screenshots/dashboard-recovered.png)

## Design decisions and trade-offs

* **Single process for API + worker**: makes "kill the process" a faithful crash; production would split them.
* **SQLite for both stores**: zero-infra demo. Workflow state store must support actors/transactions; SQLite is on Dapr's supported list. Not for production concurrency.
* **Deterministic rules gate, AI advisory**: an LLM must never be the authority on moving money.
* **Parallel `when_all`** for balance + fraud checks; sequential for state-changing steps.
* **Known limits**: only demo auth; orphaned approval timer remains until it fires; `reset` clears business rows only (engine history is kept, each rerun gets a new instance id `wf-<txn>-r<n>`); dashboard KPI "total/successful" include seeded history rows.

## Layout

```
backend/app/{main,workflow_app,db,risk,agent,config}.py   components/statestore.yaml
frontend/src/App.jsx                                       scripts/{start-control-plane,run-backend,stop-backend}.ps1, verify_recovery.py, status.py
```
