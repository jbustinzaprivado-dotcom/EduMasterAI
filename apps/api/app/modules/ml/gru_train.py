"""Entrenamiento de la red multitarea con GRU usando solo NumPy (§9.1).

Produce pesos con el mismo formato que `RiskModel` consume en inferencia.
No usa PyTorch: implementa la propagación y la retropropagación de la GRU (BPTT).

El tamaño de las capas es configurable desde la web (experimentación): neuronas de la rama tabular y del bloque
temporal (`hidden`) y de la fusión compartida (`fusion`). La inferencia y el recorrido de la red leen el tamaño
de los propios pesos, así que cualquier tamaño válido se sirve igual.
"""

from __future__ import annotations

import numpy as np

from app.core.errors import AppError
from app.modules.ml.training import _metrics, _platt, _pr_auc, _sigmoid

# Tamaño predefinido = el recomendado por los experimentos (docs/bitacora.md, D64). Entre 4 y 48 neuronas por rama
# el PR-AUC de prueba queda dentro del ruido; 12/16 rinde como 24/32 con un tercio de los parámetros.
DEFAULT_HIDDEN = 12
DEFAULT_FUSION = 16
MIN_UNITS, MAX_UNITS = 2, 64
DEFAULT_REASON = ("Recomendado: 12 neuronas por rama y 16 en la fusión. Con los datos DEMO y con el dataset público "
                  "OULAD rinde igual que 24/32 con un tercio de los parámetros; redes más grandes no mejoraron.")
EPS = 1e-5


def _init(rng: np.random.Generator, hidden: int = DEFAULT_HIDDEN, fusion: int = DEFAULT_FUSION) -> dict:
    H, F = hidden, fusion
    return {
        "tab.weight": rng.normal(0, np.sqrt(2 / 13), (H, 13)),
        "tab.bias": np.zeros(H),
        "gru.weight_ih": rng.normal(0, np.sqrt(2 / 4), (3 * H, 4)),
        "gru.bias_ih": np.zeros(3 * H),
        "gru.weight_hh": rng.normal(0, np.sqrt(1 / H), (3 * H, H)),
        "gru.bias_hh": np.zeros(3 * H),
        "fusion.weight": rng.normal(0, np.sqrt(2 / (2 * H)), (F, 2 * H)),
        "fusion.bias": np.zeros(F),
        "norm.weight": np.ones(F),
        "norm.bias": np.zeros(F),
        "head.weight": rng.normal(0, np.sqrt(1 / F), (1, F)),
        "head.bias": np.zeros(1),
    }


def _forward(w: dict, x: np.ndarray, seq: np.ndarray):
    H = w["gru.weight_hh"].shape[1]
    tab = np.maximum(0, x @ w["tab.weight"].T + w["tab.bias"])
    h = np.zeros((len(x), H))
    steps = []
    for t in range(seq.shape[1]):
        gi = seq[:, t, :] @ w["gru.weight_ih"].T + w["gru.bias_ih"]
        gh = h @ w["gru.weight_hh"].T + w["gru.bias_hh"]
        r = _sigmoid(gi[:, :H] + gh[:, :H])
        z = _sigmoid(gi[:, H:2 * H] + gh[:, H:2 * H])
        n = np.tanh(gi[:, 2 * H:] + r * gh[:, 2 * H:])
        h_prev = h
        h = (1 - z) * n + z * h_prev
        steps.append((gi, gh, r, z, n, h_prev, seq[:, t, :]))
    pre = np.concatenate([tab, h], axis=1) @ w["fusion.weight"].T + w["fusion.bias"]
    mu, var = pre.mean(axis=1, keepdims=True), pre.var(axis=1, keepdims=True)
    xhat = (pre - mu) / np.sqrt(var + EPS)
    activated = xhat * w["norm.weight"] + w["norm.bias"]
    fused = np.maximum(0, activated)
    logits = (fused @ w["head.weight"].T + w["head.bias"]).ravel()
    return {"x": x, "tab": tab, "h": h, "steps": steps, "pre": pre, "mu": mu, "var": var,
            "xhat": xhat, "fused": fused, "activated": activated, "logits": logits}


