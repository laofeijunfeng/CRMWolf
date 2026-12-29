
from collections.abc import Collection
from typing import TYPE_CHECKING, Literal, NamedTuple

from fastapi import Depends, HTTPException, status
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from sqlalchemy.orm import Session

from app.core.database import get_db
from app.core.request_scope import agent_worker_execution_id, agent_worker_permissions
from app.core.security import decode_access_token
from app.crud.permission import permission_crud
from app.crud.team import user_team_crud
from app.crud.user import user_crud
from app.models.team import UserTeam
from app.utils.public_id import is_follow_up_task_public_id, is_opportunity_public_id

if TYPE_CHECKING:
    from app.models.contract import Contract
    from app.models.customer import Customer
    from app.models.user import User

security = HTTPBearer()


def _customer_member_has_access(db: Session, team_id: int, customer_id: int, user_id: int, required_level: str) -> bool:
    from app.crud.customer_member import customer_member_crud

    return customer_member_crud.has_access(
        db=db,
        team_id=team_id,
        customer_id=customer_id,
        user_id=str(user_id),
        required_level=required_level
    )


def user_is_customer_collaborator(db: Session, team_id: int, customer_id: int, user_id: int) -> bool:
    """该客户的有效协作成员 (任意访问级别); 合同只读对协作成员开放的唯一判据."""
    return _customer_member_has_access(db, team_id, customer_id, user_id, "VIEW")


def user_can_view_customer(db: Session, team_id: int, customer_id: int, user_id: int) -> bool:
    """客户是协作和可见性边界\uff1a全部可见、客户成员 VIEW+、或自己负责的客户。"""
    from app.crud.customer import customer_crud

    customer = customer_crud.get_by_id(db, customer_id, team_id)
    if not customer:
        return False

    user_permissions = permission_crud.get_user_permissions(db, user_id, team_id)
    permission_codes = {p.code for p in user_permissions}

    if "customer:view:all" in permission_codes:
        return True
    if _customer_member_has_access(db, team_id, customer.id, user_id, "VIEW"):
        return True
    if "customer:view:own" in permission_codes and customer.owner_id == str(user_id):
        return True
    return False


def view_scope_from_codes(permission_codes: Collection[str], module: str) -> Literal["all", "own"] | None:
    """模块查看范围\uff1a`{module}:view:all` → all\uff0c`{module}:view:own` → own\uff0c否则 None。"""
    if f"{module}:view:all" in permission_codes:
        return "all"
    if f"{module}:view:own" in permission_codes:
        return "own"
    return None


def get_view_scope(db: Session, user_id: int, team_id: int, module: str) -> Literal["all", "own"] | None:
    permission_codes = {p.code for p in permission_crud.get_user_permissions(db, user_id, team_id)}
    return view_scope_from_codes(permission_codes, module)


def require_view_scope_user_id(
    db: Session,
    current_user: "User",
    team_id: int,
    module: str,
    *,
    me: bool = False,
    missing_detail: str | None = None,
) -> str | None:
    """返回按负责人/申请人过滤的用户 ID\uff1bNone 表示可看全部\uff1b无查看权限时 403。"""
    scope = get_view_scope(db, current_user.id, team_id, module)
    if scope is None:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail=missing_detail or f"缺少权限: {module}:view:own 或 {module}:view:all",
        )
    if me or scope == "own":
        return str(current_user.id)
    return None


def user_can_read_contract(
    db: Session,
    team_id: int,
    contract: "Contract",
    user_id: int,
    permission_codes: Collection[str],
) -> bool:
    """合同只读范围 (CRM-302): 查看所有合同, 查看自己的合同且是负责人, 或是合同所属客户的有效协作成员.

    只用于读取接口; 编辑、删除、提交、变更、撤销不走这里.
    """
    if "contract:view:all" in permission_codes:
        return True
    if "contract:view:own" in permission_codes and contract.owner_id == str(user_id):
        return True
    return user_is_customer_collaborator(db, team_id, int(contract.customer_id), user_id)


def customer_contract_owner_scope(
    db: Session,
    team_id: int,
    customer_id: int,
    current_user: "User",
) -> str | None:
    """按客户取合同的负责人过滤: 该客户的有效协作成员看全部 (None); 其他人沿用合同查看范围 (无权限 403)."""
    if user_is_customer_collaborator(db, team_id, customer_id, current_user.id):
        return None
    return require_view_scope_user_id(db, current_user, team_id, "contract")


class ContractFinanceView(NamedTuple):
    """查看人在一份合同下能看到的财务数字: 回款、发票各按自己的查看权限和合同负责范围判."""

    payment: bool
    invoice: bool

    @property
    def any(self) -> bool:
        return self.payment or self.invoice


