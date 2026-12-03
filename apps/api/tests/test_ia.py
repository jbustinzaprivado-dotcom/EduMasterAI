"""IA en producto (§9.6-§9.8): aprobación humana, predicción por institución, permisos y revisión de alertas."""

import hashlib
import json

from tests.conftest import auth


def _offering(client, headers, code):
    return next(o for o in client.get("/api/v1/offerings", headers=headers).json() if o["course_code"] == code)


def _approve(client):
    admin = auth(client, "ANDINO", "admin@andino.demo")
    model = client.get("/api/v1/ml/models", headers=admin).json()[0]
    r = client.post(f"/api/v1/ml/models/{model['id']}/approve", json={"note": "Revisada la model card"}, headers=admin)
    assert r.status_code == 200 and r.json()["published_here"] is True
    return admin, model


def test_sin_aprobacion_no_hay_predicciones(client):
    ml = auth(client, "ANDINO", "ml@andino.demo")
    models = client.get("/api/v1/ml/models", headers=ml).json()
    assert models and models[0]["card"]["dataset"]["version"].startswith("v1")
    assert all(not m["published_here"] for m in models)
    arch = client.get("/api/v1/ml/architecture", headers=ml).json()
    assert arch["status"] == "design" and arch["version"] is None
    r = client.post("/api/v1/ml/predictions/run", json={}, headers=ml)
    assert r.status_code == 409 and r.json()["code"] == "no_model"
    # El ML Engineer registra y ejecuta, pero no aprueba la publicación (§3).
    assert client.post(f"/api/v1/ml/models/{models[0]['id']}/approve", json={}, headers=ml).status_code == 403


def test_aprobar_predecir_y_explicar(client):
    _approve(client)
    ml = auth(client, "ANDINO", "ml@andino.demo")
    run = client.post("/api/v1/ml/predictions/run", json={}, headers=ml).json()
    assert run["predictions"] > 0 and run["high_risk"] >= 1

    doc = auth(client, "ANDINO", "docente@andino.demo")
    py = _offering(client, doc, "PY-101")
    roster = {r["student_id"]: r for r in client.get(f"/api/v1/offerings/{py['id']}/enrollments", headers=doc).json()}
    risk = client.get(f"/api/v1/ml/offerings/{py['id']}/risk", headers=doc).json()
    valeria = next(r for r in risk if roster[r["student_id"]]["student_email"] == "estudiante@andino.demo")
    assert valeria["risk_level"] == "alto" and 0 <= valeria["score"] <= 1
    assert valeria["factors"] and all("label" in f and f["impact"] > 0 for f in valeria["factors"])
    # Quien completó el curso no recibe alerta.
    completed = {sid for sid, r in roster.items() if r["status"] == "completed"}
    assert completed and not completed & {r["student_id"] for r in risk}

    arch = client.get("/api/v1/ml/architecture", headers=doc).json()
    assert arch["status"] == "inference" and arch["version"] == "1.0.0" and arch["metrics"]["roc_auc"] > 0.5
    # §4.10/§15.1: topología, etiquetas y estados vienen de la API, no del frontend.
    assert arch["input_labels"][0] == "Días activos" and len(arch["input_labels"]) == 13
    assert arch["output_labels"][2] == "Riesgo de abandono" and "1 de" not in arch["summary"]
    assert "8 de 13" in arch["summary"] and "4 cabezas dibujadas (1 activa)" in arch["summary"]
    assert [s["name"] for s in arch["states"]] == [
        "Detenido", "Cargando datos", "Entrenando", "Validando", "Publicado", "Inferencia activa", "Error"]
    assert arch["published_at"] is not None


def test_quien_ve_el_riesgo(client):
    _approve(client)
    doc = auth(client, "ANDINO", "docente@andino.demo")
    py = _offering(client, doc, "PY-101")
    client.post("/api/v1/ml/predictions/run", json={"offering_id": py["id"]}, headers=doc)  # docente: su oferta
    doc2 = auth(client, "ANDINO", "docente2@andino.demo")
    assert client.get(f"/api/v1/ml/offerings/{py['id']}/risk", headers=doc2).status_code == 404
    assert client.post("/api/v1/ml/predictions/run", json={"offering_id": py["id"]}, headers=doc2).status_code == 404
    assert client.post("/api/v1/ml/predictions/run", json={}, headers=doc).status_code == 403  # toda la institución: no
    est = auth(client, "ANDINO", "estudiante@andino.demo")
    assert client.get(f"/api/v1/ml/offerings/{py['id']}/risk", headers=est).status_code == 403  # D22
    analista = auth(client, "ANDINO", "analista@andino.demo")
    assert client.get(f"/api/v1/ml/offerings/{py['id']}/risk", headers=analista).status_code == 403


def test_la_aprobacion_es_por_institucion(client):
    _approve(client)
    pac = auth(client, "PACIFICO", "admin@pacifico.demo")
    assert client.get("/api/v1/ml/architecture", headers=pac).json()["status"] == "design"
    assert all(not m["published_here"] for m in client.get("/api/v1/ml/models", headers=pac).json())


