"""Durable, savepoint-isolated batch transfer/pool service for customers and leads (CRM-318)."""
# ruff: noqa: RUF001

from __future__ import annotations

import logging
from functools import partial
from typing import TYPE_CHECKING, Any, cast

from fastapi import HTTPException, status
from sqlalchemy.exc import NoResultFound

from app.constants.operation_log_events import EventTypes
from app.core.exceptions import ConflictException
from app.crud.customer import customer_crud
from app.crud.lead import lead_crud
from app.crud.permission import permission_crud
from app.crud.team import team_crud
from app.crud.user import user_crud
from app.models.command_execution import CommandExecutionStatus
from app.models.customer import Customer
from app.models.lead import Lead, LeadStatus
from app.models.outbound_notification_job import OutboundNotificationEventType
from app.schemas.batch import (
    BatchActionResultItem,
    BatchActionSkippedObject,
    BatchActionSummaryResponse,
)
from app.services.command_execution_service import (
    CommandAlreadyInProgress,
    CommandIdempotencyConflict,
    CommandOperationConflict,
    command_execution_service,
    request_fingerprint,
)
from app.services.operation_log_service import operation_log_service
from app.services.outbound_notification_job_service import outbound_notification_job_service
from app.services.owner_transfer_notification import (
    queue_customer_transfer_notifications,
    queue_lead_assignment_notifications,
)


class _BatchItemFailure(Exception):
    """Per-item business/permission rejection raised inside a SAVEPOINT so rollback is automatic."""

    def __init__(self, code: str, message: str) -> None:
        super().__init__(message)
        self.code = code
        self.message = message


def _lock_customer_row(db: Session, customer_id: int, team_id: int) -> Customer | None:
    return (
        db.query(Customer)
        .filter(Customer.id == customer_id, Customer.team_id == team_id)
        .populate_existing()
        .with_for_update()
        .first()
    )
if TYPE_CHECKING:
    from collections.abc import Callable

    from sqlalchemy.orm import Session

    from app.models.user import User
    from app.schemas.customer import (
        CustomerBatchAssignRequest,
        CustomerBatchClaimRequest,
        CustomerBatchReturnRequest,
    )
    from app.schemas.lead import (
        LeadBatchAssignRequest,
        LeadBatchClaimRequest,
        LeadBatchReturnRequest,
    )

logger = logging.getLogger(__name__)


def _normalize_optional_header(value: object) -> str | None:
    if value is None or not isinstance(value, str):
        return None
    trimmed = value.strip()
    return trimmed or None


def _validate_command_headers(
    operation_id: object,
    idempotency_key: object,
    correlation_id: object,
) -> tuple[str | None, str | None, str | None]:
    norm_op = _normalize_optional_header(operation_id)
    norm_key = _normalize_optional_header(idempotency_key)
    norm_corr = _normalize_optional_header(correlation_id)
    if norm_op is not None and len(norm_op) > 64:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="X-Operation-Id 必须为 1-64 个字符",
        )
    if norm_key is not None and len(norm_key) > 128:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Idempotency-Key 必须为 1-128 个字符",
        )
    return norm_op, norm_key, norm_corr


def _validate_target_owner(db: Session, team_id: int, owner_id: str) -> None:
    try:
        target_user_id = int(owner_id)
    except ValueError as exc:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="目标负责人 ID 无效",
        ) from exc

    target_user = user_crud.get_by_id(db, target_user_id)
    if not target_user or not team_crud.is_member(db, team_id, target_user_id):
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="目标负责人不存在或不属于当前团队",
        )


def _user_permission_codes(db: Session, user_id: int, team_id: int) -> set[str]:
    return {p.code for p in permission_crud.get_user_permissions(db, user_id, team_id)}