def contract_finance_view(
    contract: "Contract", user_id: int, permission_codes: Collection[str],
) -> ContractFinanceView:
    """合同详情与合同类审批详情共用的一条判据; 协作成员只读合同不带着放开回款、发票数字."""
    owns_contract = contract.owner_id == str(user_id)
    return ContractFinanceView(
        payment="payment:view:all" in permission_codes or ("payment:view:own" in permission_codes and owns_contract),
        invoice="invoice:view:all" in permission_codes or ("invoice:view:own" in permission_codes and owns_contract),
    )


def _get_customer_by_identifier(db: Session, customer_identifier, team_id: int):
    from app.crud.customer import customer_crud

    if isinstance(customer_identifier, int):
        return customer_crud.get_by_id(db, customer_identifier, team_id)
    return customer_crud.get_by_public_id(db, str(customer_identifier), team_id)


def _get_lead_by_identifier(db: Session, lead_identifier, team_id: int):
    from app.crud.lead import lead_crud

    if isinstance(lead_identifier, int):
        return lead_crud.get_by_id(db, lead_identifier, team_id)
    return lead_crud.get_by_public_id(db, str(lead_identifier), team_id)


def _get_opportunity_by_public_id(db: Session, opportunity_identifier, team_id: int):
    from app.crud.opportunity import opportunity_crud

    public_id = str(opportunity_identifier)
    if not is_opportunity_public_id(public_id):
        return None
    return opportunity_crud.get_by_public_id(db, public_id, team_id)


def _get_follow_up_task_by_public_id(db: Session, task_identifier, team_id: int):
    from app.crud.sales_commitment import follow_up_task_crud

    public_id = str(task_identifier)
    if not is_follow_up_task_public_id(public_id):
        return None
    return follow_up_task_crud.get_by_public_id(db, public_id, team_id)


async def get_current_user(
    credentials: HTTPAuthorizationCredentials = Depends(security),
    db: Session = Depends(get_db)
):
    token = credentials.credentials
    payload = decode_access_token(token)

    if payload is None:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="无效的认证凭证",
            headers={"WWW-Authenticate": "Bearer"},
        )

    user_id: str = payload.get("sub")
    if user_id is None:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="无效的认证凭证",
            headers={"WWW-Authenticate": "Bearer"},
        )

    user = user_crud.get_by_id(db, int(user_id))
    if user is None:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="用户不存在",
            headers={"WWW-Authenticate": "Bearer"},
        )

    purpose = payload.get("purpose")
    if purpose == "agent_worker":
        granted = payload.get("permissions")
        execution_id = payload.get("execution_id")
        if (
            not isinstance(granted, list)
            or any(not isinstance(item, str) for item in granted)
            or not isinstance(execution_id, str)
            or not execution_id
        ):
            raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="无效的执行凭证")
        agent_worker_permissions.set(frozenset(granted))
        agent_worker_execution_id.set(execution_id)
    elif purpose is not None:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="无效的认证凭证")
    user._token_payload = payload
    return user


async def get_current_active_user(
    current_user = Depends(get_current_user)
):
    if current_user.status != "active":
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="用户已被禁用"
        )
    return current_user


async def get_current_user_team(
    db: Session = Depends(get_db),
    current_user = Depends(get_current_active_user)
) -> int:
    """获取当前用户的活跃 team_id\uff0c无团队时抛出错误"""
    token_payload = getattr(current_user, "_token_payload", {}) or {}
    token_team_id = token_payload.get("team_id")
    if token_team_id is not None:
        try:
            team_id = int(token_team_id)
        except (TypeError, ValueError):
            raise HTTPException(
                status_code=status.HTTP_401_UNAUTHORIZED,
                detail="无效的团队凭证",
                headers={"WWW-Authenticate": "Bearer"},
            )
        if user_team_crud.get_by_user_and_team(db, current_user.id, team_id):
            return team_id
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="用户不属于该团队",
        )

    user_team = user_team_crud.get_user_current_team(db, current_user.id)

    if not user_team:
        # 检查是否有任何团队
        any_team = db.query(UserTeam).filter(
            UserTeam.user_id == current_user.id
        ).first()

        if not any_team:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="用户未加入团队",
                headers={"X-Error-Code": "NO_TEAM"}
            )
        else:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="请先选择一个团队",
                headers={"X-Error-Code": "NO_CURRENT_TEAM"}
            )

    return user_team.team_id


async def get_user_teams(
    db: Session = Depends(get_db),
    current_user = Depends(get_current_active_user)
) -> list[int]:
    """获取用户所有所属团队的 ID 列表"""
    user_teams = db.query(UserTeam.team_id).filter(
        UserTeam.user_id == current_user.id
    ).all()
    return [ut.team_id for ut in user_teams]


