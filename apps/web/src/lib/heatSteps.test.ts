import { describe, expect, it } from "vitest";
import { heatColors, heatRanges, heatStep, HEAT_STEPS } from "./heatSteps";

describe("heatStep (D60)", () => {
  it("asigna el escalón por quintiles de value / max", () => {
    expect(heatStep(1, 10)).toBe(0);
    expect(heatStep(2, 10)).toBe(0);
    expect(heatStep(3, 10)).toBe(1);
    expect(heatStep(6, 10)).toBe(2);
    expect(heatStep(8, 10)).toBe(3);
    expect(heatStep(10, 10)).toBe(4);
    expect(heatStep(0.81, 1)).toBe(4);
  });
  it("devuelve -1 para cero o sin máximo", () => {
    expect(heatStep(0, 10)).toBe(-1);
    expect(heatStep(3, 0)).toBe(-1);
  });
});

describe("heatColors", () => {
  it("usa texto oscuro en los 3 tonos claros y on-primary en los 2 intensos", () => {
    expect(HEAT_STEPS.map((_, k) => heatColors(k, "violet", "surface").color)).toEqual([
      "var(--color-text)", "var(--color-text)", "var(--color-text)", "var(--color-on-primary)", "var(--color-on-primary)",
    ]);
    expect(heatColors(4, "teal", "surface").background).toBe("color-mix(in srgb, var(--color-teal) 100%, var(--color-surface))");
  });
});

describe("heatRanges", () => {
  it("reparte los enteros 1..max entre los 5 escalones sin solaparse", () => {
    expect(heatRanges(10)).toEqual([[1, 2], [3, 4], [5, 6], [7, 8], [9, 10]]);
    expect(heatRanges(3)).toEqual([null, [1, 1], null, [2, 2], [3, 3]]);
    for (const max of [1, 3, 7, 10, 23]) {
      const ranges = heatRanges(max);
      for (let n = 1; n <= max; n++) {
        const r = ranges[heatStep(n, max)];
        expect(r && n >= r[0] && n <= r[1]).toBe(true);
      }
    }
  });
});
