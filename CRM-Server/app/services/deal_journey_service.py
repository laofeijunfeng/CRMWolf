import json
import logging
from dataclasses import dataclass
from datetime import date, datetime, time
from typing import Any, Literal

from sqlalchemy.orm import Session

from app.models.deal_journey import (
    CustomerDealJourney,
    CustomerDealJourneyEvent,
    DealJourneyEventType,
    DealJourneySourceType,
    DealJourneyStatus,
)
from app.utils.time import business_now

logger = logging.getLogger(__name__)
JsonObject = dict[str, Any]

DealJourneyRecommendationReason = Literal["no_active", "single_active", "operator_owned", "most_recent"]


@dataclass(frozen=True)
class DealJourneyRecommendation:
    journey: CustomerDealJourney | None
    active_journeys: tuple[CustomerDealJourney, ...]
    reason: DealJourneyRecommendationReason



class OpportunityDealJourneyConflictError(ValueError):
    """Raised when an opportunity changed before an association update committed."""

    def __init__(self, *, opportunity_id: int, expected_version: int, current_version: int) -> None:
        self.opportunity_id = opportunity_id
        self.expected_version = expected_version
        self.current_version = current_version
        super().__init__(
            f"商机已被其他操作更新\uff0c请刷新后重试\uff08期望版本 {expected_version}"
            f"\uff0c当前版本 {current_version}\uff09"
        )


