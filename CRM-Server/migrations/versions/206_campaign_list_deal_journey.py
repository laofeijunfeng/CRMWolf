"""CRM-335: migrate OPPORTUNITY campaign lists to DEAL_JOURNEY.

Revision ID: 206_campaign_list_deal_journey
Revises: 205_timeline_todo_hub_fusion

Upgrade:
- Convert every ``crm_campaign_lists`` row with ``entity_type = 'OPPORTUNITY'``
  (both ACTIVE and ARCHIVED) to ``entity_type = 'DEAL_JOURNEY'``, preserving
  metadata, scope, status, archive fields, and custom columns.
- Convert every ``crm_campaign_list_items`` row with ``entity_type = 'OPPORTUNITY'``
  to its non-ARCHIVED ``crm_customer_deal_journeys.id`` within the same ``team_id``
  (preferring ``crm_opportunities.deal_journey_id``, falling back to
  ``crm_customer_deal_journeys.primary_opportunity_id``).
- Remove campaign list membership rows whose opportunity has no valid non-archived
  business journey (never touching ``crm_opportunities``).
- Deduplicate multiple legacy opportunity rows in the same campaign list that map
  to the same business journey using Q1=A merge order: most recently updated wins
  (``updated_time DESC, created_time DESC, id DESC``), and empty custom-column keys
  are backfilled from older merged rows.

Downgrade:
- Best-effort rollback mapping ``DEAL_JOURNEY`` campaign lists and items back to
  ``OPPORTUNITY`` via ``crm_customer_deal_journeys.primary_opportunity_id``
  (deduplicated merges cannot be losslessly split back into multiple opportunity rows).
"""

from __future__ import annotations

import json
from datetime import datetime
from typing import TYPE_CHECKING, Any

import sqlalchemy as sa
from alembic import op

if TYPE_CHECKING:
    from collections.abc import Sequence

revision: str = "206_campaign_list_deal_journey"
down_revision: str | None = "205_timeline_todo_hub_fusion"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

_ARCHIVED_JOURNEY_STATUS = "ARCHIVED"


def _table_exists(bind: sa.Connection, table_name: str) -> bool:
    return table_name in sa.inspect(bind).get_table_names()


def _parse_json_dict(raw: object) -> dict[str, Any]:
    if isinstance(raw, dict):
        return dict(raw)
    if isinstance(raw, (str, bytes, bytearray)):
        try:
            loaded = json.loads(raw)
            if isinstance(loaded, dict):
                return loaded
        except (TypeError, ValueError):
            return {}
    return {}


def _is_non_empty_cell(value: object) -> bool:
    if value is None:
        return False
    return str(value).strip() != ""


def _sort_key_newest_first(row: dict[str, Any]) -> tuple[datetime, datetime, int]:
    epoch = datetime(1970, 1, 1)
    updated = row.get("updated_time") or row.get("created_time") or epoch
    created = row.get("created_time") or epoch
    return (updated, created, int(row["id"]))


def _merge_custom_values_q1a(rows_newest_first: list[dict[str, Any]]) -> dict[str, Any]:
    """Merge custom column JSON dicts: newest update wins, empty cells backfilled by older rows."""
    merged: dict[str, Any] = {}
    for row in rows_newest_first:
        values = _parse_json_dict(row.get("custom_values_json"))
        for key, value in values.items():
            if not isinstance(key, str) or not key:
                continue
            if not _is_non_empty_cell(value):
                continue
            if key not in merged or not _is_non_empty_cell(merged[key]):
                merged[key] = value
    return merged


