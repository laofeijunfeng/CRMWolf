"""Contract revoke requests: submit through the contract approval flow, apply on final approval."""
from dataclasses import dataclass

from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.constants.approval_phase import ApprovalPhase
from app.constants.business_types import BusinessType
from app.crud.contract_revoke import PENDING_GUARD, contract_revoke_crud
from app.models.contract import Contract, ContractStatus
from app.models.contract_revoke import ContractRevokeRequest
from app.models.deal_journey import DealJourneyEventType, DealJourneySourceType
from app.services.approval_transaction_manager import approval_transaction_manager
from app.services.file_storage import FileStorageError, file_storage_service
from app.utils.time import business_now

PENDING_REVOKE_MESSAGE = "已有一条撤销申请在审批中，审批结束前不能再次发起"


class ContractRevokeError(ValueError):
    """Business rule violation; message is safe to show to the user."""


class ContractNotFoundError(LookupError):
    """Contract is missing, deleted or belongs to another team."""


@dataclass(frozen=True)
class ContractRevokeAttachment:
    filename: str
    content: bytes
    content_type: str | None


@dataclass(frozen=True)
class ContractRevokeFulfillmentSnapshot:
    payment_record_count: int
    invoice_count: int
    license_count: int
    pending_change_count: int
    pending_revoke_count: int
    pending_payment_plan_count: int

    def to_dict(self) -> dict[str, int]:
        return {
            "payment_record_count": self.payment_record_count,
            "invoice_count": self.invoice_count,
            "license_count": self.license_count,
            "pending_change_count": self.pending_change_count,
            "pending_revoke_count": self.pending_revoke_count,
            "pending_payment_plan_count": self.pending_payment_plan_count,
        }

    def first_blocker(self) -> str | None:
        if self.payment_record_count > 0:
            return "该合同已有有效回款记录，不可撤销"
        if self.invoice_count > 0:
            return "该合同已有有效开票申请，不可撤销"
        if self.license_count > 0:
            return "该合同已有有效 License 申请，不可撤销"
        if self.pending_change_count > 0:
            return "该合同存在审批中的变更申请，请待变更审批结束后再发起撤销"
        if self.pending_revoke_count > 0:
            return PENDING_REVOKE_MESSAGE
        return None


