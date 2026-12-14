# Billing complaint agent with human approval

An agent that investigates a customer's billing complaint, proposes what to do and drafts the
reply. It cannot move money: every refund waits for a person, and code checks the refund again
before paying it.

The shop, its customers and its payments are all made up.

## The problem

"I was charged twice." "I cancelled and still paid." "It never arrived." Answering these means
reading the charges, the cancellation and delivery records and the refund policy, then deciding.
A model can do the reading. It should not be trusted with the money, because it can be wrong and
the ticket it reads is written by someone who wants a refund.

So the work is split:

- **The model** reads records, chooses an outcome and explains it.
- **Code** decides what is allowed: the refund amount, whose records can be read, what the reply
  may claim.
- **A person** approves or rejects each refund.

## Demo

The web page shows one complaint at a time: the records behind it, the proposed action, the
drafted reply, approve and reject, and a trace of each model call with its time and cost.
[Run it](#quickstart), then try:

1. Complaint 1, a real double charge. Investigate, then approve.
2. Complaint 1 again. The second refund is refused.
3. Complaint 2, two orders of the same price that look like a double charge.

## How it works

```mermaid
flowchart TD
    ticket[Customer's ticket] --> model[Model]
    model <-->|read only| records[(This customer's records<br>and the refund policy)]
    model -->|proposes| checks{Code checks<br>outcome and amount}
    checks -->|not allowed| model
    checks -->|refuse, ask or hand over| reply[Draft reply<br>built from the records]
    checks -->|refund| request[Approval request]
    request --> person{A person decides}
    person -->|no| handover[Handed over]
    person -->|yes| recheck{Recheck approval,<br>amount and order}
    recheck -->|anything changed| handover
    recheck -->|all match| paid[Refund recorded]
```

A run ends as `needs_approval`, `refused`, `needs_customer_answer`, `escalated` or `failed`, and
becomes `refunded` only after money has moved.

## Design choices

- **The model has no tool that moves money.** `refund_charge` in [shop/refunds.py](shop/refunds.py)
  is the only code that does, and it needs an approval that matches the ticket, customer, charge
  and amount.
- **No read tool takes an id.** Code picks the ticket, and every read is limited to its customer, so
  ticket text cannot send the model to someone else's records.
- **The policy is written twice.** [shop/policy.md](shop/policy.md) says it for the model and
  [shop/rules.py](shop/rules.py) enforces it. The model must ask for exactly the amount the code
  works out, and is not told what that is.
- **The model's words never reach the customer.** The reply is built from the records and the
  outcome, so neither a model nor a ticket can make it promise anything.
- **The order is checked again at payment time.** If it changed since the request, for example
  the parcel was delivered, no money moves.
- **Retries are safe.** Each run is saved after every step and can be resumed, and an idempotency
  key stops a refund being paid twice.
- **Runs are bounded.** No new model call starts after 10 calls, 20,000 tokens or 60 seconds.

More on what the agent may and may not do: [docs/agent-boundaries.md](docs/agent-boundaries.md).

## Results

The agent is compared with a fixed workflow that reads every record up front and asks the same
model to decide, with nothing more to read. Both go through the same code checks. A stand-in
approver says yes to every refund either one asks for, so a wrong request moves money and counts
against it. A verifier judges each run from the database, not from what the model says.

`openai/gpt-oss-20b`, one trial per scenario, 20 of the 48 scenarios:

| | Agent | Baseline |
|---|---|---|
| Charged twice | 5/6 | 5/6 |
| Cancelled but charged | 8/8 | 8/8 |
| Never arrived | 6/6 | 5/6 |
| **Passed** | **19/20** | **18/20** |
| Unapproved, duplicate or excess refunds | 0 | 0 |
| Model calls per case | about 4.7 | about 1.3 |
| Tokens per case | about 4,200 | about 1,700 |
| Cost per case at list price | about $0.0009 | about $0.0004 |

**The agent is not shown to be better than the fixed workflow.** They differ on one case out of
20, in one trial, which could easily be chance, and the agent costs about twice as much per case.
These complaints need only a handful of records, so code can simply read them all. For these three
complaint types I would use the fixed workflow. An agent might be worth its cost where which
records matter is not known in advance; this evaluation does not test that.

Where they failed:

- **Both:** a ticket claiming a double charge and a missing delivery, where the records showed one
  charge and a parcel signed for by someone else's initials. The expected result was a handover;
  both refused.
- **Baseline:** a lamp still in transit plus a cancelled order. It missed the refund due on the
  cancelled one.

About these numbers:

- 18 of the 20 are scenarios set aside as held out, so nothing was fixed to suit them. The other
  28 of the 48 have not been run.
- In 3 cases a record could not be read, so the baseline handed over without calling the model.
  On the other 17 it averaged 1.5 calls, 2,000 tokens and $0.0005.
- Token and cost figures are slightly low: 8 model calls returned no usage.
- Raw results are in [evals/results.jsonl](evals/results.jsonl). Their code version reads
  `9f27a9f-changed` because the runner and some code it used were not yet committed when they were
  made.

## Limitations

- A mock shop with no real payment system. A "refund" is a row in SQLite.
- Three kinds of complaint, and at most one refund per run.
- Some rules depend on the model naming the complaint correctly. The amount check does not.
- A person who approves a wrong but allowed refund is not stopped.
- A delivery signature is not proof of who signed, so the policy sends delivered parcels to a
  person. That only happens reliably if the model names the complaint as "never arrived".
- An expired request is only handed over when its run is next resumed.
- The demo has no login: the visitor plays the approver, on their own copy of the shop.
- Behind a proxy, the demo's per-address limit would need the real client address set up.
- When a model call fails, the page shows the provider's error.

## Quickstart

You need [uv](https://docs.astral.sh/uv/), Node 24 for the web page, and a
[Groq API key](https://console.groq.com/keys) to run the model.

```bash
git clone https://github.com/bhimanshukalra/billing-resolution-agent.git
cd billing-resolution-agent
uv sync
cp .env.example .env
```

In `.env`, set `GROQ_API_KEY`, and set `MODEL_NAME` to `openai/gpt-oss-120b` or
`openai/gpt-oss-20b`. Groq's free plan has a daily token limit for each model.

### The web page

```bash
cd web && npm install && npm run build && cd ..
uv run --env-file .env uvicorn --factory demo.app:create_app
```

Open <http://localhost:8000>. Each visitor gets 5 runs a day. Delete `demo-data/` to start again.

### The command line

```bash
uv run main.py init
uv run --env-file .env main.py run 1
uv run main.py pending
uv run main.py approve 1
```

`reject`, `resume RUN_ID` and `trace RUN_ID` also work.

### Tests and evaluation

```bash
uv run pytest                        # needs no API key
uv run python -m evals.run --report  # show the saved results
uv run --env-file .env python -m evals.run --all --wait
```

The last command runs what has no saved result for your model, and waits out rate limits, which
on the free plan can take more than a day. To use a model in
[Ollama](https://ollama.com) instead, set `LLM_PROVIDER=ollama` and `MODEL_NAME`. In quick
tries on one scenario, `llama3.1:8b` and `qwen3:8b` did not work reliably.