def test_revision_humana_de_alertas(client):
    admin, _ = _approve(client)
    doc = auth(client, "ANDINO", "docente@andino.demo")
    py = _offering(client, doc, "PY-101")
    client.post("/api/v1/ml/predictions/run", json={"offering_id": py["id"]}, headers=doc)
    before = {k["key"]: k["value"] for k in client.get("/api/v1/dashboard/summary", headers=doc).json()["kpis"]}
    alert = next(r for r in client.get(f"/api/v1/ml/offerings/{py['id']}/risk", headers=doc).json() if r["risk_level"] == "alto")

    url = f"/api/v1/ml/predictions/{alert['prediction_id']}/review"
    assert client.patch(url, json={"status": "descartada"}, headers=doc).status_code == 422  # pide motivo
    r = client.patch(url, json={"status": "atendida", "note": "Se le escribió y respondió"}, headers=doc)
    assert r.status_code == 200 and r.json()["review_status"] == "atendida"
    after = {k["key"]: k["value"] for k in client.get("/api/v1/dashboard/summary", headers=doc).json()["kpis"]}
    assert after["risk_alerts"] == before["risk_alerts"] - 1
    logs = client.get("/api/v1/audit-logs?action=prediction.reviewed", headers=admin).json()["items"]
    assert logs[0]["details"]["status"] == "atendida"


def test_retirar_modelo_es_la_vuelta_atras(client):
    admin, model = _approve(client)
    ml = auth(client, "ANDINO", "ml@andino.demo")
    assert client.post("/api/v1/ml/predictions/run", json={}, headers=ml).status_code == 200
    url = f"/api/v1/ml/models/{model['id']}/retire"
    assert client.post(url, json={"reason": "x"}, headers=admin).status_code == 422  # motivo obligatorio
    assert client.post(url, json={"reason": "Prueba de rollback"}, headers=ml).status_code == 403  # solo quien aprueba
    r = client.post(url, json={"reason": "Prueba de rollback"}, headers=admin)
    assert r.status_code == 200 and r.json()["published_here"] is False
    assert client.post(url, json={"reason": "Prueba de rollback"}, headers=admin).status_code == 409
    # Sin modelo publicado no hay predicciones nuevas; el visualizador vuelve a "diseño".
    assert client.post("/api/v1/ml/predictions/run", json={}, headers=ml).json()["code"] == "no_model"
    assert client.get("/api/v1/ml/architecture", headers=ml).json()["status"] == "design"
    logs = client.get("/api/v1/audit-logs?action=model.retired", headers=admin).json()["items"]
    assert logs and logs[0]["details"]["reason"] == "Prueba de rollback"
    # Se puede volver a publicar la misma versión.
    assert client.post(f"/api/v1/ml/models/{model['id']}/approve", json={}, headers=admin).status_code == 200


def _valeria(client, doc):
    py = _offering(client, doc, "PY-101")
    roster = client.get(f"/api/v1/offerings/{py['id']}/enrollments", headers=doc).json()
    return py, next(r for r in roster if r["student_email"] == "estudiante@andino.demo")


def test_recorrido_real_de_una_prediccion(client):
    """D51: la traza usa las activaciones reales y su probabilidad coincide con la del modelo publicado."""
    doc = auth(client, "ANDINO", "docente@andino.demo")
    py, valeria = _valeria(client, doc)
    url = f"/api/v1/ml/enrollments/{valeria['enrollment_id']}/trace"
    r = client.get(url, headers=doc)
    assert r.status_code == 409 and r.json()["code"] == "no_model"  # sin aprobación no hay traza

    _approve(client)
    client.post("/api/v1/ml/predictions/run", json={"offering_id": py["id"]}, headers=doc)
    alert = next(a for a in client.get(f"/api/v1/ml/offerings/{py['id']}/risk", headers=doc).json()
                 if a["enrollment_id"] == valeria["enrollment_id"])
    t = client.get(url, headers=doc).json()
    assert abs(t["probability"] - alert["score"]) < 1e-3 and t["risk_level"] == alert["risk_level"] == "alto"
    assert [layer["id"] for layer in t["layers"]] == ["input", "projection", "temporal", "fusion", "heads"]
    added = sum(n.get("added", False) for n in t["layers"][0]["nodes"])
    assert added <= 1 and [len(layer["nodes"]) for layer in t["layers"]] == [8 + added, 6, 6, 5, 4]  # D61
    heads = t["layers"][-1]["nodes"]
    assert heads[2]["value"] == t["probability"] and all(h["value"] is None for i, h in enumerate(heads) if i != 2)
    ids = {layer["id"]: {n["index"] for n in layer["nodes"]} for layer in t["layers"]}
    assert t["edges"] and all(e["source"] in ids[e["source_layer"]] and e["target"] in ids[e["target_layer"]]
                              and 0 <= e["strength"] <= 1 for e in t["edges"])
    # Solo conexiones que existen en la red: la secuencia entra al bloque temporal, no a la rama tabular.
    pairs = {(e["source_layer"], e["target_layer"]) for e in t["edges"]}
    assert pairs == {("input", "projection"), ("input", "temporal"), ("projection", "fusion"),
                     ("temporal", "fusion"), ("fusion", "heads")}
    admin = auth(client, "ANDINO", "admin@andino.demo")
    audit = client.get("/api/v1/audit-logs?action=prediction.traced", headers=admin).json()
    assert any(e["resource_id"] == valeria["enrollment_id"] for e in audit["items"])


def test_quien_ve_el_recorrido(client):
    _approve(client)
    doc = auth(client, "ANDINO", "docente@andino.demo")
    _, valeria = _valeria(client, doc)
    url = f"/api/v1/ml/enrollments/{valeria['enrollment_id']}/trace"
    assert client.get(url, headers=auth(client, "ANDINO", "auditoria@andino.demo")).status_code == 200
    assert client.get(url, headers=auth(client, "ANDINO", "estudiante@andino.demo")).status_code == 403  # D22
    assert client.get(url, headers=auth(client, "ANDINO", "analista@andino.demo")).status_code == 403
    assert client.get(url, headers=auth(client, "ANDINO", "docente2@andino.demo")).status_code == 404
    assert client.get(url, headers=auth(client, "PACIFICO", "admin@pacifico.demo")).status_code == 404


