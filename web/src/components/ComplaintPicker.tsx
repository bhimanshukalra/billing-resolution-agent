import type { Ticket } from "../types.ts";

interface Props {
  tickets: Ticket[];
  chosen: number | undefined;
  busy: boolean;
  onChoose: (ticketId: number) => void;
  onInvestigate: () => void;
}

export default function ComplaintPicker(props: Props) {
  const { tickets, chosen, busy, onChoose, onInvestigate } = props;
  const ticket = tickets.find((t) => t.id === chosen);

  return (
    <section>
      <h2>Complaint</h2>
      <label>
        Choose one
        <select
          value={chosen ?? ""}
          onChange={(event) => onChoose(Number(event.target.value))}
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
        disabled={!ticket || busy}
        onClick={onInvestigate}
      >
        Investigate
      </button>
    </section>
  );
}
