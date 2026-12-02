import { useQuery } from "@tanstack/react-query";
import { ChevronLeft, ChevronRight, Pause, Play, RotateCcw } from "lucide-react";
import { useEffect, useMemo, useRef, useState } from "react";
import { Link } from "react-router";
import { Badge, Button, ErrorState, Skeleton, cx } from "../../components/ui";
import { api } from "../../lib/api";
import { formatDateTime } from "../../lib/format";
import { edgeShown, isAbsentEdge } from "../../lib/traceFocus";
import type { Architecture } from "./NeuralNetwork";

/**
 * Recorrido real de una predicción (D51) de un estudiante o del grupo de una oferta (D52).
 * Cuatro formas de ejecución (§4.10, D60): "Todas" propaga todas las variables; "Paso a paso" avanza una capa por
 * cada clic; "Camino correcto" guía la señal desde la variable con mayor aporte real hasta la salida y pide contraste
 * docente; "Por turnos" recorre una variable tras otra, en orden de aporte, con el mismo camino que "Camino correcto". Los pulsos viajan solo por conexiones reales: su tamaño es cuánto aportaron y su color si suben (verde)
 * o bajan (rosado) la activación del destino. Ningún modo inventa neuronas ni cambia el modelo publicado.
 */

interface TraceNode {
  index: number;
  label: string;
  value: number | null;
  intensity: number;
  /** Factor principal del estudiante agregado como entrada extra porque no estaba entre las de mayor aporte (D61). */
  added?: boolean;
}

interface TraceLayer {
  id: "input" | "projection" | "temporal" | "fusion" | "heads";
  name: string;
  total: string;
  nodes: TraceNode[];
}

interface TraceEdge {
  source_layer: string;
  source: number;
  target_layer: string;
  target: number;
  strength: number;
  sign: 1 | -1;
}

export interface Trace {
  scope: "student" | "group";
  enrollment_id: string | null;
  student_name: string;
  course: string;
  model_version: string;
  computed_at: string;
  count: number;
  probability: number;
  threshold: number;
  risk_level: "alto" | "medio" | "bajo";
  levels: { alto: number; medio: number; bajo: number };
  factors: { feature: string; label: string; impact: number }[];
  layers: TraceLayer[];
  edges: TraceEdge[];
}

const COLOR: Record<TraceLayer["id"], string> = {
  input: "var(--color-cyan)",
  projection: "var(--color-sky)",
  temporal: "var(--color-violet)",
  fusion: "var(--color-primary)",
  heads: "var(--color-teal)",
};
const UP = "var(--color-teal)";
const DOWN = "var(--color-danger)";
const RISK_TONE = { alto: "danger", medio: "warning", bajo: "teal" } as const;

const W = 820;
const H = 440;
const PAD_L = 185; // cabe "Evaluaciones sin entregar 0.50"
const PAD_R = 185; // cabe "C · Riesgo de abandono · 80 %"
const TOP = 30; // borde superior del dibujo
const BOTTOM = H - 34; // borde inferior (debajo van los nombres de las capas)
const STEP_Y = 30; // separación entre neuronas de una rama
const HOP_S = 0.9; // segundos que tarda la señal en pasar de una columna a la siguiente (1×)

/**
 * Columnas de la topología real: la rama tabular y el bloque temporal son PARALELOS (§9.1), así que comparten la
 * columna 1 (tabular arriba, temporal abajo). Ninguna conexión salta una columna ni cruza neuronas ajenas, y la
 * señal llega a las dos ramas a la vez.
 */
const COLUMN: Record<TraceLayer["id"], number> = { input: 0, projection: 1, temporal: 1, fusion: 2, heads: 3 };
const LAST = 3;
const MODES = [["all", "Todas"], ["step", "Paso a paso"], ["guided", "Camino correcto"], ["turns", "Por turnos"]] as const;
type Mode = (typeof MODES)[number][0];
// "Por turnos" (D60): ~3 s por variable a 1× (3 saltos de columna) y una pausa breve antes de la siguiente.
const TURN_HOP_S = 1;
const TURN_HOLD_S = 0.6;

/** Variables de features.py → etiqueta corta de trace.py, para guiarse por el factor real más influyente. */
const FEATURE_NODE_LABEL: Record<string, string> = {
  active_days_14d: "Días activos (14 d)",
  sessions_14d: "Sesiones (14 d)",
  completion_ratio: "Avance obligatorio",
  pace_gap: "Atraso vs. calendario",
  assessment_mean: "Promedio de notas",
  assessment_trend: "Tendencia de notas",
  late_submissions_30d: "Entregas tardías",
  missed_assessments: "Evaluaciones sin entregar",
  content_engagement: "Consulta de contenidos",
  days_since_last_activity: "Días sin conectarse",
};

