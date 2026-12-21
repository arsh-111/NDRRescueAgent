import { useCallback, useEffect, useRef, useState, type FormEvent } from "react";

type Row = {
  id: string;
  awb: string;
  status: string;
  needs_human: boolean;
  taken_over: boolean;
  language: string | null;
  reason_code: string | null;
  brand: string | null;
  outcome: string | null;
  last_message: string | null;
  last_sender: string | null;
  updated_at: string;
};
type Detail = Row & {
  courier_remark: string | null;
  stage: string | null;
  messages: { id: number; sender: string; text: string; at: string; nlu: Record<string, unknown> | null }[];
  timeline: { id: number; type: string; conversation_id: string | null; data: Record<string, unknown>; at: string }[];
};
type Metrics = Record<string, number | null>;

const STATUS_EDGE: Record<string, string> = {
  needs_human: "border-l-marigold",
  resolved: "border-l-done",
  open: "border-l-line",
};
const STATUS_LABEL: Record<string, string> = {
  open: "In conversation",
  needs_human: "Needs a person",
  resolved: "Resolved",
  closed_opt_out: "Opted out",
  closed_abuse: "Closed (abuse)",
};
const REASONS = ["CUSTOMER_NOT_REACHABLE", "FUTURE_DELIVERY_REQUESTED", "ADDRESS_ISSUE", "COD_NOT_READY", "CUSTOMER_REFUSED"];
const LANGS = ["en", "hi", "hinglish", "ta"];

function useToken() {
  const [token, setToken] = useState(() => {
    // A #token=... link (fragments never reach the server or its logs) is stored, then removed from the URL.
    const fromHash = new URLSearchParams(window.location.hash.slice(1)).get("token");
    if (fromHash) {
      sessionStorage.setItem("console_token", fromHash);
      history.replaceState(null, "", window.location.pathname);
    }
    return sessionStorage.getItem("console_token") ?? "";
  });
  const save = (t: string) => {
    sessionStorage.setItem("console_token", t);
    setToken(t);
  };
  return [token, save] as const;
}

function ago(at: string) {
  const s = (Date.now() - new Date(at).getTime()) / 1000;
  if (s < 60) return "just now";
  if (s < 3600) return `${Math.floor(s / 60)} min ago`;
  if (s < 86400) return `${Math.floor(s / 3600)} h ago`;
  return new Date(at).toLocaleDateString();
}

function duration(min: number | null | undefined) {
  if (min == null) return "–";
  if (min < 120) return `${Math.round(min)} min`;
  if (min < 48 * 60) return `${(min / 60).toFixed(1)} h`;
  return `${(min / 1440).toFixed(1)} days`;
}

function human(code: string | null) {
  return code ? code.toLowerCase().replaceAll("_", " ") : "unknown reason";
}

