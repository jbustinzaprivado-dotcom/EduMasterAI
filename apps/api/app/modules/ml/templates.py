"""Catálogo de plantillas de dataset y política visible de variables por curso (§9.8, §11.5).

Las plantillas son ofrecidas por la plataforma; el docente elige una al crear su oferta y decide qué grupos de
columnas usa y cuál es su prioridad al explicar el resultado. La prioridad NO reentrena ni modifica la probabilidad:
solo ordena y etiqueta los factores que ya calculó el modelo aprobado.
"""

from __future__ import annotations

import hashlib
import json
import uuid
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.modules.ml.models import CourseRiskPolicy, DatasetTemplate

LEVELS = ("basico", "intermedio", "avanzado")
PLATFORM_ACTOR = uuid.UUID(int=0)


def _group(key: str, label: str, kind: str, features: list[str], weight: float, selected: bool = True) -> dict:
    return {"key": key, "label": label, "kind": kind, "features": features,
            "weight": weight, "selected": selected}


_BASE_GROUPS = [
    _group("asistencia", "Asistencia y participación", "tabular",
           ["active_days_14d", "sessions_14d", "days_since_last_activity"], 1.0),
    _group("examenes", "Exámenes y evaluaciones", "tabular",
           ["assessment_mean", "assessment_trend", "late_submissions_30d", "missed_assessments"], 1.0),
    _group("avance", "Avance del curso", "tabular",
           ["completion_ratio", "pace_gap", "content_engagement"], 1.0),
    _group("secuencia", "Actividad semanal", "sequence",
           ["active_days", "sessions", "completions", "hours", "recent_weeks"], 1.0),
]


def _sheet(level: str, weights: dict[str, float], selected: list[str]) -> dict:
    groups = []
    for group in _BASE_GROUPS:
        item = dict(group)
        item["weight"] = weights.get(group["key"], 1.0)
        item["selected"] = group["key"] in selected
        groups.append(item)
    return {
        "sheet_version": 1,
        "level": level,
        "label": f"Riesgo de abandono · {level}",
        "population": "Matrículas con actividad previa en la oferta",
        "target": "target_dropout_risk = 1 si no hay eventos en 14 días",
        "groups": groups,
        "note": "El docente elige grupos y prioridades; el modelo aprende los pesos del dataset histórico.",
    }


DEFAULT_TEMPLATES = [
    {"code": "RIESGO-BASICO", "name": "Riesgo · Básico", "level": "basico", "version": "1.0.0",
     "sheet": _sheet("basico", {}, ["asistencia", "examenes", "secuencia"]),
     "note": "Asistencia, exámenes y actividad semanal. Sin avance del curso."},
    {"code": "RIESGO-INTERMEDIO", "name": "Riesgo · Intermedio", "level": "intermedio", "version": "1.0.0",
     "sheet": _sheet("intermedio", {"examenes": 1.2}, ["asistencia", "examenes", "avance", "secuencia"]),
     "note": "Añade avance del curso; exámenes con prioridad algo mayor."},
    {"code": "RIESGO-AVANZADO", "name": "Riesgo · Avanzado", "level": "avanzado", "version": "1.0.0",
     "sheet": _sheet("avanzado", {"examenes": 1.5, "avance": 1.2, "secuencia": 1.2},
                     ["asistencia", "examenes", "avance", "secuencia"]),
     "note": "Todas las evidencias; exámenes y evolución semanal con mayor prioridad visible."},
]


def checksum(sheet: dict) -> str:
    """Huella canónica: el mismo contenido siempre produce la misma firma, sin depender del orden JSON."""
    canonical = json.dumps(sheet, sort_keys=True, separators=(",", ":"), ensure_ascii=False)
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()


def validate_sheet(value: Any) -> tuple[dict, list[dict]]:
    """Normaliza y valida una ficha de plantilla. Devuelve (ficha, errores de campo)."""
    errors: list[dict] = []
    if not isinstance(value, dict):
        return {}, [{"field": "sheet", "message": "La ficha debe ser un objeto JSON."}]
    sheet = dict(value)
    groups = sheet.get("groups")
    if not isinstance(groups, list) or not groups:
        return sheet, [{"field": "groups", "message": "Debe definir al menos un grupo de columnas."}]
    seen: set[str] = set()
    normalized = []
    for i, raw in enumerate(groups):
        if not isinstance(raw, dict):
            errors.append({"field": f"groups[{i}]", "message": "Cada grupo debe ser un objeto."})
            continue
        key = str(raw.get("key", "")).strip()
        features = raw.get("features")
        if not key or key in seen:
            errors.append({"field": f"groups[{i}].key", "message": "Clave vacía o repetida."})
            continue
        if not isinstance(features, list) or not features or not all(isinstance(f, str) and f.strip() for f in features):
            errors.append({"field": f"groups[{i}].features", "message": "Debe listar columnas válidas."})
            continue
        kind = raw.get("kind", "tabular")
        if kind not in ("tabular", "sequence"):
            errors.append({"field": f"groups[{i}].kind", "message": "La rama debe ser tabular o sequence."})
            continue
        try:
            weight = float(raw.get("weight", 1.0))
        except (TypeError, ValueError):
            errors.append({"field": f"groups[{i}].weight", "message": "El peso debe ser un número."})
            continue
        if not 0 <= weight <= 2:
            errors.append({"field": f"groups[{i}].weight", "message": "El peso debe estar entre 0 y 2."})
            continue
        seen.add(key)
        normalized.append({"key": key, "label": str(raw.get("label", key))[:80], "kind": kind,
                           "features": [f.strip() for f in features], "weight": weight,
                           "selected": bool(raw.get("selected", True))})
    sheet["groups"] = normalized
    sheet.setdefault("sheet_version", 1)
    return sheet, errors


