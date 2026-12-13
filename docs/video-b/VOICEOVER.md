# Video B: "The journey of an app" — voice-over and shot list (about 6:30)

Slides play from `play-all.html` in this folder (press Enter, then → for the next slide).
There is no slide B4: that is the **live demo**, recorded from the dashboard and terminal.
Speak at your own pace; the timings are guides. Sandbox project, synthetic data, no real money.

Say "no duplicate payment", never "exactly once". Say the AI agent runs in **mock mode**.

---

## B1 · Hook (slide b1-hook, 15 s)
Screen: "I will kill a payment app in the middle of a transaction" … "Will money be lost? Or paid twice?"

> Last time, a ₹25,000 transfer failed halfway and nobody could say where the money went.
> Today I'll build that exact payment, crash it on purpose, in the middle of the transaction,
> and show you what happens to the money. Will it be lost? Or paid twice? Let's find out.

## B2 · What I built (slide b2-architecture, 36 s)
Screen: boxes appear: dashboard, API, workflow code, Dapr sidecar, Diagrid Catalyst, business database, then the bolt.

> This is FinFlow, a sandbox payment app. No real money, all data is synthetic.
> A dashboard talks to a Python API. Inside the same process runs my workflow code,
> and this whole box is what I'm going to kill.
> Next to it sits the Dapr sidecar, the helper from the last video. It talks to Diagrid Catalyst,
> where the workflow engine runs, and where the progress of every payment is saved. That's the register.
> The business records, payments and ledger, go in a separate database.
> The key point: the workflow's progress lives outside my process. That's the whole trick.

## B3 · Six steps (slide b3-six-steps, 34 s)
Screen: six steps, the key `idem-TXN-2026-001`, then "KILL HERE" above Update ledger.

> A payment is six steps: validate the customer, check balance and fraud, process the payment,
> update the ledger, notify the customer, generate a report. Each one is a normal Python function.
> Look at the payment step. It carries a unique key. If it ever runs twice, the database refuses the second payment.
> That's the trap from the last video, and this is the fix.
> And here, right at the ledger step, is where I'll pull the plug.

*(Optional, 45 s: cut to the editor and scroll `backend/app/workflow_app.py`. Show the plan, then the payment step. Do not read it line by line.)*

## B4 · LIVE DEMO (about 3 minutes, no slide)

**Before recording:** Catalyst app running, dashboard open at http://localhost:5173, then run
`python scripts/reset-demo.py` (resets TXN-2026-001 and TXN-2026-002). Terminal font about 20 pt.

### 4a. A normal run (about 45 s) — use TXN-2026-002 (₹8,000 rent, low risk)
Click: select TXN-2026-002 → **Start payment**. Watch the cards turn green.

> First, the happy path. I start a payment and the six steps run one after another. Everything completes.
> That's what a normal day looks like.

### 4b. The crash (about 2 minutes) — use TXN-2026-001 (₹25,000)
1. Open the **Workflow & failure lab** tab and select **TXN-2026-001**.
2. Set **Interrupt at stage** to *before update_ledger*, mode *Kill process*. Click **Arm failure**.
3. Click **Start payment**.
4. The dashboard shows *Backend / workflow worker is down*. **Stop talking for 3 seconds.**
5. In the terminal, run the same `diagrid dev run …` command again. Send nothing else.
6. Watch `update_ledger` change to **Recovered**.

> Now the real test. I'm telling the app: die right at the ledger step. I arm the failure, and start the payment.
> The money moves, and then…
> *(pause)*
> The worker is dead. The process is gone. In the old way, this is where you'd be calling customer care.
> But the workflow's state was never inside that process. It's saved in Diagrid.
> So I start the app again with the same command, and I send nothing else.
> *(wait for recovery)*
> There it is. The app wakes up, reads its history, and picks up exactly at the ledger step.
> Validate, balance, payment: none of those ran again. Only the interrupted step did.

### 4c. The evidence (about 45 s) — dashboard
Show **Recovery evidence**, then **Engine execution history**, then **Audit history**.

> "It worked" isn't proof, so here's the proof. Payments executed: one. Ledger: debit and credit both there.
> Balance: debited once. This is the raw history from the engine.
> And in the audit log, every step records which process ran it. Two different process IDs: one before the crash, one after.

*(Optional, 20 s: run `python scripts/verify_recovery.py --runner catalyst --stage after_payment_commit` — or just show its earlier output — to show `EXECUTED` then `DUPLICATE_SUPPRESSED`.)*

### 4d. From Diagrid's side (about 30 s) — terminal
```powershell
diagrid workflow list --project finflow
diagrid workflow get <workflow id> --project finflow --id finflow
```
> And here's the same workflow from Diagrid's side. One command lists every workflow in my project,
> another shows the full history of one run. I didn't set up a scheduler or a database for any of it.

(Use the CLI. The Catalyst web viewer was not tested, so don't promise it.)

## B5 · The evidence recap (slide b5-evidence, 26 s)
Screen: two process rows (987113a4 then 29cc541a), then Payments 1 / CREDIT + DEBIT / debited once.

> Here's the whole story in one picture. The first process ran validate, balance and payment, then died at the ledger.
> A second process picked up the same workflow and finished it. The first three steps never ran again.
> One payment. Ledger complete. Balance debited once.

## B6 · What I tested, what I didn't (slide b6-honest, 28 s)

> To be fair, here's what I tested. Crash and recovery, locally and on Diagrid Catalyst. No duplicate payment after a replay.
> Human approval pausing and resuming.
> What I haven't tested: the AI agent with a real language model, it runs in a labelled mock mode.
> The approval timeout, the Catalyst web viewer, and anything at scale. This was one machine.
> This is a sandbox, not a production bank.

## B7 · Close (slide b7-end, 14 s)

> The full code is on my GitHub, the link is in the description. Run it yourself, it takes a few minutes.
> Remember: a crash is not a failure. A crash is a pause.
> Next, a short one on what happens when the AI agent itself fails.

---

## Timing
| Part | Length |
|---|---|
| B1 hook | 0:15 |
| B2 architecture | 0:36 |
| B3 six steps (+ optional code) | 0:34 (+0:45) |
| B4 live demo (4a to 4d) | about 3:00 |
| B5 recap | 0:26 |
| B6 honest limits | 0:28 |
| B7 close | 0:14 |
| **Total** | **about 5:35 (6:20 with the code scroll and the duplicate-payment check)** |
