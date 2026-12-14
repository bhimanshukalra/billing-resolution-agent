import { date } from "../format.ts";
import type { Approval } from "../types.ts";

interface Props {
  approval: Approval;
  paid: boolean;
  busy: boolean;
  onDecide: (approve: boolean) => void;
}

/** The two buttons while a request waits, then what became of it. */
export default function ApprovalControls(props: Props) {
  const { approval, paid, busy, onDecide } = props;

  if (approval.status !== "pending") {
    return (
      <p className="note">
        Request {approval.status}
        {paid ? " and paid." : ". No money moved."}
      </p>
    );
  }

  return (
    <div className="actions">
      <button className="primary" disabled={busy} onClick={() => onDecide(true)}>
        Approve refund
      </button>
      <button disabled={busy} onClick={() => onDecide(false)}>
        Reject
      </button>
      <span className="note">Expires {date(approval.expires_at)} UTC</span>
    </div>
  );
}
