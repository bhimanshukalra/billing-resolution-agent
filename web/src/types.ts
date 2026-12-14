// What the server sends. It is built in demo/app.py, so keep the two in step.

export type Status =
  | "running"
  | "needs_approval"
  | "refunded"
  | "refused"
  | "needs_customer_answer"
  | "escalated"
  | "failed";

export interface Ticket {
  id: number;
  body: string;
  customer: string;
}

export interface Charge {
  charge_id: number;
  order_id: number;
  amount_cents: number;
  charged_at: string;
  refunded_cents: number;
}

export interface Cancellation {
  order_id: number;
  cancelled_at: string | null;
}

export interface Delivery {
  order_id: number;
  status: "not_shipped" | "in_transit" | "delivered" | null;
  shipped_at: string | null;
  delivered_at: string | null;
  signed_by: string | null;
}

export interface Approval {
  id: number;
  status: "pending" | "approved" | "rejected";
  charge_id: number;
  amount_cents: number;
  expires_at: string;
}

export interface ToolCall {
  tool: string;
  input: string;
  result: unknown;
}

export interface TraceEntry {
  step: number;
  latency_ms: number;
  cost_usd: number | null;
  calls: ToolCall[];
  error: string | null;
}

export interface RunView {
  message: string;
  run: {
    id: string;
    ticket_id: number;
    status: Status;
    reason: string | null;
    reply: string | null;
    steps: number;
    tokens: number;
  };
  ticket: { id: number; body: string; created_at: string };
  customer: { id: number; name: string; email: string };
  charges: Charge[];
  cancellations: Cancellation[];
  deliveries: Delivery[];
  approval: Approval | null;
  trace: TraceEntry[];
  totals: {
    cost_usd: number;
    calls_without_cost: number;
    latency_ms: number;
  };
}
