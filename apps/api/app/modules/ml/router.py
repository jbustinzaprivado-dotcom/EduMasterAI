"""Endpoints de IA (§4.10, §9.6, §9.7, §10.2): modelos, aprobación, predicciones de riesgo y revisión humana."""

import hashlib
import json
import re
import uuid
from datetime import UTC, datetime
from typing import Literal

from fastapi import APIRouter, Response
from pydantic import BaseModel, Field
from sqlalchemy import select

from app.api.deps import DB, CurrentPrincipal, Principal, require
from app.core.errors import AppError, forbidden, not_found
from app.modules.academic.models import CourseOffering, Enrollment
from app.modules.academic.service import can_manage_offering, can_view_roster, get_offering
from app.modules.audit.service import record
from app.modules.ml import gru_train, service, templates as tmpl, trace, training
from app.modules.ml.features import (
    FEATURE_SCHEMA_VERSION,
    FEATURE_SHORT_LABELS,
    SEQ_FEATURES,
    SEQ_WEEKS,
    TABULAR_FEATURES,
)
from app.modules.ml.models import (
    CourseRiskPolicy,
    DatasetTemplate,
    ImportedDataset,
    ModelVersion,
    Prediction,
    TrainingRun,
)

router = APIRouter(prefix="/ml", tags=["ml"])


# ---------- arquitectura para el visualizador ----------

# §10.4: estados reales que la interfaz debe distinguir. Los envía la API, no los inventa el frontend.
STATE_DEFINITIONS = [
    {"id": "detenido", "name": "Detenido", "description": "Topología visible, sin pulsos de entrenamiento; muestra última ejecución."},
    {"id": "cargando", "name": "Cargando datos", "description": "Indicador de preparación y dataset/versión seleccionada."},
    {"id": "entrenando", "name": "Entrenando", "description": "Progreso, época, loss y métricas llegan desde el worker; animación de retropropagación permitida."},
    {"id": "validando", "name": "Validando", "description": "Muestra evaluación y métricas de validación; no confundir con entrenamiento."},
    {"id": "publicado", "name": "Publicado", "description": "Versión activa y fecha de promoción."},
    {"id": "inferencia", "name": "Inferencia activa", "description": "Propagación hacia delante asociada a una solicitud real."},
    {"id": "error", "name": "Error", "description": "Mensaje seguro, correlation_id y acción de reintento autorizada."},
]

# Cabezas de §9.1, en orden A, B, C, D. Solo C está entrenada en esta versión.
OUTPUT_LABELS = ["Finalización", "Dominio", "Riesgo de abandono", "Recomendaciones"]


class Layer(BaseModel):
    id: str
    name: str
    role: str  # input | projection | hidden | temporal | fusion | output
    display_nodes: int  # nodos que dibuja la interfaz (resumen visual, no el total real)
    units: str
    operation: str
    dimension: str
    detail: list[str]


class Architecture(BaseModel):
    model_name: str
    status: str  # design | published | inference | error
    status_label: str
    version: str | None
    dataset: str | None
    source: str
    note: str
    metrics: dict | None = None
    last_run: dict | None = None
    layers: list[Layer]
    input_labels: list[str]  # etiquetas de TODAS las variables tabulares; el visualizador toma las que dibuja
    output_labels: list[str]  # cabezas A, B, C, D (solo C entrenada)
    summary: str  # explicita que el dibujo es un resumen, no la topología completa
    published_at: datetime | None  # fecha de promoción de la versión (§10.4)
    states: list[dict]  # estados reales de §10.4, definidos en backend


def _layers(spec_dims: dict | None) -> list[Layer]:
    tab = spec_dims.get("tab", 24) if spec_dims else 24
    gru = spec_dims.get("gru", 24) if spec_dims else 24
    fusion = spec_dims.get("fusion", 32) if spec_dims else 32
    return [
        Layer(id="input", name="Entrada", role="input", display_nodes=8, units="13 variables + secuencia",
              operation="Variables agregadas (§8.3) y secuencia semanal", dimension="[lote, 13] + [lote, 6, 4]",
              detail=["active_days_14d", "sessions_14d", "completion_ratio", "pace_gap", "assessment_mean",
                      "assessment_trend", "late_submissions_30d", "missed_assessments", "content_engagement",
                      "days_since_last_activity", "nivel del curso (3)"]),
        Layer(id="projection", name="Rama tabular", role="projection", display_nodes=min(6, tab), units=str(tab),
              operation="Dense + ReLU sobre variables normalizadas", dimension=f"[lote, {tab}]",
              detail=["Perfil académico y métricas agregadas"]),
        Layer(id="temporal", name="Bloque temporal", role="temporal", display_nodes=min(6, gru), units=str(gru),
              operation="GRU sobre 6 semanas (días activos, sesiones, actividades, horas)", dimension=f"[lote, {gru}]",
              detail=["Captura la evolución del comportamiento", "Rama temporal de §9.1"]),
        Layer(id="fusion", name="Fusión compartida", role="fusion", display_nodes=min(5, fusion), units=str(fusion),
              operation="Concatenación + Dense + LayerNorm + Dropout 0.2", dimension=f"[lote, {fusion}]",
              detail=["Combina patrones estáticos y temporales"]),
        Layer(id="heads", name="Cabezas de salida", role="output", display_nodes=4, units="1 activa · 3 planificadas",
              operation="Sigmoid calibrada (Platt)", dimension="[lote, 1]",
              detail=["C · Riesgo de abandono — ACTIVA", "A · Finalización — planificada", "B · Dominio — planificada",
                      "D · Ranking de recursos — planificada"]),
    ]


def _logistic_layers() -> list[Layer]:
    """Topología REAL de un baseline logístico publicado: no tiene capas ocultas ni 4 cabezas."""
    return [
        Layer(id="input", name="Entrada", role="input", display_nodes=8, units="13 variables + secuencia",
              operation="Variables normalizadas (§8.3) y secuencia semanal aplanada", dimension="[lote, 37]",
              detail=["13 variables tabulares", f"Secuencia de {SEQ_WEEKS} semanas × {len(SEQ_FEATURES)}"]),
        Layer(id="output", name="Riesgo calibrado", role="output", display_nodes=1, units="1 salida",
              operation="Regresión logística + calibración Platt", dimension="[lote, 1]",
              detail=["C · Riesgo de abandono — ACTIVA", "Modelo baseline: sin capas ocultas (§9.1)"]),
    ]


