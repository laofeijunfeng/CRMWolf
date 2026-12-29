"""CRUD repository helpers for Campaign Lists (CRM-320)."""

from __future__ import annotations

from typing import TYPE_CHECKING, Any, TypedDict

from sqlalchemy import or_
from sqlalchemy.orm import selectinload

from app.models.campaign_list import (
    CampaignList,
    CampaignListColumn,
    CampaignListItem,
    CampaignListScope,
)

if TYPE_CHECKING:
    from collections.abc import Iterable

    from sqlalchemy.orm import Session


class CampaignColumnSpec(TypedDict):
    column_key: str
    name: str
    field_type: str
    options_json: list[dict[str, Any]] | None
    summary_mode: str | None


class CampaignListCRUD:
    def get_by_public_id(
        self,
        db: Session,
        *,
        team_id: int,
        public_id: str,
        for_update: bool = False,
    ) -> CampaignList | None:
        query = (
            db.query(CampaignList)
            .options(selectinload(CampaignList.columns))
            .filter(
                CampaignList.team_id == team_id,
                CampaignList.public_id == public_id,
            )
        )
        if for_update:
            query = query.with_for_update()
        return query.first()

    def list_visible_for_user(
        self,
        db: Session,
        *,
        team_id: int,
        user_id: int,
        allowed_entity_types: Iterable[str],
        status: str | None = None,
        entity_type: str | None = None,
    ) -> list[CampaignList]:
        allowed = [et for et in allowed_entity_types if et]
        if not allowed:
            return []
        query = (
            db.query(CampaignList)
            .options(selectinload(CampaignList.columns))
            .filter(
                CampaignList.team_id == team_id,
                CampaignList.entity_type.in_(allowed),
                or_(
                    CampaignList.scope == CampaignListScope.TEAM,
                    CampaignList.owner_user_id == user_id,
                ),
            )
        )
        if status is not None:
            query = query.filter(CampaignList.status == status)
        if entity_type is not None:
            query = query.filter(CampaignList.entity_type == entity_type)
        return (
            query.order_by(
                CampaignList.updated_time.desc(),
                CampaignList.id.desc(),
            ).all()
        )

    def list_items_for_lists(
        self,
        db: Session,
        *,
        team_id: int,
        campaign_list_ids: Iterable[int],
    ) -> list[CampaignListItem]:
        ids = list(dict.fromkeys(int(i) for i in campaign_list_ids))
        if not ids:
            return []
        return (
            db.query(CampaignListItem)
            .filter(
                CampaignListItem.team_id == team_id,
                CampaignListItem.campaign_list_id.in_(ids),
            )
            .order_by(CampaignListItem.created_time.asc(), CampaignListItem.id.asc())
            .all()
        )

    def list_items(
        self,
        db: Session,
        *,
        team_id: int,
        campaign_list_id: int,
    ) -> list[CampaignListItem]:
        return (
            db.query(CampaignListItem)
            .filter(
                CampaignListItem.team_id == team_id,
                CampaignListItem.campaign_list_id == campaign_list_id,
            )
            .order_by(CampaignListItem.created_time.asc(), CampaignListItem.id.asc())
            .all()
        )

    def get_item_by_public_id(
        self,
        db: Session,
        *,
        team_id: int,
        campaign_list_id: int,
        item_public_id: str,
        for_update: bool = False,
    ) -> CampaignListItem | None:
        query = db.query(CampaignListItem).filter(
            CampaignListItem.team_id == team_id,
            CampaignListItem.campaign_list_id == campaign_list_id,
            CampaignListItem.public_id == item_public_id,
        )
        if for_update:
            query = query.with_for_update()
        return query.first()

    def list_historical_column_keys(
        self,
        db: Session,
        *,
        team_id: int,
        campaign_list_id: int,
    ) -> set[str]:
        rows = (
            db.query(CampaignListItem.custom_values_json)
            .filter(
                CampaignListItem.team_id == team_id,
                CampaignListItem.campaign_list_id == campaign_list_id,
            )
            .all()
        )
        keys: set[str] = set()
        for (raw,) in rows:
            if isinstance(raw, dict):
                for k in raw:
                    if isinstance(k, str) and k:
                        keys.add(k)
        return keys

    def delete_items_by_ids(
        self,
        db: Session,
        *,
        team_id: int,
        item_ids: Iterable[int],
    ) -> int:
        ids = list(dict.fromkeys(int(i) for i in item_ids))
        if not ids:
            return 0
        deleted = (
            db.query(CampaignListItem)
            .filter(
                CampaignListItem.team_id == team_id,
                CampaignListItem.id.in_(ids),
            )
            .delete(synchronize_session=False)
        )
        return int(deleted or 0)

    def list_entity_memberships(
        self,
        db: Session,
        *,
        team_id: int,
        user_id: int,
        entity_type: str,
        entity_id: int,
    ) -> list[tuple[CampaignListItem, CampaignList]]:
        rows = (
            db.query(CampaignListItem, CampaignList)
            .join(CampaignList, CampaignList.id == CampaignListItem.campaign_list_id)
            .options(selectinload(CampaignList.columns))
            .filter(
                CampaignListItem.team_id == team_id,
                CampaignListItem.entity_type == entity_type,
                CampaignListItem.entity_id == entity_id,
                CampaignList.team_id == team_id,
                or_(
                    CampaignList.scope == CampaignListScope.TEAM,
                    CampaignList.owner_user_id == user_id,
                ),
            )
            .order_by(CampaignListItem.updated_time.desc(), CampaignList.updated_time.desc())
            .all()
        )
        return [(item, clist) for item, clist in rows]

    def replace_columns(
        self,
        db: Session,
        *,
        campaign_list: CampaignList,
        column_specs: list[CampaignColumnSpec],
    ) -> list[CampaignListColumn]:
        existing_by_key = {str(col.column_key): col for col in campaign_list.columns}
        incoming_keys = {spec["column_key"] for spec in column_specs}

        # Delete removed columns first so unique constraints stay clean
        for key, col in list(existing_by_key.items()):
            if key not in incoming_keys:
                db.delete(col)
        db.flush()

        updated_columns: list[CampaignListColumn] = []
        for idx, spec in enumerate(column_specs):
            key = spec["column_key"]
            existing_col = existing_by_key.get(key)
            if existing_col is None:
                target_col = CampaignListColumn(
                    team_id=campaign_list.team_id,
                    campaign_list_id=campaign_list.id,
                    column_key=key,
                    name=spec["name"],
                    field_type=spec["field_type"],
                    sort_order=idx,
                    options_json=spec.get("options_json"),
                    summary_mode=spec.get("summary_mode"),
                )
                db.add(target_col)
            else:
                existing_col.name = spec["name"]
                existing_col.field_type = spec["field_type"]
                existing_col.sort_order = idx
                existing_col.options_json = spec.get("options_json")
                existing_col.summary_mode = spec.get("summary_mode")
                target_col = existing_col
            updated_columns.append(target_col)

        db.flush()
        return updated_columns


campaign_list_crud = CampaignListCRUD()
