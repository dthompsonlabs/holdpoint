import { call, send } from "./http";

export type State = "queued" | "running" | "waiting" | "done" | "failed" | "stopped";
export type WorkflowId = "support" | "vendor" | "summary";
export type ActionId = "create_ticket" | "save_review" | "send_summary";
export interface Workflow {
  id: WorkflowId; name: string; about: string; action: ActionId; action_label: string;
  steps: { name: string; label: string; by: "code" | "ai" }[]; examples: { index: number; title: string }[];
}
export interface About {
  company: string; workflows: Workflow[]; recorded: { model: string; computer: string; date: string };
  limits: { calls_per_run: number; calls_per_day: number; minutes: number; approval_hours: number }; zones: string[];
}
export interface Note { tone: "good" | "warn"; text: string }
export interface Waiting { id: string; workflow: WorkflowId; title: string; example: number; action: ActionId; state: string; created_at: string; expires_at: string; notes: Note[] }
export interface RunRow { id: string; workflow: WorkflowId; title: string; model: string; place: string | null; example: number; state: State; reason: string; seconds: number; created_at: string; finished_at: string | null; scheduled: number }
export interface Ticket { topic: string; urgent: boolean; customer: string; subject: string; reply: string; sources: string[] }
export interface Review { vendor: string; terms: { name: string; value: string; quote: string; page: number | null }[]; concerns: string[]; note: string }
export interface Email { to: string; subject: string; body: string }
export type Arguments = Ticket | Review | Email;
export interface Hold {
  id: string; action: ActionId; arguments: Arguments; hash: string; notes: Note[]; changed: number;
  state: "waiting" | "approved" | "refused" | "expired" | "replaced" | "stopped"; created_at: string; expires_at: string;
}
export interface Run extends Omit<RunRow, "scheduled"> {
  input: { customer?: string; text?: string; title?: string; breaks?: number[]; week?: string }; calls: number;
  steps: { name: string; result: Record<string, unknown>; seconds: number; finished_at: string }[];
  hold: Hold | null; audit: { at: string; event: string; detail: string }[]; receipt: { key: string; hash: string; at: string } | null;
}
export interface Done { key: string; run_id: string; hash: string; action: ActionId; arguments: Arguments; at: string; approved_at: string; changed: number; title: string; workflow: WorkflowId; example: number }
export interface Server { id: "lmstudio" | "ollama"; name: string; ready: boolean; chat: string[] }
export interface Schedule { id: string; weekday: number; time: string; zone: string; model: string; next: string }
export interface Choice { place: string; model: string }

export const api = {
  about: () => call<About>("/about"),
  models: () => call<Server[]>("/models"),
  waiting: () => call<Waiting[]>("/waiting"),
  runs: (state: string, workflow: string) => call<RunRow[]>(`/runs?${new URLSearchParams([["state", state], ["workflow", workflow]].filter(([, value]) => value) as [string, string][])}`),
  run: (id: string) => call<Run>(`/runs/${encodeURIComponent(id)}`),
  start: (workflow: WorkflowId, body: object) => send<{ id: string }>(`/runs/${workflow}`, body),
  example: (index: number) => send<{ id: string }>("/runs/example", { index }),
  stop: (id: string) => send(`/runs/${id}/stop`),
  retry: (id: string) => send(`/runs/${id}/retry`),
  decide: (hold: Hold, accept: boolean) => send(`/holds/${hold.id}/decide`, { accept, hash: hold.hash }),
  change: (id: string, args: Arguments) => send<{ id: string }>(`/holds/${id}`, { arguments: args }, "PUT"),
  again: (id: string) => send<{ id: string }>(`/holds/${id}/again`),
  outbox: () => call<Done[]>("/outbox"),
  schedules: () => call<Schedule[]>("/schedules"),
  addSchedule: (body: object) => send<{ id: string }>("/schedules", body),
  removeSchedule: (id: string) => send(`/schedules/${id}`, undefined, "DELETE"),
};
