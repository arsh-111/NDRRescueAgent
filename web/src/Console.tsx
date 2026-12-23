import { useCallback, useEffect, useMemo, useRef, useState, type FormEvent, type ReactNode } from "react";
import { LANG, REASON, STATUS, ago, clock, duration, event, outcome, reason } from "./labels";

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
type TimelineEvent = { id: number; type: string; conversation_id: string | null; data: Record<string, unknown>; at: string };
type Detail = Row & {
  courier_remark: string | null;
  stage: string | null;
  messages: { id: number; sender: string; text: string; at: string; nlu: Record<string, unknown> | null }[];
  timeline: TimelineEvent[];
};
type Metrics = Record<string, number | null>;
type Api = (p: string, i?: RequestInit) => Promise<Response>;

// Status tabs: each groups one or more conversation statuses.
const TABS: { key: string; label: string; statuses: string[] | null }[] = [
  { key: "all", label: "All", statuses: null },
  { key: "needs_human", label: "Needs a person", statuses: ["needs_human"] },
  { key: "open", label: "Talking", statuses: ["open"] },
  { key: "resolved", label: "Resolved", statuses: ["resolved"] },
  { key: "closed", label: "Closed", statuses: ["closed_opt_out", "closed_abuse"] },
];

const RAIL: Record<string, string> = {
  needs_human: "bg-marigold",
  resolved: "bg-rescue",
  open: "bg-ink-2/25",
};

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