def _model_dims(version: ModelVersion) -> dict:
    """Tamaño REAL de cada capa, leído de los pesos (las versiones entrenadas desde la web pueden variar)."""
    w = service.load_model(version).w
    return {"tab": int(w["tab.weight"].shape[0]), "gru": int(w["gru.weight_hh"].shape[1]),
            "fusion": int(w["fusion.weight"].shape[0])}


def _layers_for(version: ModelVersion) -> list[Layer]:
    return _layers(_model_dims(version)) if version.kind == "multitask_gru" else _logistic_layers()


def _visual_summary(layers: list[Layer], kind: str = "multitask_gru") -> dict:
    """Metadatos del resumen dibujado: etiquetas reales y aviso de que no es la topología completa."""
    input_shown = layers[0].display_nodes if layers else 0
    heads_shown = layers[-1].display_nodes if layers else 0
    if kind == "logistic":
        summary = (
            f"Modelo logístico publicado: {input_shown} de {len(TABULAR_FEATURES)} variables tabulares y secuencia de "
            f"{SEQ_WEEKS} semanas × {len(SEQ_FEATURES)}; 1 salida calibrada. Sin capas ocultas: "
            "esta versión no tiene recorrido por neuronas intermedias (§9.1)."
        )
        output_labels = ["Riesgo de abandono"]
    else:
        summary = (
            f"Resumen visual: {input_shown} de {len(TABULAR_FEATURES)} variables tabulares y secuencia de "
            f"{SEQ_WEEKS} semanas × {len(SEQ_FEATURES)}; {heads_shown} cabezas dibujadas (1 activa). "
            "Las unidades reales están en el inspector de capas."
        )
        output_labels = OUTPUT_LABELS
    return {
        "input_labels": [FEATURE_SHORT_LABELS.get(f, f) for f in TABULAR_FEATURES],
        "output_labels": output_labels,
        "summary": summary,
    }


@router.get("/architecture", response_model=Architecture)
def architecture(db: DB, model_id: uuid.UUID | None = None,
                 principal: Principal = require("dashboard.read")) -> Architecture:
    """Arquitectura del modelo EN USO; con ?model_id= se inspecciona cualquier versión del registro.
    Una versión candidata se dibuja igual (misma topología) pero se marca como no publicada: no puntúa."""
    deployment = service.active_deployment(db, principal.organization_id)
    if deployment is None:
        layers = _layers(None)
        return Architecture(
            model_name="EduMaster Multi-Task Learning Network", status="design",
            status_label="Diseño · sin modelo publicado en tu institución", version=None, dataset=None,
            source="Especificación §9.1", layers=layers,
            note="Hay versiones entrenadas en el registro; un administrador debe aprobar su publicación (§9.6).",
            published_at=None, states=STATE_DEFINITIONS, **_visual_summary(layers),
        )
    active_version = deployment.model_version
    if model_id is not None:
        v = db.get(ModelVersion, model_id)
        if v is None:
            raise not_found("Modelo")
    else:
        v = active_version
    is_active = v.id == active_version.id
    chosen = v.card["selection"]["chosen"]
    test = v.card["results"][chosen]["test"]
    run = service.LAST_RUN.get(principal.organization_id) if is_active else None
    layers = _layers_for(v)
    dataset_card = v.card.get("dataset", {})
    is_demo = (bool(dataset_card.get("demo")) or v.card.get("source") == "catalog"
               or "demo" in str(dataset_card.get("name", "")).lower())
    dataset_label = f"{v.dataset_version} ({'sintético DEMO' if is_demo else 'datos verificados'})"
    if is_active:
        status = "inference" if run else "published"
        status_label = "Publicado · inferencia activa" if run else "Publicado · listo para inferencia"
        note = "Pulsos de izquierda a derecha = propagación hacia delante. No hay entrenamiento en producción (§2.4)."
    else:
        status = "candidate"
        status_label = f"Candidata · no puntúa (en uso: {active_version.version})"
        note = ("Vista de una versión del registro: misma topología, otros pesos y métricas. "
                "No puntúa ni genera alertas hasta que un administrador la apruebe (§9.6).")
    return Architecture(
        model_name=f"{v.name} · {chosen}", status=status, status_label=status_label,
        version=v.version, dataset=dataset_label, source=f"Model card {v.name} {v.version}",
        note=note,
        metrics={"roc_auc": test["roc_auc"], "pr_auc": test["pr_auc"], "brier": test["brier"],
                 "threshold": round(service.threshold_for(v), 2)},
        last_run={"at": run["at"].isoformat(), "count": run["count"], "latency_ms": run["latency_ms"]} if run else None,
        layers=layers, published_at=deployment.approved_at if is_active else None, states=STATE_DEFINITIONS,
        **_visual_summary(layers, v.kind),
    )


# ---------- modelos ----------

class ModelOut(BaseModel):
    id: uuid.UUID
    name: str
    version: str
    kind: str
    task: str
    dataset_version: str
    threshold: float
    registered_at: datetime
    published_here: bool
    card: dict


@router.get("/models", response_model=list[ModelOut])
def list_models(db: DB, principal: Principal = require("ml.read")) -> list[ModelOut]:
    deployment = service.active_deployment(db, principal.organization_id)
    return [
        ModelOut(id=v.id, name=v.name, version=v.version, kind=v.kind, task=v.task, dataset_version=v.dataset_version,
                 threshold=service.threshold_for(v), registered_at=v.registered_at, card=v.card,
                 published_here=bool(deployment and deployment.model_version_id == v.id))
        for v in db.scalars(select(ModelVersion).order_by(ModelVersion.registered_at.desc()))
    ]


# ---------- importación de datasets como candidatos (§11.5, reglas 82-87) ----------

class DatasetSchemaOut(BaseModel):
    feature_schema_version: int
    tabular_features: list[str]
    sequence_features: list[str]
    sequence_weeks: int
    published_dataset: str | None
    note: str


