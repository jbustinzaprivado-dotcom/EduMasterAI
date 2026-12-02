import { describe, expect, it } from "vitest";
import { edgeShown, isAbsentEdge, type FocusEdge } from "./traceFocus";

const fromInput = (source: number, strength = 0): FocusEdge =>
  ({ source_layer: "input", source, target_layer: "projection", strength });

describe("camino en foco (D62)", () => {
  it("el tramo de una variable en foco con valor 0 es «por ausencia»", () => {
    expect(isAbsentEdge(fromInput(8), 8, 0)).toBe(true);
  });

  it("solo es «por ausencia» si la variable en foco vale exactamente 0 y es su tramo hacia la rama tabular", () => {
    expect(isAbsentEdge(fromInput(8), 8, 0.4)).toBe(false); // con valor hay señal real
    expect(isAbsentEdge(fromInput(3), 8, 0)).toBe(false); // otra variable
    expect(isAbsentEdge(fromInput(8), null, 0)).toBe(false); // sin foco
    expect(isAbsentEdge({ source_layer: "input", source: 13, target_layer: "temporal", strength: 0.5 }, 13, 0)).toBe(false);
    expect(isAbsentEdge({ source_layer: "projection", source: 8, target_layer: "fusion", strength: 0 }, 8, 0)).toBe(false);
  });

  it("«Pesos permitidos» nunca oculta el camino en foco, aunque su fuerza sea 0", () => {
    const edge = fromInput(8, 0);
    expect(edgeShown(edge, 0.5, true)).toBe(true);
    expect(edgeShown(edge, 0.5, false)).toBe(false);
    expect(edgeShown(fromInput(2, 0.6), 0.5, false)).toBe(true);
    expect(edgeShown(edge, 0, false)).toBe(true); // sin filtro se ve todo
  });
});
