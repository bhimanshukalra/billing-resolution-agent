# FAQ

Answer each question before opening it.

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