export default function Console() {
  const [token, setToken] = useToken();
  const [rows, setRows] = useState<Row[]>([]);
  const [metrics, setMetrics] = useState<Metrics>({});
  const [selected, setSelected] = useState<string | null>(null);
  const [detail, setDetail] = useState<Detail | null>(null);
  const [filters, setFilters] = useState({ reason_code: "", language: "", brand: "" });
  const [tab, setTab] = useState("all");
  const [query, setQuery] = useState("");
  const [denied, setDenied] = useState(false);
  const [live, setLive] = useState(false);
  const selectedRef = useRef<string | null>(null);
  selectedRef.current = selected;

  const api = useCallback<Api>(
    async (path, init) => {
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
    if (denied) return;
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
          setLive(true);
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
        setLive(false);
        await new Promise((res) => setTimeout(res, 3000)); // reconnect after a drop
      }
    })();
    return () => {
      ctrl.abort();
      window.clearTimeout(timer);
    };
  }, [token, denied, loadList, loadDetail]);

  const counts = useMemo(() => {
    const c: Record<string, number> = {};
    for (const t of TABS) c[t.key] = t.statuses ? rows.filter((r) => t.statuses!.includes(r.status)).length : rows.length;
    return c;
  }, [rows]);

  const visible = useMemo(() => {
    const t = TABS.find((x) => x.key === tab);
    const q = query.trim().toLowerCase();
    return rows.filter(
      (r) => (!t?.statuses || t.statuses.includes(r.status)) && (!q || r.awb.toLowerCase().includes(q) || (r.brand ?? "").toLowerCase().includes(q)),
    );
  }, [rows, tab, query]);

  // Ask for a token only when the server wants one (CONSOLE_AUTH=false opens the desk on demo deployments).
  if (denied) return <TokenGate onSave={setToken} failed={denied && !!token} />;

  const brands = [...new Set(rows.map((r) => r.brand).filter(Boolean))].sort() as string[];

  return (
    <div className="flex h-dvh flex-col">
      <header className="bg-ink text-white">
        <div className="flex items-center gap-4 px-5 pt-3 pb-2">
          <div className="flex items-baseline gap-2">
            <span className="cond text-xl font-extrabold">Rescue desk</span>
            <span className="text-sm text-white/60">Dellivery</span>
          </div>
          <span className="ml-auto flex items-center gap-2 text-sm text-white/75" aria-live="polite">
            <span className={"size-2 rounded-full " + (live ? "live-dot bg-[#3ecf8e]" : "bg-white/30")} />
            {live ? "Live" : "Reconnecting"}
          </span>
        </div>
        <div className={selected ? "hidden md:block" : ""}>
          <MetricStrip m={metrics} onNeedsHuman={() => setTab("needs_human")} />
        </div>
      </header>

      <div className="grid min-h-0 flex-1 grid-cols-1 md:grid-cols-[23rem_1fr] xl:grid-cols-[23rem_1fr_23rem]">
        <aside className={"flex min-h-0 flex-col border-r border-line bg-white " + (selected ? "hidden md:flex" : "flex")}>
          <div className="space-y-3 border-b border-line p-3">
            <label className="relative block">
              <span className="sr-only">Search by AWB or brand</span>
              <svg aria-hidden viewBox="0 0 20 20" className="pointer-events-none absolute top-1/2 left-3 size-4 -translate-y-1/2 fill-muted">
                <path d="M8.5 3a5.5 5.5 0 1 0 3.2 10l3.65 3.65 1.06-1.06-3.65-3.65A5.5 5.5 0 0 0 8.5 3Zm-4 5.5a4 4 0 1 1 8 0 4 4 0 0 1-8 0Z" />
              </svg>
              <input
                value={query}
                onChange={(e) => setQuery(e.target.value)}
                placeholder="Search AWB or brand"
                className="w-full rounded-md border border-line bg-canvas/50 py-2 pr-3 pl-9 text-sm placeholder:text-muted focus:bg-white"
              />
            </label>
            <div role="tablist" aria-label="Conversation status" className="-mx-1 flex flex-wrap gap-1">
              {TABS.map((t) => (
                <button
                  key={t.key}
                  role="tab"
                  aria-selected={tab === t.key}
                  onClick={() => setTab(t.key)}
                  className={
                    "flex items-center gap-1.5 rounded-full px-2.5 py-1 text-sm " +
                    (tab === t.key ? "bg-ink text-white" : "text-ink-2 hover:bg-canvas")
                  }
                >
                  {t.key === "needs_human" && counts[t.key] > 0 && <span className="size-1.5 rounded-full bg-marigold" />}
                  {t.label}
                  <span className={"num text-xs " + (tab === t.key ? "text-white/70" : "text-muted")}>{counts[t.key]}</span>
                </button>
              ))}
            </div>
            <div className="grid grid-cols-3 gap-2">
              <Select label="Reason" value={filters.reason_code} onChange={(v) => setFilters({ ...filters, reason_code: v })} options={Object.entries(REASON)} />
              <Select
                label="Language"
                value={filters.language}
                onChange={(v) => setFilters({ ...filters, language: v })}
                options={Object.entries(LANG).map(([k, l]) => [k, l.name])}
              />
              <Select label="Brand" value={filters.brand} onChange={(v) => setFilters({ ...filters, brand: v })} options={brands.map((b) => [b, b])} />
            </div>
          </div>

          <ul className="min-h-0 flex-1 overflow-y-auto">
            {visible.length === 0 && <EmptyList filtered={rows.length > 0} />}
            {visible.map((r) => (
              <li key={r.id}>
                <ListRow r={r} active={r.id === selected} onClick={() => setSelected(r.id)} />
              </li>
            ))}
          </ul>
        </aside>

        {detail ? (
          <ConversationPane detail={detail} api={api} onBack={() => setSelected(null)} reload={() => loadDetail(detail.id)} />
        ) : (
          <section className="hidden place-items-center p-10 md:grid">
            <div className="max-w-xs text-center">
              <p className="cond text-2xl font-extrabold text-ink-2/40">No shipment open</p>
              <p className="mt-2 text-sm text-muted">Pick a conversation on the left to read it, see its timeline, or take it over.</p>
            </div>
          </section>
        )}

        {detail && (
          <aside className="hidden min-h-0 flex-col border-l border-line bg-white xl:flex">
            <div className="border-b border-line px-4 py-3">
              <h2 className="font-semibold">Shipment timeline</h2>
            </div>
            <Timeline detail={detail} />
          </aside>
        )}
      </div>
    </div>
  );
}

