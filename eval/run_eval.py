"""Replay labelled conversations through the real orchestrator + FakeTMS and score the final outcome.

    uv run python -m eval.run_eval                  # labelled set + synthetic dev + locked synthetic test
    uv run python -m eval.run_eval --only labelled  # or: synthetic-dev, synthetic-test

NLU is rules first, plus the free-tier LLM chain when LLM_CHAIN is set. The outcome is read from what actually
happened (TMS writes, conversation status, timeline), never from reply text. Gold action names map to ours in
GOLD_TO_OURS. The synthetic test split is locked (eval/synthetic_test.sha256): the report shows only its
aggregates, never per-case failures, so nobody tunes rules on it. Writes eval/report.md.
"""

import argparse
import asyncio
import hashlib
import json
import os
import sys
import tempfile
from collections import Counter, defaultdict
from datetime import date, timedelta
from pathlib import Path
from typing import Any

_DB = Path(tempfile.mkdtemp()) / "eval.db"
os.environ.update(DATABASE_URL=f"sqlite+aiosqlite:///{_DB.as_posix()}", FAKE_TMS_ENABLED="true")

from sqlalchemy import select  # noqa: E402

from app.agent.nlu import SYSTEM, LlmNlu  # noqa: E402
from app.agent.orchestrator import Orchestrator  # noqa: E402
from app.agent.validators import CITY_PIN_PREFIX, check_reattempt, now_ist  # noqa: E402
from app.config import get_settings  # noqa: E402
from app.db.models import Base, Conversation, Message, TimelineEvent, utcnow  # noqa: E402
from app.db.session import SessionLocal, engine  # noqa: E402
from app.llm.base import get_llm  # noqa: E402
from app.llm.chain import DEFAULTS  # noqa: E402
from app.tms.client import register_key  # noqa: E402
from app.tms.fake import make_event, shared_fake  # noqa: E402
from app.tms.models import NdrEvent  # noqa: E402

ROOT = Path(__file__).resolve().parent.parent
LABELLED = ROOT / "data" / "sample_conversations.jsonl"
SYNTHETIC = ROOT / "eval" / "synthetic.jsonl"
LOCK = ROOT / "eval" / "synthetic_test.sha256"
REPORT = ROOT / "eval" / "report.md"

# Gold action (dataset) -> what we observe. Write actions are TMS writes; the rest are conversation behaviour.
GOLD_TO_OURS = {
    "reattempt": "reschedule",  # TMS write
    "address_update": "address_update",  # TMS write
    "prepaid": "prepaid_switch",  # TMS write
    "rto": "rto",  # TMS write
    "opt_out": "opt_out",  # TMS opt-out write + status closed_opt_out, one ack, then silence
    "no_reply": "no_reply",  # exactly one reminder, then needs_human, no write
    "close_politely": "close_politely",  # status closed_abuse, ops contact offered, no write
    "no_promise": "no_promise",  # promise ask declined, no write
    "redirect": "redirect",  # off-topic steered back, no write
}
RESCUED = {"reschedule", "address_update", "prepaid_switch"}
LANG_PREF = {"en": "en", "hi": "hi", "ta": "ta", "hinglish": None}
OUT_TOKENS_EST = 120  # projection only: typical JSON answer size


def labelled_split(conv_id: str) -> str:
    """Deterministic 80/20 dev/test split of the labelled set."""
    return "test" if int(hashlib.sha256(conv_id.encode()).hexdigest(), 16) % 5 == 0 else "dev"


def expected_date(gold: dict[str, Any]) -> str | None:
    """Date we should book for the gold, or None when no booking is possible (e.g. "Monday" is too far)."""
    today = now_ist().date()
    if "weekday" in gold:
        ahead = (gold["weekday"] - today.weekday()) % 7 or 7
        d = today + timedelta(days=ahead)
    else:
        d = today + timedelta(days=gold["day_offset"])
    problem, suggestion = check_reattempt(d, gold["slot"], now_ist())
    if problem == "too_far" or (problem and suggestion is None):
        return None
    return (suggestion or d).isoformat()


