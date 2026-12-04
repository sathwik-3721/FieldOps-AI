from typing import Annotated

from fastapi import APIRouter, Depends, Query
from sqlalchemy.orm import Session

from app.auth import AnyUser
from app.db import get_session
from app.services import catalog

router = APIRouter(prefix="/api", tags=["catalog"])
DB = Annotated[Session, Depends(get_session)]


@router.get("/assets/resolve")
def resolve_asset(
    _: AnyUser, db: DB, site: Annotated[str, Query(min_length=1)], asset: Annotated[str, Query(min_length=1)]
) -> dict:
    return catalog.resolve_site_and_asset(db, site, asset)


@router.get("/sites")
def list_sites(_: AnyUser, db: DB) -> list[dict]:
    return catalog.list_sites_and_assets(db)


@router.get("/inventory/check")
def check_inventory(
    _: AnyUser, db: DB, part: Annotated[str, Query(min_length=1)], quantity: Annotated[int, Query(gt=0)]
) -> dict:
    return catalog.check_inventory(db, part, quantity)


@router.get("/inventory")
def list_inventory(_: AnyUser, db: DB) -> list[dict]:
    return catalog.list_inventory(db)
