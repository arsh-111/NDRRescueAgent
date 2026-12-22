import { useEffect, useRef, useState, type FormEvent } from "react";

type Msg = { id: number; from: "customer" | "dellivery"; text: string; at: string };

// Everything the customer reads is in their language; the server tells us which one.
const COPY: Record<string, { placeholder: string; today: string; sub: (b: string) => string; failed: string; bad: string; send: string }> = {
  en: {
    placeholder: "Type a message",
    today: "Today",
    sub: (b) => (b ? `About your ${b} order` : "About your delivery"),
    failed: "Not sent. Check your connection and tap send again.",
    bad: "This chat link doesn't work. Open the link from your delivery message again.",
    send: "Send",
  },
  hinglish: {
    placeholder: "Message likhiye",
    today: "Aaj",
    sub: (b) => (b ? `Aapke ${b} order ke baare mein` : "Aapki delivery ke baare mein"),
    failed: "Message nahi gaya. Internet check karke dobara bhejiye.",
    bad: "Yeh chat link kaam nahi kar raha. Delivery message wala link dobara kholiye.",
    send: "Bhejein",
  },
  hi: {
    placeholder: "संदेश लिखें",
    today: "आज",
    sub: (b) => (b ? `आपके ${b} ऑर्डर के बारे में` : "आपकी डिलीवरी के बारे में"),
    failed: "संदेश नहीं गया। इंटरनेट देखकर फिर से भेजें।",
    bad: "यह चैट लिंक काम नहीं कर रहा। डिलीवरी संदेश वाला लिंक फिर से खोलें।",
    send: "भेजें",
  },
  ta: {
    placeholder: "செய்தியை எழுதுங்கள்",
    today: "இன்று",
    sub: (b) => (b ? `உங்கள் ${b} ஆர்டர் பற்றி` : "உங்கள் டெலிவரி பற்றி"),
    failed: "அனுப்பப்படவில்லை. இணையத்தைச் சரிபார்த்து மீண்டும் அனுப்புங்கள்.",
    bad: "இந்த சாட் இணைப்பு வேலை செய்யவில்லை. டெலிவரி செய்தியில் உள்ள இணைப்பை மீண்டும் திறக்கவும்.",
    send: "அனுப்பு",
  },
};

function time(at: string) {
  return new Date(at).toLocaleTimeString([], { hour: "2-digit", minute: "2-digit" });
}

function dayLabel(at: string, today: string) {
  const d = new Date(at);
  return d.toDateString() === new Date().toDateString() ? today : d.toLocaleDateString([], { day: "numeric", month: "long" });
}

// The agent ends yes/no questions with "(yes/no)", "(haan/nahi)", "(हाँ/नहीं)" or "(ஆம்/இல்லை)": offer those as taps.
function quickReplies(text: string): string[] {
  const m = text.match(/\(([^()/]{1,12})\/([^()/]{1,12})\)\s*$/);
  return m ? [m[1].trim(), m[2].trim()] : [];
}

