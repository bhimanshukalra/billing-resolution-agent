import ComplaintPicker from "./components/ComplaintPicker.tsx";
import Evidence from "./components/Evidence.tsx";
import Header from "./components/Header.tsx";
import Proposal from "./components/Proposal.tsx";
import Trace from "./components/Trace.tsx";
import { useDemo } from "./useDemo.ts";

export default function App() {
  const { tickets, chosen, view, busy, error, choose, investigate, decide } =
    useDemo();

  return (
    <main>
      <Header />
      <ComplaintPicker
        tickets={tickets}
        chosen={chosen}
        busy={!!busy}
        onChoose={choose}
        onInvestigate={investigate}
      />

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
          <Proposal view={view} busy={!!busy} onDecide={decide} />
          <Evidence view={view} />
          <Trace view={view} />
        </>
      )}
    </main>
  );
}