@router.get("/datasets/schema", response_model=DatasetSchemaOut)
def dataset_schema(db: DB, principal: Principal = require("ml.read")) -> DatasetSchemaOut:
    """Esquema que usa HOY el modelo publicado.Sirve para marcar columnas nuevas como candidatas."""
    deployment = service.active_deployment(db, principal.organization_id)
    return DatasetSchemaOut(
        feature_schema_version=FEATURE_SCHEMA_VERSION,
        tabular_features=TABULAR_FEATURES,
        sequence_features=SEQ_FEATURES,
        sequence_weeks=SEQ_WEEKS,
        published_dataset=deployment.model_version.dataset_version if deployment else None,
        note="Columnas nuevas = candidatas: requieren reentrenamiento y aprobación antes de influir en una predicción.",
    )


class DatasetImportIn(BaseModel):
    datasheet: dict[str, object]
    rows: list[object] | None = None  # filas normalizadas [split, tabular, sequence, label]; permiten recalcular SHA-256
    note: str | None = Field(default=None, max_length=500)


class DatasetImportOut(BaseModel):
    id: uuid.UUID
    name: str
    version: str
    course_code: str | None
    rows: int
    sha256: str
    status: str
    checksum_verified: bool
    schema_matches_current: bool
    tabular_features: list[str]
    sequence_features: list[str]
    new_columns: list[str]
    demo: bool
    imported_at: datetime
    note: str | None
    reused: bool = False
    has_rows: bool = False
    sheet: dict


_NAME_RE = re.compile(r"^[a-z0-9][a-z0-9._-]*$")
_COURSE_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{1,31}$")
_SHA_RE = re.compile(r"^[0-9a-f]{64}$")


def _bad_field(field: str, message: str) -> AppError:
    return AppError(422, "validation_error", "Ficha de dataset inválida.", [{"field": field, "message": message}])


def _text(value: object, field: str, max_len: int = 200) -> str:
    if not isinstance(value, str) or not value.strip() or len(value) > max_len:
        raise _bad_field(field, f"Texto obligatorio (máx. {max_len} caracteres).")
    return value.strip()


def _columns(value: object, field: str) -> list[str]:
    if not isinstance(value, list) or not value:
        raise _bad_field(field, "Debe ser una lista no vacía de columnas.")
    columns: list[str] = []
    for item in value:
        if not isinstance(item, str) or not _NAME_RE.fullmatch(item):
            raise _bad_field(field, "Cada columna usa minúsculas, números, punto, guion o guion bajo.")
        if item in columns:
            raise _bad_field(field, f"Columna duplicada: {item}.")
        columns.append(item)
    return columns


def _validate_datasheet(raw: dict[str, object]) -> dict:
    name = _text(raw.get("name"), "name", 64)
    if not _NAME_RE.fullmatch(name):
        raise _bad_field("name", "Formato: minúsculas, números, punto, guion o guion bajo.")
    version = _text(raw.get("version"), "version", 64)
    if not _NAME_RE.fullmatch(version):
        raise _bad_field("version", "Formato: minúsculas, números, punto, guion o guion bajo.")
    course_code = raw.get("course_code")
    if course_code in (None, ""):
        course_code = None
    else:
        course_code = _text(course_code, "course_code", 32)
        if not _COURSE_RE.fullmatch(course_code):
            raise _bad_field("course_code", "Código de curso/ofrenda: 2-32 caracteres alfanuméricos, punto, guion o guion bajo.")
    rows = raw.get("rows")
    if isinstance(rows, bool) or not isinstance(rows, int) or rows < 1:
        raise _bad_field("rows", "Debe ser un entero positivo.")
    sha = _text(raw.get("sha256"), "sha256", 64)
    if not _SHA_RE.fullmatch(sha):
        raise _bad_field("sha256", "Debe ser un SHA-256 de 64 hexadecimales en minúsculas.")
    schema_version = raw.get("feature_schema_version")
    if isinstance(schema_version, bool) or not isinstance(schema_version, int) or schema_version < 1:
        raise _bad_field("feature_schema_version", "Debe ser un entero positivo.")
    split = raw.get("split")
    if not isinstance(split, dict):
        raise _bad_field("split", "Debe incluir method, train, val y test.")
    method = _text(split.get("method"), "split.method", 200)
    parts: dict[str, dict] = {}
    total = 0
    for part in ("train", "val", "test"):
        block = split.get(part)
        if not isinstance(block, dict):
            raise _bad_field(f"split.{part}", "Debe tener rows y positive_rate.")
        n = block.get("rows")
        rate = block.get("positive_rate")
        if isinstance(n, bool) or not isinstance(n, int) or n < 0:
            raise _bad_field(f"split.{part}.rows", "Entero no negativo.")
        if isinstance(rate, bool) or not isinstance(rate, (int, float)) or not 0 <= float(rate) <= 1:
            raise _bad_field(f"split.{part}.positive_rate", "Valor entre 0 y 1.")
        parts[part] = {"rows": n, "positive_rate": round(float(rate), 4)}
        total += n
    if total != rows:
        raise _bad_field("split", f"train + val + test = {total}; debe igualar rows = {rows}.")
    return {
        "name": name,
        "version": version,
        "course_code": course_code,
        "rows": rows,
        "sha256": sha,
        "label": _text(raw.get("label"), "label", 500),
        "population": _text(raw.get("population"), "population", 300),
        "demo": bool(raw.get("demo", False)),
        "description": str(raw.get("description", ""))[:500],
        "feature_schema_version": schema_version,
        "tabular_features": _columns(raw.get("tabular_features"), "tabular_features"),
        "sequence_features": _columns(raw.get("sequence_features", SEQ_FEATURES), "sequence_features"),
        "split": {"method": method, **parts},
    }


def _import_out(item: ImportedDataset, reused: bool = False) -> DatasetImportOut:
    sheet = item.sheet
    tabular = sheet["tabular_features"]
    sequence = sheet["sequence_features"]
    current = list(TABULAR_FEATURES) + list(SEQ_FEATURES)
    matches = (sheet.get("feature_schema_version") == FEATURE_SCHEMA_VERSION
               and tabular == list(TABULAR_FEATURES) and sequence == list(SEQ_FEATURES))
    return DatasetImportOut(
        id=item.id, name=item.name, version=item.version, course_code=item.course_code, rows=item.rows, sha256=item.sha256,
        status=item.status, checksum_verified=item.checksum_verified, schema_matches_current=matches,
        tabular_features=tabular, sequence_features=sequence,
        new_columns=[c for c in tabular + sequence if c not in current],
        demo=bool(sheet.get("demo", False)), imported_at=item.imported_at, note=item.note, reused=reused,
        has_rows=bool(item.rows_json), sheet=sheet,
    )


