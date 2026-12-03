"""Entrenamiento versionado ejecutado desde la web (§9.1, §11.5, §15.1).

La API no tiene PyTorch, así que entrena un baseline logístico real con NumPy sobre filas verificadas:
- catálogo DEMO: seis versiones generadas con semillas reproducibles;
- importación: filas normalizadas guardadas con su SHA-256 verificado.

El resultado se registra como VERSIÓN CANDIDATA con métricas de validación/prueba. Nunca publica: la publicación
sigue exigiendo aprobación humana (§9.6). Si el baseline supera al modelo vigente, se registra igualmente y la
decisión de publicarlo queda registrada en la bitácora.
"""

from __future__ import annotations

import sys
from datetime import UTC, datetime
from functools import lru_cache
from pathlib import Path

import numpy as np

from app.core.config import ROOT
from app.core.errors import AppError

ML_SRC = ROOT / "ml" / "src"
if str(ML_SRC) not in sys.path:
    sys.path.insert(0, str(ML_SRC))

DATASET_NAME = "riesgo-abandono-demo"
# Seis versiones prehechas y reproducibles (v1…v6). Ninguna se edita: cada semilla es una versión distinta.
CATALOG = [
    {"version": f"v{i}-seed{seed}", "seed": seed, "rows": 4000,
     "note": f"Dataset DEMO sintético · semilla {seed} · 4.000 filas"}
    for i, seed in enumerate(range(2026, 2032), start=1)
]


def _generator():
    from edumaster_ml.generate import datasheet, generate, to_arrays  # importación diferida (numpy)
    return datasheet, generate, to_arrays


def _spec_by_version(version: str) -> dict:
    spec = next((c for c in CATALOG if c["version"] == version), None)
    if spec is None:
        raise AppError(404, "not_found", "Versión de dataset no disponible en el catálogo.")
    return spec


@lru_cache(maxsize=6)
def _catalog_samples(version: str):
    spec = _spec_by_version(version)
    _, generate, _ = _generator()
    return generate(n=spec["rows"], seed=spec["seed"])


def catalog() -> list[dict]:
    """Metadatos de las seis versiones, con ficha y checksum calculados desde los datos reales."""
    datasheet, _, _ = _generator()
    out = []
    for spec in CATALOG:
        sheet = datasheet(_catalog_samples(spec["version"]), spec["seed"], spec["rows"])
        out.append({
            "version": spec["version"], "seed": spec["seed"], "rows": sheet["rows"],
            "sha256": sheet["sha256"], "demo": True, "note": spec["note"],
            "feature_schema_version": sheet["feature_schema_version"],
        })
    return out


def arrays_for_catalog(version: str) -> tuple[np.ndarray, np.ndarray, np.ndarray, np.ndarray]:
    """Convierte las muestras DEMO en [tabular, secuencia, etiqueta, split]."""
    _spec_by_version(version)
    samples = _catalog_samples(version)
    return (np.asarray([s.tabular for s in samples], dtype=np.float64),
            np.asarray([s.sequence for s in samples], dtype=np.float64),
            np.asarray([s.label for s in samples], dtype=np.float64),
            np.asarray([s.split for s in samples]))


def arrays_for_rows(rows: list[object]) -> tuple[np.ndarray, np.ndarray, np.ndarray, np.ndarray]:
    """Filas normalizadas [split, tabular, sequence, label] -> arreglos de entrenamiento."""
    splits, tabs, seqs, labels = [], [], [], []
    for i, row in enumerate(rows):
        if not isinstance(row, (list, tuple)) or len(row) != 4:
            raise AppError(422, "validation_error", f"Fila {i}: se espera [split, tabular, sequence, label].")
        split, tab, seq, label = row
        if split not in ("train", "val", "test"):
            raise AppError(422, "validation_error", f"Fila {i}: split debe ser train, val o test.")
        if not isinstance(tab, list) or len(tab) != 13 or not isinstance(seq, list) or len(seq) == 0:
            raise AppError(422, "validation_error", f"Fila {i}: columnas tabulares o secuencia inválidas.")
        try:
            tabs.append([float(x) for x in tab])
            seqs.append([[float(x) for x in week] for week in seq])
            labels.append(float(label))
        except (TypeError, ValueError):
            raise AppError(422, "validation_error", f"Fila {i}: valores numéricos inválidos.") from None
        splits.append(split)
    if not labels or not set(splits) >= {"train", "val", "test"}:
        raise AppError(422, "validation_error", "Se requieren filas train, val y test.")
    return (np.asarray(tabs, dtype=np.float64), np.asarray(seqs, dtype=np.float64),
            np.asarray(labels, dtype=np.float64), np.asarray(splits))


def _sigmoid(x: np.ndarray) -> np.ndarray:
    return 1 / (1 + np.exp(-np.clip(x, -30, 30)))