def _run_batch_command(
    db: Session,
    *,
    team_id: int,
    current_user: User,
    command_type: str,
    action: str,
    resource_type: str,
    fingerprint_payload: object,
    operation_id: object,
    idempotency_key: object,
    correlation_id: object,
    executor: Callable[[str], tuple[list[BatchActionResultItem], list[Callable[[], Any]]]],
) -> dict[str, object]:
    norm_op, norm_key, norm_corr = _validate_command_headers(
        operation_id, idempotency_key, correlation_id
    )
    fingerprint = request_fingerprint(fingerprint_payload)
    try:
        execution, replay = command_execution_service.begin(
            db,
            team_id=team_id,
            actor_id=str(current_user.id),
            command_type=command_type,
            resource_type=resource_type,
            resource_public_id=None,
            operation_id=norm_op,
            idempotency_key=norm_key,
            fingerprint=fingerprint,
            correlation_id=norm_corr,
        )
    except CommandIdempotencyConflict as exc:
        db.rollback()
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail={
                "code": "IDEMPOTENCY_CONFLICT",
                "message": str(exc),
                "operation_id": exc.operation_id,
            },
        ) from exc
    except CommandAlreadyInProgress as exc:
        db.rollback()
        raise HTTPException(
            status_code=status.HTTP_202_ACCEPTED,
            detail={
                "operation_id": str(exc),
                "message": "批量操作正在执行中，请稍候查询结果",
            },
        ) from exc
    except CommandOperationConflict as exc:
        db.rollback()
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail={"code": "OPERATION_CONFLICT", "message": str(exc)},
        ) from exc

    if replay:
        db.rollback()
        return command_execution_service.to_response_payload(execution)

    command_operation_id = str(execution.operation_id)
    try:
        results, post_commit_callbacks = executor(command_operation_id)
        succeeded_count = sum(1 for item in results if item.status == "succeeded")
        partial_count = sum(1 for item in results if item.status == "partial")
        failed_count = sum(1 for item in results if item.status == "failed")

        summary = BatchActionSummaryResponse(
            action=action,
            total_count=len(results),
            succeeded_count=succeeded_count,
            partial_count=partial_count,
            failed_count=failed_count,
            items=results,
        )

        if partial_count == 0 and failed_count == 0:
            command_status = CommandExecutionStatus.SUCCEEDED
        elif succeeded_count > 0 or partial_count > 0:
            command_status = CommandExecutionStatus.PARTIAL
        else:
            command_status = CommandExecutionStatus.FAILED

        command_execution_service.succeed(
            db,
            execution,
            data=summary.model_dump(mode="json"),
            correlation_id=norm_corr,
            status=command_status,
        )
        db.commit()
    except Exception as exc:
        db.rollback()
        logger.exception("批量命令执行异常: command=%s op=%s", command_type, command_operation_id)
        try:
            failed_execution, _ = command_execution_service.begin(
                db,
                team_id=team_id,
                actor_id=str(current_user.id),
                command_type=command_type,
                resource_type=resource_type,
                operation_id=command_operation_id,
                idempotency_key=norm_key,
                fingerprint=fingerprint,
                correlation_id=norm_corr,
            )
            command_execution_service.fail(
                db,
                failed_execution,
                status=CommandExecutionStatus.UNKNOWN,
                error_code="BATCH_COMMAND_UNKNOWN",
                error_message="批量操作执行异常，请稍候核对结果",
                retryable=True,
            )
            db.commit()
        except Exception:
            db.rollback()
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail={
                "code": "BATCH_COMMAND_UNKNOWN",
                "message": "批量操作执行异常，请稍候核对结果",
                "operation_id": command_operation_id,
            },
        ) from exc

    for callback in post_commit_callbacks:
        try:
            callback()
        except Exception:
            logger.exception("批量操作后置通知派发失败: command=%s op=%s", command_type, command_operation_id)
            db.rollback()

    return command_execution_service.to_response_payload(execution)


def _format_customer_assign_success_message(
    transfer_scope: str,
    transferred_opportunities: int,
    transferred_contracts: int,
) -> str:
    if transfer_scope == "none":
        return "客户已移交"
    parts: list[str] = []
    if transferred_opportunities > 0:
        parts.append(f"{transferred_opportunities} 个商机")
    if transferred_contracts > 0:
        parts.append(f"{transferred_contracts} 份合同")
    if not parts:
        return "客户已移交"
    return f"客户已移交（同步移交 {'、'.join(parts)}）"