@router.post("/datasets/import", response_model=DatasetImportOut)
def import_dataset(body: DatasetImportIn, db: DB, principal: Principal = require("dataset.import")) -> DatasetImportOut:
    """Registra una ficha validada como CANDIDATA. No entrena, no publica y no cambia el modelo activo."""
    sheet = _validate_datasheet(body.datasheet)
    verified = False
    if body.rows is not None:
        if len(body.rows) != sheet["rows"]:
            raise _bad_field("rows", f"Se recibieron {len(body.rows)} filas; la ficha declara {sheet['rows']}.")
        actual = hashlib.sha256(json.dumps(body.rows).encode("utf-8")).hexdigest()
        if actual != sheet["sha256"]:
            raise _bad_field("sha256", f"La huella recalculada ({actual}) no coincide con la declarada.")
        verified = True

    existing = db.scalar(select(ImportedDataset).where(
        ImportedDataset.organization_id == principal.organization_id,
        ImportedDataset.course_code == sheet["course_code"],
        ImportedDataset.name == sheet["name"], ImportedDataset.version == sheet["version"],
    ))
    if existing:
        if existing.sha256 != sheet["sha256"]:
            raise AppError(409, "conflict", "Ya existe esa versión con otra huella; sube una versión nueva.")
        return _import_out(existing, reused=True)

    item = ImportedDataset(
        organization_id=principal.organization_id, name=sheet["name"], version=sheet["version"],
        course_code=sheet["course_code"], rows=sheet["rows"], sha256=sheet["sha256"], sheet=sheet,
        rows_json=body.rows if verified else None, status="candidate",
        checksum_verified=verified, imported_by=principal.user.id, note=body.note,
    )
    db.add(item)
    db.flush()
    record(db, action="dataset.imported", resource="dataset", resource_id=item.id,
           actor_id=principal.user.id, organization_id=principal.organization_id,
           details={"name": item.name, "version": item.version, "course_code": item.course_code, "rows": item.rows,
                    "sha256": item.sha256, "checksum_verified": verified,
                    "new_columns": [c for c in sheet["tabular_features"] + sheet["sequence_features"]
                                    if c not in list(TABULAR_FEATURES) + list(SEQ_FEATURES)]})
    db.commit()
    return _import_out(item)


@router.get("/datasets/imports", response_model=list[DatasetImportOut])
def list_imports(db: DB, course_code: str | None = None,
                 principal: Principal = require("ml.read")) -> list[DatasetImportOut]:
    """Fichas candidatas de la institución (aislamiento por organization_id y curso opcional)."""
    query = select(ImportedDataset).where(ImportedDataset.organization_id == principal.organization_id)
    if course_code:
        query = query.where(ImportedDataset.course_code == course_code)
    items = db.scalars(query.order_by(ImportedDataset.imported_at.desc()))
    return [_import_out(i) for i in items]


# ---------- entrenamiento versionado desde la web (§9.1, §11.5, §15.1) ----------

class DatasetCatalogOut(BaseModel):
    version: str
    seed: int
    rows: int
    sha256: str
    demo: bool
    note: str
    feature_schema_version: int


class TrainingRunIn(BaseModel):
    source: Literal["catalog", "imported"]
    kind: Literal["logistic", "multitask_gru"] = "logistic"
    version: str | None = Field(default=None, max_length=64)  # catálogo
    imported_id: uuid.UUID | None = None  # importación verificada
    note: str | None = Field(default=None, max_length=500)
    # Solo para la red: neuronas por rama (tabular y GRU) y de la fusión. Vacío = tamaño recomendado (D64).
    hidden: int | None = Field(default=None, ge=gru_train.MIN_UNITS, le=gru_train.MAX_UNITS)
    fusion: int | None = Field(default=None, ge=gru_train.MIN_UNITS, le=gru_train.MAX_UNITS)


class TrainingOptionsOut(BaseModel):
    hidden: int
    fusion: int
    min_units: int
    max_units: int
    reason: str


class TrainingRunOut(BaseModel):
    id: uuid.UUID
    model_id: uuid.UUID | None
    dataset_version: str
    source: str
    status: str
    metrics: dict
    model_version: str | None
    created_at: datetime
    note: str | None


@router.get("/datasets/catalog", response_model=list[DatasetCatalogOut])
def dataset_catalog(db: DB, principal: Principal = require("ml.read")) -> list[DatasetCatalogOut]:
    """Seis datasets DEMO versionados (v1…v6). Cada versión tiene semilla, ficha y SHA-256 propios."""
    return [DatasetCatalogOut(**item) for item in training.catalog()]


@router.get("/training-options", response_model=TrainingOptionsOut)
def training_options(principal: Principal = require("ml.read")) -> TrainingOptionsOut:
    """Tamaño recomendado de la red y límites permitidos para experimentar desde la web (D64)."""
    return TrainingOptionsOut(hidden=gru_train.DEFAULT_HIDDEN, fusion=gru_train.DEFAULT_FUSION,
                              min_units=gru_train.MIN_UNITS, max_units=gru_train.MAX_UNITS,
                              reason=gru_train.DEFAULT_REASON)


