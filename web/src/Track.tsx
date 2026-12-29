import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useEffect, useRef, useState } from "react";
import type { About, Arguments, Hold, Run, Workflow } from "./api";
import { api } from "./api";
import { ActionForm, ActionView, DONE, missing } from "./Action";
import { Loading, Problem, when } from "./ui";

const seconds = (value: number) => (value < 0.1 ? "" : `${value.toFixed(1)} s`);

function Detail({ name, result }: { name: string; result: Record<string, unknown> }) {
  if (typeof result.problem === "string" && result.problem) return <p>{result.problem}</p>;
  if (typeof result.skipped === "string") return <p>{result.skipped}</p>;
  if (name === "sort") return <p className="first-cap">{String(result.topic)}{result.urgent ? ", urgent" : ""}</p>;
  if (name === "articles") {
    const articles = result.articles as { id: string; title: string; text: string }[];
    if (articles.length === 0) return <p>None fit</p>;
    return <>{articles.map((item) => <details key={item.id}><summary>{item.title}</summary><p>{item.text}</p></details>)}</>;
  }
  if (name === "check" && Array.isArray(result.problems)) return <p>{result.problems.length ? result.problems.join(". ") : "No new numbers, links or addresses"}</p>;
  if (name === "count") {
    const topics = Object.entries(result.topics as Record<string, number>);
    return <p>{String(result.opened)} opened, {String(result.closed)} closed, {String(result.still_open)} still open. {topics.map(([topic, count]) => `${topic} ${count}`).join(", ")}</p>;
  }
  if (name === "write") return <p className="mono">{String(result.body)}</p>;
  return null;
}

function Steps({ run, flow }: { run: Run; flow: Workflow }) {
  const active = run.state === "running" || run.state === "queued";
  return (
    <ol className="steps">
      {flow.steps.map((step, index) => {
        const done = run.steps.find((item) => item.name === step.name);
        const state = done ? "done" : active && index === run.steps.length ? "now" : run.state === "failed" && index === run.steps.length ? "failed" : "later";
        return (
          <li key={step.name} className={state}>
            <h3>
              {step.label}
              <span className={`by ${step.by}`}>{step.by === "ai" ? "AI" : "Code"}</span>
              {done && <span className="took">{seconds(done.seconds)}</span>}
              {!done && <span className="took">{state === "now" ? "Working" : state === "failed" ? "Stopped here" : "Not reached"}</span>}
            </h3>
            {done && <Detail name={step.name} result={done.result} />}
          </li>
        );
      })}
    </ol>
  );
}

function band(run: Run, hold: Hold | null, flow: Workflow): { look: string; title: string; text: string } {
  if (run.state === "done") return { look: "open", title: "You approved this", text: run.receipt ? `Done once, ${when(run.receipt.at)}` : "" };
  if (hold?.state === "approved" && run.state === "failed") return { look: "shut", title: "You approved this", text: "It wasn't done. Trying again will do it." };
  if (hold?.state === "approved") return { look: "open", title: "You approved this", text: "Doing it now" };
  if (hold?.state === "refused") return { look: "shut", title: "You refused this", text: "Nothing was done" };
  if (hold?.state === "stopped") return { look: "shut", title: "You stopped this run", text: "Nothing was done" };
  if (hold?.state === "expired") return { look: "shut", title: "This request expired", text: "Nothing was done. Ask again to decide on it." };
  if (hold) return { look: "wait", title: "Hold point", text: "Nothing below this line has happened" };
  return { look: "later", title: "Hold point", text: `Asks you before it can ${flow.action_label.toLowerCase()}` };
}

function Decide({ run, hold, flow }: { run: Run; hold: Hold; flow: Workflow }) {
  const client = useQueryClient();
  const gaps = missing(hold.arguments);
  const [editing, setEditing] = useState(gaps.length > 0);
  const changeButton = useRef<HTMLButtonElement>(null);
  const cancel = () => { setEditing(false); setTimeout(() => changeButton.current?.focus()); };
  const settle = () => client.invalidateQueries();
  const decide = useMutation({ mutationFn: (accept: boolean) => api.decide(hold, accept), onSettled: settle });
  const change = useMutation({ mutationFn: (value: Arguments) => api.change(hold.id, value), onSuccess: settle });
  const again = useMutation({ mutationFn: () => api.again(hold.id), onSettled: settle });
  const error = decide.error ?? change.error ?? again.error;
  const open = hold.state === "waiting" && run.state === "waiting";
  return (
    <div className="permit">
      <h3>{flow.action_label}{hold.changed === 1 && <span className="by">Changed by you</span>}</h3>
      {open && <ul className="notes">{hold.notes.map((note) => <li key={note.text} className={note.tone}>{note.text}</li>)}</ul>}
      {editing && open ? (
        <ActionForm value={hold.arguments} busy={change.isPending} onSave={(value) => change.mutate(value)} {...(gaps.length ? {} : { onCancel: cancel })} />
      ) : (
        <ActionView value={hold.arguments} />
      )}
      {error && <Problem error={error} />}
      {open && !editing && (
        <div className="actions decide">
          <button type="button" className="primary" disabled={decide.isPending} onClick={() => decide.mutate(true)}>Approve and {flow.action_label.toLowerCase()}</button>
          <button type="button" ref={changeButton} onClick={() => setEditing(true)}>Change it</button>
          <button type="button" className="quiet" disabled={decide.isPending} onClick={() => decide.mutate(false)}>Refuse</button>
        </div>
      )}
      {open && editing && gaps.length > 0 && (
        <p>Add {gaps.join(" and ")} before you can approve this, or <button type="button" className="link" onClick={() => decide.mutate(false)}>refuse it</button>.</p>
      )}
      {hold.state === "expired" && run.state === "waiting" && <button type="button" className="primary" disabled={again.isPending} onClick={() => again.mutate()}>Ask again</button>}
      <p className="muted small">Fingerprint <span className="mono">{hold.hash.slice(0, 12)}</span>{open && `, expires ${when(hold.expires_at)}`}</p>
    </div>
  );
}

