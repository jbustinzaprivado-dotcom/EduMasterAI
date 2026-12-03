import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { ArrowLeft, ArrowRight, Check, Database, FileUp, Play, ShieldCheck } from "lucide-react";
import { useState, type ChangeEvent } from "react";
import { Link } from "react-router";
import { Badge, Button, ErrorState, Panel, Skeleton, cx } from "../../components/ui";
import { ApiError, api } from "../../lib/api";
import { useAuth } from "../../lib/auth";
import { formatDateTime, versionLabel } from "../../lib/format";

interface DatasetSchema {
  feature_schema_version: number;
  tabular_features: string[];
  sequence_features: string[];
  sequence_weeks: number;
  published_dataset: string | null;
}
interface DatasetImportOut {
  id: string;
  name: string;
  version: string;
  course_code: string | null;
  rows: number;
  sha256: string;
  status: string;
  checksum_verified: boolean;
  new_columns: string[];
  imported_at: string;
  note: string | null;
  reused: boolean;
  has_rows: boolean;
}
interface CatalogItem {
  version: string;
  seed: number;
  rows: number;
  sha256: string;
  demo: boolean;
  note: string;
  feature_schema_version: number;
}
interface ModelOut {
  id: string;
  version: string;
  published_here: boolean;
  card: { selection: { chosen: string }; results: Record<string, { test: { roc_auc: number } }> };
}
interface TrainingRunOut {
  id: string;
  model_id: string | null;
  dataset_version: string;
  source: "catalog" | "imported";
  status: string;
  metrics: { roc_auc: number; pr_auc: number; brier: number; f1: number };
  model_version: string | null;
  created_at: string;
  note: string | null;
}

type Source = "catalog" | "imported";
const STEPS = ["Origen", "Validar", "Entrenar", "Aprobar"] as const;

/** Tamaño recomendado de la red y límites para experimentar (D64). */
interface TrainingOptions { hidden: number; fusion: number; min_units: number; max_units: number; reason: string }
const errText = (e: unknown) => (e instanceof ApiError ? e.message : "No se pudo completar la acción.");