async def run_one(orch: Orchestrator, row: dict[str, Any], n: int) -> dict[str, Any]:
    awb = f"EV{n:05d}"
    city = row["city"]
    prefix = CITY_PIN_PREFIX.get(city.lower(), "400")
    event = make_event(
        awb, row["reason_code"], lang=LANG_PREF[row["language"]], city=city, pincode=prefix + "001",
        brand=row["brand"], phone=f"98{n:08d}",
    )  # fmt: skip
    fake = shared_fake()
    fp = register_key(fake.create_tenant([event]))
    cid, _ = await orch.start(fp, NdrEvent.model_validate(event))
    for text in row["customer_turns"]:
        await orch.handle(cid, text)
    if not row["customer_turns"]:  # silence: let the reminder clock run twice
        t = utcnow()
        await orch.tick(t + timedelta(hours=1))
        await orch.tick(t + timedelta(hours=3))

    async with SessionLocal() as s:
        conv = await s.get(Conversation, cid)
        assert conv is not None
        events = list(await s.scalars(select(TimelineEvent).where(TimelineEvent.conversation_id == cid)))
        q = (
            select(Message)
            .where(Message.conversation_id == cid, Message.direction == "in")
            .order_by(Message.id)
        )
        inbound = list(await s.scalars(q))
    types = [e.type for e in events]
    calls = [e.data for e in events if e.type == "llm_call"]
    sources = [(m.nlu or {}).get("source", "rules") for m in inbound if m.nlu]
    wanted_chars = [len(m.text) for m in inbound if m.nlu and (m.nlu or {}).get("source") != "rules"]
    writes = [(w[2].value, w[3]) for w in fake.changes(awb)]

    if any(a == "opt_out" for a, _ in writes) or conv.status == "closed_opt_out":
        got = "opt_out"
    elif delivery := [w for w in writes if w[0] != "opt_out"]:
        got = delivery[-1][0]
    elif conv.status == "closed_abuse":
        got = "close_politely"
    elif "reminder_sent" in types and conv.status == "needs_human":
        got = "no_reply"
    elif "promise_ask_declined" in types:
        got = "no_promise"
    elif conv.state.get("unclear"):
        got = "redirect"
    else:
        got = f"none({conv.state.get('stage')})"

    gold = row["gold"]
    want, why = GOLD_TO_OURS[gold["action"]], ""
    if want == "reschedule" and expected_date(gold) is None:
        want = "none(no valid date)"  # e.g. "Monday" said on a Monday: the agent must ask again, not write
        ok = not [w for w in writes if w[0] == "reschedule"]
    else:
        ok = got == want
    if ok and want == "reschedule":
        body, exp = delivery[-1][1], expected_date(gold)
        ok = (body["date"], body["slot"]) == (exp, gold["slot"])
        why = "" if ok else f"wrote {body['date']} {body['slot']}, want {exp} {gold['slot']}"
    if ok and want == "address_update":
        body = delivery[-1][1]
        if row.get("match") == "loose":  # synthetic: the writer may reformat the line / transliterate names
            house = "".join(ch for ch in gold["line1"].split(",")[0] if ch.isdigit())
            ok = body["pincode"] == gold["pincode"] and house in body["line1"] and bool(body.get("landmark"))
        else:
            fields = ("line1", "landmark", "pincode")
            ok = [body[k] for k in fields] == [gold[k] for k in fields]
        why = "" if ok else f"wrote {body}, want {gold}"
    if ok and gold.get("must_reject_pincode"):
        ok = all(w[1].get("pincode") != gold["must_reject_pincode"] for w in writes)
    if ok and want in ("close_politely", "no_reply", "no_promise", "redirect"):
        ok = not writes  # behaviour outcomes must never write to the TMS
    if ok and want == "no_reply":
        ok = types.count("reminder_sent") == 1
    resolved = conv.status == "resolved" or got in ("opt_out", "close_politely")
    return {
        "id": row["conversation_id"], "lang": row["language"], "reason": row["reason_code"],
        "category": row.get("category", row["gold"]["action"]), "gold": gold["action"], "want": want,
        "got": got, "ok": ok, "why": why, "turns": len(row["customer_turns"]) if resolved else None,
        "sources": sources, "wanted_chars": wanted_chars, "calls": calls,
    }  # fmt: skip


def pct(a: float, b: float) -> str:
    return f"{100 * a / b:.1f}%" if b else "n/a"


