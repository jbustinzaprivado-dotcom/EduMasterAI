"""Dominio AI Platform (§6.3, §7.1): versiones de modelo, despliegues por institución y predicciones."""

import uuid
from datetime import datetime

from sqlalchemy import Boolean, CheckConstraint, ForeignKey, Index, Integer, String, Text, UniqueConstraint, Uuid
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.db.base import Base, JsonType, UTCDateTime, UUIDPk, utcnow


class ModelVersion(UUIDPk, Base):
    """Versión registrada desde ml/registry (model card + pesos). Es de plataforma: la usan varias instituciones."""

    __tablename__ = "model_versions"
    __table_args__ = (UniqueConstraint("name", "version", name="uq_model_versions_name_version"),)

    name: Mapped[str] = mapped_column(String(64))
    version: Mapped[str] = mapped_column(String(32))
    kind: Mapped[str] = mapped_column(String(32))
    task: Mapped[str] = mapped_column(String(64))
    artifact_path: Mapped[str] = mapped_column(String(255))  # relativo a la raíz del repositorio
    dataset_version: Mapped[str] = mapped_column(String(64))
    threshold: Mapped[float]
    card: Mapped[dict] = mapped_column(JsonType)
    spec: Mapped[dict | None] = mapped_column(JsonType, nullable=True)  # modelos entrenados desde la web (sin archivo)
    registered_at: Mapped[datetime] = mapped_column(UTCDateTime, default=utcnow)


class ImportedDataset(UUIDPk, Base):
    """Ficha de dataset importada como candidata (§11.5). No entrena ni publica: solo valida esquema y huella."""

    __tablename__ = "imported_datasets"
    __table_args__ = (
        CheckConstraint("status IN ('candidate', 'approved', 'rejected')", name="status"),
        UniqueConstraint("organization_id", "course_code", "name", "version",
                         name="uq_imported_datasets_org_course_name_version"),
        Index("ix_imported_datasets_org_status", "organization_id", "status"),
    )

    organization_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("organizations.id", ondelete="CASCADE"), index=True)
    name: Mapped[str] = mapped_column(String(64))
    version: Mapped[str] = mapped_column(String(64))
    course_code: Mapped[str | None] = mapped_column(String(32))  # NULL = esquema global; si no, aplica a esa oferta
    rows: Mapped[int] = mapped_column(Integer)
    sha256: Mapped[str] = mapped_column(String(64))
    sheet: Mapped[dict] = mapped_column(JsonType)  # ficha completa: columnas, etiqueta, población, split
    rows_json: Mapped[list | None] = mapped_column(JsonType, nullable=True)  # filas normalizadas verificadas (§11.5)
    status: Mapped[str] = mapped_column(String(16), default="candidate")
    checksum_verified: Mapped[bool] = mapped_column(Boolean, default=False)
    imported_by: Mapped[uuid.UUID] = mapped_column(Uuid)
    note: Mapped[str | None] = mapped_column(Text)
    imported_at: Mapped[datetime] = mapped_column(UTCDateTime, default=utcnow)


class DatasetTemplate(UUIDPk, Base):
    """Plantilla de dataset ofrecida por la plataforma o creada por una institución (§11.5).

    `organization_id = NULL` significa plantilla global predeterminada; una institución puede duplicarla,
    editarla como versión nueva y retirarla, pero nunca sobrescribe la publicada.
    """

    __tablename__ = "dataset_templates"
    __table_args__ = (
        CheckConstraint("level IN ('basico', 'intermedio', 'avanzado')", name="ck_dataset_templates_level"),
        CheckConstraint("status IN ('active', 'retired')", name="ck_dataset_templates_status"),
        UniqueConstraint("organization_id", "code", "version", name="uq_dataset_templates_org_code_version"),
        Index("ix_dataset_templates_org_level", "organization_id", "level"),
    )

    organization_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("organizations.id", ondelete="CASCADE"), nullable=True, index=True)
    code: Mapped[str] = mapped_column(String(32))
    name: Mapped[str] = mapped_column(String(80))
    level: Mapped[str] = mapped_column(String(16))
    version: Mapped[str] = mapped_column(String(32))
    sheet: Mapped[dict] = mapped_column(JsonType)  # grupos de columnas, etiqueta y pesos sugeridos
    checksum: Mapped[str] = mapped_column(String(64))
    status: Mapped[str] = mapped_column(String(16), default="active")
    created_by: Mapped[uuid.UUID] = mapped_column(Uuid)
    note: Mapped[str | None] = mapped_column(Text)
    created_at: Mapped[datetime] = mapped_column(UTCDateTime, default=utcnow)