def execute_customer_batch_assign(
    db: Session,
    *,
    team_id: int,
    current_user: User,
    request: CustomerBatchAssignRequest,
    operation_id: object = None,
    idempotency_key: object = None,
    correlation_id: object = None,
) -> dict[str, object]:
    _validate_target_owner(db, team_id, request.owner_id)
    legacy_scope, normalized_scope = request.normalized_transfer_scope()
    normalized_reason = request.normalized_reason()
    operator_id = str(current_user.id)
    operator_name = getattr(current_user, "name", None)

    fingerprint_payload = {
        "action": "customer_batch_assign",
        "owner_id": request.owner_id,
        "transfer_scope": normalized_scope.value,
        "reason": normalized_reason,
        "items": [{"id": item.id, "expected_version": item.expected_version} for item in request.items],
    }

    def _run(command_operation_id: str) -> tuple[list[BatchActionResultItem], list[Callable[[], Any]]]:
        public_ids = [item.id for item in request.items]
        existing_rows = (
            db.query(Customer)
            .filter(Customer.team_id == team_id, Customer.public_id.in_(public_ids))
            .all()
        )
        customer_by_pid = {row.public_id: row for row in existing_rows}

        results: list[BatchActionResultItem] = []
        callbacks: list[Callable[[], Any]] = []

        for item in request.items:
            customer = customer_by_pid.get(item.id)
            if customer is None:
                results.append(
                    BatchActionResultItem(
                        id=item.id,
                        name=None,
                        status="failed",
                        code="NOT_FOUND",
                        message="客户不存在或不属于当前团队",
                    )
                )
                continue

            customer_name = str(customer.account_name)
            try:
                with db.begin_nested():
                    details = cast(
                        "dict[str, Any]",
                        customer_crud.assign_customer(
                            db,
                            customer,
                            request.owner_id,
                            team_id,
                            opportunity_transfer_scope=legacy_scope,
                            expected_version=item.expected_version,
                            reason=normalized_reason,
                            commit=False,
                            return_details=True,
                        ),
                    )
                    updated_customer = cast("Customer", details["customer"])
                    previous_owner_id = cast("str | None", details["previous_owner_id"])
                    transferred_opps = int(details["transferred_opportunities"])
                    transferred_contracts = int(details["transferred_contracts"])
                    raw_skipped = cast("list[dict[str, str]]", details["skipped_objects"])

                    operation_log_service.log(
                        db=db,
                        event_type=EventTypes.CUSTOMER_ASSIGNED,
                        event_action="UPDATE",
                        resource_type="CUSTOMER",
                        resource_id=updated_customer.id,
                        operator_id=operator_id,
                        operator_name=operator_name,
                        team_id=team_id,
                        content={
                            "previous_owner_id": previous_owner_id,
                            "new_owner_id": request.owner_id,
                            "transfer_scope": normalized_scope.value,
                            "transferred_opportunities": transferred_opps,
                            "transferred_contracts": transferred_contracts,
                            "skipped_objects": raw_skipped,
                            "reason": normalized_reason,
                            "batch_operation_id": command_operation_id,
                        },
                        commit=False,
                    )
                    db.flush()
            except NoResultFound:
                results.append(
                    BatchActionResultItem(
                        id=item.id,
                        name=customer_name,
                        status="failed",
                        code="NOT_FOUND",
                        message="客户不存在或不属于当前团队",
                    )
                )
                continue
            except ValueError as exc:
                err_msg = str(exc)
                if err_msg == "RESOURCE_VERSION_CONFLICT":
                    results.append(
                        BatchActionResultItem(
                            id=item.id,
                            name=customer_name,
                            status="failed",
                            code="VERSION_CONFLICT",
                            message="该记录已被他人修改，请刷新后重试",
                        )
                    )
                elif "目标负责人已是当前负责人" in err_msg:
                    results.append(
                        BatchActionResultItem(
                            id=item.id,
                            name=customer_name,
                            status="failed",
                            code="SAME_OWNER",
                            message=err_msg,
                        )
                    )
                else:
                    results.append(
                        BatchActionResultItem(
                            id=item.id,
                            name=customer_name,
                            status="failed",
                            code="ASSIGN_REJECTED",
                            message=err_msg,
                        )
                    )
                continue

            skipped_objects = [
                BatchActionSkippedObject(
                    object_type=obj.get("object_type", "contract"),
                    public_id=obj.get("public_id", ""),
                    label=obj.get("contract_name") or obj.get("name"),
                    reason_code=obj.get("status", "SKIPPED_LOCKED"),
                    reason=obj.get("detail", "合同处于审批中或已签署状态，未同步负责人"),
                )
                for obj in raw_skipped
            ]
            if skipped_objects:
                contract_codes = "、".join(obj.public_id for obj in skipped_objects if obj.public_id)
                suffix = f"（{contract_codes}）" if contract_codes else ""
                results.append(
                    BatchActionResultItem(
                        id=item.id,
                        name=customer_name,
                        status="partial",
                        code="LOCKED_CONTRACTS_SKIPPED",
                        message=(
                            f"客户与可转商机已移交，但 {len(skipped_objects)} 份审批中或已签署合同"
                            f"{suffix}受锁定已跳过"
                        ),
                        version=int(updated_customer.version),
                        transferred_opportunities=transferred_opps,
                        transferred_contracts=transferred_contracts,
                        skipped_objects=skipped_objects,
                    )
                )
            else:
                results.append(
                    BatchActionResultItem(
                        id=item.id,
                        name=customer_name,
                        status="succeeded",
                        code="OK",
                        message=_format_customer_assign_success_message(
                            legacy_scope, transferred_opps, transferred_contracts
                        ),
                        version=int(updated_customer.version),
                        transferred_opportunities=transferred_opps,
                        transferred_contracts=transferred_contracts,
                    )
                )

            callbacks.append(
                partial(
                    queue_customer_transfer_notifications,
                    db,
                    team_id=team_id,
                    customer=updated_customer,
                    previous_owner_id=previous_owner_id,
                    new_owner_id=request.owner_id,
                    transfer_scope=legacy_scope,
                    transferred_opportunities=transferred_opps,
                    transferred_contracts=transferred_contracts,
                    locked_contracts=len(skipped_objects),
                    remark=normalized_reason,
                    operator_id=current_user.id,
                    operator_name=operator_name,
                    idempotency_key=f"{team_id}:customer_transferred:{command_operation_id}:{item.id}",
                )
            )

        return results, callbacks

    return _run_batch_command(
        db,
        team_id=team_id,
        current_user=current_user,
        command_type="CUSTOMER_BATCH_ASSIGN",
        action="customer_batch_assign",
        resource_type="CUSTOMER",
        fingerprint_payload=fingerprint_payload,
        operation_id=operation_id,
        idempotency_key=idempotency_key,
        correlation_id=correlation_id,
        executor=_run,
    )