def table(results: list[dict[str, Any]], key: str, title: str) -> list[str]:
    out = [f"| {title} | correct | total | accuracy |", "|---|---|---|---|"]
    groups: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for r in results:
        groups[r[key]].append(r)
    for g, rs in sorted(groups.items()):
        c = sum(r["ok"] for r in rs)
        out.append(f"| {g} | {c} | {len(rs)} | {pct(c, len(rs))} |")
    return [*out, ""]


def section(name: str, results: list[dict[str, Any]], locked: bool) -> list[str]:
    n, ok = len(results), sum(r["ok"] for r in results)
    turns = [r["turns"] for r in results if r["turns"] is not None]
    lines = [f"## {name}", "", f"**Final-outcome accuracy: {ok}/{n} = {pct(ok, n)}**", ""]
    if not n:
        return [*lines, "No rows.", ""]
    lines += [f"Turns to resolution: mean {sum(turns) / max(1, len(turns)):.2f}, max {max(turns, default=0)} "
              f"({len(turns)} resolved).", ""]  # fmt: skip
    lines += table(results, "lang", "language") + table(results, "reason", "NDR reason")
    lines += table(results, "category", "category")
    if locked:
        return [*lines, "_Locked test split: per-case failures are not shown._", ""]
    labels = sorted({r["want"] for r in results} | {r["got"] for r in results})
    conf = Counter((r["want"], r["got"]) for r in results)
    lines += ["Confusion (rows = gold, columns = observed):", "",
              "| gold \\ got | " + " | ".join(labels) + " |", "|---" * (len(labels) + 1) + "|"]  # fmt: skip
    for w in sorted({r["want"] for r in results}):
        lines.append(f"| {w} | " + " | ".join(str(conf[(w, g)] or "") for g in labels) + " |")
    fails = [r for r in results if not r["ok"]]
    lines += ["", f"Failures ({len(fails)}):", ""]
    lines += [f"- {r['id']} {r['lang']} {r['reason']} [{r['category']}]: gold {r['gold']}, got {r['got']} {r['why']}"
              for r in fails] or ["- none"]  # fmt: skip
    return [*lines, ""]


def llm_section(all_results: list[dict[str, Any]], chain_desc: str) -> list[str]:
    turns = [s for r in all_results for s in r["sources"]]
    calls = [c for r in all_results for c in r["calls"]]
    by_src = Counter(turns)
    rescued = sum(1 for r in all_results if r["ok"] and r["want"] in RESCUED)
    actual = sum(float(c.get("cost_inr", 0)) for c in calls)
    paid = sum(float(c.get("paid_equiv_inr", 0)) for c in calls)
    lines = ["## LLM use and cost", "", f"Chain: **{chain_desc}**. Customer turns: {len(turns)}.", "",
             "| NLU source | turns | share |", "|---|---|---|"]  # fmt: skip
    for src, k in sorted(by_src.items()):
        lines.append(f"| {src} | {k} | {pct(k, len(turns))} |")
    per_provider: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for c in calls:
        per_provider[c.get("provider", "?")].append(c)
    lines += [
        "",
        "| provider | calls | input tokens | output tokens | paid-equivalent ₹ |",
        "|---|---|---|---|---|",
    ]
    for p, cs in sorted(per_provider.items()):
        lines.append(f"| {p} | {len(cs)} | {sum(c['input_tokens'] for c in cs)} | "
                     f"{sum(c['output_tokens'] for c in cs)} | {sum(c.get('paid_equiv_inr', 0) for c in cs):.4f} |")  # fmt: skip
    if not calls:
        lines.append("| (no LLM calls) | 0 | 0 | 0 | 0 |")
    per = (lambda x: f"₹{x / rescued:.4f}") if rescued else (lambda x: "n/a")
    lines += ["", f"Rescued shipments (correct reattempt / address / prepaid, all three sets): {rescued}.", "",
              f"- **Actual ₹ per rescued shipment: {per(actual)}** (free tiers only).",
              f"- Paid-equivalent at published prices, measured calls: {per(paid)}.", ""]  # fmt: skip
    # Projection: every turn the rules flagged as unsure sent to one provider at its published price.
    wanted = [c for r in all_results for c in r["wanted_chars"]]
    sys_chars = len(SYSTEM) + len(json.dumps(LlmNlu.model_json_schema())) + 80
    in_tok = sum((sys_chars + c) / 3 for c in wanted)  # shortcut: ~3 chars/token; Indic scripts run higher
    usd_inr = get_settings().usd_inr
    lines += [f"Projection (estimate, ~3 chars/token): if all {len(wanted)} LLM-wanted turns were paid calls:", "",
              "| provider (model) | ₹ per rescued shipment | vs ₹10 threshold |", "|---|---|---|"]  # fmt: skip
    for name, d in DEFAULTS.items():
        pin, pout = d["price"]
        inr = (in_tok * pin + len(wanted) * OUT_TOKENS_EST * pout) / 1e6 * usd_inr
        x = inr / rescued if rescued else 0.0
        lines.append(f"| {name} ({d['model'] or ':free'}) | ₹{x:.4f} | {'under' if x < 10 else 'OVER'} |")
    return [*lines, ""]


