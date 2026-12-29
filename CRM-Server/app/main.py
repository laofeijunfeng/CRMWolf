import asyncio
import os

from fastapi import FastAPI, HTTPException
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from pydantic import ValidationError
from sqlalchemy.exc import SQLAlchemyError

# 初始化日志系统(开发环境开启 DEBUG)
from app.core.logging import get_logger, setup_logging

debug_mode = os.getenv("CRM_DEBUG", "true").lower() == "true"
setup_logging(debug=debug_mode)
logger = get_logger(__name__)

from app.api import (
    acquisition_sources,
    approval_ai,
    approvals,
    assistant_settings,
    auth,
    business_journeys,
    campaign_lists,
    collaboration_notes,
    contracts,
    customer_activities,
    customer_deal_journeys,
    customer_enrichment,
    customer_procurement,
    customer_relations,
    customer_timeline,
    customer_trade_parties,
    customers,
    dashboards,
    filter_options,
    follow_up_tasks,
    global_search,
    industry,
    internal_discussions,
    invoices,
    leads,
    legacy_agent,
    oauth,
    operation_logs,
    operations,
    opportunities,
    opportunity_stages,
    payments,
    permissions,
    procurement_admin,
    procurement_ai,
    procurement_methods,
    procurement_stage_templates,
    products,
    roles,
    system_configs,
    teams,
    users,
    view_preferences,
)
from app.api.ai_config import router as ai_config_router
from app.api.assistant import router as assistant_router
from app.api.customer_ai import router as customer_ai_router
from app.api.customer_profiles import router as customer_profiles_router
from app.api.deployment import router as deployment_router  # 新增

# Frontend Logs 路由
from app.api.frontend_logs import router as frontend_logs_router
from app.api.im_bots import router as im_bots_router
from app.api.license_application import router as license_application_router  # 新增
from app.api.automations import router as automations_router
from app.api.workflows import router as workflows_router
from app.core.exceptions import (
    AppException,
    app_exception_handler,
    generic_exception_handler,
    http_exception_handler,
    pydantic_validation_exception_handler,
    sqlalchemy_exception_handler,
    validation_exception_handler,
)

# 导入初始化服务
from app.services.init_service import init_permissions

app = FastAPI(
    title="CRM API",
    description="Customer Relationship Management API",
    version="1.0.0"
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
    expose_headers=["Content-Disposition"],
)

app.add_exception_handler(AppException, app_exception_handler)
app.add_exception_handler(HTTPException, http_exception_handler)
app.add_exception_handler(RequestValidationError, validation_exception_handler)
app.add_exception_handler(ValidationError, pydantic_validation_exception_handler)
app.add_exception_handler(SQLAlchemyError, sqlalchemy_exception_handler)
app.add_exception_handler(Exception, generic_exception_handler)

# ========================================
# 路由注册(统一 /api 前缀)
# ========================================
from fastapi import APIRouter

# 创建主 API 路由
api_router = APIRouter()

# === 认证相关(模块内部无 /v1,main.py 添加 /v1)===
api_router.include_router(auth.router, prefix="/v1")
api_router.include_router(users.router, prefix="/v1")
api_router.include_router(roles.router, prefix="/v1")
api_router.include_router(permissions.router, prefix="/v1")

