import { useQuery } from "@tanstack/react-query";
import { useEffect } from "react";
import { Link, useSearchParams } from "react-router";
import { api } from "../api";
import { Track } from "../Track";
import { Empty, Loading, Page, plural, Problem } from "../ui";

export function Waiting() {
  const [params, setParams] = useSearchParams();
  const about = useQuery({ queryKey: ["about"], queryFn: api.about, staleTime: Infinity });
  const waiting = useQuery({ queryKey: ["waiting"], queryFn: api.waiting, refetchInterval: 2000 });
  const first = waiting.data?.[0]?.id;
  useEffect(() => {
    // Keep the same action on screen, so a new or finished one can't swap what is under the buttons.
    if (first && !params.get("run")) setParams({ run: first }, { replace: true });
  }, [first, params, setParams]);
  const error = about.error ?? waiting.error;
  if (error) return <Page title="Waiting for you"><Problem error={error} retry={() => { about.refetch(); waiting.refetch(); }} /></Page>;
  if (!about.data || !waiting.data) return <Page title="Waiting for you"><Loading what="what needs you" /></Page>;
  const rows = waiting.data;
  const names = Object.fromEntries(about.data.workflows.map((item) => [item.id, item]));
  const chosen = params.get("run");
  const title = rows.length === 0 ? "Nothing is waiting for you" : rows.length === 1 ? "1 action is waiting for you" : `${rows.length} actions are waiting for you`;
  return (
    <Page title={title} lead="Each workflow did its part and stopped. Nothing is created, saved or sent until you approve it.">
      {!chosen ? (
        <Empty title="You're up to date"><p>Start a workflow and it will stop here when it needs a decision.</p><Link className="button" to="/start">Start a workflow</Link></Empty>
      ) : (
        <div className="desk">
          {rows.length > 0 && (
            <nav className="queue" aria-label={plural(rows.length, "waiting action")}>
              {rows.map((row) => {
                const warnings = row.notes.filter((note) => note.tone === "warn").length;
                return (
                  <Link key={row.id} to={`/?run=${row.id}`} aria-current={row.id === chosen ? "true" : undefined}>
                    <strong>{row.title}</strong>
                    <small>{names[row.workflow]?.name}{row.example === 1 && ", example"}</small>
                    {row.state === "expired" ? <span className="status bad">Expired</span> : warnings > 0 && <span className="status warn">Needs a closer look</span>}
                  </Link>
                );
              })}
            </nav>
          )}
          <Track key={chosen} id={chosen} about={about.data} />
        </div>
      )}
    </Page>
  );
}
