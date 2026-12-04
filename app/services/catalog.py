"""Read-only lookups: site/asset resolution and inventory checks (used by the agent's grounding tools)."""

from sqlalchemy import func, or_, select
from sqlalchemy.orm import Session

from app.models import Asset, InventoryItem, Site


def _norm(text: str) -> str:
    return " ".join(text.lower().split())


def _singular(text: str) -> str:
    t = _norm(text)
    return t[:-1] if t.endswith("s") and not t.endswith("ss") else t


def resolve_site_and_asset(session: Session, site: str, asset: str) -> dict:
    """Exact (case-insensitive) match on id/name/code first, then substring. Ambiguity -> candidates."""
    site_q, asset_q = _norm(site), _norm(asset)

    sites = session.scalars(
        select(Site).where(or_(func.lower(Site.id) == site_q, func.lower(Site.name) == site_q))
    ).all() or session.scalars(select(Site).where(Site.name.ilike(f"%{site_q}%"))).all()

    if len(sites) != 1:
        all_sites = sites or session.scalars(select(Site).order_by(Site.name)).all()
        return {
            "matched": False,
            "reason": "site_not_found" if not sites else "site_ambiguous",
            "candidates": [{"site_id": s.id, "site_name": s.name} for s in all_sites],
        }

    site_row = sites[0]
    in_site = select(Asset).where(Asset.site_id == site_row.id)
    assets = session.scalars(
        in_site.where(
            or_(
                func.lower(Asset.id) == asset_q,
                func.lower(Asset.code) == asset_q,
                func.lower(Asset.name) == asset_q,
            )
        )
    ).all() or session.scalars(
        in_site.where(or_(Asset.name.ilike(f"%{asset_q}%"), Asset.code.ilike(f"%{asset_q}%")))
    ).all()

    if len(assets) != 1:
        all_assets = assets or session.scalars(in_site.order_by(Asset.name)).all()
        return {
            "matched": False,
            "reason": "asset_not_found" if not assets else "asset_ambiguous",
            "site_id": site_row.id,
            "site_name": site_row.name,
            "candidates": [
                {"asset_id": a.id, "asset_code": a.code, "asset_name": a.name} for a in all_assets
            ],
        }

    a = assets[0]
    return {
        "matched": True,
        "site_id": site_row.id,
        "site_name": site_row.name,
        "asset_id": a.id,
        "asset_code": a.code,
        "asset_name": a.name,
    }


def find_item(session: Session, part: str) -> list[InventoryItem]:
    q, q1 = _norm(part), _singular(part)
    exact = session.scalars(
        select(InventoryItem).where(
            or_(
                func.lower(InventoryItem.id) == q,
                func.lower(InventoryItem.sku) == q,
                func.lower(InventoryItem.name).in_([q, q1]),
            )
        )
    ).all()
    if exact:
        return list(exact)
    return list(session.scalars(select(InventoryItem).where(InventoryItem.name.ilike(f"%{q1}%"))).all())


def item_view(item: InventoryItem) -> dict:
    return {
        "item_id": item.id,
        "sku": item.sku,
        "name": item.name,
        "stock_qty": item.stock_qty,
        "reserved_qty": item.reserved_qty,
        "available_qty": item.stock_qty - item.reserved_qty,
        "requires_approval": item.requires_approval,
        "approval_threshold": item.approval_threshold,
    }


def check_inventory(session: Session, part: str, quantity: int) -> dict:
    items = find_item(session, part)
    if len(items) != 1:
        return {
            "matched": False,
            "reason": "part_not_found" if not items else "part_ambiguous",
            "candidates": [{"item_id": i.id, "name": i.name} for i in items],
        }
    item = items[0]
    available = item.stock_qty - item.reserved_qty
    return {
        "matched": True,
        **item_view(item),
        "requested_qty": quantity,
        "in_stock": available >= quantity,
        "approval_required": item.requires_approval or quantity > item.approval_threshold,
    }


def list_inventory(session: Session) -> list[dict]:
    return [item_view(i) for i in session.scalars(select(InventoryItem).order_by(InventoryItem.name))]


def list_sites_and_assets(session: Session) -> list[dict]:
    """Reference data for the offline quick form."""
    sites = session.scalars(select(Site).order_by(Site.name)).all()
    assets = session.scalars(select(Asset).order_by(Asset.name)).all()
    return [
        {
            "site_id": s.id,
            "site_name": s.name,
            "assets": [
                {"asset_id": a.id, "asset_code": a.code, "asset_name": a.name}
                for a in assets
                if a.site_id == s.id
            ],
        }
        for s in sites
    ]
