import { Moon, Sun } from "lucide-react";
import { useCallback, useEffect, useState } from "react";
import { cx } from "../components/ui";

/** Tema claro/oscuro (D57). Claro por defecto; la elección se guarda en localStorage. public/theme-init.js lo aplica al cargar. */
export type Theme = "light" | "dark";
export const THEME_KEY = "edumaster.theme";

function current(): Theme {
  return document.documentElement.getAttribute("data-theme") === "dark" ? "dark" : "light";
}

export function applyTheme(theme: Theme) {
  document.documentElement.setAttribute("data-theme", theme);
  const bg = getComputedStyle(document.documentElement).getPropertyValue("--t-bg").trim();
  if (bg) document.querySelector('meta[name="theme-color"]')?.setAttribute("content", bg);
  try {
    localStorage.setItem(THEME_KEY, theme);
  } catch {
    /* almacenamiento bloqueado: el tema vale solo para esta visita */
  }
  window.dispatchEvent(new CustomEvent("edumaster:theme", { detail: theme }));
}

export function useTheme() {
  const [theme, setTheme] = useState<Theme>(current);
  useEffect(() => {
    const sync = () => setTheme(current());
    window.addEventListener("edumaster:theme", sync);
    return () => window.removeEventListener("edumaster:theme", sync);
  }, []);
  const toggle = useCallback(() => applyTheme(current() === "dark" ? "light" : "dark"), []);
  return { theme, toggle };
}

export function ThemeToggle({ className }: { className?: string }) {
  const { theme, toggle } = useTheme();
  const dark = theme === "dark";
  const Icon = dark ? Sun : Moon;
  return (
    <button type="button" onClick={toggle} aria-label={dark ? "Cambiar a tema claro" : "Cambiar a tema oscuro"}
      title={dark ? "Cambiar a tema claro" : "Cambiar a tema oscuro"}
      className={cx("rounded-lg border border-line p-2 text-muted hover:text-cyan", className)}>
      <Icon className="size-4" aria-hidden />
    </button>
  );
}

// --- Texto legible sobre una mezcla de colores (heatmap y mapa del Perú, D59) ---

type Rgb = [number, number, number];

function readToken(name: string): Rgb {
  const v = getComputedStyle(document.documentElement).getPropertyValue(`--t-${name}`).trim().replace("#", "");
  if (v.length !== 6) return [128, 128, 128];
  return [0, 2, 4].map((i) => parseInt(v.slice(i, i + 2), 16)) as Rgb;
}

function luminance([r, g, b]: Rgb) {
  const f = (c: number) => { const s = c / 255; return s <= 0.03928 ? s / 12.92 : ((s + 0.055) / 1.055) ** 2.4; };
  return 0.2126 * f(r) + 0.7152 * f(g) + 0.0722 * f(b);
}

const ratio = (a: Rgb, b: Rgb) => { const [x, y] = [luminance(a), luminance(b)].sort((m, n) => n - m); return (x! + 0.05) / (y! + 0.05); };

/**
 * Devuelve una función que, para `color-mix(tone P%, base)`, elige entre `on-primary` y `text` el de mayor contraste.
 * Lee los valores reales del tema activo, así que sigue funcionando si se afina la paleta.
 */
export function useContrastText() {
  const { theme } = useTheme();
  return useCallback((tone: string, base: string, p: number) => {
    const a = readToken(tone);
    const b = readToken(base);
    const mixed = a.map((c, i) => Math.round(c * (p / 100) + b[i]! * (1 - p / 100))) as Rgb;
    return ratio(readToken("on-primary"), mixed) > ratio(readToken("text"), mixed) ? "var(--color-on-primary)" : "var(--color-text)";
  }, [theme]); // se recalcula al cambiar de tema
}
