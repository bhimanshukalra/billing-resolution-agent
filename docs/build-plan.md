# Build Plan: Billing Complaint Agent with Human Approval 

**Goal:** an agent that investigates billing complaints, replies to the customer, and refunds only
what a person has approved. Every line of it can be explained.

**Scope:** three complaint types, a mock shop, one model provider, no agent framework. No general
support (FAQs, account questions, chat).

| Complaint | What the agent has to work out |
|---|---|
| Charged twice | Real duplicate, or two separate orders? |
| Cancelled and still charged | When it was cancelled, and what policy allows, including a partial refund |
| Order never arrived | What delivery records show, and when to hand over to a person |

Each case ends with a refund request, a refusal with the reason, a question to the customer, or a
handover. The agent drafts the reply. Build duplicate charges end to end first (phases 1-4).

## Rules

- Write the test for a safety rule before the code.
- A phase ends only when it can be explained without looking.
- Commit after each step.

## Mistakes to avoid

- An approval with no target or amount that matches any refund
- Approvals that are not tied to one ticket, never expire or can be reused
- Refunding without rechecking the account at the moment of the refund
- A baseline that replays the expected answers
- A verifier that passes a run even when the refund was denied
- Passing expected end states or actions to the model

## Phase 0: Setup

- [x] **0.1** New repo with `uv`, pytest, Ruff and CI
- [x] **0.2** Write one page: what the agent may do, what needs approval, what it must never do
- [x] **0.3** Choose a model and set a monthly spend limit
  - Groq, `openai/gpt-oss-120b`, on the free tier. Set a monthly limit before upgrading.

**Done when:** CI passes on an empty test, and the key is kept out of git.

## Phase 1: Mock shop and tools

- [x] **1.1** SQLite tables: customers, orders, charges, tickets, refunds
- [x] **1.2** Seed data, including a real duplicate charge and a look-alike that is not one
- [x] **1.3** Read tools: `get_ticket`, `get_customer`, `get_charges`
- [x] **1.4** Write tool: `refund_charge`, with typed input and an idempotency key

**Done when:** tests show a repeated call refunds once, and a refund above the charge is refused.

## Phase 2: Agent loop

- [x] **2.1** One model call that reads a ticket and picks a tool
- [x] **2.2** The loop: call the model, run the tool, return the result, repeat
- [x] **2.3** End states: refunded, refused, needs approval, needs customer answer, escalated, failed
  - Two separate orders reported as charged twice (seed ticket 2): refused, explaining both orders.
- [x] **2.4** Limits on steps, cost and time; handle bad arguments and tool errors
- [x] **2.5** Draft a reply that states only what the records and policy support

**Done when:** it handles both seeded cases correctly, and every run ends in a named state. The
model never sees expected answers.

## Phase 3: Human approval

- [x] **3.1** Approval record: run, ticket, customer, charge, amount, expiry
- [x] **3.2** Approve or reject from the command line
- [x] **3.3** `refund_charge` enforces the approval itself, whatever the model says
- [x] **3.4** Recheck account, charge and remaining amount in the same transaction as the refund

**Done when:** tests show no money moves for an empty, reused, expired, wrong-ticket or
wrong-amount approval, or for an account that changed after approval.

## Phase 4: Saved state and traces

- [ ] **4.1** Save state after every step
- [ ] **4.2** Resume a stopped run
- [ ] **4.3** Trace each step: model, tool, input, result, tokens, cost, latency

**Done when:** killing the process at any step and resuming never refunds twice, and two
simultaneous resumes refund once.

## Phase 5: The other two complaints

- [ ] **5.1** Add cancellation and delivery records to the mock shop
- [ ] **5.2** Write a short refund policy, including partial refunds; add `get_policy`
- [ ] **5.3** Add `get_cancellation` and `get_delivery`
- [ ] **5.4** Cancelled but charged: refund in full, in part, or refuse, using the policy
- [ ] **5.5** Never arrived: refund or hand over, using delivery records
- [ ] **5.6** Ask the customer when information is missing
- [ ] **5.7** Extend the approval recheck to cancellation and delivery changes

**Done when:** each complaint type reaches the right end state on seeded cases, and every phase 3
and 4 safety test still passes.

## Phase 6: Evaluation

- [ ] **6.1** Verifier that checks the database afterwards, not what the agent says
- [ ] **6.2** Prove it fails: feed it wrong runs
- [ ] **6.3** Fixed-workflow baseline that gets the same information as the agent
- [ ] **6.4** 45+ scenarios, at least 12 per complaint type: normal, ambiguous, tool failures, malicious ticket
  text, two complaints in one message, stories that contradict the records
- [ ] **6.5** 3 trials each; report success by complaint type, unapproved or duplicate refunds, cost,
  steps, latency
- [ ] **6.6** Write up 3 failures, fix them, and rerun
- [ ] **6.7** Keep some scenarios unused while fixing, and report them separately

**Done when:** one command produces the results table for both the agent and the baseline, and it
is clear where the agent wins and where it does not.

## Phase 7: Publish

- [ ] **7.1** One-screen React page: complaint and evidence, proposed action and drafted reply,
  approve and reject, trace with cost and time. No login, dashboards or chat.
- [ ] **7.2** Approve and reject go through the backend's approval check. For a public demo: fake data
  only, preset complaints, per-visitor limits and a spending cap
- [ ] **7.3** README: problem, demo, results, diagram, design choices, limitations, quickstart
- [ ] **7.4** 60-90 second recording, including a refused refund
- [ ] **7.5** Update `docs/faq.md` so it has questions and answers from every phase

**Done when:** someone else can run it from the README, and the page cannot move money without a
valid approval.

## Optional, after Phase 7

- MCP server for the read tools
- A second model in the results table
