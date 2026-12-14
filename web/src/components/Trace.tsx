import { cost } from "../format.ts";
import type { RunView } from "../types.ts";
import TraceStep from "./TraceStep.tsx";

export default function Trace({ view }: { view: RunView }) {
  const { trace, totals, run } = view;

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
          <TraceStep key={entry.step} entry={entry} />
        ))}
      </ol>
    </section>
  );
}
