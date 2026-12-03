from app.permissions.catalog import (
    CATALOG_CODES,
    GROUPS,
    OPT_IN_CODES,
    PERMISSIONS,
    TEAM_OWNER,
    TEMPLATE_KEYS,
    TEMPLATES,
    catalog_groups,
    template_codes,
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


def test_datatable_export_permissions_are_owner_only_by_default() -> None:
    assert EXPORT_PERMISSION_CODES <= template_codes(TEAM_OWNER)
    for key in TEMPLATE_KEYS - {TEAM_OWNER}:
        assert EXPORT_PERMISSION_CODES.isdisjoint(template_codes(key)), key


def test_team_owner_template_excludes_only_opt_in_codes() -> None:
    assert template_codes(TEAM_OWNER) == CATALOG_CODES - OPT_IN_CODES


def test_templates_are_seven_distinct_jobs_within_the_catalog() -> None:
    assert len(TEMPLATES) == len(TEMPLATE_KEYS) == 7
    assert len({template.name for template in TEMPLATES}) == 7
    for template in TEMPLATES:
        assert template.codes and template.codes <= CATALOG_CODES, template.key
        assert template.codes.isdisjoint(OPT_IN_CODES), template.key
    assert template_codes("custom") == frozenset()


def test_role_page_groups_are_ordered_and_scope_comes_first() -> None:
    groups = catalog_groups()
    assert [group.name for group, _ in groups] == ["客户", "线索", "商机", "合同", "回款", "发票", "设置"]
    assert len(groups) == len(GROUPS)
    for _, entries in groups:
        kinds = [entry.kind for entry in entries]
        assert kinds == sorted(kinds, key=lambda kind: kind != "scope")
    assert {entry.code for _, entries in groups for entry in entries} == CATALOG_CODES


def test_every_permission_explains_itself_in_one_line() -> None:
    for entry in PERMISSIONS:
        assert entry.description and "\n" not in entry.description, entry.code


def test_dependencies_are_closed_within_every_template() -> None:
    # 模板里不能出现「开着但置灰」的权限: 子项在模板内, 它依赖的父项也必须在。
    requires = {entry.code: entry.requires for entry in PERMISSIONS}
    assert all(parents <= CATALOG_CODES for parents in requires.values())
    for template in TEMPLATES:
        for code in template.codes:
            assert requires[code] <= template.codes, (template.key, code)