async def get_current_user_team_optional(
    db: Session = Depends(get_db),
    current_user = Depends(get_current_active_user)
) -> int | None:
    """获取当前用户的活跃 team_id\uff0c无团队时返回 None"""
    token_payload = getattr(current_user, "_token_payload", {}) or {}
    token_team_id = token_payload.get("team_id")
    if token_team_id is not None:
        try:
            team_id = int(token_team_id)
        except (TypeError, ValueError):
            return None
        if user_team_crud.get_by_user_and_team(db, current_user.id, team_id):
            return team_id
        return None

    user_team = user_team_crud.get_user_current_team(db, current_user.id)
    return user_team.team_id if user_team else None


async def check_permission(
    required_permission: str,
    team_id: int = Depends(get_current_user_team),
    current_user = Depends(get_current_active_user),
    db: Session = Depends(get_db)
):
    user_permissions = permission_crud.get_user_permissions(db, current_user.id, team_id)
    permission_codes = {p.code for p in user_permissions}

    if required_permission not in permission_codes:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail=f"缺少权限: {required_permission}"
        )

    return current_user


def _has_permission(db: Session, user_id: int, team_id: int, permission_code: str) -> bool:
    return any(
        p.code == permission_code
        for p in permission_crud.get_user_permissions(db, user_id, team_id)
    )


def require_permission(permission_code: str):
    def permission_checker(
        team_id: int = Depends(get_current_user_team),
        current_user = Depends(get_current_active_user),
        db: Session = Depends(get_db)
    ):
        user_permissions = permission_crud.get_user_permissions(db, current_user.id, team_id)
        permission_codes = {p.code for p in user_permissions}

        if permission_code not in permission_codes:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail=f"缺少权限: {permission_code}"
            )

        return current_user

    return permission_checker


def check_lead_access(
    lead_id: str,
    current_user = Depends(get_current_active_user),
    team_id: int = Depends(get_current_user_team),
    db: Session = Depends(get_db)
):
    lead = _get_lead_by_identifier(db, lead_id, team_id)
    if not lead:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="线索不存在"
        )

    user_id = str(current_user.id)
    if lead.owner_id != user_id and lead.creator_id != user_id and not _has_permission(
        db, current_user.id, team_id, "lead:view:all"
    ):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="无权访问该线索"
        )

    return lead


def check_lead_owner(
    lead_id: str,
    current_user = Depends(get_current_active_user),
    team_id: int = Depends(get_current_user_team),
    db: Session = Depends(get_db)
):
    lead = _get_lead_by_identifier(db, lead_id, team_id)
    if not lead:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="线索不存在"
        )

    if lead.owner_id != str(current_user.id) and not _has_permission(
        db, current_user.id, team_id, "lead:edit:all"
    ):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="只有线索负责人或管理员可以操作"
        )

    return lead


def check_lead_delete_permission(
    lead_id: str,
    team_id: int = Depends(get_current_user_team),
    current_user = Depends(get_current_active_user),
    db: Session = Depends(get_db)
):
    """
    检查线索删除权限\uff08基于权限码\uff09

    权限规则\uff1a
    - lead:delete:all → 可删除任何线索
    - lead:delete:own → 只能删除自己负责的线索
    """

    lead = _get_lead_by_identifier(db, lead_id, team_id)
    if not lead:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="线索不存在"
        )

    # 获取用户权限
    user_permissions = permission_crud.get_user_permissions(db, current_user.id, team_id)
    permission_codes = {p.code for p in user_permissions}

    # 检查是否有全部删除权限
    if "lead:delete:all" in permission_codes:
        return lead

    # 检查是否有删除自己线索的权限
    if "lead:delete:own" in permission_codes:
        if lead.owner_id == str(current_user.id):
            return lead
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="只能删除自己负责的线索"
        )

    # 无任何删除权限
    raise HTTPException(
        status_code=status.HTTP_403_FORBIDDEN,
        detail="缺少权限: lead:delete:own 或 lead:delete:all"
    )


def check_lead_edit_permission(
    lead_id: str,
    team_id: int = Depends(get_current_user_team),
    current_user = Depends(get_current_active_user),
    db: Session = Depends(get_db)
):
    """
    检查线索编辑权限\uff08基于权限码\uff09

    权限规则\uff1a
    - lead:edit:all → 可编辑任何线索
    - lead:edit:own → 只能编辑自己负责的线索
    """

    lead = _get_lead_by_identifier(db, lead_id, team_id)
    if not lead:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="线索不存在"
        )

    # 获取用户权限
    user_permissions = permission_crud.get_user_permissions(db, current_user.id, team_id)
    permission_codes = {p.code for p in user_permissions}

    # 检查是否有全部编辑权限
    if "lead:edit:all" in permission_codes:
        return lead

    # 检查是否有编辑自己线索的权限
    if "lead:edit:own" in permission_codes:
        if lead.owner_id == str(current_user.id):
            return lead
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="只能编辑自己负责的线索"
        )

    # 无任何编辑权限
    raise HTTPException(
        status_code=status.HTTP_403_FORBIDDEN,
        detail="缺少权限: lead:edit:own 或 lead:edit:all"
    )