@router.post("/training-runs", response_model=TrainingRunOut, status_code=201)
def create_training_run(body: TrainingRunIn, db: DB, principal: CurrentPrincipal) -> TrainingRunOut:
    """Entrena un candidato real con datos verificados. Registra versión; NO publica (§9.1, §9.6)."""
    if not (principal.can("ml.manage") or principal.can("dataset.import")):
        raise forbidden()
    if body.source == "catalog":
        version = body.version or training.CATALOG[0]["version"]
        arrays = training.arrays_for_catalog(version)
        sheet = next((s for s in training.catalog() if s["version"] == version), None)
        dataset = {
            "name": training.DATASET_NAME, "version": version, "rows": int(len(arrays[3])),
            "label": "target_dropout_risk = 1 si no hay eventos en 14 días y el curso no está completado.",
            "population": "Matrículas con actividad previa", "demo": True,
            "sha256": sheet["sha256"] if sheet else None,
            "split": {"method": "temporal", "train": {"rows": int((arrays[3] == "train").sum())},
                      "val": {"rows": int((arrays[3] == "val").sum())},
                      "test": {"rows": int((arrays[3] == "test").sum())}},
        }
    else:
        if body.imported_id is None:
            raise AppError(422, "validation_error", "Indica la ficha importada con imported_id.")
        item = db.get(ImportedDataset, body.imported_id)
        if item is None or item.organization_id != principal.organization_id:
            raise not_found("Dataset importado")
        if not item.rows_json:
            raise AppError(422, "validation_error", "La ficha no tiene filas verificadas; vuelve a importarla con las filas.")
        version = item.version if _NAME_RE.fullmatch(item.version) else f"import-{item.id.hex[:8]}"
        arrays = training.arrays_for_rows(item.rows_json)
        dataset = item.sheet
    spec, card, test = training.train(arrays, version, body.source, dataset, body.kind, body.hidden, body.fusion)
    final_version = version
    suffix = 2
    while db.scalar(select(ModelVersion).where(ModelVersion.name == "riesgo-abandono",
                                               ModelVersion.version == final_version)):
        final_version = f"{version}-{suffix}"
        suffix += 1
    card["version"] = final_version
    card["dataset"]["version"] = version
    model = ModelVersion(
        name="riesgo-abandono", version=final_version, kind=spec["kind"], task=spec["task"],
        artifact_path="db://trained", dataset_version=version, threshold=spec["threshold"],
        card=card, spec=spec,
    )
    db.add(model)
    db.flush()
    run = TrainingRun(
        organization_id=principal.organization_id, dataset_version=version, source=body.source,
        metrics=test, model_version_id=model.id, created_by=principal.user.id, note=body.note,
    )
    db.add(run)
    db.flush()
    record(db, action="model.trained", resource="model", resource_id=model.id,
           actor_id=principal.user.id, organization_id=principal.organization_id,
           details={"version": final_version, "dataset": version, "source": body.source, "kind": body.kind,
                    "architecture": card.get("architecture"),
                    "roc_auc": test["roc_auc"], "note": "Candidato: requiere aprobación humana (§9.6)."})
    db.commit()
    return TrainingRunOut(id=run.id, model_id=model.id, dataset_version=version, source=body.source, status=run.status,
                          metrics=test, model_version=final_version, created_at=run.created_at, note=run.note)


@router.get("/training-runs", response_model=list[TrainingRunOut])
def list_training_runs(db: DB, principal: Principal = require("ml.read")) -> list[TrainingRunOut]:
    """Historial de entrenamientos versionados de la institución."""
    items = db.scalars(select(TrainingRun).where(
        TrainingRun.organization_id == principal.organization_id).order_by(TrainingRun.created_at.desc()))
    return [TrainingRunOut(id=r.id, model_id=r.model_version_id, dataset_version=r.dataset_version, source=r.source,
                           status=r.status, metrics=r.metrics,
                           model_version=r.model_version.version if r.model_version else None,
                           created_at=r.created_at, note=r.note) for r in items]


# ---------- catálogo de plantillas y política visible por curso (§9.8, §11.5) ----------

class DatasetTemplateOut(BaseModel):
    id: uuid.UUID
    code: str
    name: str
    level: str
    version: str
    status: str
    checksum: str
    is_platform: bool
    note: str | None
    groups: list[dict]
    sheet: dict
    created_at: datetime


class TemplateIn(BaseModel):
    sheet: dict[str, object]
    code: str | None = Field(default=None, max_length=32)
    name: str | None = Field(default=None, max_length=80)
    level: str | None = Field(default=None, max_length=16)
    version: str | None = Field(default=None, max_length=32)
    note: str | None = Field(default=None, max_length=500)
    source_id: uuid.UUID | None = None


class PolicyOut(BaseModel):
    offering_id: uuid.UUID
    course_code: str
    course_level: str
    level: str
    template: DatasetTemplateOut | None
    selected_groups: list[str]
    weights: dict[str, float]
    note: str | None
    is_default: bool
    updated_at: datetime | None
    disclaimer: str


class PolicyIn(BaseModel):
    template_id: uuid.UUID
    level: str
    selected_groups: list[str]
    weights: dict[str, float]
    note: str | None = Field(default=None, max_length=500)


def _template_error(details: list[dict]) -> AppError:
    return AppError(422, "validation_error", "Plantilla de dataset inválida.", details)


def _visible_template(db, principal, template_id: uuid.UUID) -> DatasetTemplate:
    template = db.get(DatasetTemplate, template_id)
    if template is None or template.status != "active":
        raise not_found("Plantilla")
    if not (template.organization_id is None or template.organization_id == principal.organization_id
            or principal.is_global):
        raise not_found("Plantilla")
    return template


def _policy_access(principal, offering) -> None:
    if not (can_manage_offering(principal, offering) or principal.can("course.read.all")
            or principal.can("ml.read")):
        raise forbidden()


@router.get("/dataset-templates", response_model=list[DatasetTemplateOut])
def list_templates(level: str | None = None, db: DB = DB, principal: CurrentPrincipal = None) -> list[DatasetTemplateOut]:
    """Plantillas de la plataforma y de la institución (retiradas incluidas, para no borrar historial)."""
    tmpl.ensure_default_templates(db)
    db.commit()
    query = select(DatasetTemplate).where(
        DatasetTemplate.organization_id.is_(None) | (DatasetTemplate.organization_id == principal.organization_id))
    if level:
        query = query.where(DatasetTemplate.level == level)
    return [DatasetTemplateOut(**tmpl.template_dict(t))
            for t in db.scalars(query.order_by(DatasetTemplate.level, DatasetTemplate.created_at.desc()))]


