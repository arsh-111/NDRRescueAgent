// Plain-language names for the codes the API returns. One place, so the list, the header and the
// timeline always call a thing by the same name.

export const STATUS: Record<string, string> = {
  open: "Talking",
  needs_human: "Needs a person",
  resolved: "Resolved",
  closed_opt_out: "Opted out",
  closed_abuse: "Closed, abusive",
};

export const REASON: Record<string, string> = {
  CUSTOMER_NOT_REACHABLE: "Customer not reachable",
  FUTURE_DELIVERY_REQUESTED: "Asked for a later day",
  ADDRESS_ISSUE: "Address problem",
  COD_NOT_READY: "Cash not ready",
  CUSTOMER_REFUSED: "Refused at door",
};

export const OUTCOME: Record<string, string> = {
  reschedule: "Re-attempt booked",
  address_update: "Address corrected",
  prepaid_switch: "Switched to prepaid",
  rto: "Returning to brand",
  opt_out: "Opted out",
};

export const LANG: Record<string, { name: string; mark: string }> = {
  en: { name: "English", mark: "En" },
  hinglish: { name: "Hinglish", mark: "Hi-En" },
  hi: { name: "Hindi", mark: "हि" },
  ta: { name: "Tamil", mark: "த" },
};

export function reason(code: string | null | undefined) {
  if (!code) return "Unknown reason";
  return REASON[code] ?? code.toLowerCase().replaceAll("_", " ");
}

export function outcome(code: string | null | undefined) {
  return code ? (OUTCOME[code] ?? code.replaceAll("_", " ")) : "";
}

export function ago(at: string) {
  const s = (Date.now() - new Date(at).getTime()) / 1000;
  if (s < 60) return "just now";
  if (s < 3600) return `${Math.floor(s / 60)} min`;
  if (s < 86400) return `${Math.floor(s / 3600)} h`;
  return new Date(at).toLocaleDateString([], { day: "numeric", month: "short" });
}

export function clock(at: string, seconds = false) {
  return new Date(at).toLocaleTimeString([], { hour: "2-digit", minute: "2-digit", ...(seconds ? { second: "2-digit" } : {}) });
}

export function duration(min: number | null | undefined) {
  if (min == null) return "–";
  if (min < 120) return `${Math.round(min)} min`;
  if (min < 48 * 60) return `${(min / 60).toFixed(1)} h`;
  return `${(min / 1440).toFixed(1)} d`;
}

type Data = Record<string, unknown>;
const s = (v: unknown) => (v == null ? "" : String(v));

function day(iso: unknown) {
  const d = new Date(`${s(iso)}T00:00:00`);
  return isNaN(d.getTime()) ? s(iso) : d.toLocaleDateString("en-IN", { weekday: "short", day: "numeric", month: "short" });
}

function proposal(d: Data) {
  switch (d.kind) {
    case "reschedule":
      return `Re-attempt on ${day(d.date)}, ${s(d.slot)}`;
    case "address":
      return `New address ${s(d.line1)}, near ${s(d.landmark)}, ${s(d.pincode)}`;
    case "prepaid":
      return "Switch to prepaid";
    case "rto":
      return "Return to brand";
    default:
      return "";
  }
}

// [title, one-line detail, tone]
export function event(type: string, d: Data): [string, string, "good" | "warn" | "ops" | ""] {
  switch (type) {
    case "ndr_received":
      return ["Failed delivery received", reason(s(d.reason_code) || null), ""];
    case "conversation_started":
      return ["Conversation started", "", ""];
    case "message_out":
      return ["Message sent", "", ""];
    case "message_in":
      return ["Customer replied", "", ""];
    case "language_detected":
      return ["Language detected", LANG[s(d.language)]?.name ?? s(d.language), ""];
    case "reminder_sent":
      return ["Reminder sent", "No reply after the first message", ""];
    case "outcome_proposed":
      return ["Read back to customer", proposal(d), ""];
    case "outcome_confirmed":
      return ["Customer confirmed", proposal(d), "good"];
    case "outcome_change_requested":
      return ["Customer changed their mind", "", "warn"];
    case "writeback_attempted":
      return ["Writing to TMS", `${outcome(s(d.action)) || s(d.action)}, attempt ${s(d.attempt)}`, ""];
    case "writeback_verified":
      return ["Saved in TMS", "Checked against the shipment after writing", "good"];
    case "writeback_skipped_already_applied":
      return ["Already in TMS", "Nothing written twice", "good"];
    case "writeback_failed":
      return ["TMS update failed", s(d.reason).replaceAll("_", " "), "warn"];
    case "handoff_requested":
      return ["Handed to the desk", s(d.reason).replaceAll("_", " "), "warn"];
    case "takeover_started":
      return ["Ops took over", "The agent stopped replying", "ops"];
    case "takeover_ended":
      return ["Handed back to the agent", "", "ops"];
    case "opt_out":
      return ["Customer opted out", "No more messages to this number", "warn"];
    case "opt_out_blocked":
      return ["Not started", "This number had opted out", "warn"];
    case "closed_abuse":
      return ["Closed after abusive message", "Ops contact was offered", "warn"];
    case "promise_ask_declined":
      return ["Asked for a refund or discount", "Declined, brand support offered", ""];
    case "promise_blocked":
      return ["Outgoing message blocked", "It would have promised money", "warn"];
    case "voice_call_placed":
      return ["Calling the customer", "Phone call placed", "ops"];
    case "voice_call_answered":
      return ["Customer picked up", "Answers go through the same agent", "good"];
    case "voice_call_ended":
      return ["Call ended", `${s(d.call_status).replaceAll("-", " ")}${d.duration_s ? `, ${s(d.duration_s)}s` : ""}`, ""];
    case "voice_call_failed":
      return ["Call not placed", s(d.error), "warn"];
    case "llm_call":
      return ["Language model used", `${s(d.provider)}, ${s(d.input_tokens)} + ${s(d.output_tokens)} tokens`, ""];
    default:
      return [type.replaceAll("_", " ").replace(/^./, (c) => c.toUpperCase()), "", ""];
  }
}