function MetricStrip({ m, onNeedsHuman }: { m: Metrics; onNeedsHuman: () => void }) {
  const pct = (v: number | null | undefined) => (v == null ? "–" : `${v}%`);
  const items: [string, string, string?][] = [
    ["Contacted", String(m.contacted ?? 0)],
    ["Replied", String(m.responded ?? 0)],
    ["Resolved", String(m.resolved ?? 0)],
    ["Rescued", pct(m.rescued_pct), m.rescued ? `${m.rescued} ${m.rescued === 1 ? "shipment" : "shipments"}` : undefined],
    ["Median time to resolve", duration(m.median_minutes_to_resolve)],
    ["Opted out", pct(m.opt_out_pct)],
    ["Taken over", pct(m.takeover_pct)],
    ["LLM cost per rescue", m.inr_per_rescued == null ? "–" : `₹${m.inr_per_rescued}`],
  ];
  const need = m.needs_human ?? 0;
  return (
    <dl className="metric-strip flex gap-x-7 gap-y-2 overflow-x-auto px-5 pt-1 pb-3">
      <div className={"shrink-0 rounded-md px-3 py-1 " + (need ? "bg-marigold text-ink" : "bg-white/10")}>
        <dt className="text-xs">{need ? "Need a person" : "Nobody waiting"}</dt>
        <dd>
          <button onClick={onNeedsHuman} disabled={!need} className="cond text-2xl leading-none font-extrabold disabled:cursor-default">
            {need}
          </button>
        </dd>
      </div>
      {items.map(([k, v, sub]) => (
        <div key={k} className="shrink-0">
          <dt className="text-xs text-white/60">{k}</dt>
          <dd className="flex items-baseline gap-1.5">
            <span className="cond text-2xl leading-none font-bold">{v}</span>
            {sub && <span className="text-xs text-white/60">{sub}</span>}
          </dd>
        </div>
      ))}
    </dl>
  );
}

function Select({ label, value, onChange, options }: { label: string; value: string; onChange: (v: string) => void; options: [string, string][] }) {
  return (
    <label className="flex min-w-0 flex-col text-xs text-muted">
      {label}
      <select
        value={value}
        onChange={(e) => onChange(e.target.value)}
        className={"mt-1 w-full truncate rounded-md border bg-white px-1.5 py-1.5 text-sm " + (value ? "border-ink text-ink" : "border-line text-ink-2")}
      >
        <option value="">Any</option>
        {options.map(([v, l]) => (
          <option key={v} value={v}>
            {l}
          </option>
        ))}
      </select>
    </label>
  );
}

function LangMark({ code }: { code: string | null }) {
  const l = code ? LANG[code] : undefined;
  return (
    <span title={l?.name ?? "Language not known yet"} className="inline-grid h-5 min-w-5 place-items-center rounded-sm bg-canvas px-1 font-script text-[11px] font-semibold text-ink-2">
      {l?.mark ?? "?"}
    </span>
  );
}

function StatusPill({ r }: { r: Pick<Row, "status" | "outcome" | "taken_over"> }) {
  if (r.taken_over) return <Pill tone="ops">Ops replying</Pill>;
  if (r.status === "resolved") return <Pill tone="good">{outcome(r.outcome) || STATUS.resolved}</Pill>;
  if (r.status === "needs_human") return <Pill tone="warn">{STATUS.needs_human}</Pill>;
  if (r.status.startsWith("closed")) return <Pill tone="">{STATUS[r.status] ?? r.status}</Pill>;
  return <Pill tone="plain">{STATUS[r.status] ?? r.status}</Pill>;
}

function Pill({ tone, children }: { tone: "good" | "warn" | "ops" | "plain" | ""; children: ReactNode }) {
  const cls = {
    good: "bg-rescue-soft text-rescue",
    warn: "bg-marigold-soft text-marigold-deep",
    ops: "bg-ops-soft text-ops",
    plain: "bg-canvas text-ink-2",
    "": "bg-canvas text-muted",
  }[tone];
  return <span className={"inline-flex shrink-0 items-center rounded-sm px-1.5 py-0.5 text-xs font-medium whitespace-nowrap " + cls}>{children}</span>;
}