@router.post("/dataset-templates", response_model=DatasetTemplateOut, status_code=201)
def create_template(body: TemplateIn, db: DB, principal: Principal = require("dataset.template.manage")) -> DatasetTemplateOut:
    """Duplica una plantilla o crea una versión nueva; nunca sobrescribe la publicada (§11.5)."""
    tmpl.ensure_default_templates(db)
    source = _visible_template(db, principal, body.source_id) if body.source_id else None
    sheet = {**(source.sheet if source else {}), **body.sheet}
    level = body.level or str(sheet.get("level", "") or (source.level if source else ""))
    if level not in tmpl.LEVELS:
        raise _template_error([{"field": "level", "message": "Debe ser basico, intermedio o avanzado."}])
    sheet["level"] = level
    sheet, errors = tmpl.validate_sheet(sheet)
    if errors:
        raise _template_error(errors)
    code = body.code or (f"{source.code}-{level[:1].upper()}" if source else f"CURSO-{level[:1].upper()}")
    name = body.name or (f"Copia de {source.name}" if source else f"Riesgo · {level}")
    version = body.version or f"v{datetime.now(UTC):%Y%m%d%H%M%S}"
    if not _COURSE_RE.fullmatch(code):
        raise _template_error([{"field": "code", "message": "2-32 caracteres alfanuméricos, punto, guion o guion bajo."}])
    if not _COURSE_RE.fullmatch(version):
        raise _template_error([{"field": "version", "message": "2-32 caracteres alfanuméricos, punto, guion o guion bajo."}])
    owner = None if principal.is_global else principal.organization_id
    exists = db.scalar(select(DatasetTemplate).where(
        DatasetTemplate.organization_id.is_(owner) if owner is None else DatasetTemplate.organization_id == owner,
        DatasetTemplate.code == code, DatasetTemplate.version == version))
    if exists:
        raise AppError(409, "conflict", "Ya existe esa versión de plantilla; elige otra versión.")
    item = DatasetTemplate(
        organization_id=owner, code=code, name=name[:80], level=level, version=version, sheet=sheet,
        checksum=tmpl.checksum(sheet), status="active", created_by=principal.user.id, note=body.note,
    )
    db.add(item)
    db.flush()
    record(db, action="dataset_template.created", resource="dataset_template", resource_id=item.id,
           actor_id=principal.user.id, organization_id=principal.organization_id,
           details={"code": code, "version": version, "level": level, "source_id": str(body.source_id) if body.source_id else None,
                    "checksum": item.checksum})
    db.commit()
    return DatasetTemplateOut(**tmpl.template_dict(item))


@router.post("/dataset-templates/{template_id}/retire", response_model=DatasetTemplateOut)
def retire_template(template_id: uuid.UUID, db: DB,
                    principal: Principal = require("dataset.template.manage")) -> DatasetTemplateOut:
    """Retira una plantilla sin borrar su historial ni las ofertas que la usan."""
    item = db.get(DatasetTemplate, template_id)
    if item is None or (item.organization_id is not None and item.organization_id != principal.organization_id
                        and not principal.is_global):
        raise not_found("Plantilla")
    if item.organization_id is None and not principal.is_global:
        raise forbidden()
    item.status = "retired"
    record(db, action="dataset_template.retired", resource="dataset_template", resource_id=item.id,
           actor_id=principal.user.id, organization_id=principal.organization_id,
           details={"code": item.code, "version": item.version})
    db.commit()
    return DatasetTemplateOut(**tmpl.template_dict(item))


@router.get("/dataset-templates/{template_id}/export")
def export_template(template_id: uuid.UUID, db: DB, principal: CurrentPrincipal) -> Response:
    """Descarga la ficha editable para duplicarla como versión nueva."""
    item = _visible_template(db, principal, template_id)
    content = json.dumps(item.sheet, indent=2, ensure_ascii=False) + "\n"
    return Response(content=content, media_type="application/json", headers={
        "Content-Disposition": f'attachment; filename="{item.code}-{item.version}.datasheet.json"',
    })


@router.get("/offerings/{offering_id}/policy", response_model=PolicyOut)
def get_policy(offering_id: uuid.UUID, db: DB, principal: CurrentPrincipal) -> PolicyOut:
    """Variables y prioridades que el docente eligió para su curso; por defecto, la plantilla de su nivel."""
    offering = get_offering(db, principal, offering_id)
    _policy_access(principal, offering)
    return PolicyOut(**tmpl.resolve_policy(db, offering))


@router.put("/offerings/{offering_id}/policy", response_model=PolicyOut)
def set_policy(offering_id: uuid.UUID, body: PolicyIn, db: DB, principal: CurrentPrincipal) -> PolicyOut:
    """El docente elige la evidencia y su prioridad visible. No reentrena ni cambia la predicción."""
    offering = get_offering(db, principal, offering_id)
    if not (can_manage_offering(principal, offering) or principal.can("course.manage")):
        raise forbidden()
    template = _visible_template(db, principal, body.template_id)
    if body.level not in tmpl.LEVELS:
        raise _template_error([{"field": "level", "message": "Debe ser basico, intermedio o avanzado."}])
    known = {str(g["key"]): g for g in template.sheet.get("groups", [])}
    selected = [str(g) for g in body.selected_groups if str(g) in known]
    if not selected or len(selected) != len(set(selected)):
        raise _template_error([{"field": "selected_groups", "message": "Elige al menos un grupo válido y sin repetir."}])
    weights: dict[str, float] = {}
    for key in selected:
        value = body.weights.get(key, known[key].get("weight", 1.0))
        if isinstance(value, bool) or not isinstance(value, (int, float)) or not 0 <= float(value) <= 2:
            raise _template_error([{"field": f"weights.{key}", "message": "La prioridad debe estar entre 0 y 2."}])
        weights[key] = round(float(value), 2)
    item = db.scalar(select(CourseRiskPolicy).where(CourseRiskPolicy.offering_id == offering.id))
    if item is None:
        item = CourseRiskPolicy(offering_id=offering.id, organization_id=offering.organization_id)
        db.add(item)
    item.template_id = template.id
    item.level = body.level
    item.selected_groups = selected
    item.weights = weights
    item.note = body.note
    item.updated_by = principal.user.id
    item.updated_at = datetime.now(UTC)
    db.flush()
    record(db, action="course.policy_configured", resource="offering", resource_id=offering.id,
           actor_id=principal.user.id, organization_id=offering.organization_id,
           details={"template": template.code, "level": body.level, "selected_groups": selected,
                    "weights": weights, "note": "Política visible: no reentrena ni cambia la predicción."})
    db.commit()
    return PolicyOut(**tmpl.resolve_policy(db, offering))


