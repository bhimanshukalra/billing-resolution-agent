import { money } from "../format.ts";
import type { RunView, Status } from "../types.ts";
import ApprovalControls from "./ApprovalControls.tsx";

const OUTCOMES: Record<Status, string> = {
  needs_approval: "Ask for a refund",
  refunded: "Refunded",
  refused: "Refuse the refund",
  needs_customer_answer: "Ask the customer",
  escalated: "Hand over to a person",
  failed: "The run did not finish",
  running: "Still running",
};

interface Props {
  view: RunView;
  busy: boolean;
  onDecide: (approve: boolean) => void;
}

export default function Proposal({ view, busy, onDecide }: Props) {
  const { run, approval, message } = view;

  return (
    <section>
      <h2>Proposed action</h2>
      <p className="outcome">
        {OUTCOMES[run.status]}
        {approval &&
          ` — ${money(approval.amount_cents)} from charge ${approval.charge_id}`}
      </p>
      <p>{run.reason}</p>
      {message && <p className="alert">{message}</p>}

      {approval && (
        <ApprovalControls
          approval={approval}
          paid={run.status === "refunded"}
          busy={busy}
          onDecide={onDecide}
        />
      )}

      <h3>Drafted reply</h3>
      <pre>{run.reply}</pre>
    </section>
  );
}