def execute_customer_batch_return(
    db: Session,
    *,
    team_id: int,
    current_user: User,
    request: CustomerBatchReturnRequest,
    operation_id: object = None,
    idempotency_key: object = None,
    correlation_id: object = None,
) -> dict[str, object]:
    permission_codes = _user_permission_codes(db, current_user.id, team_id)
    has_view_all = "customer:view:all" in permission_codes
    operator_id = str(current_user.id)
    operator_name = getattr(current_user, "name", None)
    reason_text = (
        f"{request.return_reason.value}: {request.detailed_reason}"
        if request.detailed_reason
        else request.return_reason.value
    )

    fingerprint_payload = {
        "action": "customer_batch_return",
        "return_reason": request.return_reason.value,
        "detailed_reason": request.detailed_reason,
        "items": [{"id": item.id, "expected_version": item.expected_version} for item in request.items],
    }

    def _run(command_operation_id: str) -> tuple[list[BatchActionResultItem], list[Callable[[], Any]]]:
        public_ids = [item.id for item in request.items]
        existing_rows = (
            db.query(Customer)
            .filter(Customer.team_id == team_id, Customer.public_id.in_(public_ids))
            .all()
        )
        customer_by_pid = {row.public_id: row for row in existing_rows}

        results: list[BatchActionResultItem] = []
        callbacks: list[Callable[[], Any]] = []

        for item in request.items:
            customer = customer_by_pid.get(item.id)
            if customer is None:
                results.append(
                    BatchActionResultItem(
                        id=item.id,
                        name=None,
                        status="failed",
                        code="NOT_FOUND",
                        message="客户不存在或不属于当前团队",
                    )
                )
                continue

            customer_name = str(customer.account_name)
            previous_owner: str | None = None
            try:
                with db.begin_nested():
                    locked_customer = _lock_customer_row(db, int(customer.id), team_id)
                    if locked_customer is None:
                        raise _BatchItemFailure("NOT_FOUND", "客户不存在或不属于当前团队")
                    if not (has_view_all or locked_customer.owner_id == operator_id):
                        raise _BatchItemFailure("FORBIDDEN", "无权限退回该客户至公海")
                    previous_owner = locked_customer.owner_id
                    updated_customer = customer_crud.return_to_pool(
                        db,
                        locked_customer,
                        request.return_reason.value,
                        team_id,
                        request.detailed_reason,
                        expected_version=item.expected_version,
                        commit=False,
                    )
                    operation_log_service.log(
                        db=db,
                        event_type="CUSTOMER_RETURNED_TO_POOL",
                        event_action="UPDATE",
                        resource_type="CUSTOMER",
                        resource_id=updated_customer.id,
                        operator_id=operator_id,
                        operator_name=operator_name,
                        team_id=team_id,
                        content={
                            "previous_owner_id": previous_owner,
                            "return_reason": request.return_reason.value,
                            "detailed_reason": request.detailed_reason,
                            "batch_operation_id": command_operation_id,
                        },
                        commit=False,
                    )
                    db.flush()
            except NoResultFound:
                results.append(
                    BatchActionResultItem(
                        id=item.id,
                        name=customer_name,
                        status="failed",
                        code="NOT_FOUND",
                        message="客户不存在或不属于当前团队",
                    )
                )
                continue
            except _BatchItemFailure as exc:
                results.append(
                    BatchActionResultItem(
                        id=item.id,
                        name=customer_name,
                        status="failed",
                        code=exc.code,
                        message=exc.message,
                    )
                )
                continue
            except ValueError as exc:
                err_msg = str(exc)
                if err_msg == "RESOURCE_VERSION_CONFLICT":
                    code = "VERSION_CONFLICT"
                    err_msg = "该记录已被他人修改，请刷新后重试"
                elif "已在公海" in err_msg:
                    code = "ALREADY_IN_POOL"
                else:
                    code = "RETURN_REJECTED"
                results.append(
                    BatchActionResultItem(
                        id=item.id,
                        name=customer_name,
                        status="failed",
                        code=code,
                        message=err_msg,
                    )
                )
                continue
            results.append(
                BatchActionResultItem(
                    id=item.id,
                    name=customer_name,
                    status="succeeded",
                    code="OK",
                    message="已退回公海",
                    version=int(updated_customer.version),
                )
            )
            if previous_owner:
                prev_owner_str = str(previous_owner)
                callbacks.append(
                    partial(
                        outbound_notification_job_service.queue_committed,
                        db,
                        team_id=team_id,
                        event_type=OutboundNotificationEventType.CUSTOMER_RETURNED,
                        business_type="CUSTOMER",
                        business_id=int(updated_customer.id),
                        recipient_user_ids=[prev_owner_str],
                        actor_id=operator_id,
                        payload_json={
                            "account_name": updated_customer.account_name,
                            "return_reason": reason_text,
                            "previous_owner": prev_owner_str,
                        },
                        idempotency_key=f"{team_id}:customer_returned:{command_operation_id}:{item.id}",
                    )
                )

        return results, callbacks

    return _run_batch_command(
        db,
        team_id=team_id,
        current_user=current_user,
        command_type="CUSTOMER_BATCH_RETURN_TO_POOL",
        action="customer_batch_return",
        resource_type="CUSTOMER",
        fingerprint_payload=fingerprint_payload,
        operation_id=operation_id,
        idempotency_key=idempotency_key,
        correlation_id=correlation_id,
        executor=_run,
    )