def ensure_default_templates(db: Session) -> None:
    """Crea las tres plantillas de plataforma si faltan (create_all en pruebas y migraciones en producción)."""
    for spec in DEFAULT_TEMPLATES:
        exists = db.scalar(select(DatasetTemplate).where(
            DatasetTemplate.organization_id.is_(None), DatasetTemplate.code == spec["code"],
            DatasetTemplate.version == spec["version"]))
        if exists:
            continue
        sheet, errors = validate_sheet(spec["sheet"])
        if errors:  # las plantillas de plataforma son constantes: esto no debería ocurrir
            raise ValueError(f"Plantilla predeterminada inválida: {errors}")
        db.add(DatasetTemplate(
            organization_id=None, code=spec["code"], name=spec["name"], level=spec["level"],
            version=spec["version"], sheet=sheet, checksum=checksum(sheet), status="active",
            created_by=PLATFORM_ACTOR, note=spec["note"],
        ))
    db.commit()


def template_dict(t: DatasetTemplate) -> dict:
    return {
        "id": t.id, "code": t.code, "name": t.name, "level": t.level, "version": t.version,
        "status": t.status, "checksum": t.checksum, "is_platform": t.organization_id is None,
        "note": t.note, "groups": t.sheet.get("groups", []), "sheet": t.sheet, "created_at": t.created_at,
    }


def resolve_policy(db: Session, offering) -> dict:
    """Política efectiva de una oferta: la guardada, o la plantilla de plataforma de su nivel."""
    ensure_default_templates(db)
    stored = db.scalar(select(CourseRiskPolicy).where(CourseRiskPolicy.offering_id == offering.id))
    template = None
    if stored and stored.template_id:
        template = db.get(DatasetTemplate, stored.template_id)
    if template is None:
        level = offering.course.level if offering.course.level in LEVELS else "basico"
        template = db.scalar(select(DatasetTemplate).where(
            DatasetTemplate.organization_id.is_(None), DatasetTemplate.level == level,
            DatasetTemplate.status == "active").order_by(DatasetTemplate.created_at))
    if template is None:  # nunca debería faltar, pero la interfaz debe seguir funcionando
        template = db.scalar(select(DatasetTemplate).where(
            DatasetTemplate.organization_id.is_(None), DatasetTemplate.status == "active"))
    groups = template.sheet.get("groups", []) if template else []
    if stored:
        selected = list(stored.selected_groups or [])
        weights = dict(stored.weights or {})
        level = stored.level
        note = stored.note
        is_default = False
        updated_at = stored.updated_at
    else:
        selected = [g["key"] for g in groups if g.get("selected", True)]
        weights = {g["key"]: g.get("weight", 1.0) for g in groups}
        level = offering.course.level if offering.course.level in LEVELS else "basico"
        note = None
        is_default = True
        updated_at = None
    feature_group = {f: g for g in groups for f in g.get("features", []) if g["key"] in selected}
    return {
        "offering_id": offering.id, "course_code": offering.course.code, "course_level": level,
        "template": template_dict(template) if template else None,
        "level": level, "selected_groups": selected, "weights": weights,
        "feature_group": feature_group, "note": note, "is_default": is_default, "updated_at": updated_at,
        "disclaimer": "Prioridad visible de la política del curso: no reentrena ni cambia la probabilidad del modelo.",
    }


def public_policy(policy: dict) -> dict:
    """Versión serializable sin el índice interno feature→grupo, para respuestas HTTP."""
    return {k: policy[k] for k in (
        "offering_id", "course_code", "course_level", "level", "template", "selected_groups",
        "weights", "note", "is_default", "updated_at", "disclaimer")}


def enrich_factors(factors: list[dict], policy: dict) -> list[dict]:
    """Añade la prioridad elegida por el docente a cada factor, sin tocar `impact` (que es del modelo)."""
    enriched = []
    for factor in factors:
        item = dict(factor)
        group = policy["feature_group"].get(item.get("feature"))
        weight = float(policy["weights"].get(group["key"], group.get("weight", 1.0))) if group else 1.0
        item["group"] = group["label"] if group else "No seleccionado en el curso (el modelo sí lo usa)"
        item["course_weight"] = round(weight, 2)
        item["course_priority"] = round(float(item.get("impact", 0.0)) * weight, 4)
        enriched.append(item)
    return sorted(enriched, key=lambda f: f["course_priority"], reverse=True)
