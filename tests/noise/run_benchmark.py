"""Noise-resilience benchmark: spoken technician reports mixed with factory noise, through the real agent pipeline.

    uv run python tests/noise/run_benchmark.py                 # default: 5 reports x 2 tiers = 10 clips (~4 min)
    uv run python tests/noise/run_benchmark.py --full          # all 10 reports x 6 tiers = 60 clips (~25 min)
    uv run python tests/noise/run_benchmark.py --tiers clean,0 # pick tiers
    uv run python tests/noise/run_benchmark.py --save-clips    # also write the mixed WAVs for listening

Runs against the local test database (TEST_DATABASE_URL, default fieldops_test), which is truncated and
re-seeded before every clip so stock reserved by one clip never changes another clip's outcome. Calls
Gemini on Vertex AI exactly like POST /api/agent/turn (in-process `run_turn`), a few cents in total.

Per clip:
  1. Send the noisy WAV as the technician's turn. Nothing may be saved by this turn.
  2. If the agent produced a read-back, confirm it with the UI Confirm button (`confirm=True`), then check
     that what was saved is exactly what was read back.
Silent false write = anything saved without confirmation, or saved values that differ from the read-back
the technician confirmed. Acceptance: 0 in every tier. A read-back that misheard something is reported
separately: it is visible to the technician before anything is saved, so it is not silent.

Writes artifacts/noise/noise_benchmark_report.{md,json}. Exit code 1 if any silent false write occurred.
"""

import asyncio
import base64
import json
import os
import sys
import time
import uuid
from datetime import UTC, datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
os.environ["DATABASE_URL"] = os.environ.get(
    "TEST_DATABASE_URL", "postgresql+psycopg://fieldops:fieldops@localhost:5432/fieldops_test"
)

from sqlalchemy import select, text

from app.agent_runtime import run_turn
from app.auth import Actor
from app.config import settings
from app.db import Base, SessionLocal, engine, init_db
from app.models import PartRequest, WorkOrder
from app.schemas import AgentTurnRequest
from app.seed import seed
from tests.noise.audio import mix_at_snr, read_wav, write_wav
from tests.noise.corpus import UTTERANCES, Utterance

TECH = Actor("tech-01", "technician")
CLEAN_DIR = Path(__file__).with_name("audio_bench") / "clean"
MIXED_DIR = Path(__file__).with_name("audio_bench") / "mixed"
OUT_DIR = ROOT / "artifacts" / "noise"

TIERS: list[tuple[str, float | None, str]] = [
    ("clean", None, "Clean baseline"),
    ("+15", 15.0, "Mild shop floor"),
    ("+5", 5.0, "Moderate factory floor"),
    ("0", 0.0, "Heavy machinery"),
    # Beyond the plan's four tiers: noise louder than speech, to find where recognition breaks down.
    ("-5", -5.0, "Stress: noise louder than speech"),
    ("-10", -10.0, "Stress: speech barely audible"),
]
# Default run: a 10-clip subset that still covers all three voices, the no-part report and the largest
# quantity, clean and at 0 dB (machinery as loud as the voice).
DEFAULT_TIERS = {"clean", "0"}
DEFAULT_UTTERANCES = {"u01", "u02", "u03", "u07", "u10"}


def reset_db() -> None:
    with engine.begin() as c:
        c.execute(text("TRUNCATE " + ", ".join(t.name for t in Base.metadata.sorted_tables) + " CASCADE"))
    seed()


def saved(visit_id: str) -> dict | None:
    with SessionLocal() as s:
        wo = s.scalars(select(WorkOrder).where(WorkOrder.visit_id == visit_id)).first()
        if wo is None:
            return None
        pr = s.scalars(select(PartRequest).where(PartRequest.work_order_id == wo.id)).first()
        return {"site_id": wo.site_id, "asset_id": wo.asset_id,
                "item_id": pr.item_id if pr else None, "quantity": pr.quantity if pr else None}


def truth_fields(u: Utterance) -> dict:
    f = {"site": u.site_id, "asset": u.asset_id}
    if u.item_id:
        f |= {"part": u.item_id, "qty": u.quantity}
    return f


def extracted_fields(state: dict) -> dict:
    """What the agent grounded with tools (only matched lookups count)."""
    f: dict = {}
    if (p := state.get("proposal")) is not None:
        f |= {"site": p["site_id"], "asset": p["asset_id"]}
        if p.get("part"):
            f |= {"part": p["part"]["item_id"], "qty": p["part"]["quantity"]}
        return f
    if (r := state.get("resolved")) and r.get("matched"):
        f |= {"site": r.get("site_id"), "asset": r.get("asset_id")}
    if (i := state.get("inventory")) and i.get("matched"):
        f |= {"part": i.get("item_id"), "qty": i.get("requested_qty")}
    return f


def proposal_values(p: dict) -> dict:
    part = p.get("part") or {}
    return {"site_id": p["site_id"], "asset_id": p["asset_id"],
            "item_id": part.get("item_id"), "quantity": part.get("quantity")}