export default function Console() {
  const [token, setToken] = useToken();
  const [rows, setRows] = useState<Row[]>([]);
  const [metrics, setMetrics] = useState<Metrics>({});
  const [selected, setSelected] = useState<string | null>(null);
  const [detail, setDetail] = useState<Detail | null>(null);
  const [filters, setFilters] = useState({ status: "", reason_code: "", language: "", brand: "", needs_human: "" });
  const [denied, setDenied] = useState(false);
  const selectedRef = useRef<string | null>(null);
  selectedRef.current = selected;

  const api = useCallback(
    async (path: string, init?: RequestInit) => {
      const r = await fetch(path, {
        ...init,
        headers: { Authorization: `Bearer ${token}`, "Content-Type": "application/json", ...init?.headers },
      });
      if (r.status === 401 || r.status === 404) setDenied(true);
      return r;
    },
    [token],
  );

  const loadList = useCallback(async () => {
    const q = new URLSearchParams(Object.entries(filters).filter(([, v]) => v));
    const [l, m] = await Promise.all([api(`/api/console/conversations?${q}`), api("/api/console/metrics")]);
    if (l.ok) setRows(await l.json());
    if (m.ok) setMetrics(await m.json());
  }, [api, filters]);

  const loadDetail = useCallback(
    async (id: string) => {
      const r = await api(`/api/console/conversations/${id}`);
      if (r.ok) setDetail(await r.json());
    },
    [api],
  );

  useEffect(() => {
    if (!token) return;
    setDenied(false);
    loadList();
  }, [token, loadList]);

  useEffect(() => {
    if (selected) loadDetail(selected);
    else setDetail(null);
  }, [selected, loadDetail]);

  // Live: every new timeline event triggers a (debounced) refetch of what it touches. fetch() rather than
  // EventSource, so the token travels in a header and never in a URL (URLs end up in access logs).
  useEffect(() => {
    if (!token) return;
    const ctrl = new AbortController();
    let timer: number | undefined;
    const onEvent = (ev: { conversation_id: string | null }) => {
      window.clearTimeout(timer);
      timer = window.setTimeout(() => {
        loadList();
        if (ev.conversation_id && ev.conversation_id === selectedRef.current) loadDetail(ev.conversation_id);
      }, 300);
    };
    (async () => {
      while (!ctrl.signal.aborted) {
        try {
          const r = await fetch("/api/console/stream", { headers: { Authorization: `Bearer ${token}` }, signal: ctrl.signal });
          if (!r.ok || !r.body) break;
          const reader = r.body.pipeThrough(new TextDecoderStream()).getReader();
          let buf = "";
          for (;;) {
            const { value, done } = await reader.read();
            if (done) break;
            buf += value;
            const parts = buf.split("\n\n");
            buf = parts.pop() ?? "";
            for (const p of parts) if (p.startsWith("data: ")) onEvent(JSON.parse(p.slice(6)));
          }
        } catch {
          if (ctrl.signal.aborted) return;
        }
        await new Promise((res) => setTimeout(res, 3000)); // reconnect after a drop
      }
    })();
    return () => {
      ctrl.abort();
      window.clearTimeout(timer);
    };
  }, [token, loadList, loadDetail]);

  if (!token || denied) return <TokenGate onSave={setToken} failed={denied && !!token} />;

  const brands = [...new Set(rows.map((r) => r.brand).filter(Boolean))] as string[];

  return (
    <div className="flex h-dvh flex-col">
      <header className="flex flex-wrap items-baseline gap-x-8 gap-y-2 border-b border-line bg-white px-5 py-3">
        <h1 className="text-lg font-semibold">Delivery rescue desk</h1>
        <MetricStrip m={metrics} />
      </header>

      <div className="grid min-h-0 flex-1 grid-cols-1 md:grid-cols-[22rem_1fr] xl:grid-cols-[22rem_1fr_24rem]">
        <aside className={"flex min-h-0 flex-col border-r border-line " + (selected ? "hidden md:flex" : "flex")}>
          <Filters filters={filters} setFilters={setFilters} brands={brands} />
          <ul className="min-h-0 flex-1 overflow-y-auto">
            {rows.length === 0 && (
              <li className="p-5 text-sm text-muted">
                No conversations match these filters. New NDRs appear here as soon as they arrive.
              </li>
            )}
            {rows.map((r) => (
              <li key={r.id}>
                <button
                  onClick={() => setSelected(r.id)}
                  aria-current={r.id === selected}
                  className={
                    "block w-full border-b border-l-4 border-b-line px-4 py-3 text-left " +
                    (STATUS_EDGE[r.status] ?? "border-l-closed") +
                    (r.id === selected ? " bg-white ring-2 ring-inset ring-ops" : r.needs_human ? " bg-marigold-soft" : " hover:bg-white/60")
                  }
                >
                  <div className="flex items-baseline justify-between gap-2">
                    <span className="num font-medium">{r.awb}</span>
                    <span className="text-xs text-muted">{ago(r.updated_at)}</span>
                  </div>
                  <div className="mt-0.5 text-xs text-muted">
                    {r.brand ?? "Unknown brand"}, {human(r.reason_code)}, {r.language ?? "?"}
                  </div>
                  <div className="mt-1 flex items-center gap-2 text-sm">
                    <span className={r.needs_human ? "font-semibold" : ""}>{STATUS_LABEL[r.status] ?? r.status}</span>
                    {r.taken_over && <span className="rounded bg-ops-soft px-1.5 text-xs text-ops">Ops has it</span>}
                    {r.outcome && <span className="text-xs text-done">{human(r.outcome)}</span>}
                  </div>
                  {r.last_message && <p className="mt-1 truncate text-sm text-muted">{r.last_message}</p>}
                </button>
              </li>
            ))}
          </ul>
        </aside>

        {detail ? (
          <ConversationPane detail={detail} api={api} onBack={() => setSelected(null)} reload={() => loadDetail(detail.id)} />
        ) : (
          <section className="hidden place-items-center p-10 text-muted md:grid">
            Pick a conversation to read it, take it over or reply.
          </section>
        )}

        {detail && <Timeline detail={detail} />}
      </div>
    </div>
  );
}