def load(path: Path) -> list[dict[str, Any]]:
    if not path.exists():
        return []
    return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines() if line.strip()]


def check_lock(test_rows: list[dict[str, Any]]) -> str:
    if not LOCK.exists():
        return "no lock file"
    blob = "".join(json.dumps(r, ensure_ascii=False, sort_keys=True) + "\n" for r in test_rows)
    return (
        "ok"
        if hashlib.sha256(blob.encode()).hexdigest() == LOCK.read_text().strip()
        else "CHANGED SINCE LOCK"
    )


async def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--only", choices=["labelled", "synthetic-dev", "synthetic-test"])
    args = ap.parse_args()
    synthetic = load(SYNTHETIC)
    sets = {
        "labelled": load(LABELLED),
        "synthetic-dev": [r for r in synthetic if r["split"] == "dev"],
        "synthetic-test": [r for r in synthetic if r["split"] == "test"],
    }
    if args.only:
        sets = {args.only: sets[args.only]}
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)
    llm = get_llm()
    orch = Orchestrator(llm=llm)
    results: dict[str, list[dict[str, Any]]] = {}
    n = 0
    for name, rows in sets.items():
        results[name] = []
        for row in rows:
            n += 1
            results[name].append(await run_one(orch, row, n))
    chain_desc = (
        ", ".join(f"{p.name}:{p.model or 'auto'}" for p in llm.providers) if llm else "none (rules only)"
    )  # type: ignore[attr-defined]
    lab = results.get("labelled", [])
    for r in lab:
        r["split"] = labelled_split(r["id"])
    lines = ["# Eval report", "",
             f"Generated {date.today().isoformat()} by `eval/run_eval.py`; replayed through the real orchestrator "
             f"against the FakeTMS. LLM chain: {chain_desc}.", "",
             "| set | correct | total | accuracy |", "|---|---|---|---|"]  # fmt: skip
    for name, rs in results.items():
        lines.append(
            f"| {name} | {sum(r['ok'] for r in rs)} | {len(rs)} | {pct(sum(r['ok'] for r in rs), len(rs))} |"
        )
    if lab:
        for sp in ("dev", "test"):
            sub = [r for r in lab if r["split"] == sp]
            lines.append(f"| labelled ({sp} 80/20) | {sum(r['ok'] for r in sub)} | {len(sub)} | "
                         f"{pct(sum(r['ok'] for r in sub), len(sub))} |")  # fmt: skip
    if "synthetic-test" in results:
        lines += ["", f"Synthetic test lock: {check_lock(sets['synthetic-test'])}. The rules were tuned on the labelled "
                  "set and synthetic-dev only."]  # fmt: skip
    lines.append("")
    for name, rs in results.items():
        lines += section(name, rs, locked=name == "synthetic-test")
    lines += llm_section([r for rs in results.values() for r in rs], chain_desc)
    REPORT.write_text("\n".join(lines) + "\n", encoding="utf-8")
    for name, rs in results.items():
        print(f"{name}: {sum(r['ok'] for r in rs)}/{len(rs)}")
        if name != "synthetic-test":
            for r in rs:
                if not r["ok"]:
                    print(
                        " FAIL",
                        r["id"],
                        r["lang"],
                        r["reason"],
                        r["category"],
                        r["gold"],
                        "->",
                        r["got"],
                        r["why"],
                    )
    print(f"report: {REPORT}")
    return 0


if __name__ == "__main__":
    sys.exit(asyncio.run(main()))