function ListRow({ r, active, onClick }: { r: Row; active: boolean; onClick: () => void }) {
  const who = r.last_sender === "customer" ? "Customer" : r.last_sender === "ops" ? "Ops" : "Agent";
  return (
    <button
      onClick={onClick}
      aria-current={active}
      className={
        "relative block w-full border-b border-line-soft py-3 pr-4 pl-5 text-left " +
        (active ? "bg-ops-soft/60" : r.needs_human ? "bg-marigold-soft/50 hover:bg-marigold-soft" : "hover:bg-canvas/60")
      }
    >
      <span aria-hidden className={"absolute inset-y-0 left-0 w-1 " + (RAIL[r.status] ?? "bg-closed/40")} />
      <div className="flex items-baseline gap-2">
        <span className="cond text-[17px] font-bold">{r.awb}</span>
        <span className="truncate text-sm text-muted">{r.brand ?? "Unknown brand"}</span>
        <span className="num ml-auto shrink-0 text-xs text-muted">{ago(r.updated_at)}</span>
      </div>
      <div className="mt-1 flex items-center gap-2">
        <LangMark code={r.language} />
        <span className="truncate text-sm text-ink-2">{reason(r.reason_code)}</span>
      </div>
      <div className="mt-1.5 flex items-center gap-2">
        <StatusPill r={r} />
        {r.last_message && (
          <span className="min-w-0 truncate font-script text-sm text-muted">
            <span className="text-ink-2">{who}:</span> {r.last_message}
          </span>
        )}
      </div>
    </button>
  );
}

function EmptyList({ filtered }: { filtered: boolean }) {
  return (
    <li className="p-6 text-sm text-muted">
      {filtered ? (
        "Nothing matches these filters. Clear the search or pick another tab."
      ) : (
        <>
          <p className="font-medium text-ink-2">No conversations yet</p>
          <p className="mt-1">A conversation starts when a failed delivery arrives from the TMS. It shows up here the moment it does.</p>
        </>
      )}
    </li>
  );
}

// --- the rescue track: where this shipment is in the rescue ----------------------------------------------
type Step = { label: string; state: "done" | "now" | "stop" | "todo"; note?: string };

function track(d: Detail): Step[] {
  const ev = d.timeline.filter((e) => !e.conversation_id || e.conversation_id === d.id);
  const has = (...t: string[]) => ev.some((e) => t.includes(e.type));
  const lastWrite = [...ev].reverse().find((e) => e.type.startsWith("writeback_") && e.type !== "writeback_attempted");
  const reached = [
    true,
    has("message_out"),
    has("message_in"),
    has("outcome_confirmed"),
    lastWrite ? lastWrite.type !== "writeback_failed" : false,
  ];
  const labels = ["Delivery failed", "Contacted", "Replied", "Outcome agreed", "Saved in TMS"];
  let stop: string | undefined;
  if (d.status === "closed_opt_out") stop = "Opted out";
  else if (d.status === "closed_abuse") stop = "Closed";
  else if (d.status === "needs_human") stop = "With the desk";
  else if (lastWrite?.type === "writeback_failed") stop = "TMS update failed";
  const firstOpen = reached.findIndex((x) => !x);
  return labels.map((label, i) => {
    if (reached[i]) return { label, state: "done" };
    if (i === firstOpen) return stop ? { label, state: "stop", note: stop } : { label, state: "now" };
    return { label, state: "todo" };
  });
}

