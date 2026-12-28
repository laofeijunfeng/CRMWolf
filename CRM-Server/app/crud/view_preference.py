import json
from uuid import uuid4

from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.models.view_preference import ViewPreference, ViewPreferenceScope
from app.schemas.view_preference import ViewPreferenceColumn, ViewPreferenceConfig

CUSTOMERS_WARNING_SEED_KEY = "seed:customers_warning_views_v1"
TEAM_SCOPE_USER_ID = 0

_SEEDED_CUSTOM_VIEWS: dict[str, tuple[tuple[str, ViewPreferenceConfig], ...]] = {
    "customers.list": (
        (
            "大客户沉睡预警",
            ViewPreferenceConfig(
                version=1,
                columns=[
                    ViewPreferenceColumn(key="total_contract_amount", visible=True),
                    ViewPreferenceColumn(key="days_since_last_touchpoint", visible=True),
                    ViewPreferenceColumn(key="last_touchpoint_at", visible=True),
                ],
                sorts=[{"field": "days_since_last_touchpoint", "direction": "desc"}],
                filters=[
                    {"field": "total_contract_amount", "op": "gte", "value": 500000},
                    {"field": "days_since_last_touchpoint", "op": "gte", "value": 30},
                ],
            ),
        ),
        (
            "在途商机停滞",
            ViewPreferenceConfig(
                version=1,
                columns=[
                    ViewPreferenceColumn(key="open_opportunity_count", visible=True),
                    ViewPreferenceColumn(key="open_opportunity_amount", visible=True),
                    ViewPreferenceColumn(key="days_since_last_touchpoint", visible=True),
                ],
                sorts=[{"field": "open_opportunity_amount", "direction": "desc"}],
                filters=[
                    {"field": "open_opportunity_count", "op": "gte", "value": 1},
                    {"field": "days_since_last_touchpoint", "op": "gte", "value": 14},
                ],
            ),
        ),
        (
            "有逾期回款",
            ViewPreferenceConfig(
                version=1,
                columns=[
                    ViewPreferenceColumn(key="payment_health_status", visible=True),
                    ViewPreferenceColumn(key="overdue_payment_amount", visible=True),
                    ViewPreferenceColumn(key="pending_payment_amount", visible=True),
                ],
                sorts=[{"field": "overdue_payment_amount", "direction": "desc"}],
                filters=[
                    {"field": "payment_health_status", "op": "in", "value": ["OVERDUE"]},
                ],
            ),
        ),
    ),
}


