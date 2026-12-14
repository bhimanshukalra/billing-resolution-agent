import { cost } from "../format.ts";
import type { TraceEntry } from "../types.ts";

export default function TraceStep({ entry }: { entry: TraceEntry }) {
  return (
    <li>
      <details>
        <summary>
          <span>{entry.calls.map((c) => c.tool).join(", ") || "No tool call"}</span>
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
  );
}