def migrate_opportunity_campaign_lists_to_deal_journey(bind: sa.Connection) -> dict[str, int]:
    """Idempotently migrate OPPORTUNITY campaign lists & items to DEAL_JOURNEY."""
    required_tables = (
        "crm_campaign_lists",
        "crm_campaign_list_items",
        "crm_opportunities",
        "crm_customer_deal_journeys",
    )
    if not all(_table_exists(bind, name) for name in required_tables):
        return {"lists_updated": 0, "items_migrated": 0, "items_merged": 0, "items_skipped": 0}

    meta = sa.MetaData()
    lists_t = sa.Table("crm_campaign_lists", meta, autoload_with=bind)
    items_t = sa.Table("crm_campaign_list_items", meta, autoload_with=bind)
    opps_t = sa.Table("crm_opportunities", meta, autoload_with=bind)
    journeys_t = sa.Table("crm_customer_deal_journeys", meta, autoload_with=bind)

    opp_item_rows = [
        dict(r)
        for r in bind.execute(
            sa.select(
                items_t.c.id,
                items_t.c.public_id,
                items_t.c.team_id,
                items_t.c.campaign_list_id,
                items_t.c.entity_type,
                items_t.c.entity_id,
                items_t.c.custom_values_json,
                items_t.c.added_by,
                items_t.c.updated_by,
                items_t.c.created_time,
                items_t.c.updated_time,
            ).where(items_t.c.entity_type == "OPPORTUNITY")
        ).mappings()
    ]

    items_migrated = 0
    items_merged = 0
    items_skipped = 0

    if opp_item_rows:
        opp_ids = list({int(r["entity_id"]) for r in opp_item_rows})
        team_ids = list({int(r["team_id"]) for r in opp_item_rows})
        list_ids = list({int(r["campaign_list_id"]) for r in opp_item_rows})

        # Map (team_id, opp_id) -> deal_journey_id stored directly on crm_opportunities
        opp_direct_journey: dict[tuple[int, int], int] = {}
        direct_journey_ids: set[int] = set()
        for opp in bind.execute(
            sa.select(opps_t.c.id, opps_t.c.team_id, opps_t.c.deal_journey_id).where(
                opps_t.c.team_id.in_(team_ids),
                opps_t.c.id.in_(opp_ids),
            )
        ).mappings():
            if opp["deal_journey_id"] is not None:
                jid = int(opp["deal_journey_id"])
                opp_direct_journey[(int(opp["team_id"]), int(opp["id"]))] = jid
                direct_journey_ids.add(jid)

        # Load valid non-archived journeys referenced by either direct FK or primary_opportunity_id
        journey_filters = [journeys_t.c.primary_opportunity_id.in_(opp_ids)]
        if direct_journey_ids:
            journey_filters.append(journeys_t.c.id.in_(direct_journey_ids))

        valid_journey_keys: set[tuple[int, int]] = set()
        primary_opp_to_journey: dict[tuple[int, int], int] = {}
        for jrow in bind.execute(
            sa.select(
                journeys_t.c.id,
                journeys_t.c.team_id,
                journeys_t.c.primary_opportunity_id,
                journeys_t.c.status,
            )
            .where(
                journeys_t.c.team_id.in_(team_ids),
                sa.or_(*journey_filters),
            )
            .order_by(journeys_t.c.id.asc())
        ).mappings():
            if str(jrow["status"] or "").upper() == _ARCHIVED_JOURNEY_STATUS:
                continue
            tid = int(jrow["team_id"])
            jid = int(jrow["id"])
            valid_journey_keys.add((tid, jid))
            if jrow["primary_opportunity_id"] is not None:
                primary_opp_to_journey.setdefault((tid, int(jrow["primary_opportunity_id"])), jid)

        # Pre-existing DEAL_JOURNEY rows in affected lists (idempotency guard)
        existing_dj_by_key: dict[tuple[int, int], dict[str, Any]] = {}
        for dj_row in bind.execute(
            sa.select(
                items_t.c.id,
                items_t.c.public_id,
                items_t.c.team_id,
                items_t.c.campaign_list_id,
                items_t.c.entity_type,
                items_t.c.entity_id,
                items_t.c.custom_values_json,
                items_t.c.added_by,
                items_t.c.updated_by,
                items_t.c.created_time,
                items_t.c.updated_time,
            ).where(
                items_t.c.campaign_list_id.in_(list_ids),
                items_t.c.entity_type == "DEAL_JOURNEY",
            )
        ).mappings():
            existing_dj_by_key[(int(dj_row["campaign_list_id"]), int(dj_row["entity_id"]))] = dict(dj_row)

        rows_by_list: dict[int, list[dict[str, Any]]] = {}
        for row in opp_item_rows:
            rows_by_list.setdefault(int(row["campaign_list_id"]), []).append(row)

        for list_id, list_opp_rows in rows_by_list.items():
            grouped_by_journey: dict[int, list[dict[str, Any]]] = {}
            for row in list_opp_rows:
                tid = int(row["team_id"])
                oid = int(row["entity_id"])
                target_jid = opp_direct_journey.get((tid, oid))
                if target_jid is not None and (tid, target_jid) not in valid_journey_keys:
                    target_jid = None
                if target_jid is None:
                    target_jid = primary_opp_to_journey.get((tid, oid))
                if target_jid is None:
                    items_skipped += 1
                    continue
                grouped_by_journey.setdefault(target_jid, []).append(row)

            # Delete ALL legacy OPPORTUNITY rows in this list first so re-inserting DEAL_JOURNEY
            # rows can never collide transiently on uq_campaign_list_item_entity(campaign_list_id, entity_id).
            legacy_ids = [int(r["id"]) for r in list_opp_rows]
            bind.execute(sa.delete(items_t).where(items_t.c.id.in_(legacy_ids)))

            inserts: list[dict[str, Any]] = []
            for target_jid, group_rows in grouped_by_journey.items():
                existing_dj = existing_dj_by_key.get((list_id, target_jid))
                pool = list(group_rows)
                if existing_dj is not None:
                    pool.append(existing_dj)
                pool.sort(key=_sort_key_newest_first, reverse=True)
                winner = pool[0]
                merged_values = _merge_custom_values_q1a(pool)
                if len(pool) > 1:
                    items_merged += len(pool) - 1

                if existing_dj is not None:
                    bind.execute(
                        sa.update(items_t)
                        .where(items_t.c.id == int(existing_dj["id"]))
                        .values(
                            custom_values_json=merged_values,
                            updated_by=winner["updated_by"],
                            updated_time=winner["updated_time"],
                        )
                    )
                else:
                    earliest_created = min(r["created_time"] for r in group_rows)
                    inserts.append(
                        {
                            "public_id": winner["public_id"],
                            "team_id": int(winner["team_id"]),
                            "campaign_list_id": list_id,
                            "entity_type": "DEAL_JOURNEY",
                            "entity_id": target_jid,
                            "custom_values_json": merged_values,
                            "added_by": int(winner["added_by"]),
                            "updated_by": winner["updated_by"],
                            "created_time": earliest_created,
                            "updated_time": winner["updated_time"],
                        }
                    )
                    items_migrated += 1

            if inserts:
                bind.execute(sa.insert(items_t), inserts)

    res = bind.execute(
        sa.update(lists_t)
        .where(lists_t.c.entity_type == "OPPORTUNITY")
        .values(entity_type="DEAL_JOURNEY")
    )
    lists_updated = int(res.rowcount or 0)
    return {
        "lists_updated": lists_updated,
        "items_migrated": items_migrated,
        "items_merged": items_merged,
        "items_skipped": items_skipped,
    }


