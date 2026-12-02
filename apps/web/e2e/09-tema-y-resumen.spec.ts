import { expect, test, type Page } from "@playwright/test";
import { login } from "./helpers";

/** Frontend v2 (D57, D58): tema claro/oscuro con botón y Resumen sin desplazamiento horizontal. */

async function panelsWithOverflow(page: Page) {
  return page.evaluate(() => {
    const bad: string[] = [];
    for (const panel of Array.from(document.querySelectorAll<HTMLElement>("main section.panel"))) {
      const name = panel.querySelector("h2")?.textContent ?? "(panel sin título)";
      if (panel.scrollWidth > panel.clientWidth + 1) bad.push(`${name}: el panel desborda`);
      for (const el of Array.from(panel.querySelectorAll<HTMLElement>("*"))) {
        const ox = getComputedStyle(el).overflowX;
        if ((ox === "auto" || ox === "scroll") && el.scrollWidth > el.clientWidth + 1) bad.push(`${name}: ${el.tagName} con barra horizontal`);
      }
    }
    return bad;
  });
}

for (const [rol, email] of [["docente", "docente@andino.demo"], ["administración", "admin@andino.demo"]] as const) {
  for (const width of [1024, 1366]) {
    test(`Resumen de ${rol} sin desplazamiento horizontal a ${width} px`, async ({ page }) => {
      await page.setViewportSize({ width, height: 800 });
      await login(page, "ANDINO", email);
      await expect(page.getByText("Indicadores detallados")).toBeVisible();
      await expect(page.locator("main .animate-pulse")).toHaveCount(0, { timeout: 15_000 }); // datos cargados
      expect(await panelsWithOverflow(page)).toEqual([]);
      expect(await page.evaluate(() => document.documentElement.scrollWidth <= window.innerWidth)).toBe(true);
    });
  }
}

test("el Resumen de administración usa las variantes compactas", async ({ page }) => {
  await login(page, "ANDINO", "admin@andino.demo");
  const skills = page.getByTestId("heatmap-compact");
  await expect(skills).toBeVisible();
  expect(await skills.locator("tbody tr").count()).toBeLessThanOrEqual(6);
  await expect(skills.locator("abbr[title='principiante']")).toHaveText("P");
  await expect(page.getByTestId("metrics-compact").or(page.getByText("Sin datos aún"))).toBeVisible();
});

test("el botón de tema cambia el tema y se recuerda al recargar", async ({ page }) => {
  await page.goto("/login");
  const html = page.locator("html");
  await expect(html).toHaveAttribute("data-theme", "light"); // claro por defecto
  await page.getByRole("button", { name: "Cambiar a tema oscuro" }).click();
  await expect(html).toHaveAttribute("data-theme", "dark");
  await login(page, "ANDINO", "docente@andino.demo");
  await expect(html).toHaveAttribute("data-theme", "dark");
  await page.reload();
  await expect(html).toHaveAttribute("data-theme", "dark");
  expect(await page.evaluate(() => localStorage.getItem("edumaster.theme"))).toBe("dark");
  await expect(page.locator('meta[name="theme-color"]')).toHaveAttribute("content", /141318/i);
  await page.getByRole("button", { name: "Cambiar a tema claro" }).click();
  await expect(html).toHaveAttribute("data-theme", "light");
  await page.reload();
  await expect(html).toHaveAttribute("data-theme", "light");
});