class ContractRevokeService:
    def get_pending(self, db: Session, team_id: int, contract_id: int) -> ContractRevokeRequest | None:
        return contract_revoke_crud.get_pending(db, team_id, contract_id)

    def list_history(self, db: Session, team_id: int, contract_id: int) -> list[ContractRevokeRequest]:
        return contract_revoke_crud.list_by_contract(db, team_id, contract_id)

    def get_fulfillment_snapshot(
        self,
        db: Session,
        team_id: int,
        contract_id: int,
        *,
        exclude_revoke_id: int | None = None,
    ) -> ContractRevokeFulfillmentSnapshot:
        return ContractRevokeFulfillmentSnapshot(
            payment_record_count=contract_revoke_crud.blocking_payment_record_count(db, team_id, contract_id),
            invoice_count=contract_revoke_crud.blocking_invoice_count(db, team_id, contract_id),
            license_count=contract_revoke_crud.blocking_license_count(db, team_id, contract_id),
            pending_change_count=contract_revoke_crud.pending_change_count(db, team_id, contract_id),
            pending_revoke_count=contract_revoke_crud.count_pending(
                db, team_id, contract_id, exclude_revoke_id=exclude_revoke_id,
            ),
            pending_payment_plan_count=contract_revoke_crud.pending_payment_plan_count(db, team_id, contract_id),
        )

    @staticmethod
    def is_initiator(contract: Contract, actor_id: str) -> bool:
        actor = str(actor_id)
        if str(contract.creator_id) == actor:
            return True
        return contract.owner_id is not None and str(contract.owner_id) == actor

    def evaluate_request_eligibility(
        self,
        db: Session,
        contract: Contract,
        actor_id: str,
    ) -> tuple[bool, str | None, ContractRevokeFulfillmentSnapshot]:
        """Return (can_request_revoke, disabled_reason, fulfillment_snapshot)."""
        snapshot = self.get_fulfillment_snapshot(db, contract.team_id, contract.id)
        status_reason = self._status_ineligibility(contract, actor_id)
        if status_reason is not None:
            return False, status_reason, snapshot
        blocker = snapshot.first_blocker()
        if blocker is not None:
            return False, blocker, snapshot
        return True, None, snapshot

    def create_request(
        self,
        db: Session,
        *,
        team_id: int,
        contract_id: int,
        actor_id: str,
        actor_name: str,
        reason: str,
        attachment: ContractRevokeAttachment | None = None,
    ) -> ContractRevokeRequest:
        contract = contract_revoke_crud.get_active_contract(db, contract_id, team_id)
        if contract is None:
            raise ContractNotFoundError("合同不存在")
        reason = reason.strip()
        if not reason:
            raise ContractRevokeError("请填写撤销原因")

        attachment_path: str | None = None
        if attachment is not None:
            try:
                attachment_path = file_storage_service.save_contract_revoke_file(
                    team_id=team_id,
                    contract_id=contract_id,
                    filename=attachment.filename,
                    content=attachment.content,
                )
            except FileStorageError as error:
                raise ContractRevokeError(str(error)) from error

        match_kwargs: dict = {"amount": contract.total_amount, "license_type": contract.license_type}

        def create_revoke() -> ContractRevokeRequest:
            locked = contract_revoke_crud.lock_active_contract(db, contract_id, team_id)
            if locked is None:
                raise ContractRevokeError("合同不存在")
            can_request, disabled_reason, snapshot = self.evaluate_request_eligibility(db, locked, actor_id)
            if not can_request:
                raise ContractRevokeError(disabled_reason or "当前合同不可发起撤销")

            revoke = ContractRevokeRequest(
                team_id=team_id,
                contract_id=contract_id,
                creator_id=actor_id,
                reason=reason,
                approval_phase=ApprovalPhase.DRAFT.value,
                pending_guard=PENDING_GUARD,
                fulfillment_snapshot_json=snapshot.to_dict(),
                attachment_path=attachment_path,
                attachment_name=attachment.filename if attachment else None,
                attachment_size=len(attachment.content) if attachment else None,
                attachment_mime_type=attachment.content_type if attachment else None,
            )
            db.add(revoke)
            try:
                db.flush()
            except IntegrityError as error:
                raise ContractRevokeError(PENDING_REVOKE_MESSAGE) from error
            match_kwargs["amount"] = locked.total_amount
            match_kwargs["license_type"] = locked.license_type
            return revoke

        revoke, _approval, error = approval_transaction_manager.create_with_approval(
            db,
            BusinessType.CONTRACT_REVOKE,
            create_revoke,
            match_kwargs,
            submitter_id=actor_id,
            submitter_name=actor_name,
            team_id=team_id,
            rollback_on_no_flow=True,
        )
        if revoke is None:
            if attachment_path:
                file_storage_service.delete_file(attachment_path)
            raise ContractRevokeError(error or "合同撤销提交失败")
        return revoke

    def apply_approved_revoke(self, db: Session, revoke: ContractRevokeRequest) -> None:
        """Apply final approval to the contract under a row lock; caller owns the transaction."""
        contract = contract_revoke_crud.lock_active_contract(db, revoke.contract_id, revoke.team_id)
        if contract is None:
            raise ValueError("合同不存在，无法应用合同撤销")
        if contract.approval_phase != ApprovalPhase.APPROVED.value:
            raise ValueError("只有审批通过的合同可以撤销")
        if contract.status == ContractStatus.REVOKED:
            raise ValueError("该合同已撤销，无需重复生效")
        if contract.status == ContractStatus.TERMINATED:
            raise ValueError("已终止的合同不能撤销")

        snapshot = self.get_fulfillment_snapshot(
            db,
            revoke.team_id,
            revoke.contract_id,
            exclude_revoke_id=revoke.id,
        )
        blocker = snapshot.first_blocker()
        if blocker is not None:
            raise ValueError(blocker)

        contract_revoke_crud.invalidate_uncompleted_payment_plans(db, revoke.team_id, revoke.contract_id)
        now = business_now()
        contract.status = ContractStatus.REVOKED
        contract.revoked_at = now
        revoke.pending_guard = None
        revoke.applied_at = now

        if contract.deal_journey_id:
            from app.services.deal_journey_service import deal_journey_service
            deal_journey_service.record_event(
                db,
                deal_journey_id=contract.deal_journey_id,
                team_id=contract.team_id,
                customer_id=contract.customer_id,
                event_type=DealJourneyEventType.CONTRACT_REVOKED,
                source_type=DealJourneySourceType.CONTRACT,
                source_id=contract.id,
                event_time=now,
                actor_id=revoke.creator_id,
                summary=f"合同已撤销：{contract.contract_name}",
            )
            # The revoked contract leaves the journey's scope (it no longer has to
            # be paid); re-derive the journey status now instead of waiting for
            # the next payment event (CRM-311).
            deal_journey_service.refresh_closure_status(db, contract.deal_journey_id)

    def release_pending(self, revoke: ContractRevokeRequest) -> None:
        revoke.pending_guard = None

    def _status_ineligibility(self, contract: Contract, actor_id: str) -> str | None:
        if contract.approval_phase != ApprovalPhase.APPROVED.value:
            return "只有审批通过的合同可以发起撤销"
        if contract.status == ContractStatus.REVOKED:
            return "该合同已撤销"
        if contract.status == ContractStatus.TERMINATED:
            return "已终止的合同不能发起撤销"
        if not self.is_initiator(contract, actor_id):
            return "仅合同创建人或负责人可以发起撤销"
        return None


contract_revoke_service = ContractRevokeService()