function RescueTrack({ detail }: { detail: Detail }) {
  const steps = track(detail);
  return (
    <ol className="flex items-start" aria-label="Rescue progress">
      {steps.map((s, i) => (
        <li key={s.label} className="relative flex flex-1 flex-col items-start" aria-current={s.state === "now" || s.state === "stop" ? "step" : undefined}>
          {i < steps.length - 1 && (
            <span aria-hidden className={"absolute top-[7px] left-4 right-0 h-0.5 " + (steps[i + 1].state === "done" ? "bg-rescue" : "bg-line")} />
          )}
          <span
            aria-hidden
            className={
              "relative z-10 grid size-4 place-items-center rounded-full border-2 " +
              {
                done: "border-rescue bg-rescue",
                now: "border-ink bg-white",
                stop: "border-marigold bg-marigold",
                todo: "border-line bg-white",
              }[s.state]
            }
          >
            {s.state === "done" && (
              <svg viewBox="0 0 12 12" className="size-2.5 fill-none stroke-white stroke-2">
                <path d="M2.5 6.2 5 8.5l4.5-5" />
              </svg>
            )}
          </span>
          <span className={"mt-1.5 pr-2 text-xs leading-tight " + (s.state === "todo" ? "text-muted" : "font-medium text-ink")}>
            {s.label}
            <span className="sr-only">{{ done: ", done", now: ", in progress", stop: ", stopped", todo: ", not yet" }[s.state]}</span>
          </span>
          {s.note && <span className="mt-0.5 text-xs font-semibold text-marigold-deep">{s.note}</span>}
        </li>
      ))}
    </ol>
  );
}