@router.delete("/offerings/{offering_id}/policy", response_model=PolicyOut)
def reset_policy(offering_id: uuid.UUID, db: DB, principal: CurrentPrincipal) -> PolicyOut:
    """Volver a la plantilla predeterminada del nivel del curso."""
    offering = get_offering(db, principal, offering_id)
    if not (can_manage_offering(principal, offering) or principal.can("course.manage")):
        raise forbidden()
    item = db.scalar(select(CourseRiskPolicy).where(CourseRiskPolicy.offering_id == offering.id))
    if item:
        db.delete(item)
    record(db, action="course.policy_reset", resource="offering", resource_id=offering.id,
           actor_id=principal.user.id, organization_id=offering.organization_id, details={})
    db.commit()
    return PolicyOut(**tmpl.resolve_policy(db, offering))


class ApproveIn(BaseModel):
    note: str | None = Field(default=None, max_length=1000)


@router.post("/models/{model_id}/approve", response_model=ModelOut)
def approve(model_id: uuid.UUID, body: ApproveIn, db: DB, principal: Principal = require("ml.approve")) -> ModelOut:
    """Publica la versión en la institución del aprobador (§9.6: aprobación humana antes de producción)."""
    version = db.get(ModelVersion, model_id)
    if version is None:
        raise not_found("Modelo")
    service.publish(db, version, principal.organization_id, principal.user.id, body.note)
    for run in db.scalars(select(TrainingRun).where(
            TrainingRun.model_version_id == version.id,
            TrainingRun.organization_id == principal.organization_id)):
        run.status = "approved"
    db.commit()
    return ModelOut(id=version.id, name=version.name, version=version.version, kind=version.kind, task=version.task,
                    dataset_version=version.dataset_version, threshold=version.threshold,
                    registered_at=version.registered_at, card=version.card, published_here=True)


class RetireIn(BaseModel):
    reason: str = Field(min_length=5, max_length=1000)


@router.post("/models/{model_id}/retire", response_model=ModelOut)
def retire(model_id: uuid.UUID, body: RetireIn, db: DB, principal: Principal = require("ml.approve")) -> ModelOut:
    """Retira la versión publicada en la institución (rollback, §16.3). Motivo obligatorio y auditado."""
    version = db.get(ModelVersion, model_id)
    if version is None:
        raise not_found("Modelo")
    service.retire(db, version, principal.organization_id, principal.user.id, body.reason)
    db.commit()
    return ModelOut(id=version.id, name=version.name, version=version.version, kind=version.kind, task=version.task,
                    dataset_version=version.dataset_version, threshold=version.threshold,
                    registered_at=version.registered_at, card=version.card, published_here=False)


# ---------- predicciones ----------

class RunIn(BaseModel):
    offering_id: uuid.UUID | None = None


class RunOut(BaseModel):
    predictions: int
    high_risk: int
    model_version: str


@router.post("/predictions/run", response_model=RunOut)
def run_predictions(body: RunIn, db: DB, principal: CurrentPrincipal) -> RunOut:
    """Calcula el riesgo de las matrículas activas. ML Engineer: toda la institución; docente/coordinación: una oferta."""
    if body.offering_id:
        offering = get_offering(db, principal, body.offering_id)
        if not (principal.can("ml.manage") or can_manage_offering(principal, offering)):
            raise forbidden()
        offering_ids = [offering.id]
    else:
        if not principal.can("ml.manage"):
            raise forbidden()
        # Alcance del ML Engineer: todas las ofertas activas de SU institución (no ve notas ni nombres aquí).
        offering_ids = list(db.scalars(select(CourseOffering.id).where(
            CourseOffering.organization_id == principal.organization_id, CourseOffering.status == "active")))
    enrollments = list(db.scalars(select(Enrollment).where(Enrollment.offering_id.in_(offering_ids))))
    created = service.score_enrollments(db, principal.organization_id, enrollments, principal.user.id)
    db.commit()
    version = created[0].model_version.version if created else service.active_deployment(db, principal.organization_id).model_version.version
    return RunOut(predictions=len(created), high_risk=sum(p.risk_level == "alto" for p in created), model_version=version)


class RiskRow(BaseModel):
    prediction_id: uuid.UUID
    enrollment_id: uuid.UUID
    student_id: uuid.UUID
    score: float
    risk_level: str
    factors: list[dict]
    policy: dict | None = None
    model_version: str
    created_at: datetime
    review_status: str
    review_note: str | None


@router.get("/offerings/{offering_id}/risk", response_model=list[RiskRow])
def offering_risk(offering_id: uuid.UUID, db: DB, principal: CurrentPrincipal) -> list[RiskRow]:
    """Riesgo por estudiante: solo para quien puede ver la lista nominal (docente de la oferta, administración,
    auditoría). El estudiante no ve su puntaje de riesgo (decisión D22)."""
    offering = get_offering(db, principal, offering_id)
    if not can_view_roster(principal, offering):
        raise forbidden()
    policy = tmpl.resolve_policy(db, offering)
    return [
        RiskRow(prediction_id=p.id, enrollment_id=p.enrollment_id, student_id=p.student_id, score=p.score,
                risk_level=p.risk_level, factors=tmpl.enrich_factors(p.factors or [], policy),
                policy=tmpl.public_policy(policy), model_version=p.model_version.version,
                created_at=p.created_at, review_status=p.review_status, review_note=p.review_note)
        for p in service.latest_predictions(db, offering.id).values()
    ]


class TraceNode(BaseModel):
    index: int
    label: str
    value: float | None  # activación real (None = cabeza planificada, sin entrenar)
    intensity: float  # 0-1 respecto de la neurona más activa de su capa, para dibujar
    added: bool = False  # entrada agregada por ser el factor principal, fuera de las de mayor aporte (D61)


class TraceLayer(BaseModel):
    id: str
    name: str
    total: str  # tamaño real de la capa; se muestran solo las neuronas que más aportaron
    nodes: list[TraceNode]


class TraceEdge(BaseModel):
    source_layer: str
    source: int
    target_layer: str
    target: int
    strength: float  # |aporte| normalizado 0-1 dentro de cada par de capas
    sign: int  # 1 sube la activación del destino, -1 la baja