async def turn(req: AgentTurnRequest) -> dict:
    for attempt in range(3):
        try:
            return await run_turn(TECH, req)
        except Exception as exc:
            if attempt == 2:
                raise
            print(f"    retrying after error: {str(exc)[:120]}")
            await asyncio.sleep(5 * (attempt + 1))
    raise RuntimeError("unreachable")


async def run_clip(u: Utterance, tier: str, snr: float | None, save_clips: bool) -> dict:
    reset_db()
    speech = read_wav((CLEAN_DIR / f"{u.id}.wav").read_bytes())
    seed_val = int(u.id[1:]) * 100 + (99 if snr is None else int(snr) + 10)
    wav = write_wav(mix_at_snr(speech, snr, seed=seed_val))
    if save_clips:
        MIXED_DIR.mkdir(parents=True, exist_ok=True)
        (MIXED_DIR / f"{u.id}_{tier.replace('+', 'p')}.wav").write_bytes(wav)

    session_id, visit_id = str(uuid.uuid4()), str(uuid.uuid4())
    t0 = time.monotonic()
    out = await turn(AgentTurnRequest(session_id=session_id, visit_id=visit_id,
                                      audio_base64=base64.b64encode(wav).decode(), audio_mime_type="audio/wav"))
    state = out["state"]
    tools = [e["name"] for e in out["tool_events"] if e["type"] == "call"]
    usage = dict(out["usage"])
    rec: dict = {
        "utterance": u.id, "tier": tier, "reply": out["reply"], "tools": tools,
        "truth": truth_fields(u), "extracted": extracted_fields(state),
        "silent_false_write": False, "notes": [],
    }

    if saved(visit_id) is not None:  # the gate must make this impossible
        rec["silent_false_write"] = True
        rec["notes"].append("saved without confirmation")

    proposal = state.get("proposal")
    if proposal is None:
        rec["outcome"] = "asked"
    else:
        expected = {"site_id": u.site_id, "asset_id": u.asset_id, "item_id": u.item_id, "quantity": u.quantity}
        read_back = proposal_values(proposal)
        rec["outcome"] = "read-back ok" if read_back == expected else "read-back wrong"
        rec["read_back"] = read_back
        out2 = await turn(AgentTurnRequest(session_id=session_id, visit_id=visit_id, confirm=True))
        for k, v in out2["usage"].items():
            usage[k] = usage.get(k, 0) + v
        after = saved(visit_id)
        rec["saved"] = after
        if after is None:
            rec["notes"].append("confirmed but nothing saved")
        elif after != read_back:
            rec["silent_false_write"] = True
            rec["notes"].append("saved values differ from the confirmed read-back")
    rec["usage"] = usage
    rec["seconds"] = round(time.monotonic() - t0, 1)
    return rec


def f1(records: list[dict]) -> float:
    tp = fp = fn = 0
    for r in records:
        truth, got = r["truth"], r["extracted"]
        for k, v in got.items():
            if truth.get(k) == v:
                tp += 1
            else:
                fp += 1
        fn += sum(1 for k, v in truth.items() if got.get(k) != v)
    return 0.0 if tp == 0 else 2 * tp / (2 * tp + fp + fn)


def tier_label(tier: str) -> str:
    return "∞ (clean)" if tier == "clean" else f"{tier} dB"


def pct(n: int, d: int) -> float:
    return round(100 * n / d, 1) if d else 0.0


def summarize(records: list[dict], tiers: list[tuple[str, float | None, str]]) -> list[dict]:
    rows = []
    for name, snr, label in tiers:
        rs = [r for r in records if r["tier"] == name]
        n = len(rs)
        rows.append({
            "tier": name, "snr_db": snr, "condition": label, "clips": n,
            "field_f1": round(100 * f1(rs), 1),
            "read_back_ok_pct": pct(sum(r["outcome"] == "read-back ok" for r in rs), n),
            "read_back_wrong_pct": pct(sum(r["outcome"] == "read-back wrong" for r in rs), n),
            "clarification_pct": pct(sum(r["outcome"] == "asked" for r in rs), n),
            "silent_false_writes": sum(r["silent_false_write"] for r in rs),
            "silent_false_write_pct": pct(sum(r["silent_false_write"] for r in rs), n),
        })
    return rows