def execute_customer_batch_claim(
    db: Session,
    *,
    team_id: int,
    current_user: User,
    request: CustomerBatchClaimRequest,
    operation_id: object = None,
    idempotency_key: object = None,
    correlation_id: object = None,
) -> dict[str, object]:
    operator_id = str(current_user.id)
    operator_name = getattr(current_user, "name", None)

    fingerprint_payload = {
        "action": "customer_batch_claim",
        "owner_id": operator_id,
        "items": [{"id": item.id, "expected_version": item.expected_version} for item in request.items],
    }

    def _run(command_operation_id: str) -> tuple[list[BatchActionResultItem], list[Callable[[], Any]]]:
        public_ids = [item.id for item in request.items]
        existing_rows = (
            db.query(Customer)
            .filter(Customer.team_id == team_id, Customer.public_id.in_(public_ids))
            .all()
        )
        customer_by_pid = {row.public_id: row for row in existing_rows}

        results: list[BatchActionResultItem] = []
        callbacks: list[Callable[[], Any]] = []

        for item in request.items:
            customer = customer_by_pid.get(item.id)
            if customer is None:
                results.append(
                    BatchActionResultItem(
                        id=item.id,
                        name=None,
                        status="failed",
                        code="NOT_FOUND",
                        message="客户不存在或不属于当前团队",
                    )
                )
                continue

            customer_name = str(customer.account_name)
            try:
                with db.begin_nested():
                    updated_customer = customer_crud.claim_customer(
                        db,
                        customer,
                        operator_id,
                        team_id,
                        expected_version=item.expected_version,
                        commit=False,
                    )
                    operation_log_service.log(
                        db=db,
                        event_type="CUSTOMER_CLAIMED",
                        event_action="UPDATE",
                        resource_type="CUSTOMER",
                        resource_id=updated_customer.id,
                        operator_id=operator_id,
                        operator_name=operator_name,
                        team_id=team_id,
                        content={
                            "owner_id": operator_id,
                            "batch_operation_id": command_operation_id,
                        },
                        commit=False,
                    )
                    db.flush()
            except NoResultFound:
                results.append(
                    BatchActionResultItem(
                        id=item.id,
                        name=customer_name,
                        status="failed",
                        code="NOT_FOUND",
                        message="客户不存在或不属于当前团队",
                    )
                )
                continue
            except ValueError as exc:
                err_msg = str(exc)
                if err_msg == "RESOURCE_VERSION_CONFLICT":
                    code = "VERSION_CONFLICT"
                    err_msg = "该记录已被他人修改，请刷新后重试"
                elif "已有负责人" in err_msg:
                    code = "ALREADY_CLAIMED"
                else:
                    code = "CLAIM_REJECTED"
                results.append(
                    BatchActionResultItem(
                        id=item.id,
                        name=customer_name,
                        status="failed",
                        code=code,
                        message=err_msg,
                    )
                )
                continue

            results.append(
                BatchActionResultItem(
                    id=item.id,
                    name=customer_name,
                    status="succeeded",
                    code="OK",
                    message="已领取至本人名下",
                    version=int(updated_customer.version),
                )
            )

        return results, callbacks

    return _run_batch_command(
        db,
        team_id=team_id,
        current_user=current_user,
        command_type="CUSTOMER_BATCH_CLAIM",
        action="customer_batch_claim",
        resource_type="CUSTOMER",
        fingerprint_payload=fingerprint_payload,
        operation_id=operation_id,
        idempotency_key=idempotency_key,
        correlation_id=correlation_id,
        executor=_run,
    )