type Point = [number, number];
type Selection = { kind: "node"; key: string } | { kind: "layer"; id: string } | null;
const key = (layer: string, index: number) => `${layer}:${index}`;

function prefersReducedMotion() {
  return typeof window !== "undefined" && window.matchMedia("(prefers-reduced-motion: reduce)").matches;
}

function fmt(value: number | null) {
  return value === null ? "sin entrenar" : value.toFixed(3);
}

/** Punto de la curva de una conexión (Bézier cúbica horizontal) en t ∈ [0, 1]. */
function onCurve([x1, y1]: Point, [x2, y2]: Point, t: number): Point {
  const mx = (x1 + x2) / 2;
  const u = 1 - t;
  const a = u * u * u, b = 3 * u * u * t, c = 3 * u * t * t, d = t * t * t;
  return [a * x1 + b * mx + c * mx + d * x2, a * y1 + b * y1 + c * y2 + d * y2];
}

export function useTrace(offeringId: string | null, enrollment: string | null) {
  const group = enrollment === "todos";
  return useQuery({
    queryKey: ["ml", "trace", group ? offeringId : enrollment],
    queryFn: () => api<Trace>(group ? `/ml/offerings/${offeringId}/trace` : `/ml/enrollments/${enrollment}/trace`),
    enabled: !!enrollment && (!group || !!offeringId),
    staleTime: 60_000,
  });
}

export function TraceView({ arch, offeringId, enrollment }: { arch: Architecture; offeringId: string | null; enrollment: string }) {
  const query = useTrace(offeringId, enrollment);
  if (query.isPending) return <Skeleton className="h-80" />;
  if (query.isError) return <ErrorState error={query.error} onRetry={() => query.refetch()} />;
  return <TraceDiagram arch={arch} trace={query.data} offeringId={offeringId} />;
}