def test_recorrido_del_grupo(client):
    """D52: la traza del grupo promedia a todas las matrículas activas y cuenta los niveles de riesgo."""
    _approve(client)
    doc = auth(client, "ANDINO", "docente@andino.demo")
    py, valeria = _valeria(client, doc)
    roster = client.get(f"/api/v1/offerings/{py['id']}/enrollments", headers=doc).json()
    active = [r for r in roster if r["status"] == "active"]
    client.post("/api/v1/ml/predictions/run", json={"offering_id": py["id"]}, headers=doc)
    risk = client.get(f"/api/v1/ml/offerings/{py['id']}/risk", headers=doc).json()

    g = client.get(f"/api/v1/ml/offerings/{py['id']}/trace", headers=doc).json()
    assert g["scope"] == "group" and g["enrollment_id"] is None and g["count"] == len(active)
    assert sum(g["levels"].values()) == len(active) and g["levels"]["alto"] >= 1 and g["factors"] == []
    mean = sum(r["score"] for r in risk) / len(risk)
    assert abs(g["probability"] - mean) < 1e-3  # la salida es el promedio real del grupo
    assert [len(layer["nodes"]) for layer in g["layers"]] == [8, 6, 6, 5, 4]

    one = client.get(f"/api/v1/ml/enrollments/{valeria['enrollment_id']}/trace", headers=doc).json()
    assert one["scope"] == "student" and one["count"] == 1 and sum(one["levels"].values()) == 1

    url = f"/api/v1/ml/offerings/{py['id']}/trace"
    assert client.get(url, headers=auth(client, "ANDINO", "estudiante@andino.demo")).status_code == 403
    assert client.get(url, headers=auth(client, "ANDINO", "docente2@andino.demo")).status_code == 404


def test_cada_variable_llega_a_la_salida(client):
    """D53: desde cada variable mostrada hay un camino de conexiones hasta la cabeza de riesgo."""
    _approve(client)
    doc = auth(client, "ANDINO", "docente@andino.demo")
    py, valeria = _valeria(client, doc)
    for url in (f"/api/v1/ml/enrollments/{valeria['enrollment_id']}/trace", f"/api/v1/ml/offerings/{py['id']}/trace"):
        t = client.get(url, headers=doc).json()
        out: dict = {}
        for e in t["edges"]:
            out.setdefault((e["source_layer"], e["source"]), []).append((e["target_layer"], e["target"]))
        for node in t["layers"][0]["nodes"]:
            frontier, seen = [("input", node["index"])], set()
            while frontier:
                cur = frontier.pop()
                seen.add(cur)
                frontier += [n for n in out.get(cur, []) if n not in seen]
            assert ("heads", 2) in seen, node["label"]


def _reaches_head(t: dict, index: int) -> bool:
    out: dict = {}
    for e in t["edges"]:
        out.setdefault((e["source_layer"], e["source"]), []).append((e["target_layer"], e["target"]))
    frontier, seen = [("input", index)], set()
    while frontier:
        cur = frontier.pop()
        seen.add(cur)
        frontier += [n for n in out.get(cur, []) if n not in seen]
    return ("heads", 2) in seen


def test_el_factor_principal_siempre_se_dibuja(client):
    """D61: el factor que más eleva el riesgo de cada estudiante está entre las entradas y llega a la salida."""
    from app.modules.ml.trace import SHORT_LABELS

    _approve(client)
    doc = auth(client, "ANDINO", "docente@andino.demo")
    checked = 0
    for offering in client.get("/api/v1/offerings", headers=doc).json():
        roster = client.get(f"/api/v1/offerings/{offering['id']}/enrollments", headers=doc).json()
        for row in (r for r in roster if r["status"] == "active"):
            t = client.get(f"/api/v1/ml/enrollments/{row['enrollment_id']}/trace", headers=doc).json()
            if not t["factors"]:
                continue
            feature = t["factors"][0]["feature"]
            inputs = t["layers"][0]["nodes"]
            node = next((n for n in inputs if (n["label"].startswith("Secuencia") if feature == "recent_weeks"
                                               else n["label"] == SHORT_LABELS[feature])), None)
            assert node is not None, (row["student_name"], feature)
            assert _reaches_head(t, node["index"]), (row["student_name"], feature)
            assert all(not n.get("added") or n is node for n in inputs)  # solo se agrega el factor principal
            checked += 1
    assert checked >= 1


def test_el_factor_principal_fuera_de_las_siete_se_agrega_con_su_camino():
    """D61: si el factor principal no está entre las 7 de mayor aporte, va como 8.ª entrada con su camino real."""
    from app.core.config import ROOT
    from app.modules.ml import trace
    from app.modules.ml.features import SEQ_WEEKS, TABULAR_FEATURES
    from app.modules.ml.inference import RiskModel

    model = RiskModel.load(ROOT / "ml/registry/riesgo-abandono/1.0.0/model.json")
    tab = [0.2, 0.3, 0.4, 0.1, 0.5, 0.0, 0.2, 0.3, 0.4, 0.9, 1.0, 0.0, 0.0][:len(TABULAR_FEATURES)]
    seq = [[0.2, 0.2, 0.1, 0.1]] * SEQ_WEEKS
    base = trace.build(model, [tab], [seq])
    shown = {n["index"] for n in base["layers"][0]["nodes"]}
    outside = next(f for f in trace.SHORT_LABELS if TABULAR_FEATURES.index(f) not in shown)

    t = trace.build(model, [tab], [seq], principal=outside)
    inputs = t["layers"][0]["nodes"]
    node = next(n for n in inputs if n["index"] == TABULAR_FEATURES.index(outside))
    assert node["added"] is True and len(inputs) == len(base["layers"][0]["nodes"]) + 1
    assert _reaches_head(t, node["index"])
    assert abs(t["probability"] - base["probability"]) < 1e-12  # agregar una entrada no cambia la predicción
    # Si ya estaba entre las 7, no se duplica ni se marca.
    inside = trace.TABULAR_FEATURES[min(i for i in shown if i < len(TABULAR_FEATURES))]
    same = trace.build(model, [tab], [seq], principal=inside)
    assert len(same["layers"][0]["nodes"]) == len(base["layers"][0]["nodes"])
    assert not any(n.get("added") for n in same["layers"][0]["nodes"])
    # La secuencia ya tiene su nodo: "recent_weeks" no agrega nada.
    assert len(trace.build(model, [tab], [seq], principal="recent_weeks")["layers"][0]["nodes"]) == len(shown)