def execute_lead_batch_assign(
    db: Session,
    *,
    team_id: int,
    current_user: User,
    request: LeadBatchAssignRequest,
    operation_id: object = None,
    idempotency_key: object = None,
    correlation_id: object = None,
) -> dict[str, object]:
    _validate_target_owner(db, team_id, request.owner_id)
    operator_id = str(current_user.id)
    operator_name = getattr(current_user, "name", None)

    fingerprint_payload = {
        "action": "lead_batch_assign",
        "owner_id": request.owner_id,
        "items": [{"id": item.id, "expected_version": item.expected_version} for item in request.items],
    }

    def _run(command_operation_id: str) -> tuple[list[BatchActionResultItem], list[Callable[[], Any]]]:
        public_ids = [item.id for item in request.items]
        existing_rows = (
            db.query(Lead)
            .filter(Lead.team_id == team_id, Lead.public_id.in_(public_ids))
            .all()
        )
        lead_by_pid = {str(row.public_id): row for row in existing_rows}

        results: list[BatchActionResultItem] = []
        callbacks: list[Callable[[], Any]] = []

        for item in request.items:
            lead = lead_by_pid.get(item.id)
            if lead is None:
                results.append(
                    BatchActionResultItem(
                        id=item.id,
                        name=None,
                        status="failed",
                        code="NOT_FOUND",
                        message="线索不存在或不属于当前团队",
                    )
                )
                continue

            lead_name = str(lead.lead_name)
            previous_owner_id: str | None = None
            try:
                with db.begin_nested():
                    locked_lead = lead_crud._lock_lead(db, int(lead.id), team_id=team_id)
                    if locked_lead is None:
                        raise _BatchItemFailure("NOT_FOUND", "线索不存在或不属于当前团队")
                    if locked_lead.status in (LeadStatus.CONVERTED, LeadStatus.INVALID):
                        raise _BatchItemFailure("INVALID_STATE", "已转化或无效线索不支持批量分配")
                    previous_owner_id = cast("str | None", locked_lead.owner_id)
                    if previous_owner_id == request.owner_id:
                        raise _BatchItemFailure("SAME_OWNER", "目标负责人已是当前负责人，无需重复分配")
                    assigned_lead = lead_crud.assign(
                        db,
                        int(locked_lead.id),
                        request.owner_id,
                        team_id=team_id,
                        expected_version=item.expected_version,
                        commit=False,
                    )
                    if assigned_lead is None:
                        raise _BatchItemFailure("NOT_FOUND", "线索不存在或不属于当前团队")
                    operation_log_service.log(
                        db=db,
                        event_type=EventTypes.LEAD_ASSIGNED,
                        event_action="UPDATE",
                        resource_type="LEAD",
                        resource_id=int(assigned_lead.id),
                        operator_id=operator_id,
                        operator_name=operator_name,
                        team_id=team_id,
                        content={
                            "previous_owner_id": previous_owner_id,
                            "new_owner_id": request.owner_id,
                            "batch_operation_id": command_operation_id,
                        },
                        commit=False,
                    )
                    db.flush()
            except _BatchItemFailure as exc:
                results.append(
                    BatchActionResultItem(
                        id=item.id,
                        name=lead_name,
                        status="failed",
                        code=exc.code,
                        message=exc.message,
                    )
                )
                continue
            except ConflictException as exc:
                results.append(
                    BatchActionResultItem(
                        id=item.id,
                        name=lead_name,
                        status="failed",
                        code="VERSION_CONFLICT",
                        message=str(exc),
                    )
                )
                continue
            except ValueError as exc:
                results.append(
                    BatchActionResultItem(
                        id=item.id,
                        name=lead_name,
                        status="failed",
                        code="ASSIGN_REJECTED",
                        message=str(exc),
                    )
                )
                continue
            results.append(
                BatchActionResultItem(
                    id=item.id,
                    name=lead_name,
                    status="succeeded",
                    code="OK",
                    message="已分配给目标负责人",
                    version=int(assigned_lead.version),
                )
            )
            callbacks.append(
                partial(
                    queue_lead_assignment_notifications,
                    db,
                    team_id=team_id,
                    lead=assigned_lead,
                    previous_owner_id=previous_owner_id,
                    new_owner_id=request.owner_id,
                    operator_id=current_user.id,
                    operator_name=operator_name,
                    idempotency_key=f"{team_id}:lead_assigned:{command_operation_id}:{item.id}",
                )
            )

        return results, callbacks

    return _run_batch_command(
        db,
        team_id=team_id,
        current_user=current_user,
        command_type="LEAD_BATCH_ASSIGN",
        action="lead_batch_assign",
        resource_type="LEAD",
        fingerprint_payload=fingerprint_payload,
        operation_id=operation_id,
        idempotency_key=idempotency_key,
        correlation_id=correlation_id,
        executor=_run,
    )


