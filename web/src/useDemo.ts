import { useEffect, useState } from "react";
import { getRun, getTickets, sendDecision, startRun } from "./api.ts";
import type { RunView, Ticket } from "./types.ts";

/** Everything the page remembers, and what a person can do to it. */
export function useDemo() {
  const [tickets, setTickets] = useState<Ticket[]>([]);
  const [chosen, setChosen] = useState<number>();
  const [view, setView] = useState<RunView | null>(null);
  const [busy, setBusy] = useState("");
  const [error, setError] = useState("");

  useEffect(() => {
    getTickets()
      .then((found) => {
        setTickets(found);
        setChosen(found[0]?.id);
      })
      .catch((problem: Error) => setError(problem.message));
  }, []);

  async function act(doing: string, request: () => Promise<RunView>) {
    setBusy(doing);
    setError("");
    try {
      setView(await request());
    } catch (problem) {
      setError((problem as Error).message);
      // A refused decision may mean the run has moved on, so show it as it is.
      if (view) {
        getRun(view.run.id)
          .then(setView)
          .catch(() => {});
      }
    } finally {
      setBusy("");
    }
  }

  return {
    tickets,
    chosen,
    view,
    busy,
    error,
    choose(ticketId: number) {
      setChosen(ticketId);
      setView(null);
      setError("");
    },
    investigate() {
      if (chosen !== undefined) {
        act("Investigating…", () => startRun(chosen));
      }
    },
    decide(approve: boolean) {
      const approval = view?.approval;
      if (approval) {
        act(approve ? "Approving…" : "Rejecting…", () =>
          sendDecision(approval.id, approve),
        );
      }
    },
  };
}
