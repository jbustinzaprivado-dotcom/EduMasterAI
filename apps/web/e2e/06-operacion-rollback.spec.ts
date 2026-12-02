import { expect, test } from "@playwright/test";
import { approveCandidateModel, login } from "./helpers";

test("operación: métricas reales frente a los objetivos de §10.5 (D41)", async ({ page }) => {
  await login(page, "ANDINO", "admin@andino.demo");
  await page.getByRole("link", { name: "Operación" }).click();
  await expect(page.getByRole("heading", { name: "Operación" })).toBeVisible();
  await expect(page.getByText("Latencia p95 (todas las rutas)")).toBeVisible();
  await expect(page.getByText("/api/v1/dashboard/summary").first()).toBeVisible();
});

test("vuelta atrás: retirar el modelo con motivo y volver a publicarlo (§16.3, D44)", async ({ page }) => {
  await login(page, "ANDINO", "admin@andino.demo");
  await page.getByRole("link", { name: "Modelos de IA" }).click();
  await expect(page.getByTestId("model-view-active")).toBeVisible();
  if (await page.getByText("Publicado en tu institución").count() === 0) await approveCandidateModel(page);
  await page.getByRole("button", { name: "Retirar" }).click();
  const confirm = page.getByRole("button", { name: "Sí, retirar" });
  await expect(confirm).toBeDisabled(); // el motivo es obligatorio
  await page.getByLabel("Motivo (obligatorio)").fill("Prueba E2E de rollback");
  await confirm.click();
  // Se vuelve a publicar para dejar la demo como estaba.
  await approveCandidateModel(page);
});