class ViewPreferenceCRUD:
    @staticmethod
    def _normalize_scope(scope: str) -> str:
        return ViewPreferenceScope.TEAM.value if scope == ViewPreferenceScope.TEAM.value else ViewPreferenceScope.PERSONAL.value

    @staticmethod
    def _target_user_id(scope: str, user_id: int) -> int:
        return user_id if scope == ViewPreferenceScope.PERSONAL.value else TEAM_SCOPE_USER_ID

    def get(
        self,
        db: Session,
        *,
        team_id: int,
        view_key: str,
        scope: str,
        user_id: int,
        preference_key: str = "default",
    ) -> ViewPreference | None:
        return db.query(ViewPreference).filter(
            ViewPreference.team_id == team_id,
            ViewPreference.view_key == view_key,
            ViewPreference.scope == scope,
            ViewPreference.user_id == user_id,
            ViewPreference.preference_key == preference_key,
        ).first()

    def get_personal(self, db: Session, *, team_id: int, view_key: str, user_id: int) -> ViewPreference | None:
        return self.get(
            db,
            team_id=team_id,
            view_key=view_key,
            scope=ViewPreferenceScope.PERSONAL.value,
            user_id=user_id,
        )

    def get_team(self, db: Session, *, team_id: int, view_key: str) -> ViewPreference | None:
        return self.get(
            db,
            team_id=team_id,
            view_key=view_key,
            scope=ViewPreferenceScope.TEAM.value,
            user_id=0,
        )

    def upsert(
        self,
        db: Session,
        *,
        team_id: int,
        user_id: int,
        view_key: str,
        scope: str,
        config: ViewPreferenceConfig,
        actor_id: int,
        name: str | None = None,
        is_default: bool = True,
    ) -> ViewPreference:
        owner_user_id = user_id if scope == ViewPreferenceScope.PERSONAL.value else 0
        serialized_config = config.model_dump_json()
        existing = self.get(
            db,
            team_id=team_id,
            view_key=view_key,
            scope=scope,
            user_id=owner_user_id,
            preference_key="default",
        )

        if existing:
            existing.config_json = serialized_config
            existing.updated_by = actor_id
            existing.name = name
            existing.is_default = 1 if is_default else 0
            db.commit()
            db.refresh(existing)
            return existing

        preference = ViewPreference(
            team_id=team_id,
            user_id=owner_user_id,
            view_key=view_key,
            scope=scope,
            preference_key="default",
            name=name,
            is_default=1 if is_default else 0,
            config_json=serialized_config,
            created_by=actor_id,
            updated_by=actor_id,
        )
        db.add(preference)
        db.commit()
        db.refresh(preference)
        return preference

    def delete(self, db: Session, *, team_id: int, view_key: str, scope: str, user_id: int) -> bool:
        owner_user_id = user_id if scope == ViewPreferenceScope.PERSONAL.value else 0
        preference = self.get(
            db,
            team_id=team_id,
            view_key=view_key,
            scope=scope,
            user_id=owner_user_id,
            preference_key="default",
        )
        if not preference:
            return False
        db.delete(preference)
        db.commit()
        return True

    def ensure_seeded_custom_views(
        self,
        db: Session,
        *,
        team_id: int,
        view_key: str,
        user_id: int,
    ) -> None:
        templates = _SEEDED_CUSTOM_VIEWS.get(view_key)
        if not templates:
            return

        existing_sentinel = self.get(
            db,
            team_id=team_id,
            view_key=view_key,
            scope=ViewPreferenceScope.PERSONAL.value,
            user_id=user_id,
            preference_key=CUSTOMERS_WARNING_SEED_KEY,
        )
        if existing_sentinel is not None:
            return

        sentinel = ViewPreference(
            team_id=team_id,
            user_id=user_id,
            view_key=view_key,
            scope=ViewPreferenceScope.PERSONAL.value,
            preference_key=CUSTOMERS_WARNING_SEED_KEY,
            name=None,
            is_default=1,
            config_json=ViewPreferenceConfig(version=1).model_dump_json(),
            created_by=user_id,
            updated_by=user_id,
        )
        try:
            db.add(sentinel)
            db.flush()

            created: list[ViewPreference] = []
            for name, config in templates:
                preference = ViewPreference(
                    team_id=team_id,
                    user_id=user_id,
                    view_key=view_key,
                    scope=ViewPreferenceScope.PERSONAL.value,
                    preference_key=f"custom:pending:{uuid4().hex}",
                    name=name,
                    is_default=0,
                    sort_order=None,
                    config_json=config.model_dump_json(),
                    created_by=user_id,
                    updated_by=user_id,
                )
                db.add(preference)
                created.append(preference)

            db.flush()
            for preference in created:
                preference.preference_key = f"custom:{preference.id}"
            db.commit()
        except IntegrityError:
            db.rollback()

    def list_custom_views(self, db: Session, *, team_id: int, view_key: str, user_id: int) -> list[ViewPreference]:
        team_views = (
            db.query(ViewPreference)
            .filter(
                ViewPreference.team_id == team_id,
                ViewPreference.view_key == view_key,
                ViewPreference.scope == ViewPreferenceScope.TEAM.value,
                ViewPreference.user_id == TEAM_SCOPE_USER_ID,
                ViewPreference.is_default == 0,
            )
            .order_by(ViewPreference.sort_order.is_(None), ViewPreference.sort_order.asc(), ViewPreference.id.asc())
            .all()
        )
        personal_views = (
            db.query(ViewPreference)
            .filter(
                ViewPreference.team_id == team_id,
                ViewPreference.view_key == view_key,
                ViewPreference.scope == ViewPreferenceScope.PERSONAL.value,
                ViewPreference.user_id == user_id,
                ViewPreference.is_default == 0,
            )
            .order_by(ViewPreference.sort_order.is_(None), ViewPreference.sort_order.asc(), ViewPreference.id.asc())
            .all()
        )
        return [*team_views, *personal_views]

    def create_custom_view(
        self,
        db: Session,
        *,
        team_id: int,
        view_key: str,
        user_id: int,
        config: ViewPreferenceConfig,
        actor_id: int,
        name: str,
        scope: str = ViewPreferenceScope.PERSONAL.value,
    ) -> ViewPreference:
        normalized_scope = self._normalize_scope(scope)
        target_user_id = self._target_user_id(normalized_scope, user_id)
        preference = ViewPreference(
            team_id=team_id,
            user_id=target_user_id,
            view_key=view_key,
            scope=normalized_scope,
            preference_key=f"custom:pending:{uuid4().hex}",
            name=name,
            is_default=0,
            config_json=config.model_dump_json(),
            created_by=actor_id,
            updated_by=actor_id,
        )
        db.add(preference)
        db.commit()
        preference.preference_key = f"custom:{preference.id}"
        db.commit()
        db.refresh(preference)
        return preference

    def get_custom_view_by_id(
        self,
        db: Session,
        *,
        team_id: int,
        view_key: str,
        preference_id: int,
    ) -> ViewPreference | None:
        return (
            db.query(ViewPreference)
            .filter(
                ViewPreference.id == preference_id,
                ViewPreference.team_id == team_id,
                ViewPreference.view_key == view_key,
                ViewPreference.is_default == 0,
            )
            .first()
        )

    def get_custom_view(
        self,
        db: Session,
        *,
        team_id: int,
        view_key: str,
        user_id: int,
        preference_id: int,
    ) -> ViewPreference | None:
        return (
            db.query(ViewPreference)
            .filter(
                ViewPreference.id == preference_id,
                ViewPreference.team_id == team_id,
                ViewPreference.view_key == view_key,
                ViewPreference.scope == ViewPreferenceScope.PERSONAL.value,
                ViewPreference.user_id == user_id,
                ViewPreference.is_default == 0,
            )
            .first()
        )

    def update_custom_view_record(
        self,
        db: Session,
        *,
        preference: ViewPreference,
        actor_id: int,
        name: str | None = None,
        config: ViewPreferenceConfig | None = None,
        sort_order: int | None = None,
    ) -> ViewPreference:
        if name is not None:
            preference.name = name
        if config is not None:
            preference.config_json = config.model_dump_json()
        if sort_order is not None:
            preference.sort_order = sort_order
        preference.updated_by = actor_id
        db.commit()
        db.refresh(preference)
        return preference

    def update_custom_view(
        self,
        db: Session,
        *,
        team_id: int,
        view_key: str,
        user_id: int,
        preference_id: int,
        actor_id: int,
        name: str | None = None,
        config: ViewPreferenceConfig | None = None,
        sort_order: int | None = None,
    ) -> ViewPreference | None:
        preference = self.get_custom_view(
            db,
            team_id=team_id,
            view_key=view_key,
            user_id=user_id,
            preference_id=preference_id,
        )
        if not preference:
            return None
        return self.update_custom_view_record(
            db,
            preference=preference,
            actor_id=actor_id,
            name=name,
            config=config,
            sort_order=sort_order,
        )

    def delete_custom_view_record(self, db: Session, *, preference: ViewPreference) -> None:
        db.delete(preference)
        db.commit()

    def delete_custom_view(
        self,
        db: Session,
        *,
        team_id: int,
        view_key: str,
        user_id: int,
        preference_id: int,
    ) -> bool:
        preference = self.get_custom_view(
            db,
            team_id=team_id,
            view_key=view_key,
            user_id=user_id,
            preference_id=preference_id,
        )
        if not preference:
            return False
        self.delete_custom_view_record(db, preference=preference)
        return True


def parse_config(config_json: str) -> ViewPreferenceConfig:
    return ViewPreferenceConfig(**json.loads(config_json))


view_preference_crud = ViewPreferenceCRUD()
