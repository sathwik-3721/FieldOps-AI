"""Race conditions: row locks and the idempotency PK must hold under parallel requests."""

from concurrent.futures import ThreadPoolExecutor

from app.auth import Actor
from app.errors import ServiceError
from app.idempotency import run_idempotent
from app.schemas import PartLine, VisitSubmission
from app.services import visits
from tests.conftest import key, new_visit_id, stock

TECH = Actor(id="tech-01", role="technician")


def _submit(idem: str, sub: VisitSubmission) -> str:
    try:
        res = run_idempotent(
            key=idem,
            actor=TECH,
            endpoint="POST /api/visits",
            payload=sub,
            handler=lambda s: (201, visits.submit(s, TECH, sub)),
        )
        return "replayed" if res.replayed else "created"
    except ServiceError as exc:
        return exc.code


def _visit(item_id: str, qty: int) -> VisitSubmission:
    return VisitSubmission(
        visit_id=new_visit_id(),
        site_id="site-a",
        asset_id="asset-a2",
        fault_summary="Hydraulic leak",
        part=PartLine(item_id=item_id, quantity=qty),
    )


def test_parallel_requests_cannot_oversell_last_unit(_clean_db):
    subs = [_visit("item-seal", 1) for _ in range(8)]  # only 1 seal in stock
    with ThreadPoolExecutor(max_workers=8) as pool:
        outcomes = list(pool.map(lambda s: _submit(key(), s), subs))
    assert outcomes.count("created") == 1
    assert outcomes.count("insufficient_stock") == 7
    assert stock("item-seal") == (1, 1)


def test_parallel_duplicates_with_same_key_reserve_once(_clean_db):
    sub, idem = _visit("item-bolt", 3), key()
    with ThreadPoolExecutor(max_workers=6) as pool:
        outcomes = list(pool.map(lambda _: _submit(idem, sub), range(6)))
    assert outcomes.count("created") == 1
    assert outcomes.count("replayed") == 5
    assert stock("item-bolt") == (50, 3)
