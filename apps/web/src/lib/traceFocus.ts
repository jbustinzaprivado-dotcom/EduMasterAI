/**
 * Reglas del camino en foco del recorrido de la red (D62, `docs/diseno/frontend-v2.md` §7).
 * Se aíslan aquí para probarlas sin dibujar el SVG.
 */

export interface FocusEdge {
  source_layer: string;
  source: number;
  target_layer: string;
  strength: number;
}

/** «Pesos permitidos» filtra las conexiones débiles, salvo las del camino de la variable en foco. */
export function edgeShown(edge: FocusEdge, minStrength: number, inFocus: boolean): boolean {
  return inFocus || edge.strength >= minStrength;
}

/**
 * Tramo «por ausencia»: la variable en foco vale 0, así que su aporte hacia delante (valor × peso) es 0. Se dibuja
 * discontinuo y sin pulso. Solo el tramo entrada → rama tabular; la secuencia entra a la GRU, que sí da señal.
 */
export function isAbsentEdge(edge: FocusEdge, focusIndex: number | null, focusValue: number | null | undefined): boolean {
  return focusIndex !== null && focusValue === 0 && edge.source_layer === "input"
    && edge.source === focusIndex && edge.target_layer === "projection";
}
