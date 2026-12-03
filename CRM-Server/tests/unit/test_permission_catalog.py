from app.permissions.catalog import (
    CATALOG_CODES,
    FINANCE,
    GROUPS,
    OPT_IN_CODES,
    SALES_DIRECTOR,
    SALES_MEMBER,
    TEAM_ADMIN,
    catalog_groups,
    default_codes_for,
)

EXPORT_PERMISSION_CODES = {
    "customer:export",
    "follow_up_task:export",
    "lead:export",
    "opportunity:export",
    "contract:export",
    "payment:plan:export",
    "payment:record:export",
    "invoice:export",
    "approval:export",
}


def test_datatable_export_permissions_are_admin_only_by_default() -> None:
    assert EXPORT_PERMISSION_CODES <= default_codes_for(TEAM_ADMIN)
    for role_code in (SALES_DIRECTOR, SALES_MEMBER, FINANCE):
        assert EXPORT_PERMISSION_CODES.isdisjoint(default_codes_for(role_code))


def test_team_admin_template_excludes_only_opt_in_codes() -> None:
    assert default_codes_for(TEAM_ADMIN) == CATALOG_CODES - OPT_IN_CODES


def test_role_page_groups_are_ordered_and_scope_comes_first() -> None:
    groups = catalog_groups()
    assert [group.name for group, _ in groups] == ["客户", "线索", "商机", "合同", "回款", "发票", "设置"]
    assert len(groups) == len(GROUPS)
    for _, entries in groups:
        kinds = [entry.kind for entry in entries]
        assert kinds == sorted(kinds, key=lambda kind: kind != "scope")
    assert {entry.code for _, entries in groups for entry in entries} == CATALOG_CODES