function MetricStrip({ m }: { m: Metrics }) {
  const pct = (v: number | null | undefined) => (v == null ? "–" : `${v}%`);
  const items: [string, string][] = [
    ["Contacted", String(m.contacted ?? 0)],
    ["Responded", String(m.responded ?? 0)],
    ["Resolved", String(m.resolved ?? 0)],
    ["Rescued", pct(m.rescued_pct)],
    ["Median time to resolve", duration(m.median_minutes_to_resolve)],
    ["Opt-out", pct(m.opt_out_pct)],
    ["Takeover", pct(m.takeover_pct)],
    ["LLM ₹ per rescue", m.inr_per_rescued == null ? "–" : `₹${m.inr_per_rescued}`],
  ];
  return (
    <dl className="flex flex-wrap gap-x-6 gap-y-1">
      {m.needs_human ? (
        <div className="rounded bg-marigold px-2 text-ink">
          <dt className="sr-only">Needs a person</dt>
          <dd className="num font-semibold">{m.needs_human} need a person</dd>
        </div>
      ) : null}
      {items.map(([k, v]) => (
        <div key={k} className="flex items-baseline gap-1.5">
          <dt className="text-xs text-muted">{k}</dt>
          <dd className="num font-semibold">{v}</dd>
        </div>
      ))}
    </dl>
  );
}

function Filters({
  filters,
  setFilters,
  brands,
}: {
  filters: Record<string, string>;
  setFilters: (f: typeof filters & any) => void;
  brands: string[];
}) {
  const sel = (key: string, label: string, opts: [string, string][]) => (
    <label className="flex flex-col text-xs text-muted">
      {label}
      <select
        value={filters[key]}
        onChange={(e) => setFilters({ ...filters, [key]: e.target.value })}
        className="mt-0.5 rounded border border-line bg-white px-1.5 py-1 text-sm text-ink"
      >
        <option value="">All</option>
        {opts.map(([v, l]) => (
          <option key={v} value={v}>
            {l}
          </option>
        ))}
      </select>
    </label>
  );
  return (
    <div className="grid grid-cols-2 gap-2 border-b border-line p-3">
      <label className="col-span-2 flex items-center gap-2 text-sm">
        <input
          type="checkbox"
          checked={filters.needs_human === "true"}
          onChange={(e) => setFilters({ ...filters, needs_human: e.target.checked ? "true" : "" })}
        />
        Only conversations that need a person
      </label>
      {sel("status", "Status", Object.entries(STATUS_LABEL))}
      {sel("reason_code", "NDR reason", REASONS.map((r) => [r, human(r)]))}
      {sel("language", "Language", LANGS.map((l) => [l, l]))}
      {sel("brand", "Brand", brands.map((b) => [b, b]))}
    </div>
  );
}

function ConversationPane({
  detail,
  api,
  onBack,
  reload,
}: {
  detail: Detail;
  api: (p: string, i?: RequestInit) => Promise<Response>;
  onBack: () => void;
  reload: () => void;
}) {
  const [text, setText] = useState("");
  const [notice, setNotice] = useState("");
  const end = useRef<HTMLDivElement>(null);
  useEffect(() => {
    end.current?.scrollIntoView();
  }, [detail.id, detail.messages.length]);
  const optedOut = detail.status === "closed_opt_out";

  async function toggle() {
    await api(`/api/console/conversations/${detail.id}/${detail.taken_over ? "handback" : "takeover"}`, { method: "POST" });
    reload();
  }

  async function send(e: FormEvent) {
    e.preventDefault();
    const r = await api(`/api/console/conversations/${detail.id}/messages`, {
      method: "POST",
      body: JSON.stringify({ text }),
    });
    if (r.ok) {
      setText("");
      setNotice("");
      reload();
    } else setNotice((await r.json()).detail ?? "Message not sent.");
  }

  return (
    <section className="flex min-h-0 flex-col bg-white">
      <div className="flex flex-wrap items-center gap-3 border-b border-line px-5 py-3">
        <button onClick={onBack} className="text-sm text-ops md:hidden">
          Back to list
        </button>
        <div className="mr-auto">
          <div className="num font-semibold">{detail.awb}</div>
          <div className="text-xs text-muted">
            {detail.brand}, {human(detail.reason_code)}
            {detail.courier_remark ? `: "${detail.courier_remark}"` : ""}
          </div>
        </div>
        <span className="text-sm">{STATUS_LABEL[detail.status] ?? detail.status}</span>
        {!optedOut && (
          <button
            onClick={toggle}
            className={
              "rounded px-3 py-1.5 text-sm font-medium " +
              (detail.taken_over ? "border border-ops text-ops" : "bg-ops text-white")
            }
          >
            {detail.taken_over ? "Hand back to agent" : "Take over"}
          </button>
        )}
      </div>

      <div className="min-h-0 flex-1 space-y-2 overflow-y-auto bg-paper px-5 py-4">
        {detail.messages.map((m) => (
          <div key={m.id} className={m.sender === "customer" ? "flex justify-start" : "flex justify-end"}>
            <div
              className={
                "max-w-[75%] whitespace-pre-wrap rounded-xl px-3 py-2 text-sm " +
                (m.sender === "customer" ? "bg-white" : m.sender === "ops" ? "bg-ops text-white" : "bg-ink text-white")
              }
            >
              <div className={"mb-0.5 text-[11px] " + (m.sender === "customer" ? "text-muted" : "text-white/70")}>
                {m.sender === "customer" ? "Customer" : m.sender === "ops" ? "Ops" : "Agent"},{" "}
                {new Date(m.at).toLocaleTimeString([], { hour: "2-digit", minute: "2-digit" })}
              </div>
              {m.text}
            </div>
          </div>
        ))}
        <div ref={end} />
      </div>

      {optedOut ? (
        <p className="border-t border-line px-5 py-3 text-sm text-muted">
          The customer said STOP. No further messages can be sent to this number.
        </p>
      ) : (
        <form onSubmit={send} className="border-t border-line p-3">
          {notice && <p className="mb-2 rounded bg-marigold-soft px-3 py-1.5 text-sm">{notice}</p>}
          <div className="flex gap-2">
            <label className="sr-only" htmlFor="ops-msg">
              Reply as ops
            </label>
            <input
              id="ops-msg"
              value={text}
              onChange={(e) => setText(e.target.value)}
              placeholder={detail.taken_over ? "Reply to the customer" : "Replying takes this conversation over"}
              className="flex-1 rounded border border-line px-3 py-2"
            />
            <button disabled={!text.trim()} className="rounded bg-ink px-4 font-medium text-white disabled:opacity-40">
              Send
            </button>
          </div>
        </form>
      )}
    </section>
  );
}