function ConversationPane({ detail, api, onBack, reload }: { detail: Detail; api: Api; onBack: () => void; reload: () => void }) {
  const [text, setText] = useState("");
  const [notice, setNotice] = useState("");
  const [view, setView] = useState<"chat" | "timeline">("chat");
  const [busy, setBusy] = useState(false);
  const end = useRef<HTMLDivElement>(null);
  useEffect(() => {
    end.current?.scrollIntoView();
  }, [detail.id, detail.messages.length, view]);
  useEffect(() => setNotice(""), [detail.id]);
  const optedOut = detail.status === "closed_opt_out";

  async function toggle() {
    setBusy(true);
    await api(`/api/console/conversations/${detail.id}/${detail.taken_over ? "handback" : "takeover"}`, { method: "POST" });
    setBusy(false);
    reload();
  }

  async function call() {
    setBusy(true);
    const r = await api(`/api/console/conversations/${detail.id}/call`, { method: "POST" });
    setBusy(false);
    setNotice(r.ok ? "Calling the customer. Their answers appear here." : ((await r.json().catch(() => ({}))).detail ?? "Call not placed."));
    reload();
  }

  async function send(e: FormEvent) {
    e.preventDefault();
    if (!text.trim()) return;
    setBusy(true);
    const r = await api(`/api/console/conversations/${detail.id}/messages`, { method: "POST", body: JSON.stringify({ text }) });
    setBusy(false);
    if (r.ok) {
      setText("");
      setNotice("");
      reload();
    } else setNotice((await r.json().catch(() => ({}))).detail ?? "Message not sent. Try again.");
  }

  return (
    <section className="flex min-h-0 flex-col bg-white">
      <div className="border-b border-line px-5 pt-3 pb-4">
        <button onClick={onBack} className="mb-2 text-sm font-medium text-ops md:hidden">
          All conversations
        </button>
        <div className="flex flex-wrap items-start gap-x-4 gap-y-2">
          <div className="mr-auto min-w-0">
            <div className="flex items-center gap-2.5">
              <h2 className="cond text-[28px] leading-none font-extrabold">{detail.awb}</h2>
              <LangMark code={detail.language} />
              <StatusPill r={detail} />
            </div>
            <p className="mt-1.5 text-sm text-muted">
              <span className="font-medium text-ink-2">{detail.brand ?? "Unknown brand"}</span>, {reason(detail.reason_code).toLowerCase()}
              {detail.courier_remark && <span className="italic">. Courier: "{detail.courier_remark}"</span>}
            </p>
          </div>
          {detail.status === "open" && !detail.taken_over && (
            <button
              onClick={call}
              disabled={busy}
              className="rounded-md border border-line px-3.5 py-2 text-sm font-semibold text-ink-2 hover:bg-canvas disabled:opacity-50"
            >
              Call customer
            </button>
          )}
          {!optedOut && (
            <button
              onClick={toggle}
              disabled={busy}
              className={
                "rounded-md px-3.5 py-2 text-sm font-semibold disabled:opacity-50 " +
                (detail.taken_over ? "border border-ops text-ops hover:bg-ops-soft" : "bg-ops text-white hover:bg-ops/90")
              }
            >
              {detail.taken_over ? "Hand back to agent" : "Take over"}
            </button>
          )}
        </div>
        <div className="mt-4">
          <RescueTrack detail={detail} />
        </div>
      </div>

      <div role="tablist" aria-label="View" className="flex gap-1 border-b border-line px-4 py-1.5 xl:hidden">
        {(["chat", "timeline"] as const).map((v) => (
          <button
            key={v}
            role="tab"
            aria-selected={view === v}
            onClick={() => setView(v)}
            className={"rounded-full px-3 py-1 text-sm " + (view === v ? "bg-ink text-white" : "text-ink-2 hover:bg-canvas")}
          >
            {v === "chat" ? "Conversation" : "Timeline"}
          </button>
        ))}
      </div>

      {view === "timeline" ? (
        <div className="flex min-h-0 flex-1 flex-col xl:hidden">
          <Timeline detail={detail} />
        </div>
      ) : null}

      <div className={"min-h-0 flex-1 flex-col " + (view === "timeline" ? "hidden xl:flex" : "flex")}>
        <div className="min-h-0 flex-1 space-y-3 overflow-y-auto bg-canvas/60 px-5 py-5">
          {detail.messages.length === 0 && <p className="text-center text-sm text-muted">No messages yet.</p>}
          {detail.messages.map((m) => {
            const mine = m.sender !== "customer";
            return (
              <div key={m.id} className={"flex " + (mine ? "justify-end" : "justify-start")}>
                <div className="max-w-[78%]">
                  <div className={"mb-1 text-xs text-muted " + (mine ? "text-right" : "")}>
                    {m.sender === "customer" ? "Customer" : m.sender === "ops" ? "Ops" : "Agent"}, {clock(m.at)}
                  </div>
                  <div
                    className={
                      "rounded-2xl px-3.5 py-2.5 font-script text-[15px] leading-relaxed whitespace-pre-wrap " +
                      (m.sender === "customer"
                        ? "rounded-tl-sm border border-line bg-white"
                        : m.sender === "ops"
                          ? "rounded-tr-sm bg-ops text-white"
                          : "rounded-tr-sm bg-ink text-white")
                    }
                  >
                    {m.text}
                  </div>
                </div>
              </div>
            );
          })}
          <div ref={end} />
        </div>

        {optedOut ? (
          <p className="border-t border-line bg-white px-5 py-3.5 text-sm text-muted">
            The customer sent STOP. Nothing more can be sent to this number.
          </p>
        ) : (
          <form onSubmit={send} className="border-t border-line bg-white p-3">
            {notice && <p className="mb-2 rounded-md bg-marigold-soft px-3 py-2 text-sm text-marigold-deep">{notice}</p>}
            {!detail.taken_over && <p className="mb-2 px-1 text-xs text-muted">Sending a reply takes this conversation over from the agent.</p>}
            <div className="flex gap-2">
              <label className="sr-only" htmlFor="ops-msg">
                Reply to the customer
              </label>
              <input
                id="ops-msg"
                value={text}
                onChange={(e) => setText(e.target.value)}
                placeholder="Reply to the customer"
                autoComplete="off"
                className="min-w-0 flex-1 rounded-md border border-line px-3 py-2.5 font-script"
              />
              <button disabled={busy || !text.trim()} className="rounded-md bg-ink px-5 font-semibold text-white hover:bg-ink-2 disabled:opacity-40">
                Send
              </button>
            </div>
          </form>
        )}
      </div>
    </section>
  );
}

