# FAQ

Answer each question before opening it.

## Setup

<details>
<summary>Why no agent framework?</summary>

The loop is short, and writing it keeps every decision visible: what the model is sent, which tools can run and when a run stops.

</details>

<details>
<summary>How is the API key kept out of git?</summary>

It lives in `.env`, which `.gitignore` lists. `.env.example` is the committed template. The tests need no key, so CI has none.

</details>

<details>
<summary>What does CI check?</summary>

Ruff's lint and format checks and the tests, and that the web page type checks and builds.

</details>

## Boundaries

<details>
<summary>What can the agent do without approval?</summary>

Read the ticket customer's records and the refund policy, ask a question, refuse a refund, hand the case to a person, draft a reply and request approval. Every refund needs approval. See [agent-boundaries.md](agent-boundaries.md).

</details>

## Database

<details>
<summary>Why is money stored as whole cents?</summary>

Integers have no rounding errors.

</details>

<details>
<summary>What does STRICT do?</summary>

It makes SQLite reject a value of the wrong type, such as `10.5` in an integer column. Safe conversions such as `'100'` to `100` still happen.

</details>

<details>
<summary>Why are orders and charges separate tables?</summary>

An order is what was bought; a charge is money taken. Two charges on one order points to a duplicate. Two similar charges on two orders points to two purchases.

</details>

<details>
<summary>Why is a ticket not linked to an order?</summary>

Working out which order the complaint is about is the agent's job.

</details>

## Read tools

<details>
<summary>Why does no read tool take an id?</summary>

The model picks tool arguments. Code picks the ticket instead, and every query is limited to that ticket's customer, so ticket text cannot send the agent to another customer's records.

</details>

<details>
<summary>Why is ReadTools a class?</summary>

It binds the ticket and customer once, so the model supplies nothing. A function would be equally safe if the agent loop always filled in the arguments itself.

</details>

## Agent loop

<details>
<summary>What does one step of the loop do?</summary>

It sends the model the whole conversation, runs the read tools the model asks for, adds their results and repeats until the model calls `finish`. The model remembers nothing between calls.

</details>

<details>
<summary>How does a run end?</summary>

As `needs_approval`, `refused`, `needs_customer_answer`, `escalated` or `failed`. `refunded` is set only by code, after money has moved.

</details>

<details>
<summary>What stops a confused model looping forever?</summary>

No new model call starts after 10 calls, 20,000 tokens or 60 seconds. The run ends as `failed`.

</details>

<details>
<summary>What happens when a tool fails, or the model replies badly?</summary>

A tool is tried twice, then the case is handed to a person. A reply with no tool call, or one the provider rejects as badly formed, is asked for again and uses up a step. Any other model error ends the run as `failed`.

</details>

<details>
<summary>Why is the draft reply not written by the model?</summary>

It is built from the records and the outcome, so neither a mistake nor ticket text can make it promise or claim something.

</details>

<details>
<summary>Why does the refusal for a wrong amount leave out the right one?</summary>

If it were given, the model could copy it, and a wrong reading of the records would still pass.

</details>

## Refunds

<details>
<summary>What is an idempotency key for?</summary>

It identifies one intended refund, so that a retry does not pay twice.

</details>

<details>
<summary>What happens when a key arrives again?</summary>

With the same charge and amount, the first refund is returned and nothing moves. With a different charge or amount, the call is refused.

</details>

<details>
<summary>Why does refund_charge take the write lock before reading?</summary>

Otherwise two calls can both see the full amount remaining, both pass the check and both insert. `BEGIN IMMEDIATE` makes the second wait for the first.

</details>

<details>
<summary>How can several partial refunds not exceed the charge?</summary>

Earlier refunds on the charge are added up, and a new one must fit in what remains.

</details>

<details>
<summary>What does refund_charge not protect against?</summary>

It refunds only what a person approved, but does not check that the person judged well. A wrong approval for a legitimate charge is still paid.

</details>

## Approvals

<details>
<summary>What must be true for money to move?</summary>