class DealJourneyService:
    def ensure_for_opportunity(
        self,
        db: Session,
        opportunity,
        actor_id: str | None = None,
    ) -> CustomerDealJourney:
        db.flush()
        opportunity = self._lock_opportunity(db, opportunity)
        previous_deal_journey_id = self._positive_int(getattr(opportunity, "deal_journey_id", None))
        journey = None
        if previous_deal_journey_id:
            journey = (
                db.query(CustomerDealJourney)
                .filter(
                    CustomerDealJourney.id == previous_deal_journey_id,
                    CustomerDealJourney.team_id == opportunity.team_id,
                    CustomerDealJourney.customer_id == opportunity.customer_id,
                )
                .populate_existing().with_for_update().one_or_none()
            )

        if journey is None:
            journey = (
                db.query(CustomerDealJourney)
                .filter(
                    CustomerDealJourney.primary_opportunity_id == opportunity.id,
                    CustomerDealJourney.team_id == opportunity.team_id,
                    CustomerDealJourney.customer_id == opportunity.customer_id,
                )
                .populate_existing().with_for_update().one_or_none()
            )

        if journey is None:
            journey = CustomerDealJourney(
                team_id=opportunity.team_id,
                customer_id=opportunity.customer_id,
                primary_opportunity_id=opportunity.id,
                name=opportunity.opportunity_name,
                status=self._status_from_opportunity(opportunity),
                started_at=self._as_datetime(getattr(opportunity, "created_time", None)),
                closed_at=self._closing_time(opportunity) if getattr(opportunity, "status", None) in {1, 2} else None,
                last_event_at=self._as_datetime(getattr(opportunity, "created_time", None)),
            )
            db.add(journey)
            db.flush()

        opportunity.deal_journey_id = journey.id
        if previous_deal_journey_id != int(journey.id):
            self.record_event(
                db,
                deal_journey_id=journey.id,
                team_id=opportunity.team_id,
                customer_id=opportunity.customer_id,
                event_type=DealJourneyEventType.ASSOCIATION_CHANGED,
                source_type=DealJourneySourceType.OPPORTUNITY,
                source_id=opportunity.id,
                event_time=business_now(),
                actor_id=actor_id,
                summary=f"商机已关联业务旅程: {journey.name}",
                metadata={
                    "association_reason": "ENSURE_FOR_OPPORTUNITY",
                    "opportunity_id": opportunity.id,
                    "previous_deal_journey_id": previous_deal_journey_id,
                    "new_deal_journey_id": journey.id,
                },
            )
        return journey

    def associate_opportunity(
        self,
        db: Session,
        opportunity,
        *,
        deal_journey_id: int,
        actor_id: str | None = None,
        association_reason: str = "EXPLICIT_ASSOCIATION",
        expected_version: int | None = None,
    ) -> CustomerDealJourney:
        """Move an opportunity between journeys without rewriting history.

        The opportunity's association is the current routing state. Existing
        contracts, payments, activities, tasks, and commitments keep their
        original journey IDs so the profile can explain what happened before
        and after the move instead of silently changing historical evidence.
        Both sides receive an association event, allowing the old journey to
        be negatively re-projected and the new journey to be populated.
        """
        db.flush()
        opportunity = self._lock_opportunity(db, opportunity)
        current_version = int(getattr(opportunity, "version", 1) or 1)
        if expected_version is not None and current_version != expected_version:
            raise OpportunityDealJourneyConflictError(
                opportunity_id=int(opportunity.id),
                expected_version=expected_version,
                current_version=current_version,
            )

        target = (
            db.query(CustomerDealJourney)
            .filter(
                CustomerDealJourney.id == deal_journey_id,
                CustomerDealJourney.team_id == opportunity.team_id,
                CustomerDealJourney.customer_id == opportunity.customer_id,
            )
            .populate_existing().with_for_update().one_or_none()
        )
        if target is None:
            raise ValueError("目标业务旅程不存在\uff0c或不属于当前客户")
        if target.status == DealJourneyStatus.ARCHIVED:
            raise ValueError("已归档的业务旅程不能关联商机")

        previous_id = self._positive_int(getattr(opportunity, "deal_journey_id", None))
        if previous_id == int(target.id):
            return target

        previous = None
        if previous_id is not None:
            previous = (
                db.query(CustomerDealJourney)
                .filter(
                    CustomerDealJourney.id == previous_id,
                    CustomerDealJourney.team_id == opportunity.team_id,
                    CustomerDealJourney.customer_id == opportunity.customer_id,
                )
                .populate_existing().with_for_update().one_or_none()
            )
            if previous is not None and previous.primary_opportunity_id == opportunity.id:
                previous.primary_opportunity_id = None
                # ``primary_opportunity_id`` is unique.  Flush the release
                # before assigning the target so databases that execute ORM
                # updates in a batch do not transiently see both journeys
                # pointing at the same opportunity during A -> B moves.
                db.flush()

        opportunity.deal_journey_id = target.id
        if target.primary_opportunity_id is None:
            target.primary_opportunity_id = opportunity.id
        opportunity.version = current_version + 1
        db.flush()

        transition = {
            "transition_id": self._transition_id(
                opportunity_id=int(opportunity.id),
                previous_deal_journey_id=previous_id,
                new_deal_journey_id=int(target.id),
                expected_version=expected_version if expected_version is not None else current_version,
            ),
            "association_reason": association_reason,
            "opportunity_id": int(opportunity.id),
            "previous_deal_journey_id": previous_id,
            "new_deal_journey_id": int(target.id),
        }
        if previous is not None:
            self.record_event(
                db,
                deal_journey_id=previous.id,
                team_id=opportunity.team_id,
                customer_id=opportunity.customer_id,
                event_type=DealJourneyEventType.ASSOCIATION_CHANGED,
                source_type=DealJourneySourceType.OPPORTUNITY,
                source_id=opportunity.id,
                event_time=business_now(),
                actor_id=actor_id,
                summary=f"商机已移出业务旅程\uff1a{previous.name}",
                metadata={**transition, "journey_side": "previous"},
            )
        self.record_event(
            db,
            deal_journey_id=target.id,
            team_id=opportunity.team_id,
            customer_id=opportunity.customer_id,
            event_type=DealJourneyEventType.ASSOCIATION_CHANGED,
            source_type=DealJourneySourceType.OPPORTUNITY,
            source_id=opportunity.id,
            event_time=business_now(),
            actor_id=actor_id,
            summary=f"商机已关联业务旅程\uff1a{target.name}",
            metadata={**transition, "journey_side": "new"},
        )
        return target

    def detach_opportunity(
        self,
        db: Session,
        opportunity,
        *,
        actor_id: str | None = None,
        association_reason: str = "EXPLICIT_DETACH",
        expected_version: int | None = None,
    ) -> CustomerDealJourney | None:
        """Remove the current journey association and retain all evidence."""
        db.flush()
        opportunity = self._lock_opportunity(db, opportunity)
        current_version = int(getattr(opportunity, "version", 1) or 1)
        if expected_version is not None and current_version != expected_version:
            raise OpportunityDealJourneyConflictError(
                opportunity_id=int(opportunity.id),
                expected_version=expected_version,
                current_version=current_version,
            )

        previous_id = self._positive_int(getattr(opportunity, "deal_journey_id", None))
        if previous_id is None:
            return None

        previous = (
            db.query(CustomerDealJourney)
            .filter(
                CustomerDealJourney.id == previous_id,
                CustomerDealJourney.team_id == opportunity.team_id,
                CustomerDealJourney.customer_id == opportunity.customer_id,
            )
            .populate_existing().with_for_update().one_or_none()
        )
        if previous is not None and previous.primary_opportunity_id == opportunity.id:
            previous.primary_opportunity_id = None

        opportunity.deal_journey_id = None
        opportunity.version = current_version + 1
        db.flush()
        if previous is not None:
            self.record_event(
                db,
                deal_journey_id=previous.id,
                team_id=opportunity.team_id,
                customer_id=opportunity.customer_id,
                event_type=DealJourneyEventType.ASSOCIATION_CHANGED,
                source_type=DealJourneySourceType.OPPORTUNITY,
                source_id=opportunity.id,
                event_time=business_now(),
                actor_id=actor_id,
                summary=f"商机已解除业务旅程关联\uff1a{previous.name}",
                metadata={
                    "transition_id": self._transition_id(
                        opportunity_id=int(opportunity.id),
                        previous_deal_journey_id=previous_id,
                        new_deal_journey_id=None,
                        expected_version=expected_version if expected_version is not None else current_version,
                    ),
                    "association_reason": association_reason,
                    "opportunity_id": int(opportunity.id),
                    "previous_deal_journey_id": previous_id,
                    "new_deal_journey_id": None,
                    "journey_side": "previous",
                },
            )
        return previous

    @staticmethod
    def _transition_id(
        *,
        opportunity_id: int,
        previous_deal_journey_id: int | None,
        new_deal_journey_id: int | None,
        expected_version: int,
    ) -> str:
        return (
            f"journey-association:{opportunity_id}:"
            f"{previous_deal_journey_id or 0}:{new_deal_journey_id or 0}:{expected_version}"
        )

    @staticmethod
    def _lock_opportunity(db: Session, opportunity):
        """Lock a persisted opportunity when the caller passes an ORM entity.

        Service-level tests and import/replay callers may pass a lightweight
        object, so locking is intentionally best-effort for non-ORM inputs.
        On MySQL this becomes SELECT ... FOR UPDATE; on SQLite it remains a
        normal SELECT because SQLite does not implement row-level locks.
        """
        from app.models.opportunity import Opportunity

        if not isinstance(opportunity, Opportunity):
            return opportunity

        with db.no_autoflush:
            locked = (
                db.query(Opportunity)
                .filter(
                    Opportunity.id == opportunity.id,
                    Opportunity.team_id == opportunity.team_id,
                    Opportunity.customer_id == opportunity.customer_id,
                )
                .populate_existing().with_for_update().one_or_none()
            )
        if locked is None:
            raise ValueError("商机不存在\uff0c或不属于当前客户")
        return locked

    def recommend_for_customer(
        self,
        db: Session,
        customer_id: int,
        team_id: int,
        *,
        operator_user_id: int | str | None = None,
        for_update: bool = False,
    ) -> DealJourneyRecommendation:
        """Deterministic co-sourced DealJourney recommendation for manual forms and Sales Assistant.

        Active set excludes LOST, COMPLETED, ARCHIVED.
        - 0 active -> customer-level (None)
        - 1 active -> preselect it directly
        - 2+ active -> prioritize operator-owned (coalesce(primary_opportunity.owner_id, customer.owner_id)),
          then last_event_at DESC NULLS LAST, updated_time DESC NULLS LAST, id DESC.
        """
        from app.models.customer import Customer
        from app.models.opportunity import Opportunity

        query = db.query(CustomerDealJourney).filter(
            CustomerDealJourney.customer_id == customer_id,
            CustomerDealJourney.team_id == team_id,
            CustomerDealJourney.status.notin_(
                [DealJourneyStatus.LOST, DealJourneyStatus.COMPLETED, DealJourneyStatus.ARCHIVED]
            ),
        )
        if for_update:
            query = query.populate_existing().with_for_update()
        journeys = list(query.all())
        if not journeys:
            return DealJourneyRecommendation(journey=None, active_journeys=(), reason="no_active")
        if len(journeys) == 1:
            return DealJourneyRecommendation(
                journey=journeys[0],
                active_journeys=(journeys[0],),
                reason="single_active",
            )

        customer_owner_row = (
            db.query(Customer.owner_id)
            .filter(Customer.id == customer_id, Customer.team_id == team_id)
            .first()
        )
        customer_owner_id = str(customer_owner_row[0]) if customer_owner_row and customer_owner_row[0] else None
        opp_ids = [int(j.primary_opportunity_id) for j in journeys if j.primary_opportunity_id is not None]
        opp_owners: dict[int, str] = {}
        if opp_ids:
            for opp_id, owner_id in (
                db.query(Opportunity.id, Opportunity.owner_id)
                .filter(Opportunity.team_id == team_id, Opportunity.id.in_(opp_ids))
                .all()
            ):
                if owner_id:
                    opp_owners[int(opp_id)] = str(owner_id)

        operator_str = str(operator_user_id) if operator_user_id is not None and str(operator_user_id).strip() else None
        epoch = datetime.min

        def _effective_owner(journey: CustomerDealJourney) -> str | None:
            if journey.primary_opportunity_id is not None:
                opp_owner = opp_owners.get(int(journey.primary_opportunity_id))
                if opp_owner:
                    return opp_owner
            return customer_owner_id

        def _sort_key(journey: CustomerDealJourney) -> tuple[int, int, datetime, int, datetime, int]:
            owner = _effective_owner(journey)
            is_op_owned = 1 if (operator_str is not None and owner == operator_str) else 0
            has_last_event = 1 if journey.last_event_at is not None else 0
            last_event = journey.last_event_at or epoch
            has_updated = 1 if journey.updated_time is not None else 0
            updated = journey.updated_time or epoch
            return (is_op_owned, has_last_event, last_event, has_updated, updated, int(journey.id or 0))

        ranked = sorted(journeys, key=_sort_key, reverse=True)
        best = ranked[0]
        best_owned = operator_str is not None and _effective_owner(best) == operator_str
        reason: DealJourneyRecommendationReason = "operator_owned" if best_owned else "most_recent"
        return DealJourneyRecommendation(
            journey=best,
            active_journeys=tuple(ranked),
            reason=reason,
        )

    def infer_for_customer(
        self,
        db: Session,
        customer_id: int,
        team_id: int,
        operator_user_id: int | str | None = None,
    ) -> CustomerDealJourney | None:
        db.flush()
        return self.recommend_for_customer(
            db,
            customer_id,
            team_id,
            operator_user_id=operator_user_id,
            for_update=True,
        ).journey

    def record_event(
        self,
        db: Session,
        *,
        deal_journey_id: int | None,
        team_id: int,
        customer_id: int,
        event_type: str,
        source_type: str,
        source_id: int | None,
        event_time: date | datetime | None = None,
        actor_id: str | None = None,
        summary: str | None = None,
        metadata: JsonObject | None = None,
        enqueue_customer_intelligence: bool = True,
    ) -> CustomerDealJourneyEvent | None:
        del enqueue_customer_intelligence
        if not deal_journey_id:
            return None
        # Serialize both source lookup and event insertion with legacy publication.
        # Include caller changes only after the customer fence, then use current
        # locking reads even when this session began its RR snapshot earlier.
        db.flush()
        journey = (
            db.query(CustomerDealJourney)
            .filter(
                CustomerDealJourney.id == deal_journey_id,
                CustomerDealJourney.team_id == team_id,
                CustomerDealJourney.customer_id == customer_id,
            )
            .populate_existing().with_for_update().one_or_none()
        )
        if journey is None:
            raise ValueError("业务旅程不存在\uff0c或不属于当前客户")

        normalized_event_time = self._as_datetime(event_time) or business_now()
        event_query = db.query(CustomerDealJourneyEvent).filter(
            CustomerDealJourneyEvent.team_id == team_id,
            CustomerDealJourneyEvent.customer_id == customer_id,
            CustomerDealJourneyEvent.deal_journey_id == deal_journey_id,
            CustomerDealJourneyEvent.event_type == event_type,
            CustomerDealJourneyEvent.source_type == source_type,
            CustomerDealJourneyEvent.source_id == source_id,
        )
        # A missing range SELECT FOR UPDATE locks the next-key gap on every
        # event index; independent customers can then deadlock while inserting.
        # The customer fence serializes same-customer writers. Resolve IDs
        # without gap locks, then lock only an existing primary-key record.
        association = event_type == DealJourneyEventType.ASSOCIATION_CHANGED and metadata
        desired_metadata = json.dumps(metadata, ensure_ascii=False, sort_keys=True) if association else None
        with db.no_autoflush:
            local_ids = [row[0] for row in event_query.with_entities(CustomerDealJourneyEvent.id).all()]
            committed_ids = []
            if db.get_bind().dialect.name == "mysql" and (association or not local_ids):
                # An earlier RR snapshot may not see a recently committed
                # event. A fresh read-only connection sees it after the
                # customer lock, without locking an absent index gap.
                with db.get_bind().connect() as reader:
                    committed_ids = [row[0] for row in reader.execute(
                        event_query.with_entities(CustomerDealJourneyEvent.id).statement
                    )]
            existing = None
            for event_id in sorted(set(local_ids + committed_ids), reverse=bool(association)):
                candidate = db.query(CustomerDealJourneyEvent).filter_by(
                    id=event_id, team_id=team_id, customer_id=customer_id,
                ).populate_existing().with_for_update().one_or_none()
                if candidate is not None and (not association or candidate.metadata_json == desired_metadata):
                    existing = candidate
                    break
        if existing:
            self._upsert_event_evidence(db, existing)
            return existing

        event = CustomerDealJourneyEvent(
            team_id=team_id,
            deal_journey_id=deal_journey_id,
            customer_id=customer_id,
            event_type=event_type,
            event_time=normalized_event_time,
            source_type=source_type,
            source_id=source_id,
            actor_id=actor_id,
            summary=summary,
            metadata_json=json.dumps(metadata, ensure_ascii=False, sort_keys=True) if metadata else None,
        )
        db.add(event)
        db.flush()
        self._upsert_event_evidence(db, event)

        if journey.last_event_at is None or normalized_event_time > journey.last_event_at:
            journey.last_event_at = normalized_event_time
        self._enqueue_automation_event(db, event, metadata=metadata)
        self._enqueue_collaboration_note_refine(db, event, journey=journey, metadata=metadata)
        return event

    def _upsert_event_evidence(self, db: Session, event: CustomerDealJourneyEvent) -> None:
        try:
            from app.services.customer_vector_document_service import customer_vector_document_service

            # Evidence is a projection-side read model. Isolate it from the
            # journey event transaction so vector indexing/schema drift cannot
            # invalidate the business-flow event itself.
            with db.begin_nested():
                customer_vector_document_service.upsert_deal_journey_event(db, event, commit=False)
        except Exception:
            logger.exception("成交旅程事件证据元数据写入失败: event_id=%s", event.id)

    @staticmethod
    def _enqueue_automation_event(
        db: Session,
        event: CustomerDealJourneyEvent,
        *,
        metadata: JsonObject | None = None,
    ) -> None:
        if (
            event.event_type == DealJourneyEventType.ACTIVITY_ADDED
            and isinstance(metadata, dict)
            and metadata.get("submission_source") == "AUTOMATION"
        ):
            return
        from app.services.automation.events import enqueue_deal_journey_event

        enqueue_deal_journey_event(
            db,
            team_id=int(event.team_id),
            customer_id=int(event.customer_id),
            deal_journey_id=int(event.deal_journey_id),
            event_type=str(event.event_type),
            source_type=str(event.source_type),
            source_id=int(event.source_id) if event.source_id is not None else None,
            event_time=event.event_time,
            actor_id=str(event.actor_id) if event.actor_id is not None else None,
            summary=str(event.summary) if event.summary is not None else None,
            metadata=metadata,
        )

    @staticmethod
    def _enqueue_collaboration_note_refine(
        db: Session,
        event: CustomerDealJourneyEvent,
        *,
        journey: CustomerDealJourney,
        metadata: JsonObject | None = None,
    ) -> None:
        key_event_types = {
            DealJourneyEventType.OPPORTUNITY_STAGE_CHANGED,
            DealJourneyEventType.OPPORTUNITY_WON,
            DealJourneyEventType.OPPORTUNITY_LOST,
            DealJourneyEventType.CONTRACT_SIGNED,
        }
        event_type = str(event.event_type)
        if event_type not in key_event_types:
            return
        if (
            event_type == DealJourneyEventType.OPPORTUNITY_STAGE_CHANGED
            and isinstance(metadata, dict)
            and metadata.get("is_initial_stage") is True
        ):
            return
        if event_type == DealJourneyEventType.OPPORTUNITY_STAGE_CHANGED:
            stage_name = str(metadata.get("stage_name") or "").strip() if isinstance(metadata, dict) else ""
            reason = f"旅程「{journey.name}」推进至{stage_name}" if stage_name else f"旅程「{journey.name}」阶段推进"
        elif event_type == DealJourneyEventType.OPPORTUNITY_WON:
            reason = f"业务旅程赢单\uff08{journey.name}\uff09"
        elif event_type == DealJourneyEventType.OPPORTUNITY_LOST:
            reason = f"业务旅程输单\uff08{journey.name}\uff09"
        else:
            reason = f"合同签约完成\uff08{journey.name}\uff09"
        from app.services.collaboration_note_refine_job_service import (
            collaboration_note_refine_job_service,
        )

        collaboration_note_refine_job_service.enqueue_auto_in_savepoint(
            db,
            team_id=int(event.team_id),
            customer_id=int(event.customer_id),
            trigger_reason=reason,
        )

    def record_opportunity_created(self, db: Session, opportunity, actor_id: str | None = None) -> None:
        journey = self.ensure_for_opportunity(db, opportunity, actor_id)
        self.record_event(
            db,
            deal_journey_id=journey.id,
            team_id=opportunity.team_id,
            customer_id=opportunity.customer_id,
            event_type=DealJourneyEventType.OPPORTUNITY_CREATED,
            source_type=DealJourneySourceType.OPPORTUNITY,
            source_id=opportunity.id,
            event_time=opportunity.created_time,
            actor_id=actor_id,
            summary=f"创建商机\uff1a{opportunity.opportunity_name}",
        )

    def record_opportunity_approved(self, db: Session, opportunity, actor_id: str | None = None) -> None:
        journey = self.ensure_for_opportunity(db, opportunity, actor_id)
        self.record_event(
            db,
            deal_journey_id=journey.id,
            team_id=opportunity.team_id,
            customer_id=opportunity.customer_id,
            event_type=DealJourneyEventType.OPPORTUNITY_APPROVED,
            source_type=DealJourneySourceType.OPPORTUNITY,
            source_id=opportunity.id,
            event_time=business_now(),
            actor_id=actor_id,
            summary=f"商机审批通过\uff1a{opportunity.opportunity_name}",
        )

    def record_opportunity_stage_changed(
        self,
        db: Session,
        opportunity,
        snapshot,
        actor_id: str | None = None,
        *,
        is_initial_stage: bool = False,
    ) -> None:
        journey = self.ensure_for_opportunity(db, opportunity, actor_id)
        self.record_event(
            db,
            deal_journey_id=journey.id,
            team_id=opportunity.team_id,
            customer_id=opportunity.customer_id,
            event_type=DealJourneyEventType.OPPORTUNITY_STAGE_CHANGED,
            source_type=DealJourneySourceType.OPPORTUNITY_STAGE_SNAPSHOT,
            source_id=snapshot.id,
            event_time=snapshot.entered_at,
            actor_id=actor_id,
            summary=f"商机阶段推进到\uff1a{snapshot.stage_name}",
            metadata={
                "stage_name": snapshot.stage_name,
                "win_probability": snapshot.win_probability,
                "template_code": snapshot.template_code,
                "is_initial_stage": is_initial_stage,
            },
        )

    def mark_won(self, db: Session, opportunity, actor_id: str | None = None) -> None:
        journey = self.ensure_for_opportunity(db, opportunity, actor_id)
        journey.status = DealJourneyStatus.WON
        journey.closed_at = None
        self.record_event(
            db,
            deal_journey_id=journey.id,
            team_id=opportunity.team_id,
            customer_id=opportunity.customer_id,
            event_type=DealJourneyEventType.OPPORTUNITY_WON,
            source_type=DealJourneySourceType.OPPORTUNITY,
            source_id=opportunity.id,
            event_time=self._closing_time(opportunity) or business_now(),
            actor_id=actor_id,
            summary=f"商机赢单\uff1a{opportunity.opportunity_name}",
            metadata={"actual_amount": float(opportunity.actual_amount) if opportunity.actual_amount else None},
        )

    def mark_lost(self, db: Session, opportunity, actor_id: str | None = None) -> None:
        journey = self.ensure_for_opportunity(db, opportunity, actor_id)
        closed_at = business_now()
        journey.status = DealJourneyStatus.LOST
        journey.closed_at = closed_at
        self.record_event(
            db,
            deal_journey_id=journey.id,
            team_id=opportunity.team_id,
            customer_id=opportunity.customer_id,
            event_type=DealJourneyEventType.OPPORTUNITY_LOST,
            source_type=DealJourneySourceType.OPPORTUNITY,
            source_id=opportunity.id,
            event_time=closed_at,
            actor_id=actor_id,
            summary=f"商机输单\uff1a{opportunity.opportunity_name}",
            metadata={"loss_reason": opportunity.loss_reason},
        )

    def _status_from_opportunity(self, opportunity: object) -> str:
        status = getattr(opportunity, "status", None)
        if status == 1:
            return DealJourneyStatus.WON
        if status == 2:
            return DealJourneyStatus.LOST
        return DealJourneyStatus.ACTIVE

    def refresh_closure_status(self, db: Session, deal_journey_id: int | None) -> CustomerDealJourney | None:
        if not deal_journey_id:
            return None

        from app.models.contract import Contract, PaymentStatus
        from app.models.opportunity import Opportunity
        from app.models.payment import PaymentPlan, PaymentRecord
        from app.services.customer_analysis_rules import confirmed_payment_record_clause
        from app.services.journey_metric_rules import journey_contract_conditions

        # Resolve only the ownership key before locking: a journey row lock here
        # would invert the customer -> source order used by payment writers.
        with db.no_autoflush:
            owner = db.query(CustomerDealJourney.team_id, CustomerDealJourney.customer_id).filter(
                CustomerDealJourney.id == deal_journey_id,
            ).one_or_none()
        if owner is None:
            return None
        team_id, customer_id = owner
        # Include the caller's source changes in this transaction, then reload
        # the current row under its lock rather than trusting a cached journey.
        db.flush()
        journey = db.query(CustomerDealJourney).filter(
            CustomerDealJourney.id == deal_journey_id,
            CustomerDealJourney.team_id == team_id,
            CustomerDealJourney.customer_id == customer_id,
        ).populate_existing().with_for_update().one_or_none()
        if journey is None:
            return None

        opportunity = None
        if journey.primary_opportunity_id:
            opportunity = db.query(Opportunity).filter(
                Opportunity.id == journey.primary_opportunity_id,
                Opportunity.team_id == team_id,
                Opportunity.customer_id == customer_id,
            ).populate_existing().with_for_update().one_or_none()

        if opportunity and opportunity.status == 2:
            status = DealJourneyStatus.LOST
            closed_at = self._closing_time(opportunity)
            if closed_at is None:
                closed_at = journey.closed_at if journey.status == status else business_now()
        else:
            # Ownership fence on top of the shared scope: the API can only link a
            # contract to a journey of the same customer, so this never drops a
            # real contract (trade-party ones included); it only stops a stray
            # cross-customer link from closing this customer's journey.
            contracts = (
                db.query(Contract)
                .filter(
                    *journey_contract_conditions(team_id=team_id, journey_ids=[int(journey.id)]),
                    Contract.customer_id == customer_id,
                )
                .populate_existing()
                .with_for_update()
                .all()
            )
            if contracts and all(contract.payment_status == PaymentStatus.COMPLETED for contract in contracts):
                confirmed_records = (
                    db.query(PaymentRecord.confirmed_time, PaymentRecord.payment_date)
                    .join(PaymentPlan, PaymentPlan.id == PaymentRecord.payment_plan_id)
                    .join(Contract, Contract.id == PaymentPlan.contract_id)
                    .filter(
                        *journey_contract_conditions(team_id=team_id, journey_ids=[int(journey.id)]),
                        Contract.customer_id == customer_id,
                        PaymentRecord.deal_journey_id == journey.id,
                        PaymentRecord.team_id == team_id,
                        confirmed_payment_record_clause(),
                        PaymentPlan.team_id == team_id,
                    )
                    .with_for_update()
                    .all()
                )
                last_confirmed_at = max(
                    (row.confirmed_time for row in confirmed_records if row.confirmed_time is not None),
                    default=None,
                )
                if last_confirmed_at is None:
                    last_payment_date = max(
                        (row.payment_date for row in confirmed_records if row.payment_date is not None),
                        default=None,
                    )
                    last_confirmed_at = self._as_datetime(last_payment_date)
                status = DealJourneyStatus.COMPLETED
                closed_at = self._as_datetime(last_confirmed_at)
                if closed_at is None:
                    closed_at = journey.closed_at if journey.status == status else business_now()
            else:
                status = DealJourneyStatus.WON if opportunity and opportunity.status == 1 else DealJourneyStatus.ACTIVE
                closed_at = None

        # Shared journey aggregate fields are deliberately not a legacy profile
        # contribution: context derives status from eligible events/opportunity.
        # The source writer advances its own progress; an aggregate replay must
        # neither add a revision nor manufacture a fresh closure timestamp.
        previous_status = str(journey.status or "")
        if journey.status != status:
            journey.status = status
        if journey.closed_at != closed_at:
            journey.closed_at = closed_at
        if previous_status != DealJourneyStatus.COMPLETED and status == DealJourneyStatus.COMPLETED:
            from app.services.collaboration_note_refine_job_service import (
                collaboration_note_refine_job_service,
            )

            collaboration_note_refine_job_service.enqueue_auto_in_savepoint(
                db,
                team_id=int(team_id),
                customer_id=int(customer_id),
                trigger_reason=f"业务旅程回款完成\uff08{journey.name}\uff09",
            )
        return journey

    def _closing_time(self, opportunity: object) -> datetime | None:
        return self._as_datetime(
            getattr(opportunity, "actual_closing_date", None)
            or getattr(opportunity, "last_modified_time", None)
        )

    def _positive_int(self, value: object) -> int | None:
        try:
            parsed = int(value) if value is not None else 0
        except (TypeError, ValueError):
            return None
        return parsed if parsed > 0 else None

    def _as_datetime(self, value: date | datetime | None) -> datetime | None:
        if value is None:
            return None
        if isinstance(value, datetime):
            return value
        if isinstance(value, date):
            return datetime.combine(value, time.min)
        return None


deal_journey_service = DealJourneyService()
