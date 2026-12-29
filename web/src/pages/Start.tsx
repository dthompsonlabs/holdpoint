import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import type { FormEvent } from "react";
import { useState } from "react";
import { useNavigate } from "react-router";
import type { About, Choice, Server, Workflow } from "../api";
import { api } from "../api";
import { readFile } from "../http";
import { Dialog, Loading, Page, Problem, when } from "../ui";

const DAYS = ["Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday"];
const key = (choice: Choice) => `${choice.place} ${choice.model}`;
const options = (servers: Server[]) => servers.flatMap((server) => server.chat.map((model) => ({ place: server.id, model, label: `${model} in ${server.name}` })));

function ModelPicker({ servers, value, onChange, recorded }: { servers: Server[]; value: string; onChange: (value: string) => void; recorded?: string }) {
  return (
    <label>
      AI model
      <select value={value} required={!recorded} onChange={(event) => onChange(event.target.value)}>
        {recorded ? <option value="">{recorded}</option> : <option value="" disabled>Choose a model</option>}
        {options(servers).map((item) => <option key={key(item)} value={key(item)}>{item.label}</option>)}
      </select>
    </label>
  );
}

function split(value: string): Choice | object {
  const at = value.indexOf(" ");
  return at < 0 ? {} : { place: value.slice(0, at), model: value.slice(at + 1) };
}

function OwnInput({ flow, servers, onClose }: { flow: Workflow; servers: Server[]; onClose: () => void }) {
  const navigate = useNavigate();
  const [model, setModel] = useState("");
  const [name, setName] = useState("");
  const [text, setText] = useState("");
  const [file, setFile] = useState<File | null>(null);
  const start = useMutation({
    mutationFn: async () => {
      if (flow.id === "summary") return api.start("summary", split(model));
      if (flow.id === "support") return api.start("support", { customer: name, text, ...split(model) });
      const sent = file ? await readFile(file) : null;
      return api.start("vendor", { title: name, ...(sent ? { file: sent.content, file_name: sent.name } : { text }), ...split(model) });
    },
    onSuccess: ({ id }) => navigate(`/runs/${id}`),
  });
  const submit = (event: FormEvent) => { event.preventDefault(); start.mutate(); };
  if (options(servers).length === 0) {
    return (
      <Dialog title={flow.name} onClose={onClose}>
        <p>To use this, start <strong>LM Studio</strong> or <strong>Ollama</strong> with a model on this computer, then open this again. The examples work without one.</p>
      </Dialog>
    );
  }
  return (
    <Dialog title={flow.name} onClose={onClose}>
      <form className="form" onSubmit={submit}>
        {flow.id !== "summary" && <label>{flow.id === "support" ? "Customer" : "Vendor or document name"}<input value={name} required maxLength={120} onChange={(event) => setName(event.target.value)} /></label>}
        {flow.id === "vendor" && <label>File (.pdf, .txt or .md)<input type="file" accept=".pdf,.txt,.md" onChange={(event) => setFile(event.target.files?.[0] ?? null)} /></label>}
        {flow.id !== "summary" && !file && <label>{flow.id === "support" ? "What they wrote" : "Or paste the text"}<textarea value={text} required maxLength={flow.id === "support" ? 6000 : 60000} onChange={(event) => setText(event.target.value)} /></label>}
        <ModelPicker servers={servers} value={model} onChange={setModel} />
        {start.error && <Problem error={start.error} />}
        <div className="actions"><button className="primary" disabled={start.isPending}>Start</button></div>
      </form>
    </Dialog>
  );
}