def check_customer_delete_permission(
    customer_id: str,
    team_id: int = Depends(get_current_user_team),
    current_user = Depends(get_current_active_user),
    db: Session = Depends(get_db)
):
    """
    检查客户删除权限\uff08基于权限码\uff09

    权限规则\uff1a
    - customer:delete:all → 可删除任何客户
    - customer:delete:own → 只能删除自己负责的客户
    """

    customer = _get_customer_by_identifier(db, customer_id, team_id)
    if not customer:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="客户不存在"
        )

    # 获取用户权限
    user_permissions = permission_crud.get_user_permissions(db, current_user.id, team_id)
    permission_codes = {p.code for p in user_permissions}

    # 检查是否有全部删除权限
    if "customer:delete:all" in permission_codes:
        return customer

    # 检查是否有删除自己客户的权限
    if "customer:delete:own" in permission_codes:
        if customer.owner_id == str(current_user.id):
            return customer
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="只能删除自己负责的客户"
        )

    # 无任何删除权限
    raise HTTPException(
        status_code=status.HTTP_403_FORBIDDEN,
        detail="缺少权限: customer:delete:own 或 customer:delete:all"
    )


CustomerRight = Literal["profile", "contact", "billing", "member"]

# 客户各项维护权限 -> (自己的客户, 所有客户); 写跟进走 customer_activity_access_policy
CUSTOMER_RIGHT_PERMISSIONS: dict[str, tuple[str, str]] = {
    "profile": ("customer:profile_edit:own", "customer:profile_edit:all"),
    "contact": ("customer:contact_manage:own", "customer:contact_manage:all"),
    "billing": ("customer:billing_edit:own", "customer:billing_edit:all"),
    "member": ("customer:member_manage:own", "customer:member_manage:all"),
}
# 客户成员 EDIT 可维护资料/联系人/开票部署, 但不能管理成员
_CUSTOMER_RIGHT_MEMBER_LEVEL: dict[str, str | None] = {
    "profile": "EDIT",
    "contact": "EDIT",
    "billing": "EDIT",
    "member": None,
}
_CUSTOMER_RIGHT_DENIED: dict[str, str] = {
    "profile": "你没有修改该客户资料的权限",
    "contact": "你没有管理该客户联系人的权限",
    "billing": "你没有修改该客户开票或部署信息的权限",
    "member": "你没有管理该客户成员的权限",
}


def has_customer_right(
    db: Session,
    customer: "Customer",
    team_id: int,
    user_id: int,
    right: CustomerRight,
    permission_codes: set[str] | frozenset[str],
) -> bool:
    """所有客户权限 / 客户成员级别 / 负责人 + 自己客户权限, 任一满足即可"""
    own_code, all_code = CUSTOMER_RIGHT_PERMISSIONS[right]
    if all_code in permission_codes:
        return True
    member_level = _CUSTOMER_RIGHT_MEMBER_LEVEL[right]
    if member_level and _customer_member_has_access(db, team_id, customer.id, user_id, member_level):
        return True
    return customer.owner_id == str(user_id) and own_code in permission_codes


def check_customer_right(
    customer_id: object, team_id: int, current_user: "User", db: Session, right: CustomerRight,
) -> "Customer":
    customer: Customer | None = _get_customer_by_identifier(db, customer_id, team_id)
    if not customer:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="客户不存在"
        )
    permission_codes = {p.code for p in permission_crud.get_user_permissions(db, current_user.id, team_id)}
    if not has_customer_right(db, customer, team_id, current_user.id, right, permission_codes):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail=_CUSTOMER_RIGHT_DENIED[right]
        )
    return customer