def _roc_auc(y: np.ndarray, p: np.ndarray) -> float:
    if len(np.unique(y)) < 2:
        return 0.5
    order = np.argsort(p)
    ranks = np.empty(len(p), dtype=np.float64)
    sorted_p = p[order]
    i = 0
    while i < len(p):
        j = i
        while j + 1 < len(p) and sorted_p[j + 1] == sorted_p[i]:
            j += 1
        ranks[order[i:j + 1]] = (i + j) / 2 + 1
        i = j + 1
    n_pos, n_neg = int(y.sum()), int(len(y) - y.sum())
    return float((ranks[y == 1].sum() - n_pos * (n_pos + 1) / 2) / (n_pos * n_neg))


def _pr_auc(y: np.ndarray, p: np.ndarray) -> float:
    order = np.argsort(-p)
    tp = np.cumsum(y[order] == 1)
    fp = np.cumsum(y[order] == 0)
    precision = tp / np.maximum(tp + fp, 1)
    recall = tp / max(int(y.sum()), 1)
    return float(np.trapezoid(np.concatenate([[1.0], precision]), np.concatenate([[0.0], recall])))


def _metrics(y: np.ndarray, p: np.ndarray, threshold: float) -> dict:
    pred = p >= threshold
    tp = int(np.sum(pred & (y == 1)))
    fp = int(np.sum(pred & (y == 0)))
    fn = int(np.sum(~pred & (y == 1)))
    precision = tp / max(tp + fp, 1)
    recall = tp / max(tp + fn, 1)
    f1 = 2 * precision * recall / max(precision + recall, 1e-9)
    return {
        "roc_auc": round(_roc_auc(y, p), 4), "pr_auc": round(_pr_auc(y, p), 4),
        "f1": round(f1, 4), "precision": round(precision, 4), "recall": round(recall, 4),
        "brier": round(float(np.mean((p - y) ** 2)), 4), "threshold": round(threshold, 2),
        "positive_rate": round(float(np.mean(y)), 4),
    }


def _platt(logits: np.ndarray, y: np.ndarray) -> tuple[float, float]:
    """Calibración Platt por Newton (§9.4), sobre validación, sin tocar entrenamiento.

    Minimiza la log-loss de sigmoid(a·z + b). Gradiente y hessiana son los de la log-loss
    (g = Σ(p−y)·[z, 1], H = Σ p(1−p)·[z, 1][z, 1]ᵀ), que es convexa: Newton converge a la solución única.
    La versión anterior usaba otra hessiana y podía divergir (a≈17, b≈17 con logits ya calibrados).
    Cada paso se acorta a la mitad hasta que la pérdida baja (búsqueda de línea), así no se pasa de largo.
    """
    z = np.asarray(logits, dtype=np.float64)
    y = np.asarray(y, dtype=np.float64)
    ridge = 1e-6 * len(z)

    def loss(a: float, b: float) -> float:
        s = a * z + b  # log-loss estable: log(1 + e^s) − y·s
        return float(np.sum(np.logaddexp(0.0, s) - y * s)) + 0.5 * ridge * (a - 1.0) ** 2

    a, b = 1.0, 0.0
    current = loss(a, b)
    for _ in range(100):
        p = _sigmoid(a * z + b)
        w = p * (1 - p)
        g_a = float(np.sum((p - y) * z)) + ridge * (a - 1.0)
        g_b = float(np.sum(p - y))
        h_aa = float(np.sum(w * z * z)) + ridge
        h_bb = float(np.sum(w)) + 1e-9
        h_ab = float(np.sum(w * z))
        det = h_aa * h_bb - h_ab ** 2
        if det <= 1e-12:
            break
        da = (h_bb * g_a - h_ab * g_b) / det
        db = (h_aa * g_b - h_ab * g_a) / det
        step = 1.0
        while step > 1e-6:
            new = loss(a - step * da, b - step * db)
            if new <= current:
                break
            step /= 2
        else:
            break
        a, b = a - step * da, b - step * db
        improved, current = current - new, new
        if improved < 1e-10 and abs(step * da) + abs(step * db) < 1e-8:
            break
    return float(a), float(b)


