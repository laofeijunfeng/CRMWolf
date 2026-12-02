"""Persistence model for immutable contract revoke requests."""

from sqlalchemy import JSON, BigInteger, Column, DateTime, ForeignKey, Index, Integer, String, Text, UniqueConstraint

from app.constants.approval_phase import ApprovalPhase
from app.core.database import Base
from app.utils.time import business_now


class ContractRevokeRequest(Base):
    __tablename__ = "crm_contract_revokes"

    id = Column(BigInteger().with_variant(Integer, "sqlite"), primary_key=True, autoincrement=True, comment="主键")
    team_id = Column(BigInteger, nullable=False, comment="团队ID")
    contract_id = Column(
        BigInteger,
        ForeignKey("crm_contracts.id", ondelete="CASCADE"),
        nullable=False,
        comment="原合同ID",
    )
    creator_id = Column(String(100), nullable=False, comment="申请人系统用户ID")
    reason = Column(Text, nullable=False, comment="撤销原因")
    approval_phase = Column(
        String(20),
        nullable=False,
        default=ApprovalPhase.DRAFT.value,
        server_default=ApprovalPhase.DRAFT.value,
        comment="审批流程状态：draft/pending_review/approved/rejected",
    )
    pending_guard = Column(
        String(20),
        nullable=True,
        comment="待审批唯一性保护标记；待审批时由服务层设为 pending，终态置空",
    )
    fulfillment_snapshot_json = Column(
        JSON,
        nullable=False,
        comment="提交时履行状态快照（未回款计划数、回款/开票/License计数等）",
    )
    attachment_path = Column(String(500), nullable=True, comment="撤销凭证附件路径（相对路径）")
    attachment_name = Column(String(255), nullable=True, comment="撤销凭证附件原始文件名")
    attachment_size = Column(BigInteger, nullable=True, comment="撤销凭证附件大小（字节）")
    attachment_mime_type = Column(String(100), nullable=True, comment="撤销凭证附件 MIME 类型")
    applied_at = Column(DateTime, nullable=True, comment="撤销审批通过并生效时间")
    created_time = Column(DateTime, nullable=False, default=business_now, comment="创建时间")
    updated_time = Column(DateTime, nullable=False, default=business_now, onupdate=business_now, comment="更新时间")
    deleted_at = Column(DateTime, nullable=True, comment="删除时间（软删除标记）")

    __table_args__ = (
        UniqueConstraint(
            "team_id",
            "contract_id",
            "pending_guard",
            name="uq_contract_revoke_pending_guard",
        ),
        Index("idx_contract_revoke_contract", "team_id", "contract_id"),
        Index("idx_contract_revoke_phase", "team_id", "approval_phase"),
        {"comment": "合同撤销申请表"},
    )