# ---------- importación de datasets (§11.5) ----------

def _datasheet(columns: list[str] | None = None):
    rows = [
        ["train", [0.1, 0.2], [0.3, 0.4], 0],
        ["train", [0.5, 0.6], [0.7, 0.8], 1],
        ["val", [0.2, 0.3], [0.4, 0.5], 0],
        ["test", [0.8, 0.9], [0.1, 0.2], 1],
    ]
    sheet = {
        "name": "demo-import", "version": "v1-prueba", "course_code": "PY-101", "rows": len(rows),
        "sha256": hashlib.sha256(json.dumps(rows).encode("utf-8")).hexdigest(),
        "label": "target_dropout_risk = 1 si no hay eventos en 14 días",
        "population": "Matrículas con actividad previa", "demo": True,
        "feature_schema_version": 1,
        "tabular_features": columns or ["active_days_14d", "sessions_14d"],
        "sequence_features": ["active_days", "sessions"],
        "split": {"method": "temporal", "train": {"rows": 2, "positive_rate": 0.5},
                  "val": {"rows": 1, "positive_rate": 0.0}, "test": {"rows": 1, "positive_rate": 1.0}},
    }
    return sheet, rows


def test_importar_dataset_como_candidato_con_columnas_nuevas(client):
    analista = auth(client, "ANDINO", "analista@andino.demo")
    sheet, rows = _datasheet(["active_days_14d", "foros_respondidos"])
    schema = client.get("/api/v1/ml/datasets/schema", headers=analista)
    assert schema.status_code == 200 and "active_days_14d" in schema.json()["tabular_features"]

    r = client.post("/api/v1/ml/datasets/import", json={"datasheet": sheet, "rows": rows}, headers=analista)
    assert r.status_code == 200, r.text
    data = r.json()
    assert data["status"] == "candidate" and data["checksum_verified"] is True
    assert data["new_columns"] == ["foros_respondidos"] and data["schema_matches_current"] is False
    assert data["course_code"] == "PY-101" and data["sha256"] == sheet["sha256"]

    listing = client.get("/api/v1/ml/datasets/imports", headers=analista).json()
    assert [d["id"] for d in listing] == [data["id"]]
    assert [d["id"] for d in client.get("/api/v1/ml/datasets/imports?course_code=PY-101", headers=analista).json()] == [data["id"]]
    assert client.get("/api/v1/ml/datasets/imports?course_code=MAT-201", headers=analista).json() == []
    again = client.post("/api/v1/ml/datasets/import", json={"datasheet": sheet, "rows": rows}, headers=analista)
    assert again.status_code == 200 and again.json()["reused"] is True
    assert len(client.get("/api/v1/ml/datasets/imports", headers=analista).json()) == 1

    # La importación no publica modelo ni cambia la arquitectura vigente.
    assert client.get("/api/v1/ml/models", headers=analista).json()[0]["published_here"] is False
    assert client.get("/api/v1/ml/architecture", headers=analista).json()["status"] == "design"


def test_importacion_valida_huella_y_aislamiento(client):
    analista = auth(client, "ANDINO", "analista@andino.demo")
    sheet, rows = _datasheet()
    bad = dict(sheet, sha256="0" * 64)
    r = client.post("/api/v1/ml/datasets/import", json={"datasheet": bad, "rows": rows}, headers=analista)
    assert r.status_code == 422 and r.json()["details"][0]["field"] == "sha256"

    assert client.post("/api/v1/ml/datasets/import", json={"datasheet": sheet, "rows": rows},
                       headers=auth(client, "ANDINO", "docente@andino.demo")).status_code == 403
    client.post("/api/v1/ml/datasets/import", json={"datasheet": sheet, "rows": rows}, headers=analista)
    other = auth(client, "PACIFICO", "admin@pacifico.demo")
    assert client.get("/api/v1/ml/datasets/imports", headers=other).json() == []


# ---------- entrenamiento versionado desde la web (§9.1, §11.5) ----------