def check_opportunity_delete_permission(
    opportunity_id: str,
    team_id: int = Depends(get_current_user_team),
    current_user = Depends(get_current_active_user),
    db: Session = Depends(get_db)
):
    """
    检查商机删除权限\uff08基于权限码\uff09

    权限规则\uff1a
    - opportunity:delete:all → 可删除任何商机
    - opportunity:delete:own → 只能删除自己负责的商机
    """

    opportunity = _get_opportunity_by_public_id(db, opportunity_id, team_id)
    if not opportunity:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="商机不存在"
        )

    # 获取用户权限
    user_permissions = permission_crud.get_user_permissions(db, current_user.id, team_id)
    permission_codes = {p.code for p in user_permissions}

    # 检查是否有全部删除权限
    if "opportunity:delete:all" in permission_codes:
        return opportunity

    # 检查是否有删除自己商机的权限
    if "opportunity:delete:own" in permission_codes:
        if opportunity.owner_id == str(current_user.id):
            return opportunity
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="只能删除自己负责的商机"
        )

    # 无任何删除权限
    raise HTTPException(
        status_code=status.HTTP_403_FORBIDDEN,
        detail="缺少权限: opportunity:delete:own 或 opportunity:delete:all"
    )


def check_opportunity_edit_permission(
    opportunity_id: str,
    team_id: int = Depends(get_current_user_team),
    current_user = Depends(get_current_active_user),
    db: Session = Depends(get_db)
):
    """
    检查商机编辑权限\uff08基于权限码\uff09

    权限规则\uff1a
    - opportunity:edit:all → 可编辑任何商机
    - opportunity:edit:own → 只能编辑自己负责的商机
    """

    opportunity = _get_opportunity_by_public_id(db, opportunity_id, team_id)
    if not opportunity:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="商机不存在"
        )

    # 获取用户权限
    user_permissions = permission_crud.get_user_permissions(db, current_user.id, team_id)
    permission_codes = {p.code for p in user_permissions}

    # 检查是否有全部编辑权限
    if "opportunity:edit:all" in permission_codes:
        return opportunity

    # 检查是否有编辑自己商机的权限
    if "opportunity:edit:own" in permission_codes:
        if opportunity.owner_id == str(current_user.id):
            return opportunity
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="只能编辑自己负责的商机"
        )

    # 无任何编辑权限
    raise HTTPException(
        status_code=status.HTTP_403_FORBIDDEN,
        detail="缺少权限: opportunity:edit:own 或 opportunity:edit:all"
    )


def check_contract_delete_permission(
    contract_id: int,
    team_id: int = Depends(get_current_user_team),
    current_user = Depends(get_current_active_user),
    db: Session = Depends(get_db)
):
    """
    检查合同删除权限\uff08基于权限码\uff09

    权限规则\uff1a
    - contract:delete:all → 可删除任何合同
    - contract:delete:own → 只能删除自己负责的合同
    """
    from app.crud.contract import contract_crud

    contract = contract_crud.get_by_id(db, contract_id, team_id)
    if not contract:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="合同不存在"
        )

    # 获取用户权限
    user_permissions = permission_crud.get_user_permissions(db, current_user.id, team_id)
    permission_codes = {p.code for p in user_permissions}

    # 检查是否有全部删除权限
    if "contract:delete:all" in permission_codes:
        return contract

    # 检查是否有删除自己合同的权限
    if "contract:delete:own" in permission_codes:
        if contract.owner_id == str(current_user.id):
            return contract
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="只能删除自己负责的合同"
        )

    # 无任何删除权限
    raise HTTPException(
        status_code=status.HTTP_403_FORBIDDEN,
        detail="缺少权限: contract:delete:own 或 contract:delete:all"
    )


def check_contract_edit_permission(
    contract_id: int,
    team_id: int = Depends(get_current_user_team),
    current_user = Depends(get_current_active_user),
    db: Session = Depends(get_db)
):
    """
    检查合同编辑权限\uff08基于权限码\uff09

    权限规则\uff1a
    - contract:edit:all → 可编辑任何合同
    - contract:edit:own → 只能编辑自己负责的合同
    """
    from app.crud.contract import contract_crud

    contract = contract_crud.get_by_id(db, contract_id, team_id)
    if not contract:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="合同不存在"
        )

    # 获取用户权限
    user_permissions = permission_crud.get_user_permissions(db, current_user.id, team_id)
    permission_codes = {p.code for p in user_permissions}

    # 检查是否有全部编辑权限
    if "contract:edit:all" in permission_codes:
        return contract

    # 检查是否有编辑自己合同的权限
    if "contract:edit:own" in permission_codes:
        if contract.owner_id == str(current_user.id):
            return contract
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="只能编辑自己负责的合同"
        )

    # 无任何编辑权限
    raise HTTPException(
        status_code=status.HTTP_403_FORBIDDEN,
        detail="缺少权限: contract:edit:own 或 contract:edit:all"
    )


# ===== View Permission Checkers =====

