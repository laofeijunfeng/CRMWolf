from app.core.list_export import ListExportCatalog, ListExportField

FOLLOW_UP_TASKS_LIST_EXPORT_CATALOG = ListExportCatalog(
    resource="follow_up_tasks",
    sheet_name="待办中心列表",
    fields=(
        ListExportField("public_id", "业务 ID", "text"),
        ListExportField("task_kind_label", "任务类型", "text"),
        ListExportField("business_type_label", "业务类型", "text"),
        ListExportField("source_label", "来源", "text"),
        ListExportField("customer_name", "客户", "text"),
        ListExportField("linked_entity_label", "关联单据", "text"),
        ListExportField("product_name", "产品", "text"),
        ListExportField("tracking_content", "追踪内容", "text"),
        ListExportField("owner_name", "执行人", "text"),
        ListExportField("creator_name", "派发人", "text"),
        ListExportField("status_label", "状态", "text"),
        ListExportField("tracking_time", "跟进时效", "datetime"),
    ),
)
