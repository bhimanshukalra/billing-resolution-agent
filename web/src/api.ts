import type { RunView, Ticket } from "./types.ts";

async function call<T>(path: string, body?: object): Promise<T> {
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
  return data as T;
}

export const getTickets = () => call<Ticket[]>("/api/tickets");

export const startRun = (ticketId: number) =>
  call<RunView>("/api/runs", { ticket_id: ticketId });

export const getRun = (runId: string) => call<RunView>(`/api/runs/${runId}`);

export const sendDecision = (approvalId: number, approve: boolean) =>
  call<RunView>(`/api/approvals/${approvalId}/decision`, { approve });