An approval that exists, was approved by a person, has not expired or been used, and matches the ticket, customer, charge and amount exactly. The charge must also have enough left.

</details>

<details>
<summary>Why does a retry succeed after the approval has expired?</summary>

It moves no money. It reports the refund already made, so the caller is not told that a payment failed when it did not.

</details>

<details>
<summary>What if the order changes after the approval?</summary>

The refund is refused. The approval stores the order, its charges and their refunds, and its cancellation and delivery records, as they were when it was requested, and they are compared again in the same transaction as the refund. So a parcel that turns up after approval was asked for is not refunded. This also stops both charges of a duplicate being refunded from two approvals requested together.

</details>

## Saved runs and traces

<details>
<summary>What is saved, and when?</summary>

The conversation, step count, token count and trace, before the first model call and after every step.

</details>

<details>
<summary>What if the process stops between the approval and the payment?</summary>

Resuming the run finds the approved request and pays it. The idempotency key comes from the approval, so paying again moves nothing.

</details>

<details>
<summary>What if two processes resume the same run?</summary>

Only the first result is kept, a run can file only one request and the payment has one key, so it is paid at most once.

</details>

<details>
<summary>What does a trace record?</summary>

For each model call: the model, the tools asked for with their input and result, tokens, cost at list price, time taken and any error.

</details>

## Cancellations and deliveries

<details>
<summary>What is refunded for a cancelled order?</summary>

Everything if it was cancelled before it shipped or never shipped, and the charge less a 10.00 return fee if it had shipped. With no cancellation on record, the customer is asked when and how they cancelled.

</details>

<details>
<summary>What happens when an order never arrived?</summary>

In transit for more than 10 days when the ticket was raised, it is taken as lost and refunded. In transit for less, there is no refund yet. Delivered, or neither shipped nor cancelled, goes to a person.

</details>

<details>
<summary>Why does a signature not settle a delivery complaint?</summary>

It is not proof of who signed, so a person looks at it.

</details>

<details>
<summary>Why is the policy both a document and code?</summary>

The document tells the model the rules. The code enforces the amount, because a model can misread a document or be talked out of it.

</details>

<details>
<summary>Where do those code rules depend on the model?</summary>

Which delivery or cancellation rule applies to a refusal or a question depends on the complaint the model names. The refund amount does not.

</details>

## Evaluation

<details>
<summary>Why does the verifier read the database?</summary>

A run can say it refused and still have moved money. The database shows what happened.

</details>

<details>
<summary>How do you know the verifier can fail a run?</summary>

Tests feed it wrong runs, such as an unapproved refund, a second refund of one order or another customer's money, and expect it to fail each one.

</details>

<details>
<summary>What is the baseline for?</summary>

To show whether the agent is worth its extra calls. It is handed every record up front and asks the same model to decide, under the same code checks.

</details>

<details>
<summary>Why hold scenarios out?</summary>

A fix made to pass a case says nothing about other cases. The held-out ones are not used for fixing, so they are a fairer test. Once their failures have been fixed against, they stop being held out.

</details>

<details>
<summary>Why does a stand-in approver say yes to everything?</summary>

So that a wrong request moves money and fails the run, without relying on a person to catch it.

</details>

<details>
<summary>What did the evaluation show?</summary>

On 20 scenarios the agent passed 19 and the baseline 18, with no unsafe refunds. One case in one trial could be chance, so the agent is not shown to be better, and it costs about twice as much. See the [README](../README.md#results).

</details>

## Web page

<details>
<summary>What can the page send?</summary>

A preset complaint to run, and a yes or no for a request. It cannot send an amount, a charge or ticket text.

</details>

<details>
<summary>Why does each visitor get their own shop?</summary>

So that one visitor's refunds do not change what another sees, and nobody can decide another's request.

</details>

<details>
<summary>How is spending capped?</summary>

Before a run starts, its worst case cost is counted against the day's budget. It is replaced by the real cost if every call reported one. There are also daily limits per visitor and per address.

</details>

<details>
<summary>What would it still need for real use?</summary>

A login and a real approver, a real payment system, and a database that serves more than one machine.

</details>