const EVENT_TONE: Record<string, string> = {
  outcome_confirmed: "text-done",
  writeback_verified: "text-done",
  writeback_failed: "text-marigold",
  handoff_requested: "text-marigold",
  opt_out: "text-marigold",
  promise_blocked: "text-marigold",
  takeover_started: "text-ops",
  takeover_ended: "text-ops",
};
const QUIET = new Set(["message_in", "message_out"]);

function Timeline({ detail }: { detail: Detail }) {
  const [all, setAll] = useState(false);
  const events = all ? detail.timeline : detail.timeline.filter((e) => !QUIET.has(e.type));
  return (
    <aside className="hidden min-h-0 flex-col border-l border-line xl:flex">
      <div className="flex items-center justify-between border-b border-line px-4 py-3">
        <h2 className="font-semibold">Shipment timeline</h2>
        <label className="flex items-center gap-1.5 text-xs text-muted">
          <input type="checkbox" checked={all} onChange={(e) => setAll(e.target.checked)} />
          Show messages
        </label>
      </div>
      <ol className="min-h-0 flex-1 overflow-y-auto px-4 py-3">
        {events.map((e) => {
          const { tenant_fp: _t, awb: _a, conversation_id: _c, ...data } = e.data as Record<string, unknown>;
          return (
            <li key={e.id} className="border-l-2 border-line py-1.5 pl-3">
              <div className="flex justify-between gap-2 text-sm">
                <span className={"font-medium " + (EVENT_TONE[e.type] ?? "")}>{e.type.replaceAll("_", " ")}</span>
                <time className="num text-xs text-muted">
                  {new Date(e.at).toLocaleTimeString([], { hour: "2-digit", minute: "2-digit", second: "2-digit" })}
                </time>
              </div>
              {Object.keys(data).length > 0 && (
                <div className="break-words text-xs text-muted">
                  {Object.entries(data)
                    .map(([k, v]) => `${k}: ${typeof v === "object" ? JSON.stringify(v) : v}`)
                    .join(", ")}
                </div>
              )}
              {e.conversation_id && e.conversation_id !== detail.id && (
                <div className="text-xs text-muted">from another conversation on this shipment</div>
              )}
            </li>
          );
        })}
      </ol>
    </aside>
  );
}

function TokenGate({ onSave, failed }: { onSave: (t: string) => void; failed: boolean }) {
  const [t, setT] = useState("");
  return (
    <main className="mx-auto max-w-sm p-10">
      <h1 className="text-xl font-semibold">Delivery rescue desk</h1>
      <form
        className="mt-5 space-y-3"
        onSubmit={(e) => {
          e.preventDefault();
          onSave(t.trim());
        }}
      >
        <label className="block text-sm">
          Console token
          <input
            type="password"
            value={t}
            onChange={(e) => setT(e.target.value)}
            className="mt-1 block w-full rounded border border-line bg-white px-3 py-2"
            autoFocus
          />
        </label>
        {failed && (
          <p className="text-sm">That token was not accepted, or the console is turned off (set CONSOLE_TOKEN on the server).</p>
        )}
        <button className="rounded bg-ink px-4 py-2 font-medium text-white">Open the desk</button>
      </form>
    </main>
  );
}