class CourseRiskPolicy(UUIDPk, Base):
    """Decisión del docente al crear una oferta: qué evidencia usa y qué prioridad visible tiene.

    Es política de explicación (§9.8): NO reentrena ni cambia la probabilidad calculada por el modelo aprobado.
    """

    __tablename__ = "course_risk_policies"
    __table_args__ = (UniqueConstraint("offering_id", name="uq_course_risk_policies_offering"),)

    offering_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("course_offerings.id", ondelete="CASCADE"), index=True)
    organization_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("organizations.id", ondelete="CASCADE"), index=True)
    template_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("dataset_templates.id", ondelete="RESTRICT"))
    level: Mapped[str] = mapped_column(String(16))
    selected_groups: Mapped[list] = mapped_column(JsonType)
    weights: Mapped[dict] = mapped_column(JsonType)
    note: Mapped[str | None] = mapped_column(Text)
    updated_by: Mapped[uuid.UUID] = mapped_column(Uuid)
    updated_at: Mapped[datetime] = mapped_column(UTCDateTime, default=utcnow)


class TrainingRun(UUIDPk, Base):
    """Entrenamiento versionado ejecutado desde la web (§9.1). Registra candidato; nunca publica."""

    __tablename__ = "training_runs"
    __table_args__ = (Index("ix_training_runs_org_created", "organization_id", "created_at"),)

    organization_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("organizations.id", ondelete="CASCADE"), index=True)
    dataset_version: Mapped[str] = mapped_column(String(64))
    source: Mapped[str] = mapped_column(String(16))  # catalog | imported
    status: Mapped[str] = mapped_column(String(16), default="candidate")
    metrics: Mapped[dict] = mapped_column(JsonType)
    model_version_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("model_versions.id", ondelete="SET NULL"))
    created_by: Mapped[uuid.UUID] = mapped_column(Uuid)
    note: Mapped[str | None] = mapped_column(Text)
    created_at: Mapped[datetime] = mapped_column(UTCDateTime, default=utcnow)

    model_version: Mapped[ModelVersion | None] = relationship(lazy="joined")


class ModelDeployment(UUIDPk, Base):
    """Aprobación de una versión para una institución (§9.6 pasos 17-19). Solo una activa por institución."""

    __tablename__ = "model_deployments"
    __table_args__ = (
        CheckConstraint("status IN ('published', 'retired')", name="status"),
        Index("ix_model_deployments_org_status", "organization_id", "status"),
    )

    organization_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("organizations.id", ondelete="CASCADE"))
    model_version_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("model_versions.id", ondelete="RESTRICT"))
    status: Mapped[str] = mapped_column(String(16), default="published")
    approved_by: Mapped[uuid.UUID] = mapped_column(Uuid)
    approved_at: Mapped[datetime] = mapped_column(UTCDateTime, default=utcnow)
    retired_at: Mapped[datetime | None] = mapped_column(UTCDateTime)
    note: Mapped[str | None] = mapped_column(Text)

    model_version: Mapped[ModelVersion] = relationship(lazy="joined")


class Prediction(UUIDPk, Base):
    """Resultado de inferencia (§9.7). Es una estimación de apoyo: el docente la revisa (§9.8)."""

    __tablename__ = "predictions"
    __table_args__ = (
        Index("ix_predictions_offering_created", "offering_id", "created_at"),
        CheckConstraint("score >= 0 AND score <= 1", name="score"),
        CheckConstraint("review_status IN ('pendiente', 'atendida', 'descartada')", name="review_status"),
    )

    organization_id: Mapped[uuid.UUID] = mapped_column(Uuid, index=True)
    enrollment_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("enrollments.id", ondelete="CASCADE"), index=True)
    student_id: Mapped[uuid.UUID] = mapped_column(Uuid)
    offering_id: Mapped[uuid.UUID] = mapped_column(Uuid)
    model_version_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("model_versions.id", ondelete="RESTRICT"))
    task: Mapped[str] = mapped_column(String(32), default="dropout_risk")
    score: Mapped[float]
    risk_level: Mapped[str] = mapped_column(String(8))  # alto, medio, bajo
    factors: Mapped[list | None] = mapped_column(JsonType)
    feature_schema_version: Mapped[int]
    created_at: Mapped[datetime] = mapped_column(UTCDateTime, default=utcnow)
    review_status: Mapped[str] = mapped_column(String(12), default="pendiente")
    reviewed_by: Mapped[uuid.UUID | None] = mapped_column(Uuid)
    reviewed_at: Mapped[datetime | None] = mapped_column(UTCDateTime)
    review_note: Mapped[str | None] = mapped_column(Text)

    model_version: Mapped[ModelVersion] = relationship(lazy="joined")
