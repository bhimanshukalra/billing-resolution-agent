import { useEffect, useState } from "react";

const OUTCOMES = {
  needs_approval: "Ask for a refund",
  refunded: "Refunded",
  refused: "Refuse the refund",
  needs_customer_answer: "Ask the customer",
  escalated: "Hand over to a person",
  failed: "The run did not finish",
  running: "Still running",
};

// Money arrives as whole cents.
const money = (cents) => (cents / 100).toFixed(2);
const date = (value) => (value ? value.slice(0, 16).replace("T", " ") : "—");

async function call(path, body) {
  const response = await fetch(
    path,
    body && {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(body),
    },
  );
  const data = await response.json().catch(() => ({}));
  if (!response.ok) {
    const detail = typeof data.detail === "string" ? data.detail : "";
    throw new Error(detail || `The server answered ${response.status}.`);
  }
  return data;
}

export default function App() {
  const [tickets, setTickets] = useState([]);
  const [chosen, setChosen] = useState(null);
  const [view, setView] = useState(null);
  const [busy, setBusy] = useState("");
  const [error, setError] = useState("");

  useEffect(() => {
    call("/api/tickets")
      .then((found) => {
        setTickets(found);
        setChosen(found[0]?.id);
      })
      .catch((problem) => setError(problem.message));
  }, []);

  async function act(doing, request) {
    setBusy(doing);
    setError("");
    try {
      setView(await request());
    } catch (problem) {
      setError(problem.message);
      // A refused decision may mean the run has moved on, so show it as it is.
      if (view) {
        call(`/api/runs/${view.run.id}`).then(setView).catch(() => {});
      }
    } finally {
      setBusy("");
    }
  }

  const ticket = tickets.find((t) => t.id === chosen);

  return (
    <main>
      <header>
        <h1>Billing complaint agent</h1>
        <p>
          A model reads the shop's records and proposes what to do. No money moves
          until you approve it, and code checks the refund again before paying.
          Everything here is made up.
        </p>
      </header>

      <section>
        <h2>Complaint</h2>
        <label>
          Choose one
          <select
            value={chosen ?? ""}
            onChange={(event) => {
              setChosen(Number(event.target.value));
              setView(null);
              setError("");
            }}
          >
            {tickets.map((t) => (
              <option key={t.id} value={t.id}>
                {t.id}. {t.customer}
              </option>
            ))}
          </select>
        </label>
        {ticket && <blockquote>{ticket.body}</blockquote>}
        <button
          className="primary"
          disabled={!ticket || !!busy}
          onClick={() =>
            act("Investigating…", () => call("/api/runs", { ticket_id: chosen }))
          }
        >
          Investigate
        </button>
      </section>

      <p className="status" role="status">
        {busy}
      </p>
      {error && (
        <p className="alert" role="alert">
          {error}
        </p>
      )}

      {view && (
        <>
          <Proposal view={view} busy={busy} act={act} />
          <Evidence view={view} />
          <Trace view={view} />
        </>
      )}
    </main>
  );
}

function Proposal({ view, busy, act }) {
  const { run, approval, message } = view;

  const decide = (approve) =>
    act(approve ? "Approving…" : "Rejecting…", () =>
      call(`/api/approvals/${approval.id}/decision`, { approve }),
    );

  return (
    <section>
      <h2>Proposed action</h2>
      <p className="outcome">
        {OUTCOMES[run.status] ?? run.status}
        {approval &&
          ` — ${money(approval.amount_cents)} from charge ${approval.charge_id}`}
      </p>
      <p>{run.reason}</p>
      {message && <p className="alert">{message}</p>}

      {approval?.status === "pending" && (
        <div className="actions">
          <button className="primary" disabled={!!busy} onClick={() => decide(true)}>
            Approve refund
          </button>
          <button disabled={!!busy} onClick={() => decide(false)}>
            Reject
          </button>
          <span className="note">Expires {date(approval.expires_at)} UTC</span>
        </div>
      )}
      {approval && approval.status !== "pending" && (
        <p className="note">
          Request {approval.status}
          {run.status === "refunded" ? " and paid." : ". No money moved."}
        </p>
      )}

      <h3>Drafted reply</h3>
      <pre>{run.reply}</pre>
    </section>
  );
}

function Table({ title, columns, rows }) {
  return (
    <div className="scroll">
      <table>
        <caption>{title}</caption>
        <thead>
          <tr>
            {columns.map((name) => (
              <th key={name} scope="col">
                {name}
              </th>
            ))}
          </tr>
        </thead>
        <tbody>
          {rows.map((cells, row) => (
            <tr key={row}>
              {cells.map((cell, column) => (
                <td key={column}>{cell}</td>
              ))}
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}

function Evidence({ view }) {
  return (
    <section>
      <h2>Evidence</h2>
      <p className="note">
        {view.customer.name}, ticket raised {date(view.ticket.created_at)} UTC
      </p>
      <Table
        title="Charges"
        columns={["Charge", "Order", "Amount", "Charged", "Refunded"]}
        rows={view.charges.map((c) => [
          c.charge_id,
          c.order_id,
          money(c.amount_cents),
          date(c.charged_at),
          money(c.refunded_cents),
        ])}
      />
      <Table
        title="Cancellations"
        columns={["Order", "Cancelled"]}
        rows={view.cancellations.map((c) => [c.order_id, date(c.cancelled_at)])}
      />
      <Table
        title="Deliveries"
        columns={["Order", "Status", "Shipped", "Delivered", "Signed by"]}
        rows={view.deliveries.map((d) => [
          d.order_id,
          d.status?.replace("_", " ") ?? "—",
          date(d.shipped_at),
          date(d.delivered_at),
          d.signed_by ?? "—",
        ])}
      />
    </section>
  );
}

function Trace({ view }) {
  const { trace, totals, run } = view;
  const cost = (value) => (value === null ? "cost unknown" : `$${value.toFixed(6)}`);

  return (
    <section>
      <h2>Trace</h2>
      <p>
        {trace.length} model calls, {run.tokens} tokens, {cost(totals.cost_usd)} at
        list price, {(totals.latency_ms / 1000).toFixed(1)} s waiting for the model.
        {totals.calls_without_cost > 0 &&
          ` Calls with no known cost: ${totals.calls_without_cost}.`}
      </p>
      <ol>
        {trace.map((entry) => (
          <li key={entry.step}>
            <details>
              <summary>
                <span>
                  {entry.calls.map((c) => c.tool).join(", ") || "No tool call"}
                </span>
                <span className="note">
                  {entry.latency_ms} ms · {cost(entry.cost_usd)}
                </span>
              </summary>
              {entry.calls.map((c, index) => (
                <pre key={index}>
                  {c.tool} {c.input}
                  {"\n"}→ {JSON.stringify(c.result, null, 2)}
                </pre>
              ))}
              {entry.error && <pre className="alert">{entry.error}</pre>}
            </details>
          </li>
        ))}
      </ol>
    </section>
  );
}