function Source({ run }: { run: Run }) {
  const letters = Array.from(run.input.text ?? "");
  const edges = [0, ...(run.input.breaks ?? []), letters.length];
  if (!run.input.text) return null;
  return (
    <aside className="source" aria-label="What came in">
      <h2>What came in</h2>
      {edges.slice(0, -1).map((from, index) => (
        <section key={from}>
          {edges.length > 2 && <p className="muted small">Page {index + 1}</p>}
          <p className="letter">{letters.slice(from, edges[index + 1]).join("").trim()}</p>
        </section>
      ))}
    </aside>
  );
}

/** One run from top to bottom. The line stops at the hold point until a person decides. */
export function Track({ id, about }: { id: string; about: About }) {
  const client = useQueryClient();
  const query = useQuery({
    queryKey: ["run", id],
    queryFn: () => api.run(id),
    refetchInterval: (state) => (state.state.data && ["queued", "running"].includes(state.state.data.state) ? 700 : 5000),
  });
  const settle = () => client.invalidateQueries();
  const stop = useMutation({ mutationFn: () => api.stop(id), onSettled: settle });
  const retry = useMutation({ mutationFn: () => api.retry(id), onSettled: settle });
  const line = useRef<HTMLDivElement>(null);
  const now = query.data?.hold;
  const look = now && `${now.id} ${now.state}`;
  const seen = useRef(look);
  useEffect(() => {
    // The buttons are gone after a decision or a change, so move focus to the line that says what happened.
    if (seen.current && look && seen.current !== look) line.current?.focus();
    seen.current = look;
  }, [look]);
  if (query.error) return <Problem error={query.error} retry={() => query.refetch()} />;
  if (!query.data) return <Loading what="the run" />;
  const run = query.data;
  const flow = about.workflows.find((item) => item.id === run.workflow);
  if (!flow) return null;
  const { hold } = run;
  const sign = band(run, hold, flow);
  const active = run.state === "queued" || run.state === "running";
  return (
    <div className="run">
      <div className={`track ${sign.look}`}>
        <Steps run={run} flow={flow} />
        {run.state === "failed" && (
          <div className="notice bad" role="alert">
            <p>{run.reason}</p>
            <button type="button" onClick={() => retry.mutate()} disabled={retry.isPending}>Try again from here</button>
          </div>
        )}
        <div className="barrier" ref={line} tabIndex={-1} role="status">
          <strong>{sign.title}</strong>
          <span>{sign.text}</span>
        </div>
        {hold ? <Decide key={hold.id} run={run} hold={hold} flow={flow} /> : <p className="beyond">{flow.action_label}</p>}
        {run.state === "done" && <p className="finish">{DONE[flow.action]} in the practice system</p>}
        {(stop.error ?? retry.error) && <Problem error={(stop.error ?? retry.error) as Error} />}
      </div>
      <div className="beside">
        <Source run={run} />
        <details>
          <summary>Everything that happened</summary>
          <ol className="audit">{run.audit.map((item, index) => <li key={index}><time dateTime={item.at}>{when(item.at)}</time> {item.event}{item.detail && <small>{item.detail}</small>}</li>)}</ol>
          <a href={`/api/runs/${run.id}/record.json`} download>Download this record</a>
        </details>
        <p className="muted small">
          {run.place ? `AI steps used ${run.model} on this computer.` : `AI steps use replies recorded from ${about.recorded.model} on ${about.recorded.date}.`} The company, people and ticket system are made up.
        </p>
        {active && <button type="button" onClick={() => stop.mutate()} disabled={stop.isPending}>Stop this run</button>}
      </div>
    </div>
  );
}
