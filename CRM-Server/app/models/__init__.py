from app.models.acquisition_source import AcquisitionSource
from app.models.ai_config import AIConfig
from app.models.ai_write_idempotency import (
    AgentIdempotencyKey,
    AgentIdempotencyStatus,
)
from app.models.approval import Approval, ApprovalFlow, ApprovalNode, ApprovalRecord
from app.models.assistant import AssistantAction, AssistantTask, AssistantTaskStatus, AssistantWaitingType
from app.models.assistant_conversation import AssistantConversation, AssistantConversationEntry
from app.models.assistant_follow_up_projection_job import (
    AssistantFollowUpProjectionJob as AssistantFollowUpProjectionJob,
)
from app.models.assistant_follow_up_projection_job import (
    AssistantFollowUpProjectionJobStatus as AssistantFollowUpProjectionJobStatus,
)
from app.models.assistant_metric_request import AssistantMetricRequest
from app.models.assistant_open_follow_up_suppression import AssistantOpenFollowUpSuppression
from app.models.assistant_settings import (
    AssistantEntryFeedback,
    AssistantSavedQuestion,
    AssistantTeamConvention,
    AssistantUserPreference,
)
from app.models.assistant_turn import AssistantRequest, AssistantTurn, AssistantTurnEvent
from app.models.assistant_uncovered_question import AssistantUncoveredQuestion
from app.models.automation import (
    Automation,
    AutomationConfirmation,
    AutomationConfirmationStatus,
    AutomationEvent,
    AutomationEventStatus,
    AutomationKind,
    AutomationRun,
    AutomationRunStatus,
    AutomationRunStep,
    AutomationStatus,
    AutomationStepStatus,
    AutomationTriggerKind,
    AutomationVersion,
)
from app.models.campaign_list import (
    CampaignList,
    CampaignListColumn,
    CampaignListColumnType,
    CampaignListEntityType,
    CampaignListItem,
    CampaignListOptionTone,
    CampaignListScope,
    CampaignListStatus,
    CampaignListTemplateKey,
)
from app.models.collaboration_note import (
    CollaborationNote,
    CollaborationNoteRefineJob,
    CollaborationNoteRefineStatus,
    CollaborationNoteRefineTriggerMode,
    CollaborationNoteScopeType,
    CollaborationNoteSourceType,
    CollaborationNoteVersion,
)
from app.models.command_execution import CommandExecution, CommandExecutionStatus
from app.models.contract import Contract, ContractStatus, PaymentStatus
from app.models.contract_change import ContractChangeRequest
from app.models.contract_revoke import ContractRevokeRequest
from app.models.conversation_log import ConversationLog
from app.models.customer import Contact, Customer, CustomerMember, CustomerProduct
from app.models.customer_activity import CustomerActivity
from app.models.customer_activity_ai_job import CustomerActivityAIJob
from app.models.customer_activity_cutover_run import CustomerActivityCutoverRun
from app.models.customer_activity_deletion import CustomerActivityDeletionTombstone
from app.models.customer_activity_post_commit_job import (
    CustomerActivityPostCommitJob,
    CustomerActivityPostCommitJobStatus,
)
from app.models.customer_context_answer_telemetry import CustomerContextAnswerTelemetry
from app.models.customer_enrichment_job import CustomerEnrichmentJob
from app.models.customer_fact import (
    CustomerFact,
    CustomerFactRevision,
    CustomerFactRevisionType,
    CustomerFactSource,
    CustomerFactStatus,
)
from app.models.customer_identity_term import (
    CustomerIdentityTerm,
    CustomerIdentityTermSource,
    CustomerIdentityTermStatus,
    CustomerIdentityTermType,
)
from app.models.customer_legacy_source_progress import CustomerLegacySourceProgress
from app.models.customer_license import CustomerLicense
from app.models.customer_profile_projection import (
    CustomerProfileCurrent,
    CustomerProfileProjectionVersion,
    CustomerProfilePublicationStatus,
    CustomerProfileStatus,
)
from app.models.customer_relation import (
    CustomerRelation,
    CustomerRelationDirection,
    CustomerRelationType,
)
from app.models.customer_trade_party import CustomerTradeParty
from app.models.customer_vector_document import (
    CustomerVectorDocument,
    CustomerVectorDocumentSourceType,
    CustomerVectorDocumentSyncStatus,
)
from app.models.dashboard import (
    ChartTemplate,
    ChartTemplateScope,
    Dashboard,
    DashboardChartType,
    DashboardDailySnapshot,
    DashboardShare,
    DashboardShareAccess,
    DashboardSnapshotRun,
    DashboardSnapshotRunStatus,
    DashboardStatusTransition,
    DashboardTeamAccess,
    DashboardUserPin,
    DashboardWidget,
    DashboardWidgetKind,
)
from app.models.deal_journey import (
    CustomerDealJourney,
    CustomerDealJourneyEvent,
    DealJourneyEventType,
    DealJourneySourceType,
    DealJourneyStatus,
)
from app.models.deployment import DeploymentInfo
from app.models.email_verification_code import EmailVerificationCode, VerificationPurpose
from app.models.global_search import (
    GlobalSearchEntityType,
    GlobalSearchEntry,
    UserRecentView,
)
from app.models.im_bot import IMBotProvider
from app.models.internal_discussion import (
    DiscussionNotification,
    DiscussionNotificationType,
    InternalDiscussion,
    InternalDiscussionEntityType,
)
from app.models.invoice import (
    InvoiceApplication,
    InvoiceApplicationStatus,
    InvoiceRedOffset,
    InvoiceRedOffsetSourceType,
    InvoiceReissueApplication,
    InvoiceReissueApplicationStatus,
    InvoiceTitle,
    InvoiceType,
    TitleTypeEnum,
)
from app.models.lead import CompanyScale, FollowUpMethod, Lead, LeadFollowUp, LeadProduct, LeadSource, LeadStatus
from app.models.license_application import LicenseApplication, LicenseApplicationStatus, LicenseType
from app.models.oauth import OAuthProviderConfig, UserOAuthAccount
from app.models.operation_log import EventAction, OperationLog, PrimaryResourceType
from app.models.opportunity import (
    Opportunity,
    OpportunityProductModule,
    OpportunityStage,
    PurchaseType,
)
from app.models.opportunity import OpportunityStatus as OpportunityStatus
from app.models.outbound_notification_job import (
    OutboundNotificationEventType,
    OutboundNotificationJob,
    OutboundNotificationJobStatus,
)
from app.models.payment import PaymentPlan, PaymentPlanStatus, PaymentRecord
from app.models.permission import Permission
from app.models.procurement import (
    OpportunityStageSnapshot,
    ProcurementMethod,
    ProcurementStageTemplate,
    StageTemplateChangeLog,
)
from app.models.product import Product, ProductModule, ProductModuleRole
from app.models.role import Role
from app.models.role_permission import RolePermission
from app.models.sales_commitment import (
    DueAtGranularity,
    FollowUpTask,
    FollowUpTaskConfirmationCase,
    FollowUpTaskConfirmationDeliveryPurpose,
    FollowUpTaskConfirmationPromptChannel,
    FollowUpTaskConfirmationPromptDelivery,
    FollowUpTaskConfirmationPromptStatus,
    FollowUpTaskConfirmationResolutionAction,
    FollowUpTaskConfirmationStatus,
    FollowUpTaskEvent,
    FollowUpTaskEventType,
    FollowUpTaskKind,
    FollowUpTaskLinkedEntityType,
    FollowUpTaskLLMMatcherRun,
    FollowUpTaskLLMMatcherRunStatus,
    FollowUpTaskProjectionRun,
    FollowUpTaskProjectionStatus,
    FollowUpTaskProjectionTrigger,
    FollowUpTaskReconciliationEvaluationRun,
    FollowUpTaskReconciliationEvaluationRunStatus,
    FollowUpTaskReconciliationRun,
    FollowUpTaskReconciliationRunStatus,
    FollowUpTaskReminderSuppressedReason,
    FollowUpTaskSourceType,
    FollowUpTaskStatus,
    FollowUpTaskTransitionPolicyDecisionLog,
    SalesCommitment,
    SalesCommitmentStatus,
)
from app.models.system_config import ConfigType, SystemConfig
from app.models.team import Team, UserTeam
from app.models.user import User, UserStatus
from app.models.user_role import UserRole
from app.models.view_preference import ViewPreference, ViewPreferenceScope
from app.models.workflow import VALID_TRANSITIONS, Workflow, WorkflowStatus

