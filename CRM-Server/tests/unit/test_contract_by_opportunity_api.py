"""Contract-by-opportunity read scope: permission + owner, or the contract customer's active collaborator (CRM-302)."""
from types import SimpleNamespace

import pytest
from fastapi import HTTPException

from app.api import contracts as contracts_api
from app.crud import permission as permission_crud_module
from app.crud.customer_member import customer_member_crud
from app.crud.opportunity import opportunity_crud
from app.utils.public_id import is_opportunity_public_id

OPPORTUNITY_PUBLIC_ID = next(
    f"opp_{index:032x}" for index in range(1, 100) if is_opportunity_public_id(f"opp_{index:032x}")
)
VIEWER = SimpleNamespace(id=1)


class _ContractCrud:
    def __init__(self, contract):
        self.contract = contract

    def get_by_opportunity_id(self, db, opportunity_id, team_id):
        return self.contract


def _grant(monkeypatch, *codes: str) -> None:
    monkeypatch.setattr(
        permission_crud_module.permission_crud,
        "get_user_permissions",
        lambda *args, **kwargs: [SimpleNamespace(code=code) for code in codes],
    )


def _opportunity(monkeypatch, *, public_id: str = OPPORTUNITY_PUBLIC_ID) -> None:
    monkeypatch.setattr(
        opportunity_crud, "get_by_public_id", lambda db, value, team_id: SimpleNamespace(
            id=12, public_id=public_id, opportunity_name="测试商机", purchase_type="NEW", customer_id=1,
        )
    )


def _visible_opportunity(monkeypatch) -> None:
    monkeypatch.setattr(
        contracts_api,
        "check_opportunity_view_permission",
        lambda opportunity_id, team_id, current_user, db: SimpleNamespace(
            id=12, public_id=OPPORTUNITY_PUBLIC_ID, opportunity_name="测试商机", purchase_type="NEW", customer_id=1,
        ),
    )
    monkeypatch.setattr(contracts_api, "_get_customer_basic_info", lambda db, customer_id: None)
    monkeypatch.setattr(
        contracts_api, "_contract_list_response_dict",
        lambda db, contract, **kwargs: {"id": contract.id, "owner_id": contract.owner_id},
    )
    monkeypatch.setattr(contracts_api, "ContractListResponse", lambda **payload: payload)


def test_returns_null_when_the_opportunity_has_no_contract(monkeypatch):
    _grant(monkeypatch, "contract:view:own")
    _visible_opportunity(monkeypatch)
    monkeypatch.setattr(contracts_api, "contract_crud", _ContractCrud(None))

    result = contracts_api.get_contract_by_opportunity(
        opportunity_id=OPPORTUNITY_PUBLIC_ID, team_id=1, current_user=VIEWER, db=SimpleNamespace(),
    )

    assert result is None


def test_raises_404_when_opportunity_is_missing(monkeypatch):
    monkeypatch.setattr(opportunity_crud, "get_by_public_id", lambda db, value, team_id: None)
    monkeypatch.setattr(contracts_api, "contract_crud", _ContractCrud(None))

    with pytest.raises(HTTPException) as exc_info:
        contracts_api.get_contract_by_opportunity(
            opportunity_id=OPPORTUNITY_PUBLIC_ID, team_id=1, current_user=VIEWER, db=SimpleNamespace(),
        )

    assert exc_info.value.status_code == 404
    assert exc_info.value.detail == "商机不存在"


def test_owner_scope_hides_another_owners_contract_and_denies_without_permission(monkeypatch):
    contract = SimpleNamespace(id=7, owner_id="2", customer_id=1)
    monkeypatch.setattr(contracts_api, "contract_crud", _ContractCrud(contract))
    _visible_opportunity(monkeypatch)
    monkeypatch.setattr(customer_member_crud, "has_access", lambda **kwargs: False)

    _grant(monkeypatch, "contract:view:own")
    result = contracts_api.get_contract_by_opportunity(
        opportunity_id=OPPORTUNITY_PUBLIC_ID, team_id=1, current_user=VIEWER, db=SimpleNamespace(),
    )
    assert result is None

    _grant(monkeypatch, "opportunity:view:all")
    with pytest.raises(HTTPException) as exc_info:
        contracts_api.get_contract_by_opportunity(
            opportunity_id=OPPORTUNITY_PUBLIC_ID, team_id=1, current_user=VIEWER, db=SimpleNamespace(),
        )
    assert exc_info.value.status_code == 403


def test_customer_collaborator_reads_the_contract_without_contract_permission(monkeypatch):
    contract = SimpleNamespace(id=7, owner_id="2", customer_id=1)
    monkeypatch.setattr(contracts_api, "contract_crud", _ContractCrud(contract))
    _visible_opportunity(monkeypatch)
    monkeypatch.setattr(customer_member_crud, "has_access", lambda **kwargs: kwargs["required_level"] == "VIEW")
    _grant(monkeypatch, "opportunity:view:all")

    result = contracts_api.get_contract_by_opportunity(
        opportunity_id=OPPORTUNITY_PUBLIC_ID, team_id=1, current_user=VIEWER, db=SimpleNamespace(),
    )

    assert result == {"id": 7, "owner_id": "2"}


def test_customer_collaborator_without_contract_permission_gets_null_while_there_is_no_contract(monkeypatch):
    """售前成员 (没有任何合同查看权限) 打开还没签合同的商机: 是空, 不是 403."""
    _visible_opportunity(monkeypatch)
    monkeypatch.setattr(contracts_api, "contract_crud", _ContractCrud(None))
    monkeypatch.setattr(customer_member_crud, "has_access", lambda **kwargs: kwargs["required_level"] == "VIEW")
    _grant(monkeypatch, "opportunity:view:all")

    result = contracts_api.get_contract_by_opportunity(
        opportunity_id=OPPORTUNITY_PUBLIC_ID, team_id=1, current_user=VIEWER, db=SimpleNamespace(),
    )

    assert result is None


def test_non_member_without_contract_permission_still_gets_403_while_there_is_no_contract(monkeypatch):
    _visible_opportunity(monkeypatch)
    monkeypatch.setattr(contracts_api, "contract_crud", _ContractCrud(None))
    monkeypatch.setattr(customer_member_crud, "has_access", lambda **kwargs: False)
    _grant(monkeypatch, "opportunity:view:all")

    with pytest.raises(HTTPException) as exc_info:
        contracts_api.get_contract_by_opportunity(
            opportunity_id=OPPORTUNITY_PUBLIC_ID, team_id=1, current_user=VIEWER, db=SimpleNamespace(),
        )

    assert exc_info.value.status_code == 403