/** Asistente de cuatro pasos: §11.5 analiza, §9.1 entrena, §9.6 aprueba. Nada se publica automáticamente. */
export function DataWorkbenchPanel() {
  const { can } = useAuth();
  const qc = useQueryClient();
  const mayEdit = can("dataset.import");
  const [step, setStep] = useState(1);
  const [source, setSource] = useState<Source | null>(null);
  const [kind, setKind] = useState<"logistic" | "multitask_gru">("multitask_gru");
  const [selectedVersion, setSelectedVersion] = useState("");
  const [selectedImport, setSelectedImport] = useState("");
  const [sheetText, setSheetText] = useState("");
  const [rowsText, setRowsText] = useState("");
  const [note, setNote] = useState("");
  const [confirming, setConfirming] = useState(false);
  const [showAllRuns, setShowAllRuns] = useState(false);
  const [localError, setLocalError] = useState<string | null>(null);
  // Neuronas elegidas por el usuario; null = usar el tamaño recomendado que informa la API.
  const [size, setSize] = useState<{ hidden: string; fusion: string } | null>(null);

  const schema = useQuery({ queryKey: ["ml", "dataset-schema"], queryFn: () => api<DatasetSchema>("/ml/datasets/schema") });
  const catalog = useQuery({ queryKey: ["ml", "dataset-catalog"], queryFn: () => api<CatalogItem[]>("/ml/datasets/catalog") });
  const imports = useQuery({ queryKey: ["ml", "dataset-imports"], queryFn: () => api<DatasetImportOut[]>("/ml/datasets/imports") });
  const runs = useQuery({ queryKey: ["ml", "training-runs"], queryFn: () => api<TrainingRunOut[]>("/ml/training-runs") });
  const models = useQuery({ queryKey: ["ml", "models"], queryFn: () => api<ModelOut[]>("/ml/models") });
  const options = useQuery({ queryKey: ["ml", "training-options"], queryFn: () => api<TrainingOptions>("/ml/training-options") });

  const importSheet = useMutation({
    mutationFn: () => {
      const datasheet: unknown = JSON.parse(sheetText);
      if (!datasheet || typeof datasheet !== "object" || Array.isArray(datasheet)) {
        throw new Error("La ficha debe ser un objeto JSON.");
      }
      const rows: unknown = rowsText.trim() ? JSON.parse(rowsText) : undefined;
      if (rows !== undefined && !Array.isArray(rows)) throw new Error("Las filas deben ser una lista JSON.");
      return api<DatasetImportOut>("/ml/datasets/import", {
        method: "POST",
        body: JSON.stringify({ datasheet, rows, note: note.trim() || undefined }),
      });
    },
    onSuccess: (item) => {
      setLocalError(null);
      setSelectedImport(item.id);
      qc.invalidateQueries({ queryKey: ["ml", "dataset-imports"] });
    },
  });

  const train = useMutation({
    mutationFn: (body: { source: Source; kind: "logistic" | "multitask_gru"; version?: string; imported_id?: string; note?: string;
      hidden?: number; fusion?: number }) =>
      api<TrainingRunOut>("/ml/training-runs", { method: "POST", body: JSON.stringify(body) }),
    onSuccess: () => {
      setLocalError(null);
      qc.invalidateQueries({ queryKey: ["ml", "training-runs"] });
      qc.invalidateQueries({ queryKey: ["ml", "models"] });
    },
  });

  const approve = useMutation({
    mutationFn: () => {
      const id = train.data?.model_id;
      if (!id) throw new Error("El candidato todavía no tiene una versión registrada.");
      return api<ModelOut>(`/ml/models/${id}/approve`, {
        method: "POST",
        body: JSON.stringify({ note: "Aprobado desde el asistente tras revisar métricas y dataset" }),
      });
    },
    onSuccess: () => {
      setConfirming(false);
      qc.invalidateQueries({ queryKey: ["ml", "models"] });
      qc.invalidateQueries({ queryKey: ["ml", "training-runs"] });
      qc.invalidateQueries({ queryKey: ["ml", "architecture"] });
    },
  });

  const readFile = async (event: ChangeEvent<HTMLInputElement>, kind: "sheet" | "rows") => {
    const file = event.target.files?.[0];
    if (!file) return;
    try {
      const parsed: unknown = JSON.parse(await file.text());
      if (kind === "sheet") {
        if (!parsed || typeof parsed !== "object" || Array.isArray(parsed)) throw new Error();
        const obj = parsed as Record<string, unknown>;
        const nested = obj.datasheet;
        if (nested && typeof nested === "object" && !Array.isArray(nested)) {
          setSheetText(JSON.stringify(nested, null, 2));
          if (Array.isArray(obj.rows)) setRowsText(JSON.stringify(obj.rows, null, 2));
        } else setSheetText(JSON.stringify(parsed, null, 2));
      } else {
        if (!Array.isArray(parsed)) throw new Error();
        setRowsText(JSON.stringify(parsed, null, 2));
      }
      setLocalError(null);
    } catch {
      setLocalError(kind === "sheet" ? "El archivo de ficha debe ser un objeto JSON." : "El archivo de filas debe ser una lista JSON.");
    }
    event.target.value = "";
  };

  const chosenImport = imports.data?.find((d) => d.id === selectedImport);
  const chosenCatalog = catalog.data?.find((c) => c.version === selectedVersion);
  const datasetLabel = source === "catalog" ? selectedVersion : (chosenImport ? `${chosenImport.name} · ${chosenImport.version}` : "");
  const canContinue = source === "catalog" ? !!selectedVersion : !!chosenImport?.has_rows;
  const activeModel = models.data?.find((m) => m.published_here);
  const activeAuc = activeModel
    ? activeModel.card.results[activeModel.card.selection.chosen]?.test.roc_auc
    : null;
  const error = importSheet.error ?? train.error ?? approve.error;
  const errorDetails = error instanceof ApiError ? error.body.details : null;

  const go = (next: number) => { setLocalError(null); setStep(next); };
  const opts = options.data;
  const hiddenText = size?.hidden ?? (opts ? String(opts.hidden) : "");
  const fusionText = size?.fusion ?? (opts ? String(opts.fusion) : "");
  const hiddenN = Number(hiddenText);
  const fusionN = Number(fusionText);
  const inRange = (n: number) => !!opts && Number.isInteger(n) && n >= opts.min_units && n <= opts.max_units;
  const sizeValid = kind !== "multitask_gru" || (inRange(hiddenN) && inRange(fusionN));
  const isRecommended = !!opts && hiddenN === opts.hidden && fusionN === opts.fusion;
  const editSize = (field: "hidden" | "fusion", value: string) =>
    setSize({ hidden: hiddenText, fusion: fusionText, [field]: value });
  const gruSize = kind === "multitask_gru" && opts ? { hidden: hiddenN, fusion: fusionN } : {};
  const startTraining = () => {
    setLocalError(null);
    if (!sizeValid) {
      setLocalError(`Las neuronas deben ser enteros entre ${opts?.min_units} y ${opts?.max_units}.`);
      return;
    }
    if (source === "catalog" && selectedVersion) {
      train.mutate({ source: "catalog", kind, version: selectedVersion, note: "Entrenamiento desde catálogo DEMO", ...gruSize });
    } else if (source === "imported" && selectedImport) {
      train.mutate({ source: "imported", kind, imported_id: selectedImport, note: "Entrenamiento con datos verificados", ...gruSize });
    }
  };

  return (
    <div data-testid="data-workbench" className="flex flex-col gap-4">
      <Panel title="Datasets y entrenamiento versionado"
        subtitle="Asistente en 4 pasos · valida, entrena una versión candidata y deja la aprobación a un humano">
        <ol className="mb-5 flex flex-wrap items-center gap-1.5">
          {STEPS.map((label, i) => {
            const n = i + 1;
            const active = step === n;
            const done = step > n;
            return (
              <li key={label} className="flex items-center gap-1.5">
                <button type="button" disabled={n >= step && !active} onClick={() => done && go(n)}
                  aria-current={active ? "step" : undefined}
                  className={cx("flex items-center gap-1.5 rounded-full border px-2.5 py-1 text-[11px]",
                    active ? "border-cyan/60 bg-cyan/10 text-cyan" : done ? "border-teal/40 text-teal" : "border-line text-muted")}>
                  <span className={cx("grid size-4 place-items-center rounded-full text-[9px]",
                    active ? "bg-cyan text-on-primary" : done ? "bg-teal text-on-primary" : "bg-surface-2")}>
                    {done ? <Check className="size-2.5" /> : n}
                  </span>
                  {label}
                </button>
                {n < STEPS.length && <ArrowRight className="size-3 text-muted/50" />}
              </li>
            );
          })}
        </ol>

        {/* PASO 1: ORIGEN */}
        {step === 1 && (
          <div data-testid="wizard-step-1">
            <p className="mb-3 text-xs text-muted">¿De dónde sale el dataset para esta versión?</p>
            <div className="grid gap-3 sm:grid-cols-2">
              <button type="button" data-testid="source-catalog" onClick={() => { setSource("catalog"); setSelectedVersion(""); go(2); }}
                className={cx("rounded-xl border p-4 text-left transition-colors hover:border-cyan/60",
                  source === "catalog" ? "border-cyan/60 bg-cyan/5" : "border-line")}>
                <Database className="mb-2 size-5 text-cyan" />
                <p className="text-sm font-medium">Catálogo DEMO</p>
                <p className="mt-1 text-xs text-muted">6 versiones prehechas (v1…v6), con semilla, ficha y SHA-256. Solo para probar el pipeline.</p>
              </button>
              <button type="button" data-testid="source-imported" disabled={!mayEdit} onClick={() => { setSource("imported"); go(2); }}
                className={cx("rounded-xl border p-4 text-left transition-colors hover:border-cyan/60 disabled:cursor-not-allowed disabled:opacity-50",
                  source === "imported" ? "border-cyan/60 bg-cyan/5" : "border-line")}>
                <FileUp className="mb-2 size-5 text-cyan" />
                <p className="text-sm font-medium">Ficha real importada</p>
                <p className="mt-1 text-xs text-muted">Sube un `.datasheet.json` y sus filas; se valida el esquema y se verifica el SHA-256.</p>
                {!mayEdit && <p className="mt-1 text-[10px] text-warning">Solo analista o administrador.</p>}
              </button>
            </div>
            {schema.data && (
              <p className="mt-3 text-[11px] text-muted">
                Esquema v{schema.data.feature_schema_version} · {schema.data.tabular_features.length} tabulares ·
                {schema.data.sequence_features.length} temporales · {schema.data.sequence_weeks} semanas
                {schema.data.published_dataset && <> · Modelo activo: <b>{schema.data.published_dataset}</b></>}
              </p>
            )}
          </div>
        )}

        {/* PASO 2: VALIDAR */}
        {step === 2 && (
          <div data-testid="wizard-step-2">
            <div className="mb-3 flex items-center gap-2">
              <Button variant="ghost" className="px-2 py-1 text-xs" icon={ArrowLeft} onClick={() => go(1)}>Cambiar origen</Button>
              <Badge tone="cyan">{source === "catalog" ? "Catálogo DEMO" : "Ficha importada"}</Badge>
            </div>

            {source === "catalog" && (
              <>
                <p className="mb-2 text-xs text-muted">Elige una versión. Cada semilla produce un dataset distinto y verificable.</p>
                {catalog.isPending && <Skeleton className="h-32" />}
                {catalog.isError && <ErrorState error={catalog.error} onRetry={() => catalog.refetch()} />}
                <div className="grid gap-2 sm:grid-cols-2 lg:grid-cols-3">
                  {catalog.data?.map((c) => (
                    <label key={c.version} data-testid="dataset-catalog-item"
                      className={cx("cursor-pointer rounded-xl border p-2.5 text-xs",
                        selectedVersion === c.version ? "border-cyan/60 bg-cyan/5" : "border-line")}>
                      <span className="flex items-center gap-2">
                        <input type="radio" name="dataset-version" className="accent-[var(--color-cyan)]"
                          checked={selectedVersion === c.version} onChange={() => setSelectedVersion(c.version)} />
                        <b>{c.version}</b><Badge tone="cyan">DEMO</Badge>
                      </span>
                      <span className="mt-1 block text-muted">{c.rows.toLocaleString("es-PE")} filas · semilla {c.seed}</span>
                      <code className="mt-0.5 block font-mono text-[10px] text-muted">SHA {c.sha256.slice(0, 14)}…</code>
                    </label>
                  ))}
                </div>
              </>
            )}

            {source === "imported" && (
              <>
                <p className="mb-2 text-xs text-muted">Carga la ficha y las filas. Sin filas no se puede entrenar: solo se registra la candidata.</p>
                <div className="grid gap-3 lg:grid-cols-2">
                  <div>
                    <label className="label" htmlFor="workbench-sheet">Ficha (.datasheet.json)</label>
                    <input id="workbench-sheet" type="file" accept=".json,application/json" className="field"
                      onChange={(e) => readFile(e, "sheet")} />
                  </div>
                  <div>
                    <label className="label" htmlFor="workbench-rows">Filas normalizadas (.json)</label>
                    <input id="workbench-rows" type="file" accept=".json,application/json" className="field"
                      onChange={(e) => readFile(e, "rows")} />
                  </div>
                </div>
                <label className="label mt-3" htmlFor="workbench-sheet-text">Ficha JSON</label>
                <textarea id="workbench-sheet-text" data-testid="dataset-import-sheet" className="field min-h-24 font-mono text-[11px]"
                  value={sheetText} onChange={(e) => setSheetText(e.target.value)}
                  placeholder={'{"name":"...","version":"v2","sha256":"...","rows":N,...}'} />
                <label className="label mt-2" htmlFor="workbench-rows-text">Filas JSON (verifican la huella)</label>
                <textarea id="workbench-rows-text" data-testid="dataset-import-rows" className="field min-h-20 font-mono text-[11px]"
                  value={rowsText} onChange={(e) => setRowsText(e.target.value)}
                  placeholder={'[["train",[13 valores],[6×4],0], ...]'} />
                <label className="label mt-2" htmlFor="workbench-note">Motivo / alcance</label>
                <input id="workbench-note" className="field" value={note} onChange={(e) => setNote(e.target.value)}
                  placeholder="Datos reales autorizados del curso PY-101" />
                <div className="mt-3">
                  <Button data-testid="dataset-import-submit" icon={FileUp} loading={importSheet.isPending}
                    disabled={!sheetText.trim()} onClick={() => { setLocalError(null); importSheet.mutate(); }}>
                    Validar y registrar candidata
                  </Button>
                  {importSheet.isSuccess && <span className="ml-2 text-xs text-teal">Ficha registrada y seleccionada.</span>}
                </div>

                <p className="label mt-4">O elige una ficha ya registrada</p>
                {imports.isPending && <Skeleton className="h-16" />}
                {imports.data?.length === 0 && <p className="text-xs text-muted">Aún no hay fichas en esta institución.</p>}
                <div className="flex max-h-40 flex-col gap-1.5 overflow-y-auto">
                  {imports.data?.map((d) => (
                    <label key={d.id} data-testid="dataset-import-item"
                      className={cx("flex cursor-pointer flex-wrap items-center gap-2 rounded-lg border p-2 text-xs",
                        selectedImport === d.id ? "border-cyan/60 bg-cyan/5" : "border-line")}>
                      <input type="radio" name="dataset-import" className="accent-[var(--color-cyan)]"
                        checked={selectedImport === d.id} onChange={() => setSelectedImport(d.id)} />
                      <b>{d.name} · {d.version}</b>
                      <Badge tone={d.checksum_verified ? "teal" : "warning"}>{d.checksum_verified ? "SHA ok" : "SHA declarado"}</Badge>
                      {d.has_rows && <Badge tone="teal">filas listas</Badge>}
                      {d.new_columns.length > 0 && <Badge tone="warning">{d.new_columns.length} nuevas</Badge>}
                      <span className="text-muted">{d.rows.toLocaleString("es-PE")} filas · {d.course_code ?? "global"}</span>
                    </label>
                  ))}
                </div>
              </>
            )}

            <div className="mt-4 flex justify-end">
              <Button disabled={!canContinue} icon={ArrowRight} onClick={() => go(3)}>Continuar</Button>
            </div>
          </div>
        )}

        {/* PASO 3: ENTRENAR */}
        {step === 3 && (
          <div data-testid="wizard-step-3">
            <div className="mb-3 flex items-center gap-2">
              <Button variant="ghost" className="px-2 py-1 text-xs" icon={ArrowLeft} onClick={() => go(2)}>Atrás</Button>
              <Badge tone="cyan">Dataset: {datasetLabel}</Badge>
            </div>
            <p className="label">Tipo de red a entrenar</p>
            <div className="mb-3 grid gap-2 sm:grid-cols-2">
              <button type="button" data-testid="kind-gru"
                onClick={() => setKind("multitask_gru")}
                className={cx("rounded-xl border p-3 text-left text-xs",
                  kind === "multitask_gru" ? "border-cyan/60 bg-cyan/5" : "border-line")}>
                <p className="font-medium">Red GRU completa · 5 capas</p>
                <p className="mt-1 text-muted">Rama tabular + bloque temporal + fusión + 4 cabezas. El dibujo completo y la traza real funcionan al aprobarla.</p>
              </button>
              <button type="button" data-testid="kind-logistic"
                onClick={() => setKind("logistic")}
                className={cx("rounded-xl border p-3 text-left text-xs",
                  kind === "logistic" ? "border-cyan/60 bg-cyan/5" : "border-line")}>
                <p className="font-medium">Baseline logístico · 2 capas</p>
                <p className="mt-1 text-muted">Interpretable y rápido; sin capas ocultas. Útil como comparación obligatoria (§9.1).</p>
              </button>
            </div>
            {kind === "multitask_gru" && opts && (
              <div data-testid="gru-size" className="mb-3 rounded-xl border border-line p-3 text-xs">
                <div className="flex flex-wrap items-center justify-between gap-2">
                  <p className="font-medium">Tamaño de la red</p>
                  <Badge tone={isRecommended ? "teal" : "warning"}>{isRecommended ? "Recomendado" : "Experimental"}</Badge>
                </div>
                <div className="mt-2 grid gap-3 sm:grid-cols-2">
                  <div>
                    <label className="label" htmlFor="gru-hidden">Neuronas por rama (tabular y temporal)</label>
                    <input id="gru-hidden" data-testid="gru-hidden" type="number" inputMode="numeric" className="field"
                      min={opts.min_units} max={opts.max_units} step={1} value={hiddenText}
                      onChange={(e) => editSize("hidden", e.target.value)} />
                  </div>
                  <div>
                    <label className="label" htmlFor="gru-fusion">Neuronas de la fusión compartida</label>
                    <input id="gru-fusion" data-testid="gru-fusion" type="number" inputMode="numeric" className="field"
                      min={opts.min_units} max={opts.max_units} step={1} value={fusionText}
                      onChange={(e) => editSize("fusion", e.target.value)} />
                  </div>
                </div>
                <p className="mt-2 text-muted">
                  {opts.reason} Permitido: {opts.min_units} a {opts.max_units} neuronas por capa.
                </p>
                {!sizeValid && (
                  <p role="alert" className="mt-1 text-danger">Usa enteros entre {opts.min_units} y {opts.max_units}.</p>
                )}
                {!isRecommended && (
                  <Button variant="ghost" className="mt-2 px-2 py-1 text-xs" data-testid="gru-size-reset"
                    onClick={() => setSize(null)}>
                    Volver al recomendado ({opts.hidden} / {opts.fusion})
                  </Button>
                )}
              </div>
            )}
            <div className="rounded-xl border border-line bg-surface-2/50 p-4">
              <p className="text-sm font-medium">{datasetLabel}</p>
              <p className="mt-1 text-xs text-muted">
                {source === "catalog"
                  ? `Versión DEMO ${chosenCatalog?.version} · ${chosenCatalog?.rows.toLocaleString("es-PE")} filas · semilla ${chosenCatalog?.seed}`
                  : `${chosenImport?.rows.toLocaleString("es-PE")} filas verificadas · ${chosenImport?.course_code ?? "global"} · SHA ${chosenImport?.sha256.slice(0, 14)}…`}
              </p>
              <p className="mt-2 text-xs text-muted">
                Se entrenará una <b>{kind === "multitask_gru"
                  ? `red GRU con BPTT (${hiddenText} / ${hiddenText} / ${fusionText} neuronas)` : "regresión logística"}</b> con
                split temporal y calibración Platt. El resultado será una versión candidata con métricas;
                <b> no se publica</b> ni cambia el modelo activo (§9.1).
              </p>
              <Button className="mt-3" data-testid={source === "catalog" ? "train-catalog" : "train-imported"}
                icon={Play} loading={train.isPending} disabled={!sizeValid} onClick={startTraining}>
                Entrenar versión candidata
              </Button>
            </div>
            {train.isSuccess && (
              <div data-testid="train-success" className="mt-3 rounded-xl border border-teal/30 bg-teal/5 p-3 text-xs">
                <p className="font-medium text-teal">Candidato {train.data.model_version} registrado</p>
                <p className="mt-1 text-muted">
                  ROC-AUC {train.data.metrics.roc_auc.toFixed(3)} · PR-AUC {train.data.metrics.pr_auc.toFixed(3)} ·
                  Brier {train.data.metrics.brier.toFixed(3)} · dataset {train.data.dataset_version}
                </p>
              </div>
            )}
            <div className="mt-4 flex justify-end">
              <Button disabled={!train.isSuccess} icon={ArrowRight} onClick={() => go(4)}>Continuar a aprobación</Button>
            </div>
          </div>
        )}

        {/* PASO 4: APROBAR */}
        {step === 4 && (
          <div data-testid="wizard-step-4">
            <div className="mb-3 flex items-center gap-2">
              <Button variant="ghost" className="px-2 py-1 text-xs" icon={ArrowLeft} onClick={() => go(3)}>Atrás</Button>
              <Badge tone={approve.isSuccess ? "teal" : "warning"}>
                {approve.isSuccess ? "Publicado" : "Pendiente de aprobación"}
              </Badge>
            </div>

            <div className="rounded-xl border border-line bg-surface-2/50 p-4 text-xs">
              <div className="flex flex-wrap items-center justify-between gap-2">
                <div>
                  <p className="text-sm font-medium">Candidato {train.data?.model_version}</p>
                  <p className="text-muted">
                    Dataset {train.data?.dataset_version} · {kind === "multitask_gru"
                      ? `GRU 5 capas · ${hiddenText}/${hiddenText}/${fusionText} neuronas` : "Logístico 2 capas"}
                  </p>
                </div>
                <div className="flex flex-wrap gap-1">
                  <Badge tone="cyan">ROC-AUC {train.data?.metrics.roc_auc.toFixed(3)}</Badge>
                  <Badge tone="cyan">PR-AUC {train.data?.metrics.pr_auc.toFixed(3)}</Badge>
                  <Badge tone="muted">Brier {train.data?.metrics.brier.toFixed(3)}</Badge>
                </div>
              </div>
              <div className="mt-3 grid gap-2 sm:grid-cols-2">
                <div className="rounded-lg border border-line p-2.5">
                  <p className="text-muted">Modelo vigente</p>
                  <p className="font-medium">{activeModel?.version ?? "Ninguno"}</p>
                  <p className="text-muted">ROC-AUC {activeAuc?.toFixed(3) ?? "—"}</p>
                </div>
                <div className="rounded-lg border border-cyan/30 bg-cyan/5 p-2.5">
                  <p className="text-muted">Candidato</p>
                  <p className="font-medium">{train.data?.model_version}</p>
                  <p className="text-muted">ROC-AUC {train.data?.metrics.roc_auc.toFixed(3)}</p>
                </div>
              </div>
            </div>

            {approve.isSuccess ? (
              <div className="mt-3 rounded-xl border border-teal/30 bg-teal/5 p-3 text-xs">
                <p className="font-medium text-teal">Versión publicada en tu institución.</p>
                <p className="mt-1 text-muted">
                  <Link to="/red-neuronal" className="text-cyan hover:underline">Ver en la red neuronal →</Link>
                </p>
              </div>
            ) : !can("ml.approve") ? (
              <p className="mt-3 rounded-xl border border-warning/30 bg-warning/5 p-3 text-xs text-muted">
                Tu rol analiza y entrena, pero no publica. Pide a un <b>administrador</b> que apruebe esta versión en
                la lista de modelos.
              </p>
            ) : confirming ? (
              <div className="mt-3 rounded-xl border border-warning/40 bg-warning/5 p-3 text-xs">
                <p className="flex items-center gap-2 font-medium text-text">
                  <ShieldCheck className="size-4 text-warning" /> Confirmación de publicación (§9.6)
                </p>
                <p className="mt-1.5 text-muted">
                  Vas a reemplazar el modelo activo <b>{activeModel?.version ?? "—"}</b> por{" "}
                  <b>{train.data?.model_version}</b>. Quedará registrado en la bitácora con rollback disponible.
                </p>
                <div className="mt-3 flex flex-wrap gap-2">
                  <Button data-testid="approve-confirm" loading={approve.isPending} onClick={() => approve.mutate()}>
                    Confirmar publicación
                  </Button>
                  <Button variant="ghost" onClick={() => setConfirming(false)}>Cancelar</Button>
                </div>
              </div>
            ) : (
              <div className="mt-4 flex flex-wrap gap-2">
                <Button data-testid="approve-review" icon={ShieldCheck} onClick={() => setConfirming(true)}>
                  Revisar y aprobar aquí
                </Button>
                <Link to="/modelos"><Button variant="ghost" icon={ArrowRight}>Ver en lista de modelos</Button></Link>
                <Button variant="ghost" onClick={() => { setStep(1); setSource(null); setSelectedVersion(""); setSelectedImport(""); }}>
                  Empezar otro entrenamiento
                </Button>
              </div>
            )}
          </div>
        )}

        {localError && <p role="alert" className="mt-3 text-xs text-danger">{localError}</p>}
        {error && !localError && (
          <div role="alert" className="mt-3 text-xs text-danger">
            <p>{errText(error)}</p>
            {errorDetails !== null && <pre className="mt-1 overflow-x-auto font-mono text-[10px]">{JSON.stringify(errorDetails)}</pre>}
          </div>
        )}
      </Panel>

      <Panel title="Historial de entrenamientos" subtitle="Ejecuciones registradas con dataset, métricas y auditoría (§9.1).">
        {runs.isPending && <Skeleton className="h-20" />}
        {runs.data?.length === 0 && <p className="text-xs text-muted">Todavía no hay entrenamientos registrados.</p>}
        {runs.data && runs.data.length > 0 && (() => {
          const all = [...runs.data].sort((a, b) => b.created_at.localeCompare(a.created_at));
          const visibleRuns = showAllRuns ? all : all.slice(0, 8);
          const statusTone = (s: string) => s === "approved" ? "teal" : s === "candidate" ? "violet" : s === "failed" ? "danger" : "muted";
          const statusLabel = (s: string) => s === "approved" ? "Aprobado" : s === "candidate" ? "Candidato" : s === "failed" ? "Falló" : s;
          return (
            <div>
              <div className="max-h-[360px] overflow-auto rounded-xl border border-line">
                <table className="w-full min-w-[680px] text-left text-xs">
                  <thead className="sticky top-0 bg-surface text-[11px] text-muted">
                    <tr className="border-b border-line">
                      <th className="px-3 py-2 font-medium">Fecha</th>
                      <th className="px-3 py-2 font-medium">Dataset / versión</th>
                      <th className="px-3 py-2 font-medium">Estado</th>
                      <th className="px-3 py-2 text-right font-medium">ROC</th>
                      <th className="px-3 py-2 text-right font-medium">PR</th>
                      <th className="px-3 py-2 text-right font-medium">Brier</th>
                      <th className="px-3 py-2 font-medium">Nota</th>
                    </tr>
                  </thead>
                  <tbody className="divide-y divide-line">
                    {visibleRuns.map((r) => (
                      <tr key={r.id} data-testid="training-run-item" className="align-top hover:bg-surface-2/30">
                        <td className="whitespace-nowrap px-3 py-2 text-muted">{formatDateTime(r.created_at)}</td>
                        <td className="px-3 py-2">
                          <p className="font-medium text-text">{r.dataset_version}</p>
                          <p className="text-[11px] text-muted">
                            {r.source === "catalog" ? "DEMO" : "Importado"}
                            {r.model_version ? ` · ${versionLabel(r.model_version)}` : ""}
                          </p>
                        </td>
                        <td className="px-3 py-2"><Badge tone={statusTone(r.status) as any}>{statusLabel(r.status)}</Badge></td>
                        <td className="whitespace-nowrap px-3 py-2 text-right tabular-nums">{r.metrics.roc_auc.toFixed(3)}</td>
                        <td className="whitespace-nowrap px-3 py-2 text-right tabular-nums">{r.metrics.pr_auc.toFixed(3)}</td>
                        <td className="whitespace-nowrap px-3 py-2 text-right tabular-nums">{r.metrics.brier.toFixed(3)}</td>
                        <td className="max-w-[220px] px-3 py-2 text-muted"><span className="line-clamp-2">{r.note ?? "—"}</span></td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
              {all.length > 8 && (
                <div className="mt-2 flex items-center justify-between text-[11px] text-muted">
                  <span>Mostrando {visibleRuns.length} de {all.length}</span>
                  <button type="button" className="text-cyan hover:underline" onClick={() => setShowAllRuns((v) => !v)}>
                    {showAllRuns ? "Ver menos" : "Ver todo el historial"}
                  </button>
                </div>
              )}
            </div>
          );
        })()}
      </Panel>
    </div>
  );
}
