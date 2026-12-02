/**
 * Escala de 5 tonos fijos para el heatmap de habilidades y el mapa del Perú (D60, docs/diseno/frontend-v2.md §5.1).
 *
 * Reemplaza la escala continua de D59: los tonos medios (P ≈ 50-70 %) dejaban el número en ~4:1 con cualquier
 * color de texto. Estos 5 escalones saltan esa franja y todos cumplen ≥ 4,5:1 en ambos temas: los 3 claros
 * llevan texto `text` y los 2 intensos `on-primary` (medido con los valores de src/index.css; mínimo 4,72:1).
 */
export const HEAT_STEPS = [12, 24, 36, 90, 100] as const;

/** Escalón 0-4 por quintiles de value / max. Devuelve -1 para 0 (la celda queda en surface-2, sin número). */
export function heatStep(value: number, max: number): number {
  if (!(value > 0) || !(max > 0)) return -1;
  return Math.min(4, Math.max(0, Math.ceil((5 * value) / max) - 1));
}

/** Fondo y color de texto de un escalón: `tone` mezclado sobre `base` (tokens de tema). */
export function heatColors(step: number, tone: string, base: string) {
  const p = HEAT_STEPS[step]!;
  return {
    background: `color-mix(in srgb, var(--color-${tone}) ${p}%, var(--color-${base}))`,
    color: step < 3 ? "var(--color-text)" : "var(--color-on-primary)",
  };
}

/** Rangos enteros [desde, hasta] que caen en cada escalón para un máximo dado; null si el escalón queda vacío. */
export function heatRanges(max: number): Array<[number, number] | null> {
  return HEAT_STEPS.map((_, k) => {
    const lo = Math.floor((k * max) / 5) + 1;
    const hi = Math.floor(((k + 1) * max) / 5);
    return lo <= hi ? [lo, hi] : null;
  });
}
