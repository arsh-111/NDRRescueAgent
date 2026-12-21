import { useEffect, useRef, useState, type FormEvent } from "react";

type Msg = { id: number; from: "customer" | "dellivery"; text: string; at: string };

const PLACEHOLDER: Record<string, string> = {
  en: "Type a message",
  hi: "संदेश लिखें",
  ta: "செய்தியை எழுதுங்கள்",
  hinglish: "Message likhein",
};

function time(at: string) {
  return new Date(at).toLocaleTimeString([], { hour: "2-digit", minute: "2-digit" });
}

export default function Chat({ conversationId }: { conversationId: string }) {
  const [msgs, setMsgs] = useState<Msg[]>([]);
  const [brand, setBrand] = useState<string>("");
  const [lang, setLang] = useState("en");
  const [text, setText] = useState("");
  const [error, setError] = useState("");
  const [sending, setSending] = useState(false);
  const end = useRef<HTMLDivElement>(null);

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
      .catch(() => setError("This chat link is not valid. Check the link in your delivery message."));
    return () => es?.close();
  }, [conversationId]);

  useEffect(() => {
    end.current?.scrollIntoView({ behavior: "smooth" });
  }, [msgs.length]);

  async function send(e: FormEvent) {
    e.preventDefault();
    const t = text.trim();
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
      setError("Message not sent. Check your connection and send it again.");
    } else setError("");
    setSending(false);
  }

  return (
    <div className="mx-auto flex h-dvh max-w-lg flex-col bg-white shadow-sm">
      <header className="flex items-center gap-3 bg-ink px-4 py-3 text-white">
        <div aria-hidden className="grid size-9 place-items-center rounded-full bg-ops font-semibold">
          D
        </div>
        <div>
          <div className="font-semibold">Dellivery</div>
          <div className="text-xs text-white/70">{brand ? `Your ${brand} order` : "Your delivery"}</div>
        </div>
      </header>

      <main className="flex-1 space-y-2 overflow-y-auto bg-paper px-3 py-4" aria-live="polite">
        {msgs.map((m) => (
          <div key={m.id} className={m.from === "customer" ? "flex justify-end" : "flex justify-start"}>
            <div
              className={
                "max-w-[80%] whitespace-pre-wrap rounded-2xl px-3 py-2 text-[15px] leading-relaxed " +
                (m.from === "customer" ? "rounded-br-sm bg-ops text-white" : "rounded-bl-sm bg-white text-ink")
              }
            >
              {m.text}
              <div className={"mt-1 text-right text-[11px] " + (m.from === "customer" ? "text-white/70" : "text-muted")}>
                {time(m.at)}
              </div>
            </div>
          </div>
        ))}
        <div ref={end} />
      </main>

      {error && <p className="bg-marigold-soft px-4 py-2 text-sm">{error}</p>}
      <form onSubmit={send} className="flex gap-2 border-t border-line bg-white p-3">
        <label className="sr-only" htmlFor="msg">
          Message
        </label>
        <input
          id="msg"
          value={text}
          onChange={(e) => setText(e.target.value)}
          placeholder={PLACEHOLDER[lang] ?? PLACEHOLDER.en}
          className="flex-1 rounded-full border border-line px-4 py-2"
          autoComplete="off"
        />
        <button disabled={sending || !text.trim()} className="rounded-full bg-ink px-5 font-medium text-white disabled:opacity-40">
          Send
        </button>
      </form>
    </div>
  );
}