export function TraceDiagram({ arch, trace, offeringId }: { arch: Architecture; trace: Trace; offeringId?: string | null }) {
  const reduced = useMemo(prefersReducedMotion, []);
  const last = LAST;
  const inputs = trace.layers[0]!.nodes;
  const [selected, setSelected] = useState<Selection>(null);
  const [playing, setPlaying] = useState(!reduced);
  const [speed, setSpeed] = useState(1);
  // Formas de ejecución (§4.10, D60): todas, una capa por clic, guiada por el factor real de mayor aporte y por turnos.
  const [mode, setMode] = useState<Mode>("all");
  const [guidedVar, setGuidedVar] = useState<number | null>(null);
  // §4.10 "pesos permitidos": filtro real de conexiones por fuerza, nunca edición de pesos del modelo.
  const [minStrength, setMinStrength] = useState(0);
  // step = última columna encendida; t = avance hacia la siguiente (solo en ejecución automática).
  // turn = posición en el orden de "Por turnos"; hold = pausa tras completar el camino de una variable.
  const anim = useRef({ step: 0, t: 0, turn: 0, hold: 0 });
  const [, setFrame] = useState(0);
  const redraw = () => setFrame((f) => (f + 1) % 1_000_000);

  const nodeOfFeature = (feature: string) => feature === "recent_weeks"
    ? inputs.find((n) => n.label.startsWith("Secuencia"))?.index
    : inputs.find((n) => n.label === FEATURE_NODE_LABEL[feature])?.index;
  // Con factores, la ruta sale del factor principal: la API garantiza que está entre las entradas (D61), así que no
  // hay respaldo que resalte otra variable. Sin factores, sale de la variable con mayor intensidad, como dice el texto.
  const guidedDefault = useMemo(() => {
    const factor = trace.factors[0];
    if (factor) return nodeOfFeature(factor.feature) ?? null;
    return [...inputs].sort((a, b) => b.intensity - a.intensity)[0]?.index ?? null;
  }, [trace, inputs]); // eslint-disable-line react-hooks/exhaustive-deps

  // Orden de "Por turnos": primero los factores reales en el orden de la API (prioridad en el curso = impacto × peso,
  // el mismo que usa "Camino correcto"); luego el resto de variables por intensidad.
  const turnOrder = useMemo(() => {
    const byFactor = trace.factors.map((f) => nodeOfFeature(f.feature)).filter((i): i is number => i !== undefined);
    const seen = new Set(byFactor);
    const rest = [...inputs].filter((n) => !seen.has(n.index)).sort((a, b) => b.intensity - a.intensity).map((n) => n.index);
    return [...new Set(byFactor), ...rest];
  }, [trace, inputs]); // eslint-disable-line react-hooks/exhaustive-deps
  const turnCount = turnOrder.length;

  const replay = () => {
    const fromEnd = reduced && mode !== "step";
    anim.current = { step: fromEnd ? last : 0, t: 0, turn: 0, hold: 0 };
    setPlaying(!reduced && mode !== "step");
    redraw();
  };
  // Otra traza, otro modo o otra variable guía: vuelve al inicio (o al final si hay movimiento reducido).
  useEffect(() => { setSelected(null); }, [trace]);
  useEffect(replay, [trace, reduced, mode, guidedVar]); // eslint-disable-line react-hooks/exhaustive-deps

  const stepMode = mode === "step";
  const turns = mode === "turns";
  const focusing = mode === "guided" || turns;
  const hop = turns ? TURN_HOP_S : HOP_S * (focusing ? 1.5 : 1);
  useEffect(() => {
    if (!playing || stepMode) return;
    let raf = 0;
    let prev = performance.now();
    const tick = (now: number) => {
      const dt = Math.min(now - prev, 250) / 1000;
      prev = now;
      const a = anim.current;
      if (a.step >= last) {
        // Por turnos: tras una pausa breve pasa a la siguiente variable; con la última se detiene (no repite).
        if (turns && a.turn < turnCount - 1) {
          a.hold += dt * speed;
          if (a.hold >= TURN_HOLD_S) { a.turn += 1; a.step = 0; a.t = 0; a.hold = 0; }
          redraw();
          raf = requestAnimationFrame(tick);
          return;
        }
        a.step = last; redraw(); setPlaying(false); return;
      }
      a.t += (dt * speed) / hop;
      if (a.t >= 1) { a.step += 1; a.t = 0; }
      redraw();
      raf = requestAnimationFrame(tick);
    };
    raf = requestAnimationFrame(tick);
    return () => cancelAnimationFrame(raf);
  }, [playing, speed, last, hop, stepMode, turns, turnCount]);

  const advance = (delta: number) => {
    if (!stepMode) return;
    const a = anim.current;
    a.step = Math.max(0, Math.min(last, a.step + delta));
    a.t = 0;
    redraw();
  };

  // Por turnos con movimiento reducido (o en pausa): cambia de variable mostrando su camino completo.
  const goTurn = (delta: number) => {
    const a = anim.current;
    a.turn = Math.max(0, Math.min(turnCount - 1, a.turn + delta));
    a.step = reduced ? last : 0;
    a.t = 0;
    a.hold = 0;
    if (!reduced) setPlaying(true);
    redraw();
  };

  const { step, t, turn } = anim.current;
  const done = step >= last;
  // "Terminado" para los controles: en Por turnos solo cuando acabó la última variable.
  const finished = done && (!turns || turn >= turnCount - 1);
  const layerIndex = useMemo(() => new Map(trace.layers.map((l) => [l.id as string, COLUMN[l.id]])), [trace]);
  const pos = useMemo(() => {
    const map = new Map<string, Point>();
    const tabular = trace.layers.find((l) => l.id === "projection")?.nodes.length ?? 0;
    const branchTop = { projection: TOP + 22, temporal: TOP + 22 + (tabular - 1) * STEP_Y + 46 };
    trace.layers.forEach((layer) => {
      const x = PAD_L + (COLUMN[layer.id] * (W - PAD_L - PAD_R)) / LAST;
      const n = layer.nodes.length;
      layer.nodes.forEach((node, j) => {
        let y: number;
        if (layer.id === "projection" || layer.id === "temporal") {
          y = branchTop[layer.id] + j * STEP_Y; // cada rama en su mitad de la columna, con su nombre encima
        } else {
          const gap = layer.id === "input" ? (BOTTOM - TOP - 10) / Math.max(n - 1, 1) : Math.min(54, (BOTTOM - TOP) / Math.max(n - 1, 1));
          y = (TOP + BOTTOM) / 2 - (gap * (n - 1)) / 2 + j * gap;
        }
        map.set(key(layer.id, node.index), [x, y]);
      });
    });
    return map;
  }, [trace]);

  // Camino de cada variable: las neuronas y conexiones que alcanza su señal, de la entrada a la salida.
  const reach = useMemo(() => {
    const out = new Map<string, number[]>();
    trace.edges.forEach((e, k) => {
      const s = key(e.source_layer, e.source);
      out.set(s, [...(out.get(s) ?? []), k]);
    });
    return new Map(inputs.map((n) => {
      const nodes = new Set<string>([key("input", n.index)]);
      const edges = new Set<number>();
      const queue = [key("input", n.index)];
      while (queue.length) {
        for (const k of out.get(queue.shift()!) ?? []) {
          const e = trace.edges[k]!;
          const target = key(e.target_layer, e.target);
          edges.add(k);
          if (!nodes.has(target)) { nodes.add(target); queue.push(target); }
        }
      }
      return [n.index, { nodes, edges }] as const;
    }));
  }, [trace, inputs]);
  const focusIndex = turns ? turnOrder[turn] ?? null : focusing ? guidedVar ?? guidedDefault : null;
  const focus = focusIndex !== null ? reach.get(focusIndex) ?? null : null;
  const focusNode = focusIndex !== null ? inputs.find((n) => n.index === focusIndex) ?? null : null;
  // D62: el camino en foco nunca se oculta con «Pesos permitidos», y si la variable en foco vale 0 su tramo hacia la
  // rama tabular es «por ausencia» (aporte real 0): discontinuo y sin pulso.
  const inFocusEdge = (k: number) => !!focus && focus.edges.has(k);
  const shown = (e: TraceEdge, k: number) => edgeShown(e, minStrength, inFocusEdge(k));
  const absent = (e: TraceEdge) => isAbsentEdge(e, focusIndex, focusNode?.value);

  // Señal en tránsito hacia la columna step + 1. Con una variable en foco, sus neuronas destino se encienden por
  // turnos (de arriba abajo); con todas, salen primero los pulsos que más aportan.
  const travelling = trace.edges.map((e, k) => ({ e, k }))
    .filter(({ e, k }) => !done && shown(e, k)
      && layerIndex.get(e.target_layer) === step + 1 && (!focus || focus.edges.has(k)));
  const order = [...new Set(travelling.map(({ e }) => key(e.target_layer, e.target)))]
    .sort((a, b) => pos.get(a)![1] - pos.get(b)![1]);
  const progress = (e: TraceEdge) => {
    if (focus) {
      const rank = order.indexOf(key(e.target_layer, e.target));
      const delay = order.length > 1 ? (0.55 * rank) / (order.length - 1) : 0;
      return Math.min(Math.max((t - delay) / 0.45, 0), 1);
    }
    const delay = 0.35 * (1 - e.strength);
    return Math.min(Math.max((t - delay) / (1 - delay), 0), 1);
  };
  const arrived = new Set(order.filter((k) => travelling.filter(({ e }) => key(e.target_layer, e.target) === k).every(({ e }) => progress(e) >= 1)));
  const isLit = (k: string, col: number) => (col <= step || (col === step + 1 && arrived.has(k))) && (!focus || focus.nodes.has(k));

  const labelOf = (layerId: string, index: number) =>
    trace.layers.find((l) => l.id === layerId)?.nodes.find((n) => n.index === index)?.label ?? "";
  const selNode = selected?.kind === "node" ? (() => {
    const [layerId, idx] = selected.key.split(":");
    const layer = trace.layers.find((l) => l.id === layerId)!;
    const node = layer.nodes.find((n) => n.index === Number(idx))!;
    const incoming = trace.edges.filter((e, k) => shown(e, k) && e.target_layer === layerId && e.target === node.index).sort((a, b) => b.strength - a.strength);
    const outgoing = trace.edges.filter((e, k) => shown(e, k) && e.source_layer === layerId && e.source === node.index).sort((a, b) => b.strength - a.strength);
    return { layer, node, incoming, outgoing };
  })() : null;
  const selLayer = selected?.kind === "layer" ? arch.layers.find((l) => l.id === selected.id) : null;
  const selLayerTrace = selected?.kind === "layer" ? trace.layers.find((l) => l.id === selected.id) : null;
  const linked = new Set(selNode ? [...selNode.incoming.map((e) => key(e.source_layer, e.source)),
    ...selNode.outgoing.map((e) => key(e.target_layer, e.target))] : []);
  const group = trace.scope === "group";
  const selKey = selected?.kind === "node" ? selected.key : null;
  const pct = Math.round(trace.probability * 100);
  const pathSize = focus ? [...focus.nodes].filter((k) => !k.startsWith("input:") && !k.startsWith("heads:")).length : 0;
  const topFactor = trace.factors[0] ?? null;

  return (
    <div className="flex flex-col gap-3">
      <div className="flex flex-wrap items-center gap-2 text-xs">
        <Badge tone="cyan">Datos reales · modelo v{trace.model_version}</Badge>
        <span className="font-semibold text-text">{trace.student_name}</span>
        <span className="text-muted">{trace.course}</span>
        {group ? (
          <>
            <Badge tone="danger">Alto: {trace.levels.alto}</Badge>
            <Badge tone="warning">Medio: {trace.levels.medio}</Badge>
            <Badge tone="teal">Bajo: {trace.levels.bajo}</Badge>
          </>
        ) : (
          <Badge tone={RISK_TONE[trace.risk_level]}>Riesgo {trace.risk_level} · {pct} %</Badge>
        )}
        <div className="ml-auto flex items-center gap-2">
          {stepMode ? (
            <>
              <Button variant="ghost" icon={ChevronLeft} className="px-2.5 py-1.5 text-xs"
                onClick={() => advance(-1)} disabled={step === 0} aria-label="Capa anterior">Anterior</Button>
              <span className="tabular-nums text-muted">Paso {step + 1} de {last + 1}</span>
              <Button variant="ghost" icon={ChevronRight} className="px-2.5 py-1.5 text-xs"
                onClick={() => advance(1)} disabled={done} aria-label="Siguiente capa">Siguiente</Button>
              <Button variant="ghost" icon={RotateCcw} onClick={replay} className="px-2.5 py-1.5 text-xs" aria-label="Volver al inicio" />
            </>
          ) : reduced && turns ? (
            <>
              <Button variant="ghost" icon={ChevronLeft} className="px-2.5 py-1.5 text-xs"
                onClick={() => goTurn(-1)} disabled={turn === 0} aria-label="Variable anterior">Anterior</Button>
              <Button variant="ghost" icon={ChevronRight} className="px-2.5 py-1.5 text-xs" data-testid="trace-turn-next"
                onClick={() => goTurn(1)} disabled={turn >= turnCount - 1} aria-label="Siguiente variable">Siguiente</Button>
            </>
          ) : reduced ? (
            <span className="text-[11px] text-muted">Vista completa (movimiento reducido)</span>
          ) : (
            <>
              <Button variant="ghost" icon={playing ? Pause : Play} className="px-2.5 py-1.5 text-xs"
                data-testid="trace-play" onClick={() => (finished ? replay() : setPlaying((v) => !v))}>
                {playing ? "Pausar" : finished ? "Repetir" : "Reanudar"}
              </Button>
              <Button variant="ghost" icon={RotateCcw} onClick={replay} className="px-2.5 py-1.5 text-xs" aria-label="Recorrer de nuevo" />
              <label className="sr-only" htmlFor="trace-speed">Velocidad</label>
              <select id="trace-speed" value={speed} onChange={(e) => setSpeed(Number(e.target.value))} className="field w-auto px-2 py-1 text-xs">
                <option value={0.5}>0.5×</option>
                <option value={1}>1×</option>
                <option value={2}>2×</option>
              </select>
            </>
          )}
        </div>
      </div>

      {/* Formas de ejecución (§4.10): ninguna modifica el modelo; solo cambian cómo se recorre la traza real. */}
      <div className="flex flex-wrap items-center gap-2 text-xs">
        <div role="group" aria-label="Forma de ejecución" className="flex overflow-hidden rounded-[10px] border border-line">
          {MODES.map(([m, label]) => (
            <button key={m} type="button" aria-pressed={mode === m} data-testid={`trace-mode-${m}`}
              className={cx("px-2.5 py-1.5", mode === m ? "bg-primary/20 text-cyan" : "text-muted hover:text-text")}
              onClick={() => { setMode(m); if (m === "guided") setGuidedVar(guidedDefault); }}>{label}</button>
          ))}
        </div>
        {mode === "guided" && (
          <>
            <label className="sr-only" htmlFor="trace-guided-variable">Variable guía</label>
            <select id="trace-guided-variable" className="field w-auto px-2 py-1 text-xs"
              value={guidedVar ?? ""} onChange={(e) => setGuidedVar(e.target.value === "" ? null : Number(e.target.value))}>
              <option value="">Automática (mayor aporte)</option>
              {inputs.map((n) => <option key={n.index} value={n.index}>{n.label}</option>)}
            </select>
            {focusNode && (
              <span data-testid="trace-focus" className="text-muted">
                Camino desde <span className="font-semibold text-text">{focusNode.label}</span> ({focusNode.value?.toFixed(2)}):{" "}
                {pathSize} neuronas hasta la salida.{" "}
                {topFactor && focusIndex === guidedDefault && <>Aporta {Math.round(topFactor.impact * 100)} pts a la predicción. </>}
                <span className="text-cyan">Contrástalo con tu observación (§9.3).</span>
              </span>
            )}
          </>
        )}
        {turns && focusNode && (
          <span data-testid="trace-turn-label" aria-live="polite" className="text-muted">
            Variable {turn + 1} de {turnCount}: <span className="font-semibold text-text">{focusNode.label}</span>
            {" "}({focusNode.value?.toFixed(2)}) · {pathSize} neuronas hasta la salida
          </span>
        )}
        <label className="flex items-center gap-2 text-[11px] text-muted" htmlFor="trace-min-strength">
          Pesos permitidos
          <input id="trace-min-strength" data-testid="trace-min-strength" type="range" min={0} max={0.5} step={0.05}
            className="w-28 accent-[var(--color-cyan)]" value={minStrength}
            onChange={(e) => setMinStrength(Number(e.target.value))} />
          <span className="tabular-nums text-text">≥ {minStrength.toFixed(2)}</span>
          <span data-testid="trace-hidden-edges" className="text-muted">
            {trace.edges.filter((e, k) => !shown(e, k)).length} ocultas
          </span>
        </label>
      </div>

      {mode === "guided" && (
        <div data-testid="trace-guided-card" className="rounded-xl border border-cyan/25 bg-cyan/5 p-3 text-xs">
          <div className="flex flex-wrap items-center gap-2">
            <Badge tone="cyan">Camino correcto · guiado por evidencia real</Badge>
            <span className="text-muted">Predicción: <span className="font-semibold text-text">{trace.risk_level} · {pct} %</span> (umbral {Math.round(trace.threshold * 100)} %)</span>
          </div>
          <p className="mt-1.5 text-muted">
            {topFactor && focusIndex !== guidedDefault
              ? <>Estás explorando <span className="font-medium text-text">{focusNode?.label ?? "otra variable"}</span>. La variable con mayor impacto real es <span className="font-medium text-text">{topFactor.label}</span> (+{Math.round(topFactor.impact * 100)} pts); elige «Automática» para seguir su ruta.</>
              : topFactor
                ? <>La variable que más eleva la probabilidad es <span className="font-medium text-text">{topFactor.label}</span> (+{Math.round(topFactor.impact * 100)} pts). La ruta resaltada sale de ella y llega a la cabeza C, la única entrenada.</>
                : <>No hay factores con impacto destacado: la ruta sale de la variable con mayor intensidad y llega a la cabeza C, la única entrenada.</>}
            {" "}No es una verdad automática ni una sanción: compara con el seguimiento docente antes de actuar (§4.5, §9.3).
          </p>
          {offeringId && (
            <Link to={`/cursos/${offeringId}`} className="mt-2 inline-block font-medium text-cyan hover:underline">
              ¿No coincide con tu seguimiento? Registra el contraste en la ficha del curso →
            </Link>
          )}
        </div>
      )}

      {/* En pantallas angostas el diagrama conserva un ancho legible y se desplaza dentro del panel */}
      <div className="overflow-x-auto">
      <svg viewBox={`0 0 ${W} ${H}`} role="img" data-testid="trace-svg"
        aria-label={group
          ? `Recorrido del grupo de ${trace.count} estudiantes: ${pct} % de riesgo promedio`
          : `Recorrido de la predicción de ${trace.student_name}: ${pct} % de riesgo`}
        className="w-full min-w-[680px] rounded-xl">
        {/* Conexiones reales: las ya recorridas se ven con su fuerza; las que recorre la señal ahora, tenues */}
        {trace.edges.map((e, k) => {
          const target = layerIndex.get(e.target_layer)!;
          if (target > step + 1 || !shown(e, k)) return null;
          const from = pos.get(key(e.source_layer, e.source))!;
          const to = pos.get(key(e.target_layer, e.target))!;
          const mx = (from[0] + to[0]) / 2;
          const inFocus = !focus || focus.edges.has(k);
          const onPath = inFocus && (!selNode || selKey === key(e.source_layer, e.source) || selKey === key(e.target_layer, e.target));
          const moving = target === step + 1;
          const d = `M${from[0]} ${from[1]}C${mx} ${from[1]} ${mx} ${to[1]} ${to[0]} ${to[1]}`;
          if (absent(e)) {
            // D62: tramo «por ausencia», con el color de la entrada y 1,5 px (provisional) para que se vea.
            return <path key={k} d={d} fill="none" data-testid="trace-absent-edge" stroke={COLOR.input} strokeWidth={1.5}
              strokeDasharray="4 3" strokeOpacity={moving ? 0.45 : onPath ? 0.9 : 0.35} />;
          }
          return (
            <path key={k} d={d} fill="none"
              stroke={e.sign > 0 ? UP : DOWN} strokeWidth={0.6 + 2.6 * e.strength}
              strokeOpacity={!inFocus ? 0.05 : moving ? 0.14 : onPath ? 0.25 + 0.6 * e.strength : 0.08} />
          );
        })}
        {/* Pulsos de la señal viajando hacia la siguiente columna */}
        <g pointerEvents="none">
          {travelling.map(({ e, k }) => {
            const te = progress(e);
            if (te <= 0 || te >= 1 || absent(e)) return null; // sin señal real, sin pulso (D62)
            const [x, y] = onCurve(pos.get(key(e.source_layer, e.source))!, pos.get(key(e.target_layer, e.target))!, te);
            return <circle key={k} cx={x} cy={y} r={1.8 + 2.6 * e.strength} fill={e.sign > 0 ? UP : DOWN} fillOpacity={0.9} />;
          })}
        </g>
        {trace.layers.map((layer) => {
          const col = COLUMN[layer.id];
          const branch = layer.id === "projection" || layer.id === "temporal";
          const [lx, firstY] = pos.get(key(layer.id, layer.nodes[0]!.index))!;
          const layerSel = selected?.kind === "layer" && selected.id === layer.id;
          return (
            <g key={layer.id}>
              {layer.nodes.map((node) => {
                const k = key(layer.id, node.index);
                const [x, y] = pos.get(k)!;
                const isSel = selKey === k;
                const lit = isLit(k, col);
                const outOfFocus = !!focus && !focus.nodes.has(k);
                const dim = outOfFocus || (selNode && !isSel && !linked.has(k)) || !lit;
                const planned = node.value === null;
                const glow = lit && !planned;
                return (
                  <g key={k} className="cursor-pointer" role="button" tabIndex={0} aria-pressed={isSel}
                    aria-label={`${layer.name}, ${node.label}: ${fmt(node.value)}`}
                    onClick={() => setSelected(isSel ? null : { kind: "node", key: k })}
                    onKeyDown={(ev) => (ev.key === "Enter" || ev.key === " ") && setSelected(isSel ? null : { kind: "node", key: k })}
                    opacity={outOfFocus ? 0.15 : dim ? 0.3 : 1}>
                    <title>{`${node.label} · ${fmt(node.value)}`}</title>
                    {glow && <circle cx={x} cy={y} r={9 + 5 * node.intensity} fill={COLOR[layer.id]} fillOpacity={0.05 + 0.2 * node.intensity} />}
                    {layer.id === "input" && node.added && (
                      // D62: anillo coral de la entrada agregada por ser el factor principal (D61).
                      <circle cx={x} cy={y} r={11.5} fill="none" stroke="var(--color-accent)" strokeWidth={2} data-testid="trace-principal-ring" />
                    )}
                    <circle cx={x} cy={y} r={isSel ? 8.5 : 7} fill={planned || !lit ? "var(--color-surface)" : COLOR[layer.id]}
                      fillOpacity={planned || !lit ? 1 : 0.15 + 0.8 * node.intensity}
                      stroke={planned ? "var(--color-muted)" : COLOR[layer.id]} strokeWidth={isSel || layerSel ? 2.6 : 1.6}
                      strokeDasharray={planned ? "3 3" : undefined} />
                  </g>
                );
              })}
              <text x={lx} y={branch ? firstY - 20 : H - 8} textAnchor="middle" fontSize={11}
                fill={layerSel ? "var(--color-text)" : "var(--color-muted)"} className="cursor-pointer" role="button" tabIndex={0}
                aria-label={`Capa ${layer.name}`} aria-pressed={layerSel}
                onClick={() => setSelected(layerSel ? null : { kind: "layer", id: layer.id })}
                onKeyDown={(ev) => (ev.key === "Enter" || ev.key === " ") && setSelected(layerSel ? null : { kind: "layer", id: layer.id })}>
                {layer.name}
              </text>
            </g>
          );
        })}
        {/* Variables de entrada con su valor real y cabezas de salida con la probabilidad */}
        {inputs.map((node) => {
          const [x, y] = pos.get(key("input", node.index))!;
          const on = !focus || focusIndex === node.index;
          const absentNote = !!focus && focusIndex === node.index && node.value === 0;
          const notes = [node.added && "factor principal", absentNote && "Aporta por ausencia: el valor es 0"].filter(Boolean) as string[];
          return (
            <g key={`in-${node.index}`}>
              <text x={x - 16} y={y + 3.5} textAnchor="end" fontSize={10.5}
                fill="var(--color-muted)" fillOpacity={on ? 1 : 0.45} fontWeight={focus && on ? 600 : 400}>
                {node.label} <tspan fill={on ? "var(--color-text)" : "var(--color-muted)"}>{node.value?.toFixed(2)}</tspan>
              </text>
              {notes.map((note, i) => (
                <text key={note} x={x - 16} y={y + 15.5 + 11 * i} textAnchor="end" fontSize={9.5}
                  data-testid={note === "factor principal" ? "trace-principal-label" : "trace-absent-note"}
                  fill={note === "factor principal" ? "var(--color-accent)" : "var(--color-muted)"} fillOpacity={on ? 1 : 0.6}>
                  {note}
                </text>
              ))}
            </g>
          );
        })}
        {trace.layers.find((l) => l.id === "heads")!.nodes.map((node) => {
          const [x, y] = pos.get(key("heads", node.index))!;
          const reached = done && node.value !== null;
          return (
            <text key={`out-${node.index}`} x={x + 14} y={y + 3.5} fontSize={10.5}
              fill={node.value === null ? "var(--color-muted)" : "var(--color-teal)"} fontWeight={node.value === null ? 400 : 600}>
              {node.label}{reached && ` · ${Math.round(node.value! * 100)} %`}
            </text>
          );
        })}
      </svg>
      </div>

      <div className="grid gap-3 text-xs sm:grid-cols-2">
        <div className="rounded-xl border border-line bg-surface-2/60 p-3">
          {selNode ? (
            <div className="space-y-1.5">
              <p className="text-sm font-semibold" style={{ color: COLOR[selNode.layer.id] }}>{selNode.layer.name} · {selNode.node.label}</p>
              <p><span className="text-muted">{group ? "Activación promedio del grupo:" : "Activación real:"}</span> <code className="text-primary">{fmt(selNode.node.value)}</code></p>
              <p className="text-muted">
                {selNode.layer.id === "heads" ? "Solo la cabeza C está entrenada; las otras 3 esperan datos reales."
                  : selNode.layer.id === "input" ? (selNode.layer.nodes.some((n) => n.added)
                    ? `Se muestran las ${selNode.layer.nodes.length - 2} variables que más aportaron (de ${selNode.layer.total}), el factor principal del estudiante y la secuencia semanal.${selNode.node.added ? " Esta variable se agregó por ser el factor principal." : ""}`
                    : `Se muestran las ${selNode.layer.nodes.length - 1} variables que más aportaron (de ${selNode.layer.total}) y la secuencia semanal.`)
                  : `Se muestran ${selNode.layer.nodes.length} de ${selNode.layer.total} neuronas: las que más aportaron a esta predicción.`}
              </p>
              {selNode.incoming.length > 0 && (
                <p><span className="text-muted">Recibe sobre todo de:</span>{" "}
                  {selNode.incoming.slice(0, 3).map((e) => (
                    <span key={key(e.source_layer, e.source)} className={cx("mr-2", e.sign > 0 ? "text-teal" : "text-danger")}>
                      {labelOf(e.source_layer, e.source)} ({e.sign > 0 ? "sube" : "baja"})
                    </span>
                  ))}
                </p>
              )}
              {selNode.outgoing.length > 0 && (
                <p><span className="text-muted">Envía sobre todo a:</span>{" "}
                  {selNode.outgoing.slice(0, 3).map((e) => (
                    <span key={key(e.target_layer, e.target)} className={cx("mr-2", e.sign > 0 ? "text-teal" : "text-danger")}>
                      {labelOf(e.target_layer, e.target)} ({e.sign > 0 ? "sube" : "baja"})
                    </span>
                  ))}
                </p>
              )}
            </div>
          ) : selLayer && selLayerTrace ? (
            <div className="space-y-1">
              <p className="text-sm font-semibold" style={{ color: COLOR[selLayerTrace.id] }}>{selLayer.name}</p>
              <p><span className="text-muted">Operación:</span> {selLayer.operation}</p>
              <p><span className="text-muted">Unidades:</span> {selLayer.units} · se muestran {selLayerTrace.nodes.length}</p>
              <p><span className="text-muted">Dimensión:</span> <code className="text-primary">{selLayer.dimension}</code></p>
            </div>
          ) : (
            <p className="text-muted">
              La señal recorre la red de la entrada a la salida con valores reales. Haz clic en una neurona para ver su
              activación y de dónde recibe y a dónde envía la señal, o en el nombre de una capa para ver su operación.
              El brillo es cuánto se activó; el grosor, cuánto aportó (verde sube, rosado baja).
            </p>
          )}
        </div>
        <div className="rounded-xl border border-line bg-surface-2/60 p-3">
          {group ? (
            <>
              <p className="font-semibold text-text">Qué muestra el recorrido del grupo</p>
              <p className="mt-1.5 text-muted">
                Promedio de las {trace.count} matrículas en curso: {pct} % de riesgo medio. Cada neurona muestra su
                activación promedio y cada conexión su aporte promedio. Para ver a una persona, elígela en el selector.
              </p>
            </>
          ) : (
            <>
              <p className="font-semibold text-text">Qué explica esta probabilidad</p>
              {trace.factors.length > 0 ? (
                <ul className="mt-1.5 list-inside list-disc space-y-0.5">
                  {trace.factors.map((f) => <li key={f.feature}>{f.label} <span className="text-muted">(+{Math.round(f.impact * 100)} pts)</span></li>)}
                </ul>
              ) : <p className="mt-1.5 text-muted">Sin factores destacados: la probabilidad está lejos del umbral.</p>}
            </>
          )}
          <p className="mt-2 text-muted">
            Umbral de alerta: {Math.round(trace.threshold * 100)} %. Calculado {formatDateTime(trace.computed_at)} con los
            datos actuales. Es un apoyo para el docente, no un diagnóstico (§9.8); el estudiante no ve este cálculo (D22).
          </p>
        </div>
      </div>
    </div>
  );
}