def _backward(w: dict, cache: dict, y: np.ndarray, n: int) -> dict:
    H = w["gru.weight_hh"].shape[1]
    dlogit = ((_sigmoid(cache["logits"]) - y) / n)[:, None]
    grads = {k: np.zeros_like(v) for k, v in w.items()}
    grads["head.weight"] = dlogit.T @ cache["fused"]
    grads["head.bias"] = dlogit.sum(axis=0)
    dfused = (dlogit @ w["head.weight"]) * (cache["activated"] > 0)
    grads["norm.weight"] = (dfused * cache["xhat"]).sum(axis=0)
    grads["norm.bias"] = dfused.sum(axis=0)
    dxhat = dfused * w["norm.weight"]
    pre, mu, var = cache["pre"], cache["mu"], cache["var"]
    inv = 1 / np.sqrt(var + EPS)
    dvar = (dxhat * (pre - mu) * -0.5 * (var + EPS) ** -1.5).sum(axis=1, keepdims=True)
    dmu = ((dxhat * -inv).sum(axis=1, keepdims=True)
           + dvar * (-2 * (pre - mu)).sum(axis=1, keepdims=True) / pre.shape[1])
    dpre = dxhat * inv + dvar * 2 * (pre - mu) / pre.shape[1] + dmu / pre.shape[1]
    cat = np.concatenate([cache["tab"], cache["h"]], axis=1)
    grads["fusion.weight"] = dpre.T @ cat
    grads["fusion.bias"] = dpre.sum(axis=0)
    dcat = dpre @ w["fusion.weight"]
    tab_h = cache["tab"].shape[1]
    dtab = dcat[:, :tab_h] * (cache["tab"] > 0)
    grads["tab.weight"] = dtab.T @ cache["x"]
    grads["tab.bias"] = dtab.sum(axis=0)
    dh = dcat[:, tab_h:]
    for gi, gh, r, z, nn, h_prev, xt in reversed(cache["steps"]):
        dz = dh * (h_prev - nn)
        dn = dh * (1 - z)
        dgi = np.zeros_like(gi)
        dgh = np.zeros_like(gh)
        dgi[:, 2 * H:] = dn * (1 - nn ** 2)
        dgh[:, 2 * H:] = dgi[:, 2 * H:] * r
        # n = tanh(gi_n + r·gh_n): la compuerta r recibe el gradiente DESPUÉS de la derivada de tanh.
        dr = dgi[:, 2 * H:] * gh[:, 2 * H:] * r * (1 - r)
        dgi[:, :H] = dr
        dgh[:, :H] = dr
        dzs = dz * z * (1 - z)
        dgi[:, H:2 * H] = dzs
        dgh[:, H:2 * H] = dzs
        grads["gru.weight_ih"] += dgi.T @ xt
        grads["gru.bias_ih"] += dgi.sum(axis=0)
        grads["gru.weight_hh"] += dgh.T @ h_prev
        grads["gru.bias_hh"] += dgh.sum(axis=0)
        dh = dh * z + dgh @ w["gru.weight_hh"]
    return grads


def _adam(w: dict, grads: dict, state: dict, step: int, lr: float = 0.01) -> None:
    b1, b2 = 0.9, 0.999
    for key in w:
        m = state["m"][key]
        v = state["v"][key]
        m *= b1
        m += (1 - b1) * grads[key]
        v *= b2
        v += (1 - b2) * grads[key] ** 2
        mh = m / (1 - b1 ** step)
        vh = v / (1 - b2 ** step)
        w[key] -= lr * mh / (np.sqrt(vh) + 1e-8)


def train_gru(arrays: tuple[np.ndarray, np.ndarray, np.ndarray, np.ndarray], hidden: int = DEFAULT_HIDDEN,
              fusion: int = DEFAULT_FUSION) -> tuple[dict, dict, dict, list]:
    for name, value in (("hidden", hidden), ("fusion", fusion)):
        if not isinstance(value, int) or not MIN_UNITS <= value <= MAX_UNITS:
            raise AppError(422, "validation_error", f"{name} debe ser un entero entre {MIN_UNITS} y {MAX_UNITS}.")
    tab, seq, y, splits = arrays
    tr, va, te = splits == "train", splits == "val", splits == "test"
    if not (tr.any() and va.any() and te.any()):
        raise AppError(422, "validation_error", "El dataset debe tener filas train, val y test.")
    x, seq_tr, y_tr = tab[tr], seq[tr], y[tr]
    rng = np.random.default_rng(2026)
    w = _init(rng, hidden, fusion)
    state = {"m": {k: np.zeros_like(v) for k, v in w.items()},
             "v": {k: np.zeros_like(v) for k, v in w.items()}}
    history = []
    for epoch in range(1, 61):
        cache = _forward(w, x, seq_tr)
        grads = _backward(w, cache, y_tr, len(y_tr))
        norm = np.sqrt(sum(float(np.sum(g ** 2)) for g in grads.values()))
        if norm > 5:
            for g in grads.values():
                g *= 5 / norm
        _adam(w, grads, state, epoch)
        if epoch % 10 == 0:
            logits_va = _forward(w, tab[va], seq[va])["logits"]
            history.append({"epoch": epoch, "val_pr_auc": _pr_auc(y[va], _sigmoid(logits_va))})
    logits_va = _forward(w, tab[va], seq[va])["logits"]
    a, b = _platt(logits_va, y[va])
    p_va = _sigmoid(a * logits_va + b)
    candidates = np.unique(np.quantile(p_va, np.linspace(0.1, 0.9, 17)))
    threshold = max(candidates, key=lambda t: _metrics(y[va], p_va, float(t))["f1"])
    logits_te = _forward(w, tab[te], seq[te])["logits"]
    validation = _metrics(y[va], p_va, float(threshold))
    test = _metrics(y[te], _sigmoid(a * logits_te + b), float(threshold))
    spec = {
        "kind": "multitask_gru", "task": "dropout_risk", "threshold": round(float(threshold), 4),
        "calibration": {"a": round(a, 4), "b": round(b, 4)},
        "reference_tabular": np.median(tab[tr], axis=0).round(6).tolist(),
        "reference_sequence": np.median(seq[tr], axis=0).round(6).tolist(),
        "weights": {k: v.round(6).tolist() for k, v in w.items()},
        "feature_schema_version": 1,
        "architecture": {"tab": hidden, "gru": hidden, "fusion": fusion},
    }
    return spec, validation, test, history