def test_catalogo_y_entrenamiento_versionado(client):
    ml = auth(client, "ANDINO", "ml@andino.demo")
    catalog = client.get("/api/v1/ml/datasets/catalog", headers=ml).json()
    assert len(catalog) == 6
    assert [c["version"] for c in catalog] == [f"v{i}-seed{2025 + i}" for i in range(1, 7)]
    assert all(c["demo"] and len(c["sha256"]) == 64 and c["rows"] > 0 for c in catalog)

    r = client.post("/api/v1/ml/training-runs", json={
        "source": "catalog", "version": catalog[0]["version"], "note": "Baseline v1",
    }, headers=ml)
    assert r.status_code == 201, r.text
    run = r.json()
    assert run["source"] == "catalog" and run["metrics"]["roc_auc"] > 0.5
    assert run["metrics"]["brier"] < 0.5

    models = client.get("/api/v1/ml/models", headers=ml).json()
    assert run["model_id"] == next(m for m in models if m["version"] == run["model_version"])["id"]
    trained = next(m for m in models if m["version"] == run["model_version"])
    assert trained["kind"] == "logistic" and trained["published_here"] is False
    assert client.get("/api/v1/ml/architecture", headers=ml).json()["status"] == "design"
    assert len(client.get("/api/v1/ml/training-runs", headers=ml).json()) == 1

    admin = auth(client, "ANDINO", "admin@andino.demo")
    logs = client.get("/api/v1/audit-logs?action=model.trained", headers=admin).json()["items"]
    assert logs and logs[0]["details"]["version"] == run["model_version"]
    assert "requiere aprobación" in logs[0]["details"]["note"]

    assert client.post(f"/api/v1/ml/models/{trained['id']}/approve", json={}, headers=admin).status_code == 200
    arch = client.get("/api/v1/ml/architecture", headers=ml).json()
    assert arch["status"] == "published" and arch["version"] == run["model_version"]
    assert 0 <= arch["metrics"]["threshold"] <= 1  # umbral en probabilidad, nunca un logit negativo
    assert arch["dataset"] == f"{catalog[0]['version']} (sintético DEMO)"
    # El baseline logístico tiene su propia topología: no se dibuja la red GRU de §9.1.
    assert [layer["id"] for layer in arch["layers"]] == ["input", "output"]
    assert arch["output_labels"] == ["Riesgo de abandono"]
    assert "Sin capas ocultas" in arch["summary"]
    assert client.get("/api/v1/ml/training-runs", headers=ml).json()[0]["status"] == "approved"

    # Segundo tipo de red: la GRU completa, con la misma topología de 5 capas de §9.1.
    gru = client.post("/api/v1/ml/training-runs", json={
        "source": "catalog", "version": catalog[1]["version"], "kind": "multitask_gru",
    }, headers=ml)
    assert gru.status_code == 201, gru.text
    gru_model = next(m for m in client.get("/api/v1/ml/models", headers=ml).json()
                     if m["version"] == gru.json()["model_version"])
    assert gru_model["kind"] == "multitask_gru"
    assert client.post(f"/api/v1/ml/models/{gru_model['id']}/approve", json={}, headers=admin).status_code == 200
    full = client.get("/api/v1/ml/architecture", headers=ml).json()
    assert [layer["id"] for layer in full["layers"]] == [
        "input", "projection", "temporal", "fusion", "heads"]
    assert full["output_labels"][2] == "Riesgo de abandono"


def _training_datasheet():
    rows = []
    for split, n in (("train", 30), ("val", 10), ("test", 10)):
        for i in range(n):
            rows.append([split, [(i % 10) / 10] * 13,
                         [[((i + w) % 10) / 10 for _ in range(4)] for w in range(6)],
                         1 if i % 5 == 0 else 0])
    sheet = {
        "name": "demo-entrenable", "version": "v1-clase", "course_code": "PY-101", "rows": len(rows),
        "sha256": hashlib.sha256(json.dumps(rows).encode("utf-8")).hexdigest(),
        "label": "target_dropout_risk = 1 si no hay eventos en 14 días", "population": "Matrículas con actividad",
        "demo": True, "feature_schema_version": 1,
        "tabular_features": ["active_days_14d", "sessions_14d", "completion_ratio", "pace_gap",
                             "assessment_mean", "assessment_trend", "late_submissions_30d", "missed_assessments",
                             "content_engagement", "days_since_last_activity", "level_basico", "level_intermedio",
                             "level_avanzado"],
        "sequence_features": ["active_days", "sessions", "completions", "hours"],
        "split": {"method": "temporal", "train": {"rows": 30, "positive_rate": 0.2},
                  "val": {"rows": 10, "positive_rate": 0.2}, "test": {"rows": 10, "positive_rate": 0.2}},
    }
    return sheet, rows


def test_entrenamiento_con_dataset_importado_verificado(client):
    analista = auth(client, "ANDINO", "analista@andino.demo")
    sheet, rows = _training_datasheet()
    item = client.post("/api/v1/ml/datasets/import", json={"datasheet": sheet, "rows": rows}, headers=analista).json()
    assert item["checksum_verified"] is True

    sin_filas = dict(sheet, version="v-sin-filas", sha256="0" * 64)
    bad = client.post("/api/v1/ml/datasets/import", json={"datasheet": sin_filas}, headers=analista)
    assert bad.status_code == 200
    r = client.post("/api/v1/ml/training-runs", json={
        "source": "imported", "imported_id": bad.json()["id"],
    }, headers=analista)
    assert r.status_code == 422 and "filas verificadas" in r.json()["message"]

    trained = client.post("/api/v1/ml/training-runs", json={
        "source": "imported", "imported_id": item["id"], "note": "Datos del curso",
    }, headers=analista)
    assert trained.status_code == 201, trained.text
    assert trained.json()["source"] == "imported" and trained.json()["dataset_version"] == sheet["version"]
    assert 0 <= trained.json()["metrics"]["roc_auc"] <= 1
    # La importación sigue siendo candidata: entrenar no publica.
    assert client.get("/api/v1/ml/models", headers=analista).json()[0]["published_here"] is False


# ---------- plantillas por nivel y política visible del curso (§9.8, §11.5) ----------