def downgrade_deal_journey_campaign_lists_to_opportunity(bind: sa.Connection) -> dict[str, int]:
    """Best-effort rollback of DEAL_JOURNEY campaign lists & items back to OPPORTUNITY."""
    required_tables = (
        "crm_campaign_lists",
        "crm_campaign_list_items",
        "crm_customer_deal_journeys",
    )
    if not all(_table_exists(bind, name) for name in required_tables):
        return {"lists_reverted": 0, "items_reverted": 0, "items_dropped": 0}

    meta = sa.MetaData()
    lists_t = sa.Table("crm_campaign_lists", meta, autoload_with=bind)
    items_t = sa.Table("crm_campaign_list_items", meta, autoload_with=bind)
    journeys_t = sa.Table("crm_customer_deal_journeys", meta, autoload_with=bind)

    dj_item_rows = [
        dict(r)
        for r in bind.execute(
            sa.select(
                items_t.c.id,
                items_t.c.public_id,
                items_t.c.team_id,
                items_t.c.campaign_list_id,
                items_t.c.entity_id,
                items_t.c.custom_values_json,
                items_t.c.added_by,
                items_t.c.updated_by,
                items_t.c.created_time,
                items_t.c.updated_time,
            ).where(items_t.c.entity_type == "DEAL_JOURNEY")
        ).mappings()
    ]

    items_reverted = 0
    items_dropped = 0

    if dj_item_rows:
        journey_ids = list({int(r["entity_id"]) for r in dj_item_rows})
        team_ids = list({int(r["team_id"]) for r in dj_item_rows})
        journey_to_opp: dict[tuple[int, int], int] = {}
        for jrow in bind.execute(
            sa.select(journeys_t.c.id, journeys_t.c.team_id, journeys_t.c.primary_opportunity_id).where(
                journeys_t.c.team_id.in_(team_ids),
                journeys_t.c.id.in_(journey_ids),
            )
        ).mappings():
            if jrow["primary_opportunity_id"] is not None:
                journey_to_opp[(int(jrow["team_id"]), int(jrow["id"]))] = int(jrow["primary_opportunity_id"])

        rows_by_list: dict[int, list[dict[str, Any]]] = {}
        for row in dj_item_rows:
            rows_by_list.setdefault(int(row["campaign_list_id"]), []).append(row)

        for list_id, list_rows in rows_by_list.items():
            grouped_by_opp: dict[int, list[dict[str, Any]]] = {}
            for row in list_rows:
                target_oid = journey_to_opp.get((int(row["team_id"]), int(row["entity_id"])))
                if target_oid is None:
                    items_dropped += 1
                    continue
                grouped_by_opp.setdefault(target_oid, []).append(row)

            bind.execute(sa.delete(items_t).where(items_t.c.id.in_([int(r["id"]) for r in list_rows])))
            inserts: list[dict[str, Any]] = []
            for target_oid, group_rows in grouped_by_opp.items():
                group_rows.sort(key=_sort_key_newest_first, reverse=True)
                winner = group_rows[0]
                inserts.append(
                    {
                        "public_id": winner["public_id"],
                        "team_id": int(winner["team_id"]),
                        "campaign_list_id": list_id,
                        "entity_type": "OPPORTUNITY",
                        "entity_id": target_oid,
                        "custom_values_json": _merge_custom_values_q1a(group_rows),
                        "added_by": int(winner["added_by"]),
                        "updated_by": winner["updated_by"],
                        "created_time": min(r["created_time"] for r in group_rows),
                        "updated_time": winner["updated_time"],
                    }
                )
                items_reverted += 1
            if inserts:
                bind.execute(sa.insert(items_t), inserts)

    res = bind.execute(
        sa.update(lists_t)
        .where(lists_t.c.entity_type == "DEAL_JOURNEY")
        .values(entity_type="OPPORTUNITY")
    )
    return {
        "lists_reverted": int(res.rowcount or 0),
        "items_reverted": items_reverted,
        "items_dropped": items_dropped,
    }


def upgrade() -> None:
    migrate_opportunity_campaign_lists_to_deal_journey(op.get_bind())


def downgrade() -> None:
    downgrade_deal_journey_campaign_lists_to_opportunity(op.get_bind())