# === 业务路由(模块内部已有 /v1)===
api_router.include_router(leads.router)
api_router.include_router(leads.analytics_router)
api_router.include_router(procurement_ai.router)
api_router.include_router(approval_ai.router)
api_router.include_router(customer_enrichment.router)
api_router.include_router(customers.router)
api_router.include_router(customer_deal_journeys.router)
api_router.include_router(customer_timeline.router)
api_router.include_router(customer_ai_router)
api_router.include_router(customer_profiles_router)
api_router.include_router(industry.router)
api_router.include_router(customer_procurement.router)
api_router.include_router(customer_relations.router)
api_router.include_router(customer_trade_parties.router)
api_router.include_router(customer_activities.router)
api_router.include_router(opportunities.router)
api_router.include_router(workflows_router)
api_router.include_router(automations_router)
api_router.include_router(opportunities.analytics_router)
api_router.include_router(filter_options.router)
api_router.include_router(contracts.router)
api_router.include_router(approvals.router)
api_router.include_router(dashboards.router)
api_router.include_router(follow_up_tasks.router)
api_router.include_router(follow_up_tasks.projection_router)
api_router.include_router(follow_up_tasks.observability_router)
api_router.include_router(global_search.router)
api_router.include_router(internal_discussions.router)
api_router.include_router(collaboration_notes.router)
api_router.include_router(business_journeys.router)
api_router.include_router(system_configs.router)
api_router.include_router(view_preferences.router)
api_router.include_router(campaign_lists.router)
api_router.include_router(payments.router)
api_router.include_router(invoices.router, prefix="/v1")
api_router.include_router(invoices.invoice_router, prefix="/v1")
api_router.include_router(operation_logs.router, prefix="/v1")
api_router.include_router(operations.router)
api_router.include_router(acquisition_sources.router)
api_router.include_router(procurement_methods.router)
api_router.include_router(procurement_stage_templates.router)
api_router.include_router(opportunity_stages.router)
api_router.include_router(procurement_admin.router)
api_router.include_router(teams.router)
api_router.include_router(oauth.router)
api_router.include_router(deployment_router)  # 新增:部署信息管理
api_router.include_router(products.router)
api_router.include_router(license_application_router)  # 新增:License申请管理

# === AI 相关路由 ===
api_router.include_router(ai_config_router)
api_router.include_router(assistant_router)
api_router.include_router(legacy_agent.router)  # ADR 0003: 410 stub, no new turns
api_router.include_router(assistant_settings.router)
api_router.include_router(im_bots_router)
api_router.include_router(frontend_logs_router)

# 注册主 API 路由到 app(添加统一的 /api 前缀)
app.include_router(api_router, prefix="/api")


@app.on_event("startup")
async def startup_event():
    """应用启动时初始化权限和定时任务"""
    from app.core.app_loop import bind_app_loop

    bind_app_loop(asyncio.get_running_loop())
    logger.info("应用启动，开始初始化权限...")
    init_permissions()

    logger.info("启动客户活动 AI 持久任务恢复扫描...")
    from app.tasks.customer_activity_ai_job_recovery import (
        start_customer_activity_ai_job_recovery_scheduler,
    )
    start_customer_activity_ai_job_recovery_scheduler()

    logger.info("启动客户初始补全持久任务恢复扫描...")
    from app.tasks.customer_enrichment_recovery import (
        start_customer_enrichment_recovery_scheduler,
    )
    start_customer_enrichment_recovery_scheduler()

    logger.info("启动客户初始补全历史回填任务...")
    from app.tasks.customer_enrichment_backfill import (
        start_customer_enrichment_backfill_scheduler,
    )
    start_customer_enrichment_backfill_scheduler()

    logger.info("启动客户初始补全对账任务...")
    from app.tasks.customer_enrichment_reconciliation import (
        start_customer_enrichment_reconciliation_scheduler,
    )
    start_customer_enrichment_reconciliation_scheduler()

    logger.info("启动客户证据向量同步任务...")
    from app.tasks.customer_evidence_sync import start_customer_evidence_sync_scheduler
    start_customer_evidence_sync_scheduler()


    logger.info("启动跟进确认投递恢复扫描任务...")
    from app.tasks.follow_up_confirmation_delivery_recovery import (
        start_follow_up_confirmation_delivery_recovery_scheduler,
    )
    start_follow_up_confirmation_delivery_recovery_scheduler()

    logger.info("启动客户活动后提交持久任务恢复扫描...")
    from app.tasks.customer_activity_post_commit_recovery import (
        start_customer_activity_post_commit_recovery_scheduler,
    )
    start_customer_activity_post_commit_recovery_scheduler()
    logger.info("启动 Assistant 2.0 跟进任务投影恢复扫描...")
    from app.tasks.assistant_follow_up_projection_recovery import (
        start_assistant_follow_up_projection_recovery_scheduler,
    )
    start_assistant_follow_up_projection_recovery_scheduler()

    logger.info("启动出站通知持久任务恢复扫描...")
    from app.tasks.outbound_notification_recovery import (
        start_outbound_notification_recovery_scheduler,
    )
    start_outbound_notification_recovery_scheduler()
    logger.info("启动自动化定时扫描与恢复调度...")
    from app.tasks.automation_recovery import start_automation_recovery_scheduler
    from app.tasks.automation_scheduler import start_automation_scheduler
    start_automation_scheduler()
    start_automation_recovery_scheduler()

    from app.tasks.assistant_turn_recovery import start_assistant_turn_recovery
    start_assistant_turn_recovery()

    from app.tasks.assistant_attachment_cleanup import start_assistant_attachment_cleanup_scheduler
    start_assistant_attachment_cleanup_scheduler()

    from app.tasks.dashboard_snapshot_scheduler import start_dashboard_snapshot_scheduler
    start_dashboard_snapshot_scheduler()
    from app.tasks.todo_overdue_reminder import start_todo_overdue_reminder_scheduler
    start_todo_overdue_reminder_scheduler()
    logger.info("启动客户长期笔记 AI 提炼持久任务恢复扫描...")
    from app.tasks.collaboration_note_refine_recovery import (
        start_collaboration_note_refine_recovery_scheduler,
    )
    start_collaboration_note_refine_recovery_scheduler()

    logger.info("审批超时自动催办任务已停用，催办改为审批中心手动触发")


