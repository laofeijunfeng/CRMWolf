"""Team-scoped persistence queries for contract revoke requests."""
from sqlalchemy import func
from sqlalchemy.orm import Session

from app.constants.approval_phase import ApprovalPhase
from app.models.contract import Contract
from app.models.contract_change import ContractChangeRequest
from app.models.contract_revoke import ContractRevokeRequest
from app.models.invoice import InvoiceApplication, InvoiceApplicationStatus
from app.models.license_application import LicenseApplication, LicenseApplicationStatus
from app.models.payment import PaymentPlan, PaymentPlanStatus, PaymentRecord

PENDING_GUARD = "pending"


class ContractRevokeCRUD:
    def get_by_id(self, db: Session, revoke_id: int, team_id: int) -> ContractRevokeRequest | None:
        return db.query(ContractRevokeRequest).filter(
            ContractRevokeRequest.id == revoke_id,
            ContractRevokeRequest.team_id == team_id,
            ContractRevokeRequest.deleted_at.is_(None),
        ).first()

    def get_by_ids(self, db: Session, revoke_ids: list[int], team_id: int) -> list[ContractRevokeRequest]:
        if not revoke_ids:
            return []
        return db.query(ContractRevokeRequest).filter(
            ContractRevokeRequest.id.in_(revoke_ids),
            ContractRevokeRequest.team_id == team_id,
            ContractRevokeRequest.deleted_at.is_(None),
        ).all()

    def get_pending(self, db: Session, team_id: int, contract_id: int) -> ContractRevokeRequest | None:
        return db.query(ContractRevokeRequest).filter(
            ContractRevokeRequest.team_id == team_id,
            ContractRevokeRequest.contract_id == contract_id,
            ContractRevokeRequest.pending_guard == PENDING_GUARD,
            ContractRevokeRequest.deleted_at.is_(None),
        ).first()

    def count_pending(
        self,
        db: Session,
        team_id: int,
        contract_id: int,
        *,
        exclude_revoke_id: int | None = None,
    ) -> int:
        query = db.query(func.count(ContractRevokeRequest.id)).filter(
            ContractRevokeRequest.team_id == team_id,
            ContractRevokeRequest.contract_id == contract_id,
            ContractRevokeRequest.pending_guard == PENDING_GUARD,
            ContractRevokeRequest.deleted_at.is_(None),
        )
        if exclude_revoke_id is not None:
            query = query.filter(ContractRevokeRequest.id != exclude_revoke_id)
        return int(query.scalar() or 0)

    def list_by_contract(self, db: Session, team_id: int, contract_id: int) -> list[ContractRevokeRequest]:
        return db.query(ContractRevokeRequest).filter(
            ContractRevokeRequest.team_id == team_id,
            ContractRevokeRequest.contract_id == contract_id,
            ContractRevokeRequest.deleted_at.is_(None),
        ).order_by(ContractRevokeRequest.created_time.desc(), ContractRevokeRequest.id.desc()).all()

    def get_active_contract(self, db: Session, contract_id: int, team_id: int) -> Contract | None:
        return db.query(Contract).filter(
            Contract.id == contract_id,
            Contract.team_id == team_id,
            Contract.deleted_at.is_(None),
        ).first()

    def lock_active_contract(self, db: Session, contract_id: int, team_id: int) -> Contract | None:
        return db.query(Contract).filter(
            Contract.id == contract_id,
            Contract.team_id == team_id,
            Contract.deleted_at.is_(None),
        ).populate_existing().with_for_update().first()

    def blocking_payment_record_count(self, db: Session, team_id: int, contract_id: int) -> int:
        """Count non-rejected payment records linked to this contract."""
        return int(
            db.query(func.count(PaymentRecord.id)).join(
                PaymentPlan, PaymentPlan.id == PaymentRecord.payment_plan_id,
            ).filter(
                PaymentPlan.contract_id == contract_id,
                PaymentPlan.team_id == team_id,
                PaymentRecord.team_id == team_id,
                PaymentRecord.approval_phase != ApprovalPhase.REJECTED.value,
            ).scalar()
            or 0
        )

    def blocking_invoice_count(self, db: Session, team_id: int, contract_id: int) -> int:
        """Count non-rejected invoice applications linked to this contract."""
        return int(
            db.query(func.count(InvoiceApplication.id)).filter(
                InvoiceApplication.contract_id == contract_id,
                InvoiceApplication.team_id == team_id,
                InvoiceApplication.status != InvoiceApplicationStatus.REJECTED,
            ).scalar()
            or 0
        )

    def blocking_license_count(self, db: Session, team_id: int, contract_id: int) -> int:
        """Count non-rejected license applications linked to this contract."""
        return int(
            db.query(func.count(LicenseApplication.id)).filter(
                LicenseApplication.contract_id == contract_id,
                LicenseApplication.team_id == team_id,
                LicenseApplication.status != LicenseApplicationStatus.REJECTED,
            ).scalar()
            or 0
        )

    def pending_change_count(self, db: Session, team_id: int, contract_id: int) -> int:
        """Count pending contract change requests for this contract."""
        return int(
            db.query(func.count(ContractChangeRequest.id)).filter(
                ContractChangeRequest.contract_id == contract_id,
                ContractChangeRequest.team_id == team_id,
                ContractChangeRequest.pending_guard == PENDING_GUARD,
                ContractChangeRequest.deleted_at.is_(None),
            ).scalar()
            or 0
        )

    def pending_payment_plan_count(self, db: Session, team_id: int, contract_id: int) -> int:
        """Count uncompleted, non-invalidated payment plans that will be invalidated on revoke."""
        return int(
            db.query(func.count(PaymentPlan.id)).filter(
                PaymentPlan.contract_id == contract_id,
                PaymentPlan.team_id == team_id,
                PaymentPlan.status.notin_([PaymentPlanStatus.COMPLETED, PaymentPlanStatus.INVALIDATED]),
            ).scalar()
            or 0
        )

    def invalidate_uncompleted_payment_plans(self, db: Session, team_id: int, contract_id: int) -> int:
        """Mark all uncompleted payment plans for this contract as INVALIDATED."""
        plans = db.query(PaymentPlan).filter(
            PaymentPlan.contract_id == contract_id,
            PaymentPlan.team_id == team_id,
            PaymentPlan.status.notin_([PaymentPlanStatus.COMPLETED, PaymentPlanStatus.INVALIDATED]),
        ).all()
        for plan in plans:
            plan.status = PaymentPlanStatus.INVALIDATED
        return len(plans)


contract_revoke_crud = ContractRevokeCRUD()
