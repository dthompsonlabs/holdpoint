import { useQuery } from "@tanstack/react-query";
import { Link, useParams, useSearchParams } from "react-router";
import type { State } from "../api";
import { api } from "../api";
import { Track } from "../Track";
import type { Tone } from "../ui";
import { Empty, Loading, Page, Problem, Status, when } from "../ui";

export const STATE: Record<State, [string, Tone]> = {
  queued: ["In line", "muted"], running: ["Working", "info"], waiting: ["Waiting for you", "warn"], done: ["Done", "good"], failed: ["Failed", "bad"], stopped: ["Stopped", "muted"],
};

export function Runs() {
  const [params, setParams] = useSearchParams();
  const state = params.get("state") ?? "";
  const workflow = params.get("workflow") ?? "";
  const about = useQuery({ queryKey: ["about"], queryFn: api.about, staleTime: Infinity });
  const runs = useQuery({ queryKey: ["runs", state, workflow], queryFn: () => api.runs(state, workflow), refetchInterval: 3000, placeholderData: (old) => old });
  const set = (name: string, value: string) => setParams((old) => { old.set(name, value); if (!value) old.delete(name); return old; }, { replace: true });
  const names = Object.fromEntries((about.data?.workflows ?? []).map((item) => [item.id, item.name]));
  return (
    <Page title="Runs" lead="Every run and how it ended, newest first.">
      <div className="toolbar">
        <label>Result<select value={state} onChange={(event) => set("state", event.target.value)}><option value="">All</option>{Object.entries(STATE).map(([key, [label]]) => <option key={key} value={key}>{label}</option>)}</select></label>
        <label>Workflow<select value={workflow} onChange={(event) => set("workflow", event.target.value)}><option value="">All</option>{Object.entries(names).map(([key, label]) => <option key={key} value={key}>{label}</option>)}</select></label>
      </div>
      {runs.error && <Problem error={runs.error} retry={() => runs.refetch()} />}
      {runs.isLoading && <Loading what="runs" />}
      {runs.data?.length === 0 && <Empty title="No runs match"><Link to="/start">Start a workflow</Link></Empty>}
      {runs.data && runs.data.length > 0 && (
        <div className="scroll" role="region" aria-label="Runs" tabIndex={0}>
          <table>
            <thead><tr><th scope="col">Run</th><th scope="col">Workflow</th><th scope="col">Result</th><th scope="col">AI</th><th scope="col">Started</th></tr></thead>
            <tbody>
              {runs.data.map((run) => (
                <tr key={run.id}>
                  <th scope="row"><Link to={`/runs/${run.id}`}>{run.title}</Link></th>
                  <td>{names[run.workflow]}{run.scheduled === 1 && <small>By schedule</small>}</td>
                  <td><Status tone={STATE[run.state][1]}>{STATE[run.state][0]}</Status>{run.reason && <small>{run.reason}</small>}</td>
                  <td>{run.place ? run.model : "Recorded"}</td>
                  <td className="nowrap">{when(run.created_at)}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
    </Page>
  );
}

export function RunPage() {
  const { id = "" } = useParams();
  const about = useQuery({ queryKey: ["about"], queryFn: api.about, staleTime: Infinity });
  const run = useQuery({ queryKey: ["run", id], queryFn: () => api.run(id) });
  const error = about.error ?? run.error;
  if (error) return <Page title="Run not available"><Problem error={error} /><Link to="/runs">See all runs</Link></Page>;
  if (!about.data || !run.data) return <Page title="Run"><Loading what="the run" /></Page>;
  const flow = about.data.workflows.find((item) => item.id === run.data.workflow);
  return (
    <Page title={run.data.title} lead={`${flow?.name}, started ${when(run.data.created_at)}`} actions={<Status tone={STATE[run.data.state][1]}>{STATE[run.data.state][0]}</Status>}>
      <Track id={id} about={about.data} />
    </Page>
  );
}
