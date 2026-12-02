import { expect, test } from "@playwright/test";
import { login } from "./helpers";

test("mapa mundial con los estudiantes DEMO en Sudamérica y vista del Perú (D47)", async ({ page }) => {
  await login(page, "ANDINO", "admin@andino.demo");
  const map = page.locator("section").filter({ hasText: "Mapa de progreso de aprendizaje" }).first();
  await expect(map.getByRole("img", { name: /Mapa mundial/ })).toBeVisible();
  const continents = map.getByRole("list", { name: "Estudiantes por continente" });
  await expect(continents.getByText("América del Sur")).toBeVisible();
  await expect(continents.getByText("Europa")).toBeVisible();
  await map.getByRole("tab", { name: "Perú" }).click();
  await expect(map.getByText("LIM", { exact: true })).toBeVisible();
});

test("la red neuronal aparece capa por capa y simula por capas (D48)", async ({ page }) => {
  await login(page, "ANDINO", "admin@andino.demo");
  const net = page.getByRole("img", { name: /^Arquitectura/ }).first();
  // La primera capa aparece de inmediato; la de salida, cuando la red termina de armarse.
  await expect(net.getByRole("button", { name: "Capa Entrada" })).toBeVisible();
  await expect(net.getByRole("button", { name: "Capa Cabezas de salida" })).toBeVisible({ timeout: 5000 });
  await page.getByRole("button", { name: "Simular" }).first().click();
  // Sin modelo publicado dice "SIMULACIÓN DEMO"; con modelo publicado, "Ilustración del recorrido de la inferencia".
  await expect(page.getByText(/SIMULACIÓN DEMO|Ilustración del recorrido/).first()).toBeVisible();
  await page.getByRole("button", { name: "Pausar" }).first().click();
});

test("recorrido real de una predicción por la red (D51)", async ({ page }) => {
  // El modelo quedó publicado en 06; el docente traza a Valeria (perfil en riesgo) con sus datos actuales.
  await login(page, "ANDINO", "docente@andino.demo");
  await page.getByRole("link", { name: "Red neuronal" }).click();
  const offering = page.getByLabel("Oferta", { exact: true });
  const py101 = await offering.locator("option", { hasText: "PY-101" }).first().getAttribute("value");
  await offering.selectOption(py101!);
  await page.getByLabel("Estudiante", { exact: true }).selectOption({ label: "Valeria Mendoza" });
  const trace = page.getByTestId("trace-svg");
  await expect(trace).toHaveAccessibleName(/Recorrido de la predicción de Valeria Mendoza: \d+ % de riesgo/);
  await expect(page.getByText(/Datos reales · modelo v/)).toBeVisible();
  // La señal llega a la salida: solo la cabeza C tiene valor; las otras están sin entrenar.
  const riskHead = trace.getByRole("button", { name: /Cabezas de salida, C · Riesgo de abandono: 0\.\d{3}/ });
  await expect(riskHead).toBeVisible({ timeout: 5000 });
  await expect(trace.getByRole("button", { name: "Cabezas de salida, A · Finalización: sin entrenar" })).toBeVisible();
  await riskHead.click();
  await expect(page.getByText("Recibe sobre todo de:")).toBeVisible();
  // Al terminar el recorrido, la salida muestra la probabilidad.
  await expect(trace.getByText(/C · Riesgo de abandono · \d+ %/)).toBeVisible({ timeout: 8000 });

  // Formas de ejecución (§4.10): camino guiado por el factor real, paso a paso y todas a la vez.
  await page.getByRole("button", { name: "Camino correcto" }).click();
  await expect(page.getByTestId("trace-guided-card")).toBeVisible();
  await expect(page.getByTestId("trace-focus")).toContainText(/Camino desde .+ \(-?\d\.\d\d\): \d+ neuronas hasta la salida/);
  await expect(trace.getByText(/C · Riesgo de abandono · \d+ %/)).toBeVisible({ timeout: 8000 });
  await page.getByRole("button", { name: "Paso a paso" }).click();
  await expect(page.getByText(/Paso 1 de \d+/)).toBeVisible();
  await page.getByRole("button", { name: "Siguiente capa" }).click();
  await expect(page.getByText(/Paso 2 de \d+/)).toBeVisible();
  await page.getByRole("button", { name: "Todas", exact: true }).click();
  await expect(page.getByTestId("trace-focus")).toHaveCount(0);
  // «Pesos permitidos» solo filtra conexiones de la vista; no cambia el modelo.
  await page.getByTestId("trace-min-strength").fill("0.3");
  await expect(page.getByTestId("trace-hidden-edges")).toContainText(/\d+ ocultas/);

  // D52: «Todos los estudiantes» recorre la red con el promedio del grupo.
  await page.getByLabel("Estudiante", { exact: true }).selectOption("todos");
  await expect(trace).toHaveAccessibleName(/Recorrido del grupo de \d+ estudiantes: \d+ % de riesgo promedio/);
  await expect(page.getByText(/^Alto: \d+$/)).toBeVisible();
  // Y «Ver la arquitectura» vuelve al plano de la red.
  await page.getByLabel("Estudiante", { exact: true }).selectOption("");
  await expect(page.getByRole("img", { name: /^Arquitectura/ })).toBeVisible();
});

