import { useQuery } from "@tanstack/react-query";
import { Link } from "react-router";
import { ActionView, DONE } from "../Action";
import { api } from "../api";
import { Empty, Loading, Page, plural, Problem, when } from "../ui";

export function Outbox() {
  const query = useQuery({ queryKey: ["outbox"], queryFn: api.outbox, refetchInterval: 4000 });
  if (query.error) return <Page title="Done"><Problem error={query.error} retry={() => query.refetch()} /></Page>;
  if (!query.data) return <Page title="Done"><Loading what="finished actions" /></Page>;
  return (
    <Page title={query.data.length ? `${plural(query.data.length, "action")} done` : "Nothing has been done yet"} lead="What really happened, each with the approval behind it. This is a practice system, so no real ticket or email leaves the app.">
      {query.data.length === 0 && <Empty title="It starts with your approval"><p>Approve a waiting action and it appears here once.</p><Link className="button" to="/">See what is waiting</Link></Empty>}
      <ul className="done-list">
        {query.data.map((item) => (
          <li key={item.key} className="panel">
            <h2>{DONE[item.action]}: {item.title}</h2>
            <p className="muted">Approved {when(item.approved_at)}, done {when(item.at)}. {item.changed === 1 && "You changed it first. "}<Link to={`/runs/${item.run_id}`}>See the run</Link></p>
            <details><summary>What was {item.action === "send_summary" ? "sent" : "saved"}</summary><ActionView value={item.arguments} /></details>
          </li>
        ))}
      </ul>
    </Page>
  );
}