def _train_logistic(arrays: tuple[np.ndarray, np.ndarray, np.ndarray, np.ndarray]) -> tuple[dict, dict, dict, list]:
    """Baseline logístico real (§9.1): devuelve spec, validación, prueba e historial."""
    tab, seq, y, splits = arrays
    x = np.concatenate([tab, seq.reshape(len(seq), -1)], axis=1)
    tr, va, te = splits == "train", splits == "val", splits == "test"
    if not (tr.any() and va.any() and te.any()):
        raise AppError(422, "validation_error", "El dataset debe tener filas train, val y test.")
    mu, sigma = x[tr].mean(axis=0), x[tr].std(axis=0) + 1e-6
    xtr, xva, xte = (x[tr] - mu) / sigma, (x[va] - mu) / sigma, (x[te] - mu) / sigma
    w = np.zeros(x.shape[1])
    bias = 0.0
    history = []
    for epoch in range(1, 301):
        p = _sigmoid(xtr @ w + bias)
        diff = p - y[tr]
        w -= 0.5 * (xtr.T @ diff / len(diff) + 1e-4 * w)
        bias -= 0.5 * float(diff.mean())
        if epoch % 50 == 0:
            history.append({"epoch": epoch, "val_pr_auc": _pr_auc(y[va], _sigmoid(xva @ w + bias))})
    logits_va = xva @ w + bias
    a, b = _platt(logits_va, y[va])
    p_va = _sigmoid(a * logits_va + b)
    candidates = np.unique(np.quantile(p_va, np.linspace(0.1, 0.9, 17)))
    threshold = max(candidates, key=lambda t: _metrics(y[va], p_va, float(t))["f1"])
    p_te = _sigmoid(a * (xte @ w + bias) + b)
    test = _metrics(y[te], p_te, float(threshold))
    validation = _metrics(y[va], p_va, float(threshold))
    spec = {
        "kind": "logistic", "task": "dropout_risk", "threshold": round(float(threshold), 4),
        "calibration": {"a": round(a, 4), "b": round(b, 4)},
        "reference_tabular": np.median(tab[tr], axis=0).round(6).tolist(),
        "reference_sequence": np.median(seq[tr], axis=0).round(6).tolist(),
        "weights": {"coef": w.round(6).tolist(), "intercept": [round(float(bias), 6)]},
        "feature_schema_version": 1,
    }
    return spec, validation, test, history


def train(arrays: tuple[np.ndarray, np.ndarray, np.ndarray, np.ndarray], version: str,
          source: str, sheet: dict | None = None, kind: str = "logistic",
          hidden: int | None = None, fusion: int | None = None) -> tuple[dict, dict, dict]:
    """Entrena el tipo elegido y devuelve (spec, model_card, métricas de prueba).

    `hidden` y `fusion` (solo para la red) fijan las neuronas por capa; si faltan se usa el tamaño recomendado."""
    architecture = None
    if kind == "multitask_gru":
        from app.modules.ml.gru_train import DEFAULT_FUSION, DEFAULT_HIDDEN, train_gru
        hidden = DEFAULT_HIDDEN if hidden is None else hidden
        fusion = DEFAULT_FUSION if fusion is None else fusion
        spec, validation, test, history = train_gru(arrays, hidden, fusion)
        architecture = {**spec["architecture"],
                        "recommended": hidden == DEFAULT_HIDDEN and fusion == DEFAULT_FUSION,
                        "parameters": int(sum(np.asarray(v).size for v in spec["weights"].values()))}
        criterion = "Red multitarea con GRU entrenada desde la web (§9.1), comparada contra el baseline."
        limitations = ["Entrenada con NumPy desde la web; se publica solo tras aprobación humana (§9.6).",
                       f"Tamaño: {hidden} neuronas por rama y {fusion} en la fusión"
                       + (" (recomendado)." if architecture["recommended"] else " (experimental, no el recomendado).")]
    elif kind == "logistic":
        if hidden is not None or fusion is not None:
            raise AppError(422, "validation_error", "La regresión logística no tiene capas ocultas: no indiques neuronas.")
        spec, validation, test, history = _train_logistic(arrays)
        criterion = "Baseline logístico entrenado con datos verificados (§9.1)."
        limitations = ["Modelo logístico: sin capas ocultas (§9.1).",
                       "La publicación requiere aprobación humana (§9.6)."]
    else:
        raise AppError(422, "validation_error", "Tipo de red no soportado.")
    tab, seq, y, splits = arrays
    dataset = sheet or {
        "name": DATASET_NAME, "version": version, "rows": len(y),
        "label": "target_dropout_risk = 1 si no hay eventos en 14 días y el curso no está completado.",
        "population": "Matrículas con actividad previa", "sha256": None,
        "split": {"method": "temporal", "train": {"rows": int((splits == "train").sum())},
                  "val": {"rows": int((splits == "val").sum())},
                  "test": {"rows": int((splits == "test").sum())}},
    }
    card = {
        "name": "riesgo-abandono", "version": version, "kind": spec["kind"],
        "task": "Riesgo de abandono (cabeza C de §9.1)", "created_at": datetime.now(UTC).isoformat(),
        "source": source, "dataset": dataset,
        "selection": {"criterion": criterion, "chosen": spec["kind"],
                      "network_wins": spec["kind"] != "logistic"},
        "results": {spec["kind"]: {"validation": validation, "test": test}},
        "segments_test": {}, "calibration_test": [],
        "limitations": limitations, "training_history": history,
    }
    if architecture:
        card["architecture"] = architecture
    return spec, card, test