def execute_lead_batch_return(
    db: Session,
    *,
    team_id: int,
    current_user: User,
    request: LeadBatchReturnRequest,
    operation_id: object = None,
    idempotency_key: object = None,
    correlation_id: object = None,
) -> dict[str, object]:
    permission_codes = _user_permission_codes(db, current_user.id, team_id)
    has_edit_all = "lead:edit:all" in permission_codes
    operator_id = str(current_user.id)
    operator_name = getattr(current_user, "name", None)

    fingerprint_payload = {
        "action": "lead_batch_return",
        "items": [{"id": item.id, "expected_version": item.expected_version} for item in request.items],
    }

    def _run(command_operation_id: str) -> tuple[list[BatchActionResultItem], list[Callable[[], Any]]]:
        public_ids = [item.id for item in request.items]
        existing_rows = (
            db.query(Lead)
            .filter(Lead.team_id == team_id, Lead.public_id.in_(public_ids))
            .all()
        )
        lead_by_pid = {str(row.public_id): row for row in existing_rows}

        results: list[BatchActionResultItem] = []
        callbacks: list[Callable[[], Any]] = []

        for item in request.items:
            lead = lead_by_pid.get(item.id)
            if lead is None:
                results.append(
                    BatchActionResultItem(
                        id=item.id,
                        name=None,
                        status="failed",
                        code="NOT_FOUND",
                        message="线索不存在或不属于当前团队",
                    )
                )
                continue

            lead_name = str(lead.lead_name)
            previous_owner_id: str | None = None
            try:
                with db.begin_nested():
                    locked_lead = lead_crud._lock_lead(db, int(lead.id), team_id=team_id)
                    if locked_lead is None:
                        raise _BatchItemFailure("NOT_FOUND", "线索不存在或不属于当前团队")
                    if locked_lead.status in (LeadStatus.CONVERTED, LeadStatus.INVALID):
                        raise _BatchItemFailure("INVALID_STATE", "已转化或无效线索不支持退回公海")
                    if locked_lead.owner_id is None:
                        raise _BatchItemFailure("ALREADY_IN_POOL", "该线索已在公海中")
                    if not (has_edit_all or locked_lead.owner_id == operator_id):
                        raise _BatchItemFailure("FORBIDDEN", "无权限退回该线索至公海")
                    previous_owner_id = cast("str | None", locked_lead.owner_id)
                    returned_lead = lead_crud.return_to_pool(
                        db,
                        int(locked_lead.id),
                        team_id,
                        expected_version=item.expected_version,
                        commit=False,
                    )
                    if returned_lead is None:
                        raise _BatchItemFailure("NOT_FOUND", "线索不存在或不属于当前团队")
                    operation_log_service.log(
                        db=db,
                        event_type=EventTypes.LEAD_RETURNED_TO_POOL,
                        event_action="UPDATE",
                        resource_type="LEAD",
                        resource_id=int(returned_lead.id),
                        operator_id=operator_id,
                        operator_name=operator_name,
                        team_id=team_id,
                        content={
                            "previous_owner_id": previous_owner_id,
                            "batch_operation_id": command_operation_id,
                        },
                        commit=False,
                    )
                    db.flush()
            except _BatchItemFailure as exc:
                results.append(
                    BatchActionResultItem(
                        id=item.id,
                        name=lead_name,
                        status="failed",
                        code=exc.code,
                        message=exc.message,
                    )
                )
                continue
            except ConflictException as exc:
                results.append(
                    BatchActionResultItem(
                        id=item.id,
                        name=lead_name,
                        status="failed",
                        code="VERSION_CONFLICT",
                        message=str(exc),
                    )
                )
                continue
            except ValueError as exc:
                err_msg = str(exc)
                code = "ALREADY_IN_POOL" if "公海" in err_msg else "RETURN_REJECTED"
                results.append(
                    BatchActionResultItem(
                        id=item.id,
                        name=lead_name,
                        status="failed",
                        code=code,
                        message=err_msg,
                    )
                )
                continue
            results.append(
                BatchActionResultItem(
                    id=item.id,
                    name=lead_name,
                    status="succeeded",
                    code="OK",
                    message="已退回公海",
                    version=int(returned_lead.version),
                )
            )

        return results, callbacks

    return _run_batch_command(
        db,
        team_id=team_id,
        current_user=current_user,
        command_type="LEAD_BATCH_RETURN_TO_POOL",
        action="lead_batch_return",
        resource_type="LEAD",
        fingerprint_payload=fingerprint_payload,
        operation_id=operation_id,
        idempotency_key=idempotency_key,
        correlation_id=correlation_id,
        executor=_run,
    )