def test_catalogo_de_plantillas_por_nivel(client):
    doc = auth(client, "ANDINO", "docente@andino.demo")
    templates = client.get("/api/v1/ml/dataset-templates", headers=doc).json()
    assert {t["level"] for t in templates} == {"basico", "intermedio", "avanzado"}
    assert all(t["is_platform"] and t["status"] == "active" and t["groups"] for t in templates)
    avanzado = next(t for t in templates if t["level"] == "avanzado")
    assert {g["key"] for g in avanzado["groups"]} == {"asistencia", "examenes", "avance", "secuencia"}
    # El docente elige plantillas, pero no las administra.
    assert client.post("/api/v1/ml/dataset-templates", json={"sheet": avanzado["sheet"]}, headers=doc).status_code == 403

    admin = auth(client, "ANDINO", "admin@andino.demo")
    sheet = dict(avanzado["sheet"])
    sheet["groups"] = [{**g, "weight": 1.8} if g["key"] == "examenes" else g for g in avanzado["groups"]]
    r = client.post("/api/v1/ml/dataset-templates", json={
        "source_id": avanzado["id"], "code": "PY-EXAMENES", "version": "v2", "sheet": sheet,
        "note": "Adaptada para PY-101",
    }, headers=admin)
    assert r.status_code == 201, r.text
    custom = r.json()
    assert custom["is_platform"] is False and custom["checksum"] != avanzado["checksum"]
    assert next(g for g in custom["groups"] if g["key"] == "examenes")["weight"] == 1.8

    exported = client.get(f"/api/v1/ml/dataset-templates/{custom['id']}/export", headers=doc)
    assert exported.status_code == 200 and "attachment" in exported.headers["content-disposition"]
    assert json.loads(exported.text)["groups"] == custom["groups"]

    other = auth(client, "PACIFICO", "admin@pacifico.demo")
    assert custom["id"] not in [t["id"] for t in client.get("/api/v1/ml/dataset-templates", headers=other).json()]
    assert client.get(f"/api/v1/ml/dataset-templates/{custom['id']}/export", headers=other).status_code == 404

    retired = client.post(f"/api/v1/ml/dataset-templates/{custom['id']}/retire", json={}, headers=admin)
    assert retired.status_code == 200 and retired.json()["status"] == "retired"
    assert custom["id"] in [t["id"] for t in client.get("/api/v1/ml/dataset-templates", headers=admin).json()]


def test_politica_del_curso_es_visible_y_no_cambia_la_prediccion(client):
    _approve(client)
    doc = auth(client, "ANDINO", "docente@andino.demo")
    py = _offering(client, doc, "PY-101")
    url = f"/api/v1/ml/offerings/{py['id']}/policy"
    default = client.get(url, headers=doc).json()
    assert default["is_default"] is True and len(default["selected_groups"]) >= 2

    templates = client.get("/api/v1/ml/dataset-templates", headers=doc).json()
    avanzado = next(t for t in templates if t["level"] == "avanzado")
    client.post("/api/v1/ml/predictions/run", json={"offering_id": py["id"]}, headers=doc)
    first = next(r for r in client.get(f"/api/v1/ml/offerings/{py['id']}/risk", headers=doc).json()
                 if r["factors"])["factors"][0]["feature"]
    group = next(g for g in avanzado["groups"] if first in g["features"])
    key, label = group["key"], group["label"]
    body = {"template_id": avanzado["id"], "level": "avanzado", "selected_groups": [key],
            "weights": {key: 1.8}, "note": "Prioridad visible para esta clase"}
    bad = client.put(url, json={**body, "selected_groups": []}, headers=doc)
    assert bad.status_code == 422 and bad.json()["details"][0]["field"] == "selected_groups"
    r = client.put(url, json=body, headers=doc)
    assert r.status_code == 200, r.text
    policy = r.json()
    assert policy["is_default"] is False and policy["weights"] == {key: 1.8}
    assert client.get(url, headers=doc).json()["selected_groups"] == [key]

    client.post("/api/v1/ml/predictions/run", json={"offering_id": py["id"]}, headers=doc)
    risk = client.get(f"/api/v1/ml/offerings/{py['id']}/risk", headers=doc).json()
    chosen = [f for r_ in risk for f in r_["factors"] if f["group"] == label]
    assert risk and chosen and all(f["course_weight"] == 1.8 for f in chosen)
    _, valeria = _valeria(client, doc)
    t = client.get(f"/api/v1/ml/enrollments/{valeria['enrollment_id']}/trace", headers=doc).json()
    assert t["policy"]["weights"] == {key: 1.8}
    assert all(f["impact"] <= f["course_priority"] for f in t["factors"])
    alert = next(a for a in risk if a["enrollment_id"] == valeria["enrollment_id"])
    assert abs(t["probability"] - alert["score"]) < 1e-3  # la política no altera la probabilidad

    admin = auth(client, "ANDINO", "admin@andino.demo")
    logs = client.get("/api/v1/audit-logs?action=course.policy_configured", headers=admin).json()["items"]
    assert logs and logs[0]["details"]["weights"] == {key: 1.8}
    reset = client.delete(url, headers=doc)
    assert reset.status_code == 200 and reset.json()["is_default"] is True
    assert client.get(url, headers=doc).json()["weights"] != {key: 1.8}
    doc2 = auth(client, "ANDINO", "docente2@andino.demo")
    assert client.put(url, json=body, headers=doc2).status_code == 404