def check_lead_view_permission(
    lead_id: str,
    team_id: int = Depends(get_current_user_team),
    current_user = Depends(get_current_active_user),
    db: Session = Depends(get_db)
):
    """
    检查线索查看权限\uff08基于权限码\uff09

    权限规则\uff1a
    - lead:view:all → 可查看任何线索
    - lead:view:own → 只能查看自己负责或创建的线索
    """

    lead = _get_lead_by_identifier(db, lead_id, team_id)
    if not lead:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="线索不存在"
        )

    user_permissions = permission_crud.get_user_permissions(db, current_user.id, team_id)
    permission_codes = {p.code for p in user_permissions}

    # 检查是否有全部查看权限
    if "lead:view:all" in permission_codes:
        return lead

    # 检查是否有查看自己线索的权限
    if "lead:view:own" in permission_codes:
        if lead.owner_id == str(current_user.id) or lead.creator_id == str(current_user.id):
            return lead
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="只能查看自己负责的线索"
        )

    # 无任何查看权限
    raise HTTPException(
        status_code=status.HTTP_403_FORBIDDEN,
        detail="缺少权限: lead:view:own 或 lead:view:all"
    )


def check_customer_view_permission(
    customer_id: str,
    team_id: int = Depends(get_current_user_team),
    current_user = Depends(get_current_active_user),
    db: Session = Depends(get_db)
):
    """
    检查客户查看权限\uff08基于权限码\uff09

    权限规则\uff1a
    - customer:view:all → 可查看任何客户
    - customer:view:own → 可查看自己负责的客户
    - 客户团队成员 VIEW/FOLLOW_UP/EDIT → 可查看被授权的客户
    """

    customer = _get_customer_by_identifier(db, customer_id, team_id)
    if not customer:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="客户不存在"
        )

    user_permissions = permission_crud.get_user_permissions(db, current_user.id, team_id)
    permission_codes = {p.code for p in user_permissions}

    # 检查是否有全部查看权限
    if "customer:view:all" in permission_codes:
        return customer

    if _customer_member_has_access(db, team_id, customer.id, current_user.id, "VIEW"):
        return customer

    # 检查是否有查看自己客户的权限
    if "customer:view:own" in permission_codes:
        if customer.owner_id == str(current_user.id):
            return customer
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="只能查看自己负责或参与协作的客户"
        )

    # 无任何查看权限
    raise HTTPException(
        status_code=status.HTTP_403_FORBIDDEN,
        detail="缺少权限: customer:view:own 或 customer:view:all"
    )


def check_customer_activity_permission(
    customer_id: str,
    team_id: int = Depends(get_current_user_team),
    current_user = Depends(get_current_active_user),
    db: Session = Depends(get_db),
):
    from app.services.customer_activity_access_policy import (
        CustomerActivityAccessDeniedError,
        CustomerActivityCustomerNotFoundError,
        customer_activity_access_policy,
    )

    user_permissions = permission_crud.get_user_permissions(db, current_user.id, team_id)
    permission_codes = frozenset(permission.code for permission in user_permissions)
    try:
        return customer_activity_access_policy.resolve_customer(
            db,
            customer_identifier=customer_id,
            team_id=team_id,
            user_id=current_user.id,
            permission_codes=permission_codes,
        )
    except CustomerActivityCustomerNotFoundError as exc:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="客户不存在",
        ) from exc
    except CustomerActivityAccessDeniedError as exc:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="你没有跟进该客户的权限",
        ) from exc


def check_follow_up_task_direct_view_permission(
    task_id: str,
    team_id: int = Depends(get_current_user_team),
    current_user = Depends(get_current_active_user),
    db: Session = Depends(get_db),
):
    """
    检查跟进任务直接查看权限。

    权限规则\uff1a
    - task public_id 必须合法\uff0c内部不接受数据库主键作为对外入参。
    - 任务 owner 可查看自己的任务。
    - 持有 follow_up_task:view:all 可查看团队内所有任务。
    """
    task = _get_follow_up_task_by_public_id(db, task_id, team_id)
    if not task:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="跟进任务不存在",
        )

    if task.owner_id == str(current_user.id):
        return task

    user_permissions = permission_crud.get_user_permissions(db, current_user.id, team_id)
    permission_codes = {p.code for p in user_permissions}

    if "follow_up_task:view:all" in permission_codes:
        return task

    raise HTTPException(
        status_code=status.HTTP_403_FORBIDDEN,
        detail="缺少跟进任务查看权限",
    )