@app.on_event("shutdown")
async def shutdown_event():
    """应用关闭时停止后台调度任务"""
    from app.tasks.assistant_follow_up_projection_recovery import (
        stop_assistant_follow_up_projection_recovery_scheduler,
    )
    from app.tasks.customer_activity_ai_job_recovery import (
        stop_customer_activity_ai_job_recovery_scheduler,
    )
    from app.tasks.customer_activity_post_commit_recovery import (
        stop_customer_activity_post_commit_recovery_scheduler,
    )
    from app.tasks.customer_enrichment_backfill import (
        stop_customer_enrichment_backfill_scheduler,
    )
    from app.tasks.customer_enrichment_reconciliation import (
        stop_customer_enrichment_reconciliation_scheduler,
    )
    from app.tasks.customer_enrichment_recovery import (
        stop_customer_enrichment_recovery_scheduler,
    )
    stop_assistant_follow_up_projection_recovery_scheduler()
    from app.tasks.customer_evidence_sync import stop_customer_evidence_sync_scheduler
    from app.tasks.follow_up_confirmation_delivery_recovery import (
        stop_follow_up_confirmation_delivery_recovery_scheduler,
    )
    from app.tasks.outbound_notification_recovery import (
        stop_outbound_notification_recovery_scheduler,
    )
    from app.tasks.automation_recovery import stop_automation_recovery_scheduler
    from app.tasks.automation_scheduler import stop_automation_scheduler

    stop_customer_activity_ai_job_recovery_scheduler()
    stop_automation_scheduler()
    stop_automation_recovery_scheduler()
    stop_customer_enrichment_recovery_scheduler()
    stop_customer_enrichment_backfill_scheduler()
    stop_customer_enrichment_reconciliation_scheduler()
    stop_customer_activity_post_commit_recovery_scheduler()
    stop_outbound_notification_recovery_scheduler()
    stop_follow_up_confirmation_delivery_recovery_scheduler()
    from app.tasks.assistant_turn_recovery import stop_assistant_turn_recovery
    stop_assistant_turn_recovery()
    from app.tasks.assistant_attachment_cleanup import stop_assistant_attachment_cleanup_scheduler
    stop_assistant_attachment_cleanup_scheduler()
    from app.tasks.dashboard_snapshot_scheduler import stop_dashboard_snapshot_scheduler
    stop_dashboard_snapshot_scheduler()
    from app.tasks.todo_overdue_reminder import stop_todo_overdue_reminder_scheduler
    stop_todo_overdue_reminder_scheduler()
    from app.tasks.collaboration_note_refine_recovery import (
        stop_collaboration_note_refine_recovery_scheduler,
    )
    stop_collaboration_note_refine_recovery_scheduler()
    from app.services.assistant.turns import stop_turn_runner
    stop_turn_runner()
    stop_customer_evidence_sync_scheduler()
    from app.services.assistant.model_transport import aclose_shared_http_client
    await aclose_shared_http_client()


@app.get("/")
async def root():
    return {"message": "CRM API is running", "version": "1.0.0"}


@app.get("/health")
async def health_check():
    return {"status": "healthy"}

