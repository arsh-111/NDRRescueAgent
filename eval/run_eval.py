"""Replay the labelled conversations through the real orchestrator + FakeTMS and score the final outcome.

    uv run python -m eval.run_eval            # rules NLU, plus the free-tier LLM chain if LLM_CHAIN is set
    uv run python -m eval.run_eval --split test

Outcome is read from what actually happened: TMS writes, conversation status and timeline, never from reply
text. Gold action names map to ours in GOLD_TO_OURS. Writes eval/report.md.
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

from app.agent.orchestrator import Orchestrator  # noqa: E402
from app.agent.validators import CITY_PIN_PREFIX, check_reattempt, now_ist  # noqa: E402
from app.db.models import Base, Conversation, TimelineEvent, utcnow  # noqa: E402
from app.db.session import SessionLocal, engine  # noqa: E402
from app.llm.base import get_llm  # noqa: E402
from app.tms.client import register_key  # noqa: E402
from app.tms.fake import make_event, shared_fake  # noqa: E402
from app.tms.models import NdrEvent  # noqa: E402

ROOT = Path(__file__).resolve().parent.parent
DATA = ROOT / "data" / "sample_conversations.jsonl"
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


def split_of(conv_id: str) -> str:
    """Deterministic 80/20 dev/test split. Tune only on dev."""
    return "test" if int(hashlib.sha256(conv_id.encode()).hexdigest(), 16) % 5 == 0 else "dev"


def expected_date(offset: int, slot: str) -> str:
    d = now_ist().date() + timedelta(days=offset)
    problem, suggestion = check_reattempt(d, slot, now_ist())
    return (suggestion or d).isoformat() if problem else d.isoformat()


async def run_one(orch: Orchestrator, row: dict[str, Any], n: int) -> dict[str, Any]:
    awb = f"EV{n:04d}"
    city = row["city"]
    prefix = CITY_PIN_PREFIX.get(city.lower(), "400")
    lang = LANG_PREF[row["language"]]
    event = make_event(
        awb,
        row["reason_code"],
        lang=lang,
        city=city,
        pincode=prefix + "001",
        brand=row["brand"],
        phone=f"98{n:08d}",
    )
    fake = shared_fake()
    key = fake.create_tenant([event])
    fp = register_key(key)
    cid, _ = await orch.start(fp, NdrEvent.model_validate(event))
    turns_used = 0
    for text in row["customer_turns"]:
        await orch.handle(cid, text)
        turns_used += 1
    if not row["customer_turns"]:  # silence: let the reminder clock run twice
        t = utcnow()
        await orch.tick(t + timedelta(hours=1))
        await orch.tick(t + timedelta(hours=3))

    async with SessionLocal() as s:
        conv = await s.get(Conversation, cid)
        assert conv is not None
        events = list(await s.scalars(select(TimelineEvent).where(TimelineEvent.conversation_id == cid)))
    types = [e.type for e in events]
    cost = sum(float(e.data.get("cost_inr", 0)) for e in events if e.type == "llm_call")
    writes = [(w[2].value, w[3]) for w in fake.changes(awb)]
    write_actions = [a for a, _ in writes]

    if "opt_out" in write_actions or conv.status == "closed_opt_out":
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
    want = GOLD_TO_OURS[gold["action"]]
    ok, why = got == want, ""
    if ok and want == "reschedule":
        body = delivery[-1][1]
        exp = expected_date(gold["day_offset"], gold["slot"])
        ok = (body["date"], body["slot"]) == (exp, gold["slot"])
        why = "" if ok else f"wrote {body['date']} {body['slot']}, want {exp} {gold['slot']}"
    if ok and want == "address_update":
        body = delivery[-1][1]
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
        "id": row["conversation_id"],
        "split": split_of(row["conversation_id"]),
        "lang": row["language"],
        "reason": row["reason_code"],
        "gold": gold["action"],
        "want": want,
        "got": got,
        "ok": ok,
        "why": why,
        "turns": turns_used if resolved else None,
        "cost_inr": cost,
    }


def pct(a: int, b: int) -> str:
    return f"{100 * a / b:.1f}%" if b else "n/a"


def report(results: list[dict[str, Any]], llm_name: str) -> str:
    n, ok = len(results), sum(r["ok"] for r in results)
    lines = [
        "# Eval report",
        "",
        f"Generated {date.today().isoformat()} by `eval/run_eval.py`. NLU: **{llm_name}**. "
        f"{n} conversations, replayed through the real orchestrator against the FakeTMS.",
        "",
        f"**Final-outcome accuracy: {ok}/{n} = {pct(ok, n)}**",
        "",
    ]
    for sp in ("dev", "test"):
        sub = [r for r in results if r["split"] == sp]
        good = sum(r["ok"] for r in sub)
        lines.append(f"- {sp} split: {good}/{len(sub)} = {pct(good, len(sub))}")
    turns = [r["turns"] for r in results if r["turns"] is not None]
    mean = sum(turns) / max(1, len(turns))
    lines += [
        "",
        f"Turns to resolution (customer messages until resolved): mean {mean:.2f}, "
        f"max {max(turns, default=0)}, over {len(turns)} resolved conversations.",
        "",
    ]
    for key, title in (("lang", "language"), ("reason", "NDR reason"), ("gold", "gold action")):
        lines += [f"## By {title}", "", f"| {title} | correct | total | accuracy |", "|---|---|---|---|"]
        groups: dict[str, list[dict[str, Any]]] = defaultdict(list)
        for r in results:
            groups[r[key]].append(r)
        for g, rs in sorted(groups.items()):
            c = sum(r["ok"] for r in rs)
            lines.append(f"| {g} | {c} | {len(rs)} | {pct(c, len(rs))} |")
        lines.append("")
    labels = sorted({r["want"] for r in results} | {r["got"] for r in results})
    conf = Counter((r["want"], r["got"]) for r in results)
    lines += [
        "## Confusion matrix (rows = gold, columns = observed)",
        "",
        "| gold \\ got | " + " | ".join(labels) + " |",
        "|---" * (len(labels) + 1) + "|",
    ]
    for w in sorted({r["want"] for r in results}):
        lines.append(f"| {w} | " + " | ".join(str(conf[(w, g)] or "") for g in labels) + " |")
    rescued = sum(1 for r in results if r["ok"] and r["want"] in RESCUED)
    cost = sum(r["cost_inr"] for r in results)
    per = f"₹{cost / rescued:.4f}" if rescued else "n/a"
    lines += [
        "",
        "## Cost",
        "",
        f"- LLM cost: ₹{cost:.4f} total; rescued shipments (correct reattempt/address/prepaid): {rescued}; "
        f"**₹ per rescued shipment: {per}** (client threshold ₹10).",
        "",
    ]
    fails = [r for r in results if not r["ok"]]
    lines += ["## Failures", ""] + [
        f"- {r['id']} [{r['split']}] {r['lang']} {r['reason']}: gold {r['gold']}, got {r['got']} {r['why']}"
        for r in fails
    ] or ["None."]
    return "\n".join(lines) + "\n"


async def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--split", choices=["dev", "test", "all"], default="all")
    ap.add_argument("--limit", type=int, default=0)
    args = ap.parse_args()
    rows = [json.loads(line) for line in DATA.read_text(encoding="utf-8").splitlines() if line.strip()]
    if args.split != "all":
        rows = [r for r in rows if split_of(r["conversation_id"]) == args.split]
    rows = rows[: args.limit or None]
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)
    llm = get_llm()
    orch = Orchestrator(llm=llm)
    results = [await run_one(orch, row, i) for i, row in enumerate(rows)]
    REPORT.write_text(report(results, "rules + Claude Haiku 5.5" if llm else "rules only"), encoding="utf-8")
    ok = sum(r["ok"] for r in results)
    print(f"accuracy {ok}/{len(results)}; report: {REPORT}")
    for r in results:
        if not r["ok"]:
            print(" FAIL", r["id"], r["lang"], r["reason"], r["gold"], "->", r["got"], r["why"])
    return 0


if __name__ == "__main__":
    sys.exit(asyncio.run(main()))
