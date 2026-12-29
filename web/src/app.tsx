export const LINKS = [
  { to: "/", label: "Waiting for you", end: true },
  { to: "/start", label: "Start a workflow", end: false },
  { to: "/runs", label: "Runs", end: false },
  { to: "/outbox", label: "Done", end: false },
];

export const Mark = () => (
  <svg viewBox="0 0 32 32" aria-hidden="true">
    <rect className="brand-mark" width="32" height="32" rx="7" />
    <path className="brand-line" d="M16 5v8M5 17h22M16 23v1M16 27.500v.5" />
  </svg>
);

export const Sample = () => (
  <>
    <span className="status good">Done</span> <span className="status warn">Waiting for you</span>{" "}
    <span className="status bad">Failed</span> <span className="status muted">Stopped</span>
  </>
);