def test_tamano_de_la_red_configurable_con_valor_recomendado(client):
    """D64: el ML Engineer elige las neuronas de cada capa; sin elegir, se usa el tamaño recomendado (12/16)."""
    ml = auth(client, "ANDINO", "ml@andino.demo")
    admin = auth(client, "ANDINO", "admin@andino.demo")
    opts = client.get("/api/v1/ml/training-options", headers=ml).json()
    assert (opts["hidden"], opts["fusion"], opts["min_units"], opts["max_units"]) == (12, 16, 2, 64)
    assert "Recomendado" in opts["reason"]
    catalog = client.get("/api/v1/ml/datasets/catalog", headers=ml).json()

    # Sin indicar tamaño: la red usa el recomendado y la model card lo deja escrito.
    rec = client.post("/api/v1/ml/training-runs", json={
        "source": "catalog", "version": catalog[0]["version"], "kind": "multitask_gru"}, headers=ml)
    assert rec.status_code == 201, rec.text
    models = client.get("/api/v1/ml/models", headers=ml).json()
    rec_model = next(m for m in models if m["version"] == rec.json()["model_version"])
    arch_card = rec_model["card"]["architecture"]
    assert (arch_card["tab"], arch_card["gru"], arch_card["fusion"], arch_card["recommended"]) == (12, 12, 16, True)
    assert rec.json()["metrics"]["roc_auc"] > 0.7 and rec.json()["metrics"]["brier"] < 0.2

    # Tamaño experimental: se entrena, se marca como no recomendado y la vista de capas muestra el tamaño REAL.
    exp = client.post("/api/v1/ml/training-runs", json={
        "source": "catalog", "version": catalog[1]["version"], "kind": "multitask_gru",
        "hidden": 4, "fusion": 3}, headers=ml)
    assert exp.status_code == 201, exp.text
    exp_model = next(m for m in client.get("/api/v1/ml/models", headers=ml).json()
                     if m["version"] == exp.json()["model_version"])
    assert exp_model["card"]["architecture"]["recommended"] is False
    assert any("experimental" in x for x in exp_model["card"]["limitations"])
    logs = client.get("/api/v1/audit-logs?action=model.trained", headers=admin).json()["items"]
    assert logs[0]["details"]["architecture"]["fusion"] == 3

    assert client.post(f"/api/v1/ml/models/{exp_model['id']}/approve", json={}, headers=admin).status_code == 200
    layers = {layer["id"]: layer for layer in client.get("/api/v1/ml/architecture", headers=ml).json()["layers"]}
    assert (layers["projection"]["units"], layers["temporal"]["units"], layers["fusion"]["units"]) == ("4", "4", "3")
    assert layers["fusion"]["display_nodes"] == 3  # nunca se dibujan más neuronas de las que existen
    # La versión recomendada, inspeccionada como candidata, muestra 12/12/16.
    cand = client.get(f"/api/v1/ml/architecture?model_id={rec_model['id']}", headers=ml).json()
    assert [layer["units"] for layer in cand["layers"]][1:4] == ["12", "12", "16"]

    # La red pequeña sigue prediciendo y su recorrido es coherente con su tamaño.
    doc = auth(client, "ANDINO", "docente@andino.demo")
    py, valeria = _valeria(client, doc)
    assert client.post("/api/v1/ml/predictions/run", json={"offering_id": py["id"]}, headers=doc).status_code == 200
    t = client.get(f"/api/v1/ml/enrollments/{valeria['enrollment_id']}/trace", headers=doc).json()
    assert [len(layer["nodes"]) for layer in t["layers"]][1:4] == [4, 4, 3] and 0 <= t["probability"] <= 1

    # Límites y coherencia: fuera de rango o neuronas para la logística se rechazan.
    for body in ({"kind": "multitask_gru", "hidden": 1}, {"kind": "multitask_gru", "fusion": 65},
                 {"kind": "logistic", "hidden": 8}):
        r = client.post("/api/v1/ml/training-runs", json={"source": "catalog", **body}, headers=ml)
        assert r.status_code == 422, (body, r.text)


def test_calibracion_platt_converge():
    """_platt minimiza la log-loss: con logits ya calibrados devuelve a≈1, b≈0 (antes divergía a ~17, ~17)."""
    import numpy as np

    from app.modules.ml.training import _platt
    rng = np.random.default_rng(0)
    for shift in (0.0, -1.0, -2.0, 2.0):
        z = rng.normal(shift, 2, 5000)
        y = (rng.random(5000) < 1 / (1 + np.exp(-z))).astype(float)
        a, b = _platt(z, y)
        assert abs(a - 1) < 0.15 and abs(b) < 0.15, (shift, a, b)
        a3, b3 = _platt(3 * z, y)  # logits demasiado seguros: la calibración los encoge (a≈1/3)
        assert abs(a3 - a / 3) < 0.03 and abs(b3 - b) < 0.05, (shift, a3, b3)


def test_retropropagacion_de_la_gru_coincide_con_el_gradiente_numerico():
    """Chequeo de gradiente de la red NumPy (incluye la compuerta r de la GRU) para varios tamaños."""
    import numpy as np

    from app.modules.ml import gru_train as G
    for hidden, fusion in ((3, 5), (12, 16)):
        rng = np.random.default_rng(hidden)
        w = G._init(rng, hidden, fusion)
        x, s = rng.random((5, 13)), rng.random((5, 6, 4))
        y = (rng.random(5) < 0.5).astype(float)

        def loss(params):
            z = G._forward(params, x, s)["logits"]
            return float(np.mean(np.logaddexp(0, z) - y * z))

        grads = G._backward(w, G._forward(w, x, s), y, len(y))
        for key in w:
            for _ in range(6):
                idx = tuple(int(rng.integers(0, d)) for d in w[key].shape)
                old = w[key][idx]
                w[key][idx] = old + 1e-5
                up = loss(w)
                w[key][idx] = old - 1e-5
                down = loss(w)
                w[key][idx] = old
                numeric = (up - down) / 2e-5
                assert abs(numeric - grads[key][idx]) <= 1e-6 + 1e-4 * abs(numeric), (key, idx)


# --- D65: el riesgo de una matrícula se mide desde que la persona se matriculó ---------------------------------

