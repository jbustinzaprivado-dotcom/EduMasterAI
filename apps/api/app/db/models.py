"""Importa todos los modelos para que Alembic y create_all los conozcan."""

from app.db.base import Base
from app.modules.academic.models import (
    Assessment,
    AssessmentAttempt,
    Course,
    CourseActivity,
    CourseOffering,
    CourseUnit,
    Enrollment,
    LearningEvent,
)
from app.modules.audit.models import AuditLog
from app.modules.certificates.models import Certificate
from app.modules.community.models import Comment, Mute, Post, Report
from app.modules.notifications.models import Notification
from app.modules.paths.models import LearningPath, PathAssignment, PathStep
from app.modules.skills.models import AssessmentSkill, CourseSkill, Skill, SkillValidation
from app.modules.identity.models import Organization, Permission, RefreshToken, Role, User
from app.modules.ml.models import (
    CourseRiskPolicy,
    DatasetTemplate,
    ImportedDataset,
    ModelDeployment,
    ModelVersion,
    Prediction,
    TrainingRun,
)
from app.modules.recommendations.models import Recommendation

__all__ = [
    "Assessment", "AssessmentAttempt", "Course", "CourseActivity", "CourseOffering", "CourseUnit", "Enrollment",
    "LearningEvent", "Base", "AuditLog", "Organization", "Permission", "RefreshToken", "Role", "User",
    "ModelDeployment", "ModelVersion", "Prediction", "TrainingRun", "ImportedDataset", "DatasetTemplate", "CourseRiskPolicy",
    "Recommendation", "Certificate", "Notification", "Comment", "Mute", "Post", "Report", "LearningPath", "PathAssignment", "PathStep",
    "AssessmentSkill", "CourseSkill", "Skill", "SkillValidation",
]