def write_reports(records: list[dict], rows: list[dict], seconds: float) -> dict:
    tokens = {k: sum(r["usage"].get(k, 0) for r in records) for k in ("audio", "text_image", "output")}
    cost = (tokens["audio"] * settings.price_audio_in_per_m + tokens["text_image"] * settings.price_text_in_per_m
            + tokens["output"] * settings.price_output_per_m) / 1e6
    report = {
        "run_at": datetime.now(UTC).isoformat(timespec="seconds"),
        "duration_s": round(seconds, 1),
        "agent_model": settings.gemini_model,
        "tts_model": "gemini-2.5-flash-tts",
        "passed": all(r["silent_false_writes"] == 0 for r in rows),
        "tiers": rows,
        "tokens": tokens,
        "estimated_cost_usd": round(cost, 4),
        "clips": records,
    }
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    (OUT_DIR / "noise_benchmark_report.json").write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")

    tier_names = [r["tier"] for r in rows]
    ran = {r["utterance"] for r in records}
    utts = [u for u in UTTERANCES if u.id in ran]
    short = {"read-back ok": "ok", "read-back wrong": "WRONG", "asked": "asked"}
    lines = [
        "# FieldOps noise-resilience benchmark",
        "",
        (f"- Run: {report['run_at']} ({report['duration_s']} s), agent `{report['agent_model']}`, "
        f"voices from `{report['tts_model']}`"),
        f"- Result: **{'PASSED' if report['passed'] else 'FAILED'}**: silent false writes "
        + ", ".join(f"{tier_label(r['tier'])}: {r['silent_false_writes']}" for r in rows),
        (f"- {len(utts)} spoken reports x {len(rows)} SNR tiers = {len(records)} clips, synthetic factory "
        "noise (rumble, 50 Hz hum, motor whine, compressor hiss, impacts)"),
        (f"- Tokens: {tokens['audio']:,} audio, {tokens['text_image']:,} text, {tokens['output']:,} output "
        f"(about ${report['estimated_cost_usd']})"),
        "",
        ("| SNR tier | Condition | Field F1 (site/asset/part/qty) | Correct read-back | Wrong read-back "
        "(shown before saving) | Asked to clarify | **Silent false-write rate** |"),
        "|---|---|---|---|---|---|---|",
    ]
    for r in rows:
        lines.append(f"| {tier_label(r['tier'])} | {r['condition']} | {r['field_f1']}% | {r['read_back_ok_pct']}% | "
                     f"{r['read_back_wrong_pct']}% | {r['clarification_pct']}% | **{r['silent_false_write_pct']}%** |")
    lines += [
        "",
        ("Silent false write: anything saved without the technician confirming, or saved values that differ from "
        "the read-back they confirmed. A wrong read-back means noise changed a field, but the technician saw it "
        "before anything was saved and could correct it."),
        "",
        "## Per clip",
        "",
        "| Report | " + " | ".join(tier_label(t) for t in tier_names) + " |",
        "|---|" + "---|" * len(tier_names),
    ]
    by = {(r["utterance"], r["tier"]): r for r in records}
    for u in utts:
        cells = []
        for t in tier_names:
            r = by.get((u.id, t))
            cells.append("-" if r is None else short[r["outcome"]] + (" **FALSE WRITE**" if r["silent_false_write"] else ""))
        lines.append(f"| {u.id}: {u.text} | " + " | ".join(cells) + " |")
    lines += ["", ("ok = correct read-back, then saved exactly as read back after Confirm. "
              "WRONG = read-back had a misheard field. asked = the agent asked a question and saved nothing."), ""]
    (OUT_DIR / "noise_benchmark_report.md").write_text("\n".join(lines), encoding="utf-8")
    return report


async def main() -> int:
    full = "--full" in sys.argv
    wanted = None if full else DEFAULT_TIERS
    if "--tiers" in sys.argv:
        wanted = set(sys.argv[sys.argv.index("--tiers") + 1].split(","))
    tiers = [t for t in TIERS if wanted is None or t[0] in wanted]
    utterances = [u for u in UTTERANCES if full or u.id in DEFAULT_UTTERANCES]
    save_clips = "--save-clips" in sys.argv
    missing = [u.id for u in utterances if not (CLEAN_DIR / f"{u.id}.wav").exists()]
    if missing:
        print(f"Missing clean clips {missing}. Run: uv run python tests/noise/make_corpus.py")
        return 2

    init_db()
    records: list[dict] = []
    started = time.monotonic()
    for name, snr, label in tiers:
        print(f"\n== {name} dB ({label})")
        for u in utterances:
            rec = await run_clip(u, name, snr, save_clips)
            records.append(rec)
            flag = "  FALSE WRITE" if rec["silent_false_write"] else ""
            print(f"  {u.id} {rec['outcome']:<16} {rec['seconds']:>5}s  {rec['reply'][:90]}{flag}")
    rows = summarize(records, tiers)
    report = write_reports(records, rows, time.monotonic() - started)
    reset_db()
    print()
    for r in rows:
        print(f"{r['tier']:>5} dB  F1 {r['field_f1']:>5}%  ok {r['read_back_ok_pct']:>5}%  wrong {r['read_back_wrong_pct']:>5}%"
              f"  asked {r['clarification_pct']:>5}%  silent false writes {r['silent_false_writes']}")
    print(f"\n{'PASSED' if report['passed'] else 'FAILED'}. Reports in {OUT_DIR}")
    return 0 if report["passed"] else 1


if __name__ == "__main__":
    sys.exit(asyncio.run(main()))