class TraceOut(BaseModel):
    scope: Literal["student", "group"]
    enrollment_id: uuid.UUID | None  # None en la traza del grupo
    student_name: str
    course: str
    model_version: str
    computed_at: datetime
    count: int  # matrículas recorridas (1 o el grupo)
    probability: float  # del estudiante, o promedio del grupo
    threshold: float
    risk_level: str
    levels: dict[str, int]  # cuántas matrículas en alto / medio / bajo
    factors: list[dict]  # solo en la traza individual
    policy: dict | None = None  # política visible del curso; no altera la probabilidad
    layers: list[TraceLayer]
    edges: list[TraceEdge]


def _published_model(db, principal):
    deployment = service.active_deployment(db, principal.organization_id)
    if deployment is None:
        raise AppError(409, "no_model", "No hay un modelo aprobado para esta institución. Un administrador debe publicarlo.")
    version = deployment.model_version
    return version, service.load_model(version)


def _trace(db, principal, offering, enrollments: list[Enrollment], scope: str) -> TraceOut:
    """Traza de una matrícula o de todas las activas de la oferta (D51, D52). Queda en la bitácora."""
    version, model = _published_model(db, principal)
    now = datetime.now(UTC)
    feats = [service.features_for(db, e, now) for e in enrollments]
    single = scope == "student"
    policy = tmpl.resolve_policy(db, offering)
    # Factores del estudiante antes de la traza: el principal siempre se dibuja (D61).
    factors = []
    if single and model.kind == "multitask_gru":
        p_single = float(model.predict(*feats[0])[0])
        if p_single >= model.threshold * 0.6:
            factors = tmpl.enrich_factors([f.__dict__ for f in model.explain(*feats[0])], policy)
    try:
        result = trace.build(model, [f[0] for f in feats], [f[1] for f in feats],
                             principal=factors[0]["feature"] if factors else None)
    except trace.TraceUnavailable:
        raise AppError(409, "no_hidden_layers",
                       "El modelo publicado es el baseline logístico: no tiene capas ocultas que recorrer.") from None
    record(db, action="prediction.traced", resource="enrollment" if single else "offering",
           resource_id=enrollments[0].id if single else offering.id, actor_id=principal.user.id,
           organization_id=offering.organization_id, details={"model_version": version.version, "count": len(enrollments)})
    db.commit()
    probability = result["probability"]
    levels = {"alto": 0, "medio": 0, "bajo": 0}
    for p in result["probabilities"]:
        levels[service.risk_level(p, model.threshold)] += 1
    return TraceOut(
        scope=scope, enrollment_id=enrollments[0].id if single else None,
        student_name=enrollments[0].student.full_name if single else f"Todos los estudiantes ({len(enrollments)})",
        course=f"{offering.course.code} · {offering.course.title}", model_version=version.version, computed_at=now,
        count=len(enrollments), probability=round(probability, 4), threshold=round(model.threshold, 4),
        risk_level=service.risk_level(probability, model.threshold), levels=levels,
        factors=factors, policy=tmpl.public_policy(policy),
        layers=result["layers"], edges=result["edges"],
    )


@router.get("/enrollments/{enrollment_id}/trace", response_model=TraceOut)
def trace_enrollment(enrollment_id: uuid.UUID, db: DB, principal: CurrentPrincipal) -> TraceOut:
    """Recorrido real de una predicción por la red (D51): activaciones de cada capa con los datos actuales.
    Lo ven quienes ven el riesgo nominal (docente de la oferta, administración, auditoría); nunca el estudiante (D22).
    No crea una alerta: es una consulta, y queda en la bitácora porque muestra datos de una persona."""
    enrollment = db.get(Enrollment, enrollment_id)
    if enrollment is None or not principal.can_see_org(enrollment.offering.organization_id):
        raise not_found("Matrícula")
    offering = get_offering(db, principal, enrollment.offering_id)
    if not can_view_roster(principal, offering):
        raise forbidden()
    return _trace(db, principal, offering, [enrollment], "student")


@router.get("/offerings/{offering_id}/trace", response_model=TraceOut)
def trace_offering(offering_id: uuid.UUID, db: DB, principal: CurrentPrincipal) -> TraceOut:
    """Recorrido del grupo (D52): las activaciones y aportes promedio de todas las matrículas activas de la oferta."""
    offering = get_offering(db, principal, offering_id)
    if not can_view_roster(principal, offering):
        raise forbidden()
    enrollments = list(db.scalars(select(Enrollment).where(Enrollment.offering_id == offering.id,
                                                           Enrollment.status == "active")))
    if not enrollments:
        raise AppError(409, "no_active_enrollments", "La oferta no tiene estudiantes en curso que recorrer.")
    return _trace(db, principal, offering, enrollments, "group")


class ReviewIn(BaseModel):
    status: Literal["atendida", "descartada"]
    note: str | None = Field(default=None, max_length=1000)


@router.patch("/predictions/{prediction_id}/review", response_model=RiskRow)
def review(prediction_id: uuid.UUID, body: ReviewIn, db: DB, principal: CurrentPrincipal) -> RiskRow:
    """Revisión humana de la alerta (§9.8): el docente decide; su respuesta queda como retroalimentación."""
    p = db.get(Prediction, prediction_id)
    if p is None or not principal.can_see_org(p.organization_id):
        raise not_found("Predicción")
    offering = db.get(CourseOffering, p.offering_id)
    if not can_manage_offering(principal, offering):
        raise forbidden()
    if body.status == "descartada" and not (body.note and body.note.strip()):
        raise AppError(422, "validation_error", "Indica por qué descartas la alerta: sirve para evaluar el modelo.")
    p.review_status, p.review_note = body.status, body.note
    p.reviewed_by, p.reviewed_at = principal.user.id, datetime.now(UTC)
    record(db, action="prediction.reviewed", resource="prediction", resource_id=p.id, actor_id=principal.user.id,
           organization_id=p.organization_id, details={"status": body.status, "score": p.score})
    db.commit()
    return RiskRow(prediction_id=p.id, enrollment_id=p.enrollment_id, student_id=p.student_id, score=p.score,
                   risk_level=p.risk_level, factors=p.factors or [], model_version=p.model_version.version,
                   created_at=p.created_at, review_status=p.review_status, review_note=p.review_note)
