import type { FormEvent } from "react";
import { useEffect, useRef, useState } from "react";
import type { ActionId, Arguments, Email, Review, Ticket } from "./api";

const TOPICS = ["billing", "delivery", "returns", "account", "product"];
const isTicket = (value: Arguments): value is Ticket => "reply" in value;
const isReview = (value: Arguments): value is Review => "terms" in value;

/** What a person must fill in before the action can be approved. */
export function missing(value: Arguments): string[] {
  if (isTicket(value)) return [!value.topic && "a topic", !value.reply.trim() && "a reply"].filter((item) => item !== false);
  return [];
}

const Terms = ({ terms }: { terms: Review["terms"] }) => (
  <dl className="terms">
    {terms.map((term) => (
      <div key={term.name}>
        <dt>{term.name}</dt>
        <dd>
          <strong className={term.quote ? "" : "muted"}>{term.value}</strong>
          {term.quote && <q>{term.quote}</q>}
          {term.page && <small>Page {term.page}</small>}
        </dd>
      </div>
    ))}
  </dl>
);

const Field = ({ name, children }: { name: string; children: React.ReactNode }) => <div><dt>{name}</dt><dd>{children}</dd></div>;

/** The exact action, in the words that will be saved or sent. */
export function ActionView({ value }: { value: Arguments }) {
  if (isTicket(value)) {
    return (
      <dl className="exact">
        <Field name="Customer">{value.customer}</Field>
        <Field name="Subject">{value.subject}</Field>
        <Field name="Topic">{value.topic ? <span className="first-cap">{value.topic}</span> : <span className="reason">Not chosen</span>}{value.urgent && <strong className="urgent">Urgent</strong>}</Field>
        <Field name="Reply">{value.reply ? <p className="letter">{value.reply}</p> : <span className="reason">Not written</span>}</Field>
        <Field name="Articles">{value.sources.join(", ") || "None"}</Field>
      </dl>
    );
  }
  if (isReview(value)) {
    return (
      <>
        <dl className="exact">
          <Field name="Vendor">{value.vendor}</Field>
          <Field name="Concerns">{value.concerns.length ? <ul className="bullets">{value.concerns.map((item) => <li key={item}>{item}</li>)}</ul> : "None"}</Field>
          {value.note && <Field name="Your note"><p className="letter">{value.note}</p></Field>}
        </dl>
        <Terms terms={value.terms} />
      </>
    );
  }
  return (
    <dl className="exact">
      <Field name="To">{value.to}</Field>
      <Field name="Subject">{value.subject}</Field>
      <Field name="Message"><p className="letter">{value.body}</p></Field>
    </dl>
  );
}

function TicketFields({ value, set }: { value: Ticket; set: (value: Ticket) => void }) {
  return (
    <>
      <label>
        Topic
        <select value={value.topic} required onChange={(event) => set({ ...value, topic: event.target.value })}>
          <option value="" disabled>Choose a topic</option>
          {TOPICS.map((item) => <option key={item}>{item}</option>)}
        </select>
      </label>
      <label className="check"><input type="checkbox" checked={value.urgent} onChange={(event) => set({ ...value, urgent: event.target.checked })} />Urgent</label>
      <label>Subject<input value={value.subject} required maxLength={150} onChange={(event) => set({ ...value, subject: event.target.value })} /></label>
      <label>Reply<textarea value={value.reply} required maxLength={4000} onChange={(event) => set({ ...value, reply: event.target.value })} /></label>
    </>
  );
}

function ReviewFields({ value, set }: { value: Review; set: (value: Review) => void }) {
  return (
    <>
      <label>Vendor<input value={value.vendor} required maxLength={120} onChange={(event) => set({ ...value, vendor: event.target.value })} /></label>
      <label>
        Concerns, one on each line
        <textarea value={value.concerns.join("\n")} onChange={(event) => set({ ...value, concerns: event.target.value.split("\n") })} />
      </label>
      <label>Your note<textarea value={value.note} maxLength={2000} onChange={(event) => set({ ...value, note: event.target.value })} /></label>
    </>
  );
}

function EmailFields({ value, set }: { value: Email; set: (value: Email) => void }) {
  return (
    <>
      <label>Subject<input value={value.subject} required maxLength={150} onChange={(event) => set({ ...value, subject: event.target.value })} /></label>
      <label>Message<textarea value={value.body} required maxLength={4000} onChange={(event) => set({ ...value, body: event.target.value })} /></label>
    </>
  );
}

export function ActionForm({ value, busy, onSave, onCancel }: { value: Arguments; busy: boolean; onSave: (value: Arguments) => void; onCancel?: () => void }) {
  const [draft, setDraft] = useState(value);
  const form = useRef<HTMLFormElement>(null);
  const opened = Boolean(onCancel);
  useEffect(() => { if (opened) form.current?.querySelector<HTMLElement>("select, input, textarea")?.focus(); }, [opened]);
  const submit = (event: FormEvent) => {
    event.preventDefault();
    onSave(isReview(draft) ? { ...draft, concerns: draft.concerns.map((item) => item.trim()).filter(Boolean) } : draft);
  };
  return (
    <form className="form" ref={form} onSubmit={submit}>
      {isTicket(draft) ? <TicketFields value={draft} set={setDraft} /> : isReview(draft) ? <ReviewFields value={draft} set={setDraft} /> : <EmailFields value={draft} set={setDraft} />}
      <div className="actions">
        <button className="primary" disabled={busy}>Save changes</button>
        {onCancel && <button type="button" onClick={onCancel}>Keep it as it was</button>}
      </div>
    </form>
  );
}

export const DONE: Record<ActionId, string> = { create_ticket: "Ticket created", save_review: "Review saved", send_summary: "Summary sent" };