__all__ = [
    "VALID_TRANSITIONS",
    "AIConfig",
    "AcquisitionSource",
    "AgentIdempotencyKey",
    "AgentIdempotencyStatus",
    "Approval",
    "ApprovalFlow",
    "ApprovalNode",
    "ApprovalRecord",
    "AssistantAction",
    "AssistantConversation",
    "AssistantConversationEntry",
    "AssistantEntryFeedback",
    "AssistantMetricRequest",
    "AssistantOpenFollowUpSuppression",
    "AssistantRequest",
    "AssistantSavedQuestion",
    "AssistantTask",
    "AssistantTaskStatus",
    "AssistantTeamConvention",
    "AssistantTurn",
    "AssistantTurnEvent",
    "AssistantUncoveredQuestion",
    "AssistantUserPreference",
    "AssistantWaitingType",
    "Automation",
    "AutomationConfirmation",
    "AutomationConfirmationStatus",
    "AutomationEvent",
    "AutomationEventStatus",
    "AutomationKind",
    "AutomationRun",
    "AutomationRunStatus",
    "AutomationRunStep",
    "AutomationStatus",
    "AutomationStepStatus",
    "AutomationTriggerKind",
    "AutomationVersion",
    "CampaignList",
    "CampaignListColumn",
    "CampaignListColumnType",
    "CampaignListEntityType",
    "CampaignListItem",
    "CampaignListOptionTone",
    "CampaignListScope",
    "CampaignListStatus",
    "CampaignListTemplateKey",
    "ChartTemplate",
    "ChartTemplateScope",
    "CollaborationNote",
    "CollaborationNoteRefineJob",
    "CollaborationNoteRefineStatus",
    "CollaborationNoteRefineTriggerMode",
    "CollaborationNoteScopeType",
    "CollaborationNoteSourceType",
    "CollaborationNoteVersion",
    "CommandExecution",
    "CommandExecutionStatus",
    "CompanyScale",
    "ConfigType",
    "Contact",
    "Contract",
    "ContractChangeRequest",
    "ContractRevokeRequest",
    "ContractStatus",
    "ConversationLog",
    "Customer",
    "CustomerActivity",
    "CustomerActivityAIJob",
    "CustomerActivityCutoverRun",
    "CustomerActivityDeletionTombstone",
    "CustomerActivityPostCommitJob",
    "CustomerActivityPostCommitJobStatus",
    "CustomerContextAnswerTelemetry",
    "CustomerDealJourney",
    "CustomerDealJourneyEvent",
    "CustomerEnrichmentJob",
    "CustomerFact",
    "CustomerFactRevision",
    "CustomerFactRevisionType",
    "CustomerFactSource",
    "CustomerFactStatus",
    "CustomerIdentityTerm",
    "CustomerIdentityTermSource",
    "CustomerIdentityTermStatus",
    "CustomerIdentityTermType",
    "CustomerLegacySourceProgress",
    "CustomerLicense",
    "CustomerMember",
    "CustomerProduct",
    "CustomerProfileCurrent",
    "CustomerProfileProjectionVersion",
    "CustomerProfilePublicationStatus",
    "CustomerProfileStatus",
    "CustomerRelation",
    "CustomerRelationDirection",
    "CustomerRelationType",
    "CustomerTradeParty",
    "CustomerVectorDocument",
    "CustomerVectorDocumentSourceType",
    "CustomerVectorDocumentSyncStatus",
    "Dashboard",
    "DashboardChartType",
    "DashboardDailySnapshot",
    "DashboardShare",
    "DashboardShareAccess",
    "DashboardSnapshotRun",
    "DashboardSnapshotRunStatus",
    "DashboardStatusTransition",
    "DashboardTeamAccess",
    "DashboardUserPin",
    "DashboardWidget",
    "DashboardWidgetKind",
    "DealJourneyEventType",
    "DealJourneySourceType",
    "DealJourneyStatus",
    "DeploymentInfo",
    "DiscussionNotification",
    "DiscussionNotificationType",
    "DueAtGranularity",
    "EmailVerificationCode",
    "EventAction",
    "FollowUpMethod",
    "FollowUpTask",
    "FollowUpTaskConfirmationCase",
    "FollowUpTaskConfirmationDeliveryPurpose",
    "FollowUpTaskConfirmationPromptChannel",
    "FollowUpTaskConfirmationPromptDelivery",
    "FollowUpTaskConfirmationPromptStatus",
    "FollowUpTaskConfirmationResolutionAction",
    "FollowUpTaskConfirmationStatus",
    "FollowUpTaskEvent",
    "FollowUpTaskEventType",
    "FollowUpTaskKind",
    "FollowUpTaskLLMMatcherRun",
    "FollowUpTaskLLMMatcherRunStatus",
    "FollowUpTaskLinkedEntityType",
    "FollowUpTaskProjectionRun",
    "FollowUpTaskProjectionStatus",
    "FollowUpTaskProjectionTrigger",
    "FollowUpTaskReconciliationEvaluationRun",
    "FollowUpTaskReconciliationEvaluationRunStatus",
    "FollowUpTaskReconciliationRun",
    "FollowUpTaskReconciliationRunStatus",
    "FollowUpTaskReminderSuppressedReason",
    "FollowUpTaskSourceType",
    "FollowUpTaskStatus",
    "FollowUpTaskTransitionPolicyDecisionLog",
    "GlobalSearchEntityType",
    "GlobalSearchEntry",
    "IMBotProvider",
    "InternalDiscussion",
    "InternalDiscussionEntityType",
    "InvoiceApplication",
    "InvoiceApplicationStatus",
    "InvoiceRedOffset",
    "InvoiceRedOffsetSourceType",
    "InvoiceReissueApplication",
    "InvoiceReissueApplicationStatus",
    "InvoiceTitle",
    "InvoiceType",
    "Lead",
    "LeadFollowUp",
    "LeadProduct",
    "LeadSource",
    "LeadStatus",
    "LicenseApplication",
    "LicenseApplicationStatus",
    "LicenseType",
    "OAuthProviderConfig",
    "OperationLog",
    "Opportunity",
    "OpportunityProductModule",
    "OpportunityStage",
    "OpportunityStageSnapshot",
    "OutboundNotificationEventType",
    "OutboundNotificationJob",
    "OutboundNotificationJobStatus",
    "PaymentPlan",
    "PaymentPlanStatus",
    "PaymentRecord",
    "PaymentStatus",
    "Permission",
    "PrimaryResourceType",
    "ProcurementMethod",
    "ProcurementStageTemplate",
    "Product",
    "ProductModule",
    "ProductModuleRole",
    "PurchaseType",
    "Role",
    "RolePermission",
    "SalesCommitment",
    "SalesCommitmentStatus",
    "StageTemplateChangeLog",
    "SystemConfig",
    "Team",
    "TitleTypeEnum",
    "User",
    "UserOAuthAccount",
    "UserRecentView",
    "UserRole",
    "UserStatus",
    "UserTeam",
    "VerificationPurpose",
    "ViewPreference",
    "ViewPreferenceScope",
    "Workflow",
    "WorkflowStatus",
]

# Register transaction-scoped global search index & dashboard transition listeners once all models are loaded.
from app.models.dashboard_hooks import register_dashboard_status_transition_hooks
from app.services.global_search_index import register_global_search_listeners

register_global_search_listeners()
register_dashboard_status_transition_hooks()
