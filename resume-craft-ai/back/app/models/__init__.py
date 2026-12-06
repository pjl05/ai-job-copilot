"""SQLAlchemy ORM models package."""
from app.models.user import User, UserRole
from app.models.resume import Analysis, Resume, ResumeStatus
from app.models.document import Document, DocumentStatus
from app.models.resume_section import ResumeSection, SectionFocusPoint
from app.models.knowledge_node import KnowledgeNode, KnowledgeNodeSource
from app.models.knowledge_entry import KnowledgeEntry, KnowledgeEntrySource, KnowledgeConflict
from app.models.job_matching import JobMatching, JobMatchingPhase, JobMatchingStatus
from app.models.job_matching_chat_message import (
    JobMatchingChatMessage,
    JobMatchingChatMessageKind,
)
from app.models.chat import Chat, ChatMessage
from app.models.invite_code import InviteCode, InviteCodeStatus
from app.models.interview_guide import InterviewGuide, InterviewGuideStatus
from app.models.job_recommendation import JobRecommendationRecord
from app.models.company_job_recommendation import CompanyJobRecommendationRecord
from app.models.user_profile_source import UserProfileSource
from app.models.guided_session import GuidedSession
from app.models.application_pack import ApplicationPack, ApplicationPackStatus, ApplicationPackGenerationMethod
from app.models.application_record import (
    ApplicationRecord,
    RecordStatus,
    RecordResult,
    ReviewNote,
)
from app.models.operation_log import OperationLog, OperationType
from app.models.daily_stat import DailyStat
from app.models.announcement import Announcement, AnnouncementCategory, AnnouncementStatus
from app.models.autumn_source import AutumnSourceBlacklist, AutumnSourceItem
from app.models.subscription_order import (
    PAID_PLANS,
    SubscriptionOrder,
    SubscriptionOrderStatus,
    SubscriptionPlan,
)
from app.models.feedback import Feedback, FeedbackStatus  # 2026-09-08：用户反馈 / 反馈圈
from app.models.resume_template import ResumeTemplate

__all__ = [
    "User",
    "UserRole",
    "Resume",
    "ResumeStatus",
    "Analysis",
    "Document",
    "DocumentStatus",
    "ResumeSection",
    "SectionFocusPoint",
    "KnowledgeNode",
    "KnowledgeNodeSource",
    "KnowledgeEntry",
    "KnowledgeEntrySource",
    "KnowledgeConflict",
    "JobMatching",
    "JobMatchingPhase",
    "JobMatchingStatus",
    "JobMatchingChatMessage",
    "JobMatchingChatMessageKind",
    "Chat",
    "ChatMessage",
    "InviteCode",
    "InviteCodeStatus",
    "InterviewGuide",
    "InterviewGuideStatus",
    "JobRecommendationRecord",
    "CompanyJobRecommendationRecord",
    "UserProfileSource",
    "GuidedSession",
    "ApplicationPack",
    "ApplicationPackStatus",
    "ApplicationPackGenerationMethod",
    "ApplicationRecord",
    "RecordStatus",
    "RecordResult",
    "ReviewNote",
    "OperationLog",
    "OperationType",
    "DailyStat",
    "Announcement",
    "AnnouncementCategory",
    "AnnouncementStatus",
    "AutumnSourceItem",
    "AutumnSourceBlacklist",
    "SubscriptionOrder",
    "SubscriptionOrderStatus",
    "SubscriptionPlan",
    "PAID_PLANS",
    "Feedback",
    "FeedbackStatus",
    "ResumeTemplate",
]