def check_follow_up_task_view_permission(
    task_id: str,
    team_id: int = Depends(get_current_user_team),
    current_user = Depends(get_current_active_user),
    db: Session = Depends(get_db),
):
    """
    检查客户上下文里的跟进任务查看权限。

    该 helper 适用于客户详情、客户上下文 Agent 回答等场景\uff1b全局任务详情应使用
    check_follow_up_task_direct_view_permission\uff0c避免客户查看权限被扩大成任务管理视图权限。
    """
    task = _get_follow_up_task_by_public_id(db, task_id, team_id)
    if not task:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="跟进任务不存在",
        )

    if task.owner_id == str(current_user.id):
        return task

    user_permissions = permission_crud.get_user_permissions(db, current_user.id, team_id)
    permission_codes = {p.code for p in user_permissions}

    if "follow_up_task:view:all" in permission_codes:
        return task

    if task.customer_id is not None:
        check_customer_view_permission(task.customer_id, team_id, current_user, db)
        return task

    if task.linked_entity_type and task.linked_entity_id is not None:
        from app.services.entity_access_service import entity_access_service

        if entity_access_service.user_can_view_entity(
            db,
            team_id=team_id,
            user_id=current_user.id,
            entity_type=task.linked_entity_type,
            entity_identifier=task.linked_entity_id,
        ):
            return task

    raise HTTPException(
        status_code=status.HTTP_403_FORBIDDEN,
        detail="无权查看该跟进任务",
    )


def check_follow_up_task_owner_permission(
    task_id: str,
    team_id: int = Depends(get_current_user_team),
    current_user = Depends(get_current_active_user),
    db: Session = Depends(get_db),
):
    """
    检查跟进任务状态操作权限。

    能查看客户或任务\uff0c不代表能完成/取消任务\uff1bPhase 1 以任务 owner 为准\uff0c
    持有 follow_up_task:operate:all 可处理他人的任务。
    """
    task = _get_follow_up_task_by_public_id(db, task_id, team_id)
    if not task:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="跟进任务不存在",
        )

    if task.owner_id == str(current_user.id):
        return task

    user_permissions = permission_crud.get_user_permissions(db, current_user.id, team_id)
    permission_codes = {p.code for p in user_permissions}
    if "follow_up_task:operate:all" in permission_codes:
        return task

    raise HTTPException(
        status_code=status.HTTP_403_FORBIDDEN,
        detail="只能操作自己的跟进任务",
    )


def check_opportunity_view_permission(
    opportunity_id: str,
    team_id: int = Depends(get_current_user_team),
    current_user = Depends(get_current_active_user),
    db: Session = Depends(get_db)
):
    """
    检查商机查看权限\uff08基于权限码\uff09

    权限规则\uff1a
    - opportunity:view:all → 可查看任何商机
    - opportunity:view:own → 只能查看自己负责的商机
    - 客户团队成员 VIEW/FOLLOW_UP/EDIT → 可查看该客户下的商机
    """

    opportunity = _get_opportunity_by_public_id(db, opportunity_id, team_id)
    if not opportunity:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="商机不存在"
        )

    user_permissions = permission_crud.get_user_permissions(db, current_user.id, team_id)
    permission_codes = {p.code for p in user_permissions}

    # 检查是否有全部查看权限
    if "opportunity:view:all" in permission_codes:
        return opportunity

    if _customer_member_has_access(db, team_id, opportunity.customer_id, current_user.id, "VIEW"):
        return opportunity

    # 检查是否有查看自己商机的权限
    if "opportunity:view:own" in permission_codes:
        if opportunity.owner_id == str(current_user.id):
            return opportunity
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="只能查看自己负责的商机"
        )

    # 无任何查看权限
    raise HTTPException(
        status_code=status.HTTP_403_FORBIDDEN,
        detail="缺少权限: opportunity:view:own 或 opportunity:view:all"
    )


def check_contract_view_permission(
    contract_id: int,
    team_id: int = Depends(get_current_user_team),
    current_user = Depends(get_current_active_user),
    db: Session = Depends(get_db)
):
    """
    检查合同查看权限\uff08基于权限码\uff09

    权限规则\uff1a
    - contract:view:all → 可查看任何合同
    - contract:view:own → 只能查看自己负责的合同
    """
    from app.crud.contract import contract_crud

    contract = contract_crud.get_by_id(db, contract_id, team_id)
    if not contract:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="合同不存在"
        )

    user_permissions = permission_crud.get_user_permissions(db, current_user.id, team_id)
    permission_codes = {p.code for p in user_permissions}
    # 检查是否有全部查看权限
    if "contract:view:all" in permission_codes:
        return contract

    # 检查是否有查看自己合同的权限
    if "contract:view:own" in permission_codes and contract.owner_id == str(current_user.id):
        return contract

    # 该客户的有效协作成员可只读查看 (CRM-302)
    if user_can_read_contract(db, team_id, contract, current_user.id, permission_codes):
        return contract

    if "contract:view:own" in permission_codes:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="只能查看自己负责的合同"
        )

    # 无任何查看权限
    raise HTTPException(
        status_code=status.HTTP_403_FORBIDDEN,
        detail="缺少权限: contract:view:own 或 contract:view:all"
    )