function Schedules({ about, servers }: { about: About; servers: Server[] }) {
  const client = useQueryClient();
  const query = useQuery({ queryKey: ["schedules"], queryFn: api.schedules });
  const [weekday, setWeekday] = useState("0");
  const [time, setTime] = useState("09:00");
  const [zone, setZone] = useState(Intl.DateTimeFormat().resolvedOptions().timeZone);
  const [model, setModel] = useState("");
  const settle = () => client.invalidateQueries({ queryKey: ["schedules"] });
  const add = useMutation({ mutationFn: () => api.addSchedule({ weekday: Number(weekday), time, zone, ...split(model) }), onSuccess: settle });
  const remove = useMutation({ mutationFn: api.removeSchedule, onSettled: settle });
  const error = query.error ?? add.error ?? remove.error;
  return (
    <section className="block">
      <h2>Every week</h2>
      <p className="muted">The weekly summary can start by itself while Holdpoint is open. It still stops and waits for you. If the app was closed at that time, it catches up once.</p>
      <form className="toolbar schedule" onSubmit={(event) => { event.preventDefault(); add.mutate(); }}>
        <label>Day<select value={weekday} onChange={(event) => setWeekday(event.target.value)}>{DAYS.map((day, index) => <option key={day} value={index}>{day}</option>)}</select></label>
        <label>Time<input type="time" required value={time} onChange={(event) => setTime(event.target.value)} /></label>
        <label>Time zone<select value={zone} onChange={(event) => setZone(event.target.value)}>{[...new Set([zone, ...about.zones])].map((item) => <option key={item}>{item}</option>)}</select></label>
        <ModelPicker servers={servers} value={model} onChange={setModel} recorded="Recorded replies" />
        <button disabled={add.isPending}>Add</button>
      </form>
      {error && <Problem error={error} />}
      {query.data && query.data.length > 0 && (
        <ul className="rows">
          {query.data.map((item) => (
            <li key={item.id} className="block-head">
              <span>{DAYS[item.weekday]} at {item.time}, {item.zone}<small>Next: {when(item.next)} your time</small></span>
              <button type="button" className="quiet" onClick={() => remove.mutate(item.id)}>Remove<span className="hidden"> {DAYS[item.weekday]} at {item.time}</span></button>
            </li>
          ))}
        </ul>
      )}
    </section>
  );
}

export function Start() {
  const navigate = useNavigate();
  const about = useQuery({ queryKey: ["about"], queryFn: api.about, staleTime: Infinity });
  const models = useQuery({ queryKey: ["models"], queryFn: api.models });
  const [own, setOwn] = useState<Workflow | null>(null);
  const opened = { onSuccess: ({ id }: { id: string }) => navigate(`/runs/${id}`) };
  const example = useMutation({ mutationFn: api.example, ...opened });
  const summary = useMutation({ mutationFn: (choice: object) => api.start("summary", choice), ...opened });
  if (about.error) return <Page title="Start a workflow"><Problem error={about.error} retry={() => about.refetch()} /></Page>;
  if (!about.data) return <Page title="Start a workflow"><Loading what="workflows" /></Page>;
  const { recorded, limits } = about.data;
  const servers = models.data ?? [];
  const error = example.error ?? summary.error;
  return (
    <Page title="Start a workflow" lead={`The examples use replies recorded from ${recorded.model} on ${recorded.date}, so they work without an AI model.`}>
      {error && <Problem error={error} />}
      <ul className="flows">
        {about.data.workflows.map((flow) => (
          <li key={flow.id} className="panel">
            <h2>{flow.name}</h2>
            <p>{flow.about}</p>
            <ol className="path" aria-label="Steps">
              {flow.steps.map((step) => <li key={step.name}>{step.label}<span className={`by ${step.by}`}>{step.by === "ai" ? "AI" : "Code"}</span></li>)}
              <li className="stop">You decide</li>
              <li>{flow.action_label}<span className="by code">Code</span></li>
            </ol>
            <div className="actions">
              {flow.examples.map((item) => <button key={item.index} type="button" disabled={example.isPending} onClick={() => example.mutate(item.index)}>{item.title}</button>)}
              {flow.id === "summary" ? (
                <>
                  <button type="button" disabled={summary.isPending} onClick={() => summary.mutate({})}>Last week, recorded</button>
                  <button type="button" className="primary" onClick={() => setOwn(flow)}>Use your own model</button>
                </>
              ) : (
                <button type="button" className="primary" onClick={() => setOwn(flow)}>Use your own</button>
              )}
            </div>
          </li>
        ))}
      </ul>
      <Schedules about={about.data} servers={servers} />
      <p className="muted small block">Limits: {limits.calls_per_run} AI calls and {limits.minutes} minutes for each run, and {limits.calls_per_day} AI calls a day.</p>
      {own && <OwnInput flow={own} servers={servers} onClose={() => setOwn(null)} />}
    </Page>
  );
}