const QUIET = new Set(["message_in", "message_out", "llm_call"]);
const TONE_DOT: Record<string, string> = { good: "bg-rescue", warn: "bg-marigold", ops: "bg-ops", "": "bg-ink-2/30" };
const TONE_TEXT: Record<string, string> = { good: "text-rescue", warn: "text-marigold-deep", ops: "text-ops", "": "text-ink" };

function Timeline({ detail }: { detail: Detail }) {
  const [all, setAll] = useState(false);
  const events = all ? detail.timeline : detail.timeline.filter((e) => !QUIET.has(e.type));
  const hidden = detail.timeline.length - events.length;
  return (
    <>
      <ol className="min-h-0 flex-1 overflow-y-auto px-4 py-4">
        {events.map((e, i) => {
          const { tenant_fp: _t, awb: _a, conversation_id: _c, ...data } = e.data as Record<string, unknown>;
          const [title, sub, tone] = event(e.type, data);
          return (
            <li key={e.id} className="relative pb-4 pl-6">
              {i < events.length - 1 && <span aria-hidden className="absolute top-3 bottom-0 left-[5px] w-px bg-line" />}
              <span aria-hidden className={"absolute top-1.5 left-0 size-[11px] rounded-full ring-2 ring-white " + TONE_DOT[tone]} />
              <div className="flex items-baseline justify-between gap-3">
                <span className={"text-sm font-medium " + TONE_TEXT[tone]}>{title}</span>
                <time className="num shrink-0 text-xs text-muted">{clock(e.at, true)}</time>
              </div>
              {sub && <p className="mt-0.5 text-sm break-words text-muted">{sub}</p>}
              {e.conversation_id && e.conversation_id !== detail.id && <p className="mt-0.5 text-xs text-muted">From an earlier conversation on this shipment</p>}
              {all && Object.keys(data).length > 0 && (
                <details className="mt-1 text-xs text-muted">
                  <summary className="cursor-pointer select-none hover:text-ink">Raw data</summary>
                  <pre className="mt-1 overflow-x-auto rounded-sm bg-canvas p-2 whitespace-pre-wrap">{JSON.stringify(data, null, 2)}</pre>
                </details>
              )}
            </li>
          );
        })}
      </ol>
      <div className="border-t border-line px-4 py-2.5">
        <button onClick={() => setAll(!all)} className="text-sm font-medium text-ops">
          {all ? "Show key events only" : `Show every event and raw data${hidden ? ` (${hidden} more)` : ""}`}
        </button>
      </div>
    </>
  );
}

function TokenGate({ onSave, failed }: { onSave: (t: string) => void; failed: boolean }) {
  const [t, setT] = useState("");
  return (
    <main className="grid min-h-dvh place-items-center bg-ink px-5">
      <div className="w-full max-w-sm">
        <p className="cond text-4xl font-extrabold text-white">Rescue desk</p>
        <p className="mt-2 text-white/65">Failed COD deliveries, the customer chats that fix them, and what was written back to the TMS.</p>
        <form
          className="mt-8 rounded-lg bg-white p-5"
          onSubmit={(e) => {
            e.preventDefault();
            if (t.trim()) onSave(t.trim());
          }}
        >
          <label className="block text-sm font-medium" htmlFor="token">
            Desk access token
          </label>
          <input
            id="token"
            type="password"
            value={t}
            onChange={(e) => setT(e.target.value)}
            className="mt-1.5 block w-full rounded-md border border-line px-3 py-2.5"
            autoFocus
            autoComplete="current-password"
          />
          {failed && (
            <p className="mt-3 rounded-md bg-marigold-soft px-3 py-2 text-sm text-marigold-deep">
              That token wasn't accepted. Check it, or ask whoever runs the server to set CONSOLE_TOKEN.
            </p>
          )}
          <button className="mt-4 w-full rounded-md bg-ink py-2.5 font-semibold text-white hover:bg-ink-2">Open the desk</button>
        </form>
      </div>
    </main>
  );
}