export default function Chat({ conversationId }: { conversationId: string }) {
  const [msgs, setMsgs] = useState<Msg[]>([]);
  const [brand, setBrand] = useState("");
  const [lang, setLang] = useState("en");
  const [text, setText] = useState("");
  const [error, setError] = useState("");
  const [broken, setBroken] = useState(false);
  const [sending, setSending] = useState(false);
  const end = useRef<HTMLDivElement>(null);
  const input = useRef<HTMLInputElement>(null);
  const c = COPY[lang] ?? COPY.en;

  useEffect(() => {
    let es: EventSource | undefined;
    fetch(`/api/chat/${conversationId}`)
      .then((r) => (r.ok ? r.json() : Promise.reject(r.status)))
      .then((d) => {
        setMsgs(d.messages);
        setBrand(d.brand ?? "");
        setLang(d.language ?? "en");
        const last = d.messages.length ? d.messages[d.messages.length - 1].id : 0;
        // Every new message (ours, the agent's, ops, the reminder) arrives here, so the POST reply is not used.
        es = new EventSource(`/api/chat/${conversationId}/stream?after=${last}`);
        es.onmessage = (e) => {
          const m: Msg = JSON.parse(e.data);
          setMsgs((prev) => (prev.some((p) => p.id === m.id) ? prev : [...prev, m]));
        };
      })
      .catch(() => setBroken(true));
    return () => es?.close();
  }, [conversationId]);

  useEffect(() => {
    end.current?.scrollIntoView({ behavior: "smooth", block: "end" });
  }, [msgs.length, sending]);

  async function deliver(t: string) {
    if (!t || sending) return;
    setSending(true);
    setText("");
    const r = await fetch(`/api/chat/${conversationId}/messages`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ text: t }),
    }).catch(() => null);
    if (!r?.ok) {
      setText(t);
      setError(c.failed);
    } else setError("");
    setSending(false);
    input.current?.focus();
  }

  function send(e: FormEvent) {
    e.preventDefault();
    deliver(text.trim());
  }

  const last = msgs[msgs.length - 1];
  const chips = !sending && last?.from === "dellivery" ? quickReplies(last.text) : [];
  const initial = (brand || "D").charAt(0).toUpperCase();

  return (
    <div className="flex h-dvh justify-center bg-ink sm:py-6">
      <div className="flex w-full max-w-md flex-col overflow-hidden bg-[#f4f6f9] sm:rounded-2xl sm:shadow-[0_30px_80px_-30px_rgb(0_0_0/0.6)]">
        <header className="flex items-center gap-3 bg-ink px-4 pt-[max(0.75rem,env(safe-area-inset-top))] pb-3 text-white">
          <div aria-hidden className="grid size-10 place-items-center rounded-full bg-marigold text-lg font-extrabold text-ink">
            {initial}
          </div>
          <div className="min-w-0">
            <div className="truncate font-semibold">{brand ? `${brand} delivery` : "Dellivery"}</div>
            <div className="truncate font-script text-sm text-white/65">{c.sub(brand)}</div>
          </div>
        </header>

        <main className="flex-1 overflow-y-auto px-3 py-4" aria-live="polite" aria-busy={sending}>
          {broken && <p className="mx-auto mt-10 max-w-xs text-center font-script text-sm text-muted">{c.bad}</p>}
          {msgs.map((m, i) => {
            const mine = m.from === "customer";
            const newDay = i === 0 || dayLabel(msgs[i - 1].at, c.today) !== dayLabel(m.at, c.today);
            const grouped = i > 0 && msgs[i - 1].from === m.from && !newDay;
            return (
              <div key={m.id}>
                {newDay && (
                  <div className="my-3 flex justify-center">
                    <span className="rounded-full bg-white px-3 py-0.5 font-script text-xs text-muted shadow-sm">{dayLabel(m.at, c.today)}</span>
                  </div>
                )}
                <div className={"flex " + (mine ? "justify-end" : "justify-start") + (grouped ? " mt-1" : " mt-3")}>
                  <div
                    className={
                      "max-w-[82%] rounded-2xl px-3.5 pt-2 pb-1.5 font-script text-[15.5px] leading-relaxed whitespace-pre-wrap shadow-sm " +
                      (mine ? "bg-ink text-white " + (grouped ? "" : "rounded-tr-sm") : "bg-white text-ink " + (grouped ? "" : "rounded-tl-sm"))
                    }
                  >
                    {m.text}
                    <div className={"mt-0.5 text-right text-[11px] " + (mine ? "text-white/60" : "text-muted")}>{time(m.at)}</div>
                  </div>
                </div>
              </div>
            );
          })}
          {sending && (
            <div className="mt-3 flex justify-start">
              <div className="typing rounded-2xl rounded-tl-sm bg-white px-4 py-3 shadow-sm" role="status" aria-label="Replying">
                <span />
                <span />
                <span />
              </div>
            </div>
          )}
          <div ref={end} />
        </main>

        {chips.length > 0 && (
          <div className="flex justify-end gap-2 px-3 pb-2">
            {chips.map((q) => (
              <button
                key={q}
                onClick={() => deliver(q)}
                className="rounded-full border border-ink/20 bg-white px-4 py-1.5 font-script text-[15px] font-medium text-ink shadow-sm hover:border-ink"
              >
                {q}
              </button>
            ))}
          </div>
        )}

        {error && <p className="bg-marigold-soft px-4 py-2 font-script text-sm text-marigold-deep">{error}</p>}
        <form onSubmit={send} className="flex gap-2 bg-white px-3 pt-3 pb-[max(0.75rem,env(safe-area-inset-bottom))]">
          <label className="sr-only" htmlFor="msg">
            {c.placeholder}
          </label>
          <input
            id="msg"
            ref={input}
            value={text}
            onChange={(e) => setText(e.target.value)}
            placeholder={c.placeholder}
            disabled={broken}
            className="min-w-0 flex-1 rounded-full border border-line bg-[#f4f6f9] px-4 py-2.5 font-script text-[15.5px] focus:bg-white"
            autoComplete="off"
          />
          <button
            disabled={sending || !text.trim()}
            aria-label={c.send}
            className="grid size-11 shrink-0 place-items-center rounded-full bg-marigold text-ink disabled:opacity-40"
          >
            <svg aria-hidden viewBox="0 0 24 24" className="size-5 fill-current">
              <path d="M3.4 20.4 21 12 3.4 3.6 3.4 10l12.6 2-12.6 2z" />
            </svg>
          </button>
        </form>
      </div>
    </div>
  );
}
