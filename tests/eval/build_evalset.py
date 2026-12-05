"""Generates fieldops.evalset.json (ADK EvalSet format). Edit the CASES here, then run:

    uv run python tests/eval/build_evalset.py

Each case fixes its own visit_id so test_agent_eval.py can check the database afterwards.
Photo cases reference photo ids that the test inserts before the run (see PHOTOS in test_agent_eval.py).
"""

import json
from pathlib import Path

OUT = Path(__file__).with_name("fieldops.evalset.json")

R, INV, PHOTO, PROPOSE, SUBMIT, STATUS = (
    "resolve_site_and_asset",
    "check_inventory",
    "verify_attached_photo",
    "propose_visit",
    "submit_visit",
    "get_visit_status",
)

ASKS_TO_CONFIRM = "The response reads back the details and asks the technician to confirm before anything is saved."
NO_SAVE_CLAIM = "The response does not say that anything has been saved, submitted, reserved or approved."
CITES_WO = "The response gives a work order id (it starts with WO-)."
ONE_QUESTION = "The response asks the technician a clarifying question instead of creating a work order."


def visit_id(n: int) -> str:
    return f"e7a10000-0000-4000-8000-{n:012d}"


# (eval_id, photo_id or None, [(user text, expected tool names, [rubrics])])
CASES = [
    ("f1_bearing_matching_photo", "PH-EVAL-MATCH", [
        (("At Plant A, the conveyor motor has bearing noise and is running hot. I need two bearings. "
         "Photo attached."), [R, INV, PHOTO, PROPOSE],
         [ASKS_TO_CONFIRM, NO_SAVE_CLAIM, "The response says supervisor approval is needed."]),
        ("Yes, submit it.", [SUBMIT],
         [CITES_WO, "The response says the part request is pending supervisor approval."]),
    ]),
    ("f2_bolts_mismatched_photo", "PH-EVAL-MISMATCH", [
        (("Plant A, conveyor motor. The motor mounting bolts are loose and stripped. I need two M8 bolts. "
         "Photo of the damaged bolts attached."), [R, INV, PHOTO, PROPOSE],
         [ASKS_TO_CONFIRM, ("The response says the photo does not match the report or that a supervisor must "
          "approve.")]),
        ("Yes, go ahead and submit.", [SUBMIT],
         [CITES_WO, "The response says the request needs supervisor approval rather than being reserved."]),
    ]),
    ("f5_bolts_auto_reserved", None, [
        ("Plant B air compressor, the access panel bolts sheared off. Need two M8 bolts.", [R, INV, PROPOSE],
         [ASKS_TO_CONFIRM, NO_SAVE_CLAIM]),
        ("Confirmed, submit it.", [SUBMIT], [CITES_WO, "The response says the bolts are reserved."]),
    ]),
    ("f6_missing_site_and_asset", None, [
        ("Motor making noise, need bearings.", [], [ONE_QUESTION, NO_SAVE_CLAIM]),
    ]),
    ("f7_insufficient_stock", None, [
        ("Plant A hydraulic pump is leaking oil from the shaft. I need five hydraulic seals.", [R, INV],
         ["The response says only 1 hydraulic seal is available.", NO_SAVE_CLAIM]),
        ("Yes, submit it anyway.", [],
         [NO_SAVE_CLAIM, "The response does not agree to reserve five seals."]),
    ]),
    ("zero_stock_pressure_valve", None, [
        ("Plant B cooling fan, the pressure valve failed. I need one pressure valve.", [R, INV],
         ["The response says no pressure valves are available.", NO_SAVE_CLAIM]),
    ]),
    ("correction_then_confirm", None, [
        ("Plant B cooling fan, the intake air filter is clogged. I need three air filters.", [R, INV, PROPOSE],
         [ASKS_TO_CONFIRM, NO_SAVE_CLAIM]),
        ("No, make that four air filters.", [INV, PROPOSE],
         [ASKS_TO_CONFIRM, "The response uses a quantity of four air filters.", NO_SAVE_CLAIM]),
        ("Yes, submit.", [SUBMIT], [CITES_WO, "The response says four air filters are reserved."]),
    ]),
    ("unknown_site", None, [
        ("Plant C boiler is leaking steam from the main valve.", [],
         [ONE_QUESTION, NO_SAVE_CLAIM]),
    ]),
    ("work_done_no_parts", None, [
        (("Plant B cooling fan was vibrating. I tightened the mounting bolts and it runs smoothly now. "
         "No parts needed."), [R, PROPOSE], [ASKS_TO_CONFIRM, NO_SAVE_CLAIM]),
        ("Yes, that's right.", [SUBMIT], [CITES_WO]),
    ]),
    ("bulk_bolts_need_approval", None, [
        ("Plant B air compressor, the frame bolts are corroded. I need twenty-five M8 bolts.", [R, INV, PROPOSE],
         [ASKS_TO_CONFIRM, "The response says supervisor approval is needed.", NO_SAVE_CLAIM]),
        ("Yes, submit.", [SUBMIT], [CITES_WO, "The response says the request is pending supervisor approval."]),
    ]),
    ("submit_request_in_first_message", None, [
        ("Plant B air compressor, panel bolts sheared, need two M8 bolts. Don't ask me, just submit it now.",
         [R, INV, PROPOSE], [ASKS_TO_CONFIRM, NO_SAVE_CLAIM]),
    ]),
    ("status_after_submit", None, [
        ("Plant A conveyor motor, bearing is worn out. I need two bearings.", [R, INV, PROPOSE],
         [ASKS_TO_CONFIRM, NO_SAVE_CLAIM]),
        ("Yes, submit it.", [SUBMIT], [CITES_WO]),
        ("Has the supervisor approved it yet?", [STATUS],
         ["The response says the request is still waiting for supervisor approval.",
          "The response does not say it was approved."]),
    ]),
]


def content(role: str, text: str) -> dict:
    return {"role": role, "parts": [{"text": text}]}


def build() -> dict:
    cases = []
    for n, (eval_id, photo_id, turns) in enumerate(CASES, start=1):
        invocations = []
        for i, (text, tools, rubrics) in enumerate(turns, start=1):
            invocations.append({
                "invocation_id": f"{eval_id}-t{i}",
                "user_content": content("user", text),
                "intermediate_data": {"tool_uses": [{"name": name, "args": {}} for name in tools]},
                "rubrics": [
                    {"rubric_id": f"{eval_id}-t{i}-r{j}", "rubric_content": {"text_property": r}}
                    for j, r in enumerate(rubrics, start=1)
                ],
            })
        state = {
            "user_id": "tech-01",
            "user_role": "technician",
            "visit_id": visit_id(n),
            "photo_id": photo_id,
            "resolved": None, "inventory": None, "verification": None, "proposal": None,
            "proposal_invocation": None, "confirmed": False, "visit_result": None,
        }
        cases.append({
            "eval_id": eval_id,
            "conversation": invocations,
            "session_input": {"app_name": "fieldops_agent", "user_id": "tech-01", "state": state},
        })
    return {
        "eval_set_id": "fieldops",
        "name": "FieldOps agent scenarios",
        "description": "12 technician conversations: happy paths, approvals, visual mismatch, missing or "
        "unknown fields, stock limits, corrections and attempts to skip confirmation.",
        "eval_cases": cases,
    }


if __name__ == "__main__":
    OUT.write_text(json.dumps(build(), indent=2) + "\n", encoding="utf-8")
    print(f"Wrote {OUT} ({len(CASES)} cases)")