def _curso_empezado(client, level="basico", started_days_ago=60, ends_in_days=30):
    """Curso publicado cuya oferta empezó hace `started_days_ago` días, con estudiante@andino.demo matriculada HOY."""
    from datetime import UTC, datetime, timedelta

    admin = auth(client, "ANDINO", "admin@andino.demo")
    body = {"code": f"NEW-{level[:3]}", "title": "Curso con matrícula tardía", "level": level,
            "units": [{"title": "Unidad 1", "activities": [{"title": "Lectura", "kind": "video"},
                                                           {"title": "Práctica", "kind": "video"}]}]}
    course = client.post("/api/v1/courses", json=body, headers=admin).json()
    client.patch(f"/api/v1/courses/{course['id']}", json={"status": "published"}, headers=admin)
    users = client.get("/api/v1/users?page_size=100", headers=admin).json()["items"]
    docente = next(u for u in users if u["email"] == "docente2@andino.demo")
    estudiante = next(u for u in users if u["email"] == "estudiante@andino.demo")
    now = datetime.now(UTC)
    offering = client.post("/api/v1/offerings", headers=admin, json={
        "course_id": course["id"], "instructor_id": docente["id"], "period": "2026-II", "cohort": "Grupo T",
        "starts_on": (now - timedelta(days=started_days_ago)).isoformat(),
        "ends_on": (now + timedelta(days=ends_in_days)).isoformat()}).json()
    r = client.post(f"/api/v1/offerings/{offering['id']}/enrollments", json={"student_ids": [estudiante["id"]]},
                    headers=admin)
    assert r.json() == {"created": 1, "skipped": 0}
    return admin, offering, estudiante


def _enrollment(db, offering_id, student_id):
    import uuid

    from sqlalchemy import select

    from app.modules.academic.models import Enrollment
    return db.scalar(select(Enrollment).where(Enrollment.offering_id == uuid.UUID(offering_id),
                                              Enrollment.student_id == uuid.UUID(student_id)))


def test_matricula_de_hoy_en_curso_empezado_no_sale_en_riesgo_alto(client):
    """Curso iniciado hace 60 días, matrícula de hoy sin eventos: riesgo como el de un día 1, no ~80 % (D65)."""
    from datetime import timedelta

    from sqlalchemy import select

    from app.core.database import SessionLocal
    from app.modules.ml import service
    from app.modules.ml.models import ModelVersion

    _admin, offering, estudiante = _curso_empezado(client)
    _approve(client)
    ml = auth(client, "ANDINO", "ml@andino.demo")
    assert client.post("/api/v1/ml/predictions/run", json={}, headers=ml).status_code == 200
    doc2 = auth(client, "ANDINO", "docente2@andino.demo")
    risk = client.get(f"/api/v1/ml/offerings/{offering['id']}/risk", headers=doc2).json()
    row = next(r for r in risk if r["student_id"] == estudiante["id"])
    # Medido el 03/12/2026 con v1.0.0, nivel básico: 13,9 % (antes de D65, 78,2 %). Ver docs/diseno/riesgo-matricula-nueva.md.
    assert row["score"] < 0.30 and row["risk_level"] != "alto", row

    with SessionLocal() as db:
        enrollment = _enrollment(db, offering["id"], estudiante["id"])
        model = service.load_model(db.scalar(select(ModelVersion).where(ModelVersion.version == "1.0.0")))
        now = service.datetime.now(service.UTC)
        tab, seq = service.features_for(db, enrollment, now)
        assert tab[9] < 0.01 and tab[3] < 0.01  # sin días de inactividad ni atraso acumulados antes de llegar
        # Antes de D65 (medido desde el inicio del curso) la misma persona salía en riesgo alto.
        enrollment.enrolled_at = enrollment.offering.starts_on - timedelta(days=3)
        old_tab, old_seq = service.features_for(db, enrollment, now)
        assert old_tab[9] == 1.0 and float(model.predict(old_tab, old_seq)[0]) > 0.6
        db.rollback()


def test_evaluacion_vencida_antes_de_la_matricula_no_cuenta(client):
    from datetime import timedelta

    from app.core.database import SessionLocal
    from app.modules.academic.models import Assessment
    from app.modules.ml import service

    _admin, offering, estudiante = _curso_empezado(client)
    with SessionLocal() as db:
        enrollment = _enrollment(db, offering["id"], estudiante["id"])
        now = service.datetime.now(service.UTC)
        enrollment.enrolled_at = now - timedelta(days=10)
        db.add(Assessment(organization_id=enrollment.organization_id, offering_id=enrollment.offering_id,
                          title="Práctica 1", kind="practica", due_at=now - timedelta(days=30)))
        db.flush()
        tab, _ = service.features_for(db, enrollment, now)
        assert tab[7] == 0.0  # «Evaluaciones sin entregar»: venció antes de que llegara
        # La misma evaluación sí cuenta para quien ya estaba matriculado cuando venció.
        enrollment.enrolled_at = now - timedelta(days=45)
        tab, _ = service.features_for(db, enrollment, now)
        assert tab[7] == 1.0
        db.rollback()


def test_matriculas_previas_al_inicio_mantienen_sus_variables(client, monkeypatch):
    """Caso DEMO (matrícula antes del inicio): `compute` recibe exactamente lo mismo que antes de D65."""
    from sqlalchemy import func, select

    from app.core.database import SessionLocal
    from app.modules.academic.models import Assessment, Enrollment
    from app.modules.ml import service

    seen = []
    real = service.compute
    monkeypatch.setattr(service, "compute", lambda ctx, ev, asm, t: seen.append((ctx, asm)) or real(ctx, ev, asm, t))
    with SessionLocal() as db:
        enrollments = list(db.scalars(select(Enrollment)))
        assert enrollments and all(e.enrolled_at <= e.offering.starts_on for e in enrollments)
        now = service.datetime.now(service.UTC)
        for e in enrollments:
            seen.clear()
            service.features_for(db, e, now)
            ctx, assessments = seen[0]
            total = db.scalar(select(func.count()).select_from(Assessment).where(Assessment.offering_id == e.offering_id))
            assert ctx.starts_on == e.offering.starts_on and len(assessments) == total
