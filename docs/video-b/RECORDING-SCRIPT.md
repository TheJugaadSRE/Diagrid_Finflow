# Video B: recording script (read aloud, one file per scene)

Record each scene as its own file (phone voice recorder is fine; m4a/mp3/wav all work).
Name them `01`, `02`, … as below. Leave 1 second of silence at the start and end of each file.
Speak at your normal, calm pace (about 130 words a minute). Don't rush: the picture will be adjusted to your timing.
If you slip, say the sentence again and keep going. I'll use the clean take.
Read numbers as words: ₹25,000 = "twenty-five thousand rupees".

---

### 01 · Hook (about 20 s) — slide: "I will kill a payment app…"
Last time, a twenty-five thousand rupee transfer failed halfway, and nobody could say where the money went.
Today I'll build that exact payment, crash it on purpose, in the middle of the transaction, and show you what happens to the money.
Will it be lost? Or paid twice? Let's find out.

### 02 · What I built (about 45 s) — slide: architecture diagram
This is FinFlow, a sandbox payment app. No real money, all data is synthetic.
A dashboard talks to a Python API. Inside the same process runs my workflow code, and this whole box is what I'm going to kill.
Next to it sits the Dapr sidecar, the helper from the last video. It talks to Diagrid Catalyst, where the workflow engine runs, and where the progress of every payment is saved. That's the register.
The business records, payments and ledger, go in a separate database.
The key point: the workflow's progress lives outside my process. That's the whole trick.

### 03 · Six steps (about 35 s) — slide: six steps and the unique key
A payment is six steps: validate the customer, check balance and fraud, process the payment, update the ledger, notify the customer, generate a report. Each one is a normal Python function.
Look at the payment step. It carries a unique key. If it ever runs twice, the database refuses the second payment. That's the trap from the last video, and this is the fix.
And here, right at the ledger step, is where I'll pull the plug.

### 04 · Normal run (about 12 s) — screen: a normal payment completes
First, the happy path. I start a payment, and the six steps run one after another. Everything completes. That's what a normal day looks like.

### 05 · Arm the failure (about 10 s) — screen: arming the failure, clicking Start payment
Now the real test. I'm telling the app: die right at the ledger step. I arm the failure, and start the payment.

### 06 · The crash (about 12 s) — screen: red "Worker is down" banner
The money moves, and then…
*(pause two seconds)*
The worker is dead. The process is gone. In the old way, this is where you'd be calling customer care.

### 07 · The restart (about 14 s) — screen: waiting while the app restarts
But the workflow's state was never inside that process. It's saved in Diagrid. So I start the app again, with the same command, and I send nothing else.

### 08 · Recovery (about 15 s) — screen: "Recovered" on the ledger step
There it is. The app wakes up, reads its history, and picks up exactly at the ledger step. Validate, balance, payment: none of those ran again. Only the interrupted step did.

### 09 · Evidence (about 25 s) — screen: recovery evidence, engine history, audit log
"It worked" isn't proof, so here's the proof. Payments executed: one. Ledger: debit and credit, both there. Balance: debited once.
This is the raw history from the engine.
And in the audit log, every step records which process ran it. Two different process IDs: one before the crash, one after.

### 10 · Diagrid's side (about 17 s) — screen: the two CLI outputs
And here's the same workflow, from Diagrid's side. One command lists every workflow in my project. Another shows the full history of one run. I didn't set up a scheduler or a database for any of it.

### 11 · Recap (about 22 s) — slide: "The evidence"
Here's the whole story in one picture. The first process ran validate, balance and payment, then died at the ledger.
A second process picked up the same workflow and finished it. The first three steps never ran again.
One payment. Ledger complete. Balance debited once.

### 12 · Honest limits (about 30 s) — slide: tested / not tested
To be fair, here's what I tested. Crash and recovery, locally and on Diagrid Catalyst. No duplicate payment after a replay. Human approval pausing and resuming.
What I haven't tested: the AI agent with a real language model. It runs in a labelled mock mode. The approval timeout, the Catalyst web viewer, and anything at scale. This was one machine.
This is a sandbox, not a production bank.

### 13 · Close (about 20 s) — slide: end card
The full code is on my GitHub. The link is in the description. Run it yourself, it takes a few minutes.
Remember: a crash is not a failure. A crash is a pause.
Next, a short one on what happens when the AI agent itself fails.

---

Total speaking time: about 5 minutes.
