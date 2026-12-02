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