async function traceValeria(page: import("@playwright/test").Page) {
  await login(page, "ANDINO", "docente@andino.demo");
  await page.getByRole("link", { name: "Red neuronal" }).click();
  const offering = page.getByLabel("Oferta", { exact: true });
  const py101 = await offering.locator("option", { hasText: "PY-101" }).first().getAttribute("value");
  await offering.selectOption(py101!);
  await page.getByLabel("Estudiante", { exact: true }).selectOption({ label: "Valeria Mendoza" });
  await expect(page.getByTestId("trace-svg")).toHaveAccessibleName(/Recorrido de la predicción de Valeria Mendoza/);
}

test("recorrido «Por turnos»: una variable tras otra en orden de aporte y se detiene al final (D60)", async ({ page }) => {
  await traceValeria(page);
  await page.getByRole("button", { name: "Por turnos" }).click();
  const label = page.getByTestId("trace-turn-label");
  await expect(label).toContainText(/^Variable 1 de (\d+): .+ \(-?\d\.\d\d\) · \d+ neuronas hasta la salida$/);
  const total = Number((await label.textContent())!.match(/de (\d+)/)![1]);
  expect(total).toBeGreaterThan(1);
  // Avanza solo (~3 s por variable a 1×) y se puede pausar.
  await expect(label).toContainText("Variable 2 de", { timeout: 8000 });
  await page.getByTestId("trace-play").click();
  await expect(page.getByTestId("trace-play")).toHaveText("Reanudar");
  const paused = await label.textContent();
  await page.waitForTimeout(1500);
  await expect(label).toHaveText(paused!);
  // A 2× termina con la última variable y no vuelve a empezar.
  await page.getByLabel("Velocidad").selectOption("2");
  await page.getByTestId("trace-play").click();
  await expect(page.getByTestId("trace-play")).toHaveText("Repetir", { timeout: 30000 });
  await expect(label).toContainText(`Variable ${total} de ${total}`);
});

test("«Por turnos» con movimiento reducido muestra cada camino completo y avanza con Siguiente (D60)", async ({ page }) => {
  await page.emulateMedia({ reducedMotion: "reduce" });
  await traceValeria(page);
  await page.getByRole("button", { name: "Por turnos" }).click();
  const label = page.getByTestId("trace-turn-label");
  await expect(label).toContainText("Variable 1 de");
  await expect(page.getByTestId("trace-svg").getByText(/C · Riesgo de abandono · \d+ %/)).toBeVisible();
  await page.waitForTimeout(4000);
  await expect(label).toContainText("Variable 1 de"); // sin animación no avanza solo
  await page.getByRole("button", { name: "Siguiente variable" }).click();
  await expect(label).toContainText("Variable 2 de");
  await page.getByRole("button", { name: "Variable anterior" }).click();
  await expect(label).toContainText("Variable 1 de");
});

test("el estudiante no ve el recorrido de su predicción (D22)", async ({ page }) => {
  await login(page, "ANDINO", "estudiante@andino.demo");
  await page.getByRole("link", { name: "Red neuronal" }).click();
  await expect(page.getByRole("heading", { name: "Arquitectura neuronal" })).toBeVisible();
  await expect(page.getByRole("img", { name: /^Arquitectura/ })).toBeVisible();
  await expect(page.getByLabel("Estudiante", { exact: true })).toHaveCount(0);
});

test("una variable en foco con valor 0 aporta «por ausencia» y no se oculta con el filtro (D62)", async ({ page }) => {
  // Los datos E2E de Valeria no tienen variables en 0: se ajusta la respuesta del recorrido para fijar el caso.
  // La primera entrada pasa a valer 0 (su aporte hacia la rama tabular es 0) y se marca como agregada (D61).
  let label = "";
  await page.route("**/api/v1/ml/enrollments/*/trace", async (route) => {
    const response = await route.fetch();
    const trace = await response.json();
    const input = trace.layers[0].nodes[0];
    label = input.label;
    Object.assign(input, { value: 0, intensity: 0, added: true });
    for (const e of trace.edges) if (e.source_layer === "input" && e.source === input.index) e.strength = 0;
    await route.fulfill({ response, json: trace });
  });
  await traceValeria(page);
  await expect(page.getByTestId("trace-principal-ring")).toHaveCount(1);
  await expect(page.getByTestId("trace-principal-label")).toHaveText("factor principal");

  await page.getByRole("button", { name: "Camino correcto" }).click();
  await page.locator("#trace-guided-variable").selectOption({ label });
  await expect(page.getByTestId("trace-focus")).toContainText(`Camino desde ${label} (0.00)`);
  const absent = page.getByTestId("trace-absent-edge");
  await expect(absent.first()).toBeAttached({ timeout: 8000 });
  await expect(absent.first()).toHaveAttribute("stroke-dasharray", "4 3");
  await expect(page.getByTestId("trace-absent-note")).toHaveText("Aporta por ausencia: el valor es 0");
  // «Pesos permitidos» al máximo: el tramo del camino en foco sigue dibujado.
  const before = await absent.count();
  await page.getByTestId("trace-min-strength").fill("0.5");
  await expect(absent).toHaveCount(before);
});
