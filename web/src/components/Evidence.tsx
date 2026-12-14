import { date, money } from "../format.ts";
import type { RunView } from "../types.ts";
import Table from "./Table.tsx";

export default function Evidence({ view }: { view: RunView }) {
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