def check_invoice_view_permission(
    invoice_application_id: int,
    team_id: int = Depends(get_current_user_team),
    current_user = Depends(get_current_active_user),
    db: Session = Depends(get_db)
):
    """
    检查发票申请查看权限\uff08基于权限码\uff09

    权限规则\uff1a
    - invoice:view:all → 可查看任何发票申请
    - invoice:view:own → 可查看自己申请的发票申请
    """
    from app.crud.invoice import invoice_application_crud

    application = invoice_application_crud.get_by_id(db, invoice_application_id, team_id)
    if not application:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="发票申请不存在"
        )

    user_permissions = permission_crud.get_user_permissions(db, current_user.id, team_id)
    permission_codes = {p.code for p in user_permissions}

    # 检查是否有全部查看权限
    if "invoice:view:all" in permission_codes:
        return application

    # 检查是否有查看自己发票申请的权限
    if "invoice:view:own" in permission_codes:
        if application.applicant_id == str(current_user.id):
            return application
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="只能查看自己申请的发票申请"
        )

    # 无任何查看权限
    raise HTTPException(
        status_code=status.HTTP_403_FORBIDDEN,
        detail="缺少权限: invoice:view:own 或 invoice:view:all"
    )


def check_invoice_write_scope(
    invoice_application_id: int,
    team_id: int = Depends(get_current_user_team),
    current_user = Depends(get_current_active_user),
    db: Session = Depends(get_db)
):
    """
    单据负责人是写入责任边界。

    客户可见只够只读。对指定发票发起重开等写入操作需要\uff1a
    - invoice:view:all / invoice:edit:all
    - 或当前用户是该发票申请人
    """
    from app.crud.invoice import invoice_application_crud

    application = invoice_application_crud.get_by_id(db, invoice_application_id, team_id)
    if not application:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="发票申请不存在"
        )

    user_permissions = permission_crud.get_user_permissions(db, current_user.id, team_id)
    permission_codes = {p.code for p in user_permissions}

    if "invoice:view:all" in permission_codes or "invoice:edit:all" in permission_codes:
        return application

    if application.applicant_id == str(current_user.id):
        return application

    raise HTTPException(
        status_code=status.HTTP_403_FORBIDDEN,
        detail="只能操作自己申请的发票申请"
    )


def check_invoice_edit_permission(
    invoice_application_id: int,
    team_id: int = Depends(get_current_user_team),
    current_user = Depends(get_current_active_user),
    db: Session = Depends(get_db)
):
    """
    检查发票申请编辑权限\uff08基于权限码\uff09

    权限规则\uff1a
    - invoice:edit:all → 可编辑任何发票申请
    - invoice:edit:own → 只能编辑自己申请的发票申请
    """
    from app.crud.invoice import invoice_application_crud

    application = invoice_application_crud.get_by_id(db, invoice_application_id, team_id)
    if not application:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="发票申请不存在"
        )

    user_permissions = permission_crud.get_user_permissions(db, current_user.id, team_id)
    permission_codes = {p.code for p in user_permissions}

    if "invoice:edit:all" in permission_codes:
        return application

    if "invoice:edit:own" in permission_codes:
        if application.applicant_id == str(current_user.id):
            return application
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="只能编辑自己申请的发票申请"
        )

    raise HTTPException(
        status_code=status.HTTP_403_FORBIDDEN,
        detail="缺少权限: invoice:edit:own 或 invoice:edit:all"
    )


def check_payment_view_permission(
    payment_plan_id: int,
    team_id: int = Depends(get_current_user_team),
    current_user = Depends(get_current_active_user),
    db: Session = Depends(get_db)
):
    """
    检查回款计划查看权限\uff08基于权限码\uff09

    权限规则\uff1a
    - payment:view:all → 可查看任何回款计划
    - payment:view:own → 只能查看自己负责的回款计划\uff08申请人\uff09
    """
    from app.crud.payment import payment_plan_crud

    plan = payment_plan_crud.get_by_id(db, payment_plan_id, team_id)
    if not plan:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="回款计划不存在"
        )

    user_permissions = permission_crud.get_user_permissions(db, current_user.id, team_id)
    permission_codes = {p.code for p in user_permissions}

    # 检查是否有全部查看权限
    if "payment:view:all" in permission_codes:
        return plan

    # 检查是否有查看自己回款计划的权限
    if "payment:view:own" in permission_codes:
        # 回款计划的负责人通过合同关联
        if plan.contract and plan.contract.owner_id == str(current_user.id):
            return plan
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="只能查看自己负责的回款计划"
        )

    # 无任何查看权限
    raise HTTPException(
        status_code=status.HTTP_403_FORBIDDEN,
        detail="缺少权限: payment:view:own 或 payment:view:all"
    )
