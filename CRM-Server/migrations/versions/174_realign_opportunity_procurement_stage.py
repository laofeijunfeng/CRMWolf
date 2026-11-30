"""Move in-progress opportunities onto the start stage of their own procurement method (CRM-192).

Before CRM-192, editing an opportunity's procurement method left its current stage on the old
method, so it could no longer advance. Each such opportunity enters the new method's default start
stage (else its first stage by sort_order). The old snapshot is closed, not deleted. Won/lost
opportunities and methods without stages in the opportunity's team are skipped. Rerunning finds no
mismatched rows, so the repair is idempotent.

Revision ID: 174_realign_opportunity_procurement_stage
Revises: 173_long_transcript_text
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

from app.utils.time import business_now

revision: str = "174_realign_opportunity_procurement_stage"
down_revision: str | None = "173_long_transcript_text"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

_snapshots = sa.Table(
    "crm_opportunity_stage_snapshots",
    sa.MetaData(),
    sa.Column("id", sa.BigInteger, primary_key=True),
    sa.Column("team_id", sa.BigInteger),
    sa.Column("opportunity_id", sa.BigInteger),
    sa.Column("procurement_stage_template_id", sa.BigInteger),
    sa.Column("stage_name", sa.String),
    sa.Column("win_probability", sa.Integer),
    sa.Column("template_sort_order", sa.Integer),
    sa.Column("template_code", sa.String),
    sa.Column("snapshot_version", sa.Integer),
    sa.Column("entered_at", sa.DateTime),
)


def upgrade() -> None:
    conn = op.get_bind()
    stuck = conn.execute(
        sa.text(
            "SELECT o.id, o.team_id, o.procurement_method_id, o.current_stage_snapshot_id "
            "FROM crm_opportunities o "
            "JOIN crm_opportunity_stage_snapshots s "
            "  ON s.id = o.current_stage_snapshot_id AND s.team_id = o.team_id "
            "JOIN crm_procurement_stage_templates t ON t.id = s.procurement_stage_template_id "
            "WHERE o.status = 0 AND o.procurement_method_id IS NOT NULL "
            "AND t.procurement_method_id <> o.procurement_method_id "
            "ORDER BY o.id"
        )
    ).fetchall()

    for opportunity in stuck:
        stage = conn.execute(
            sa.text(
                "SELECT id, stage_name, win_probability, sort_order, template_code, version "
                "FROM crm_procurement_stage_templates "
                "WHERE procurement_method_id = :method_id AND team_id = :team_id "
                "ORDER BY is_default_start DESC, sort_order, id LIMIT 1"
            ),
            {"method_id": opportunity.procurement_method_id, "team_id": opportunity.team_id},
        ).first()
        if stage is None:
            continue
        now = business_now()
        conn.execute(
            sa.text(
                "UPDATE crm_opportunity_stage_snapshots SET exited_at = :now "
                "WHERE id = :snapshot_id AND team_id = :team_id AND exited_at IS NULL"
            ),
            {"now": now, "snapshot_id": opportunity.current_stage_snapshot_id, "team_id": opportunity.team_id},
        )
        snapshot_id = conn.execute(
            _snapshots.insert().values(
                team_id=opportunity.team_id,
                opportunity_id=opportunity.id,
                procurement_stage_template_id=stage.id,
                stage_name=stage.stage_name,
                win_probability=stage.win_probability,
                template_sort_order=stage.sort_order,
                template_code=stage.template_code,
                snapshot_version=stage.version,
                entered_at=now,
            )
        ).inserted_primary_key[0]
        conn.execute(
            sa.text(
                "UPDATE crm_opportunities SET current_stage_snapshot_id = :snapshot_id, "
                "current_stage_name = :stage_name, current_win_probability = :win_probability, "
                "current_stage_entered_at = :now, win_probability = :win_probability, "
                "version = version + 1 "
                "WHERE id = :opportunity_id AND team_id = :team_id"
            ),
            {
                "snapshot_id": snapshot_id,
                "stage_name": stage.stage_name,
                "win_probability": stage.win_probability,
                "now": now,
                "opportunity_id": opportunity.id,
                "team_id": opportunity.team_id,
            },
        )


def downgrade() -> None:
    # The previous stage stays in history as a closed snapshot; pointing an opportunity back at a
    # stage of another procurement method would recreate the stuck state. Intentionally irreversible.
    pass