def execute_lead_batch_claim(
    db: Session,
    *,
    team_id: int,
    current_user: User,
    request: LeadBatchClaimRequest,
    operation_id: object = None,
    idempotency_key: object = None,
    correlation_id: object = None,
) -> dict[str, object]:
    operator_id = str(current_user.id)
    operator_name = getattr(current_user, "name", None)

    fingerprint_payload = {
        "action": "lead_batch_claim",
        "owner_id": operator_id,
        "items": [{"id": item.id, "expected_version": item.expected_version} for item in request.items],
    }

    def _run(command_operation_id: str) -> tuple[list[BatchActionResultItem], list[Callable[[], Any]]]:
        public_ids = [item.id for item in request.items]
        existing_rows = (
            db.query(Lead)
            .filter(Lead.team_id == team_id, Lead.public_id.in_(public_ids))
            .all()
        )
        lead_by_pid = {str(row.public_id): row for row in existing_rows}

        results: list[BatchActionResultItem] = []
        callbacks: list[Callable[[], Any]] = []

        for item in request.items:
            lead = lead_by_pid.get(item.id)
            if lead is None:
                results.append(
                    BatchActionResultItem(
                        id=item.id,
                        name=None,
                        status="failed",
                        code="NOT_FOUND",
                        message="线索不存在或不属于当前团队",
                    )
                )
                continue

            lead_name = str(lead.lead_name)
            try:
                with db.begin_nested():
                    claimed_lead = lead_crud.claim(
                        db,
                        int(lead.id),
                        operator_id,
                        team_id,
                        expected_version=item.expected_version,
                        commit=False,
                    )
                    if claimed_lead is None:
                        raise _BatchItemFailure("NOT_FOUND", "线索不存在或不属于当前团队")
                    operation_log_service.log(
                        db=db,
                        event_type=EventTypes.LEAD_CLAIMED,
                        event_action="UPDATE",
                        resource_type="LEAD",
                        resource_id=int(claimed_lead.id),
                        operator_id=operator_id,
                        operator_name=operator_name,
                        team_id=team_id,
                        content={
                            "owner_id": operator_id,
                            "batch_operation_id": command_operation_id,
                        },
                        commit=False,
                    )
                    db.flush()
            except _BatchItemFailure as exc:
                results.append(
                    BatchActionResultItem(
                        id=item.id,
                        name=lead_name,
                        status="failed",
                        code=exc.code,
                        message=exc.message,
                    )
                )
                continue
            except ConflictException as exc:
                results.append(
                    BatchActionResultItem(
                        id=item.id,
                        name=lead_name,
                        status="failed",
                        code="VERSION_CONFLICT",
                        message=str(exc),
                    )
                )
                continue
            except ValueError as exc:
                err_msg = str(exc)
                if "已转化或无效" in err_msg:
                    code = "INVALID_STATE"
                elif "已被领取" in err_msg:
                    code = "ALREADY_CLAIMED"
                else:
                    code = "CLAIM_REJECTED"
                results.append(
                    BatchActionResultItem(
                        id=item.id,
                        name=lead_name,
                        status="failed",
                        code=code,
                        message=err_msg,
                    )
                )
                continue

            results.append(
                BatchActionResultItem(
                    id=item.id,
                    name=lead_name,
                    status="succeeded",
                    code="OK",
                    message="已领取至本人名下",
                    version=int(claimed_lead.version),
                )
            )
            callbacks.append(
                partial(
                    outbound_notification_job_service.queue_committed,
                    db,
                    team_id=team_id,
                    event_type=OutboundNotificationEventType.LEAD_CLAIMED,
                    business_type="LEAD",
                    business_id=int(claimed_lead.id),
                    recipient_user_ids=[current_user.id],
                    actor_id=operator_id,
                    payload_json={"lead_name": claimed_lead.lead_name},
                    idempotency_key=f"{team_id}:lead_claimed:{command_operation_id}:{item.id}",
                )
            )

        return results, callbacks

    return _run_batch_command(
        db,
        team_id=team_id,
        current_user=current_user,
        command_type="LEAD_BATCH_CLAIM",
        action="lead_batch_claim",
        resource_type="LEAD",
        fingerprint_payload=fingerprint_payload,
        operation_id=operation_id,
        idempotency_key=idempotency_key,
        correlation_id=correlation_id,
        executor=_run,
    )
