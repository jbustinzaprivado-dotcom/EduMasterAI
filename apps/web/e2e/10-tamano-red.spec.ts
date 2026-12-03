import { expect, test } from "@playwright/test";
import { login } from "./helpers";

// D64: el ML Engineer puede cambiar las neuronas de la red; por defecto se usa el tamaño recomendado (12/16).
test.describe("Tamaño de la red configurable (D64)", () => {
  test("el asistente propone el tamaño recomendado y permite uno experimental", async ({ page }) => {
    await login(page, "ANDINO", "ml@andino.demo");
    await page.goto("/modelos");
    await page.getByTestId("source-catalog").click();
    await page.getByTestId("dataset-catalog-item").first().click();
    await page.getByTestId("wizard-step-2").getByRole("button", { name: "Continuar" }).click();

    const size = page.getByTestId("gru-size");
    await expect(size).toBeVisible();
    await expect(page.getByTestId("gru-hidden")).toHaveValue("12");
    await expect(page.getByTestId("gru-fusion")).toHaveValue("16");
    await expect(size.getByText("Recomendado", { exact: true })).toBeVisible();

    // Fuera de rango: no deja entrenar.
    await page.getByTestId("gru-hidden").fill("1");
    await expect(size.getByRole("alert")).toBeVisible();
    await expect(page.getByTestId("train-catalog")).toBeDisabled();

    // Tamaño experimental válido: se entrena y queda escrito en el candidato.
    await page.getByTestId("gru-hidden").fill("4");
    await page.getByTestId("gru-fusion").fill("6");
    await expect(size.getByText("Experimental", { exact: true })).toBeVisible();
    await page.getByTestId("train-catalog").click();
    await expect(page.getByTestId("train-success")).toBeVisible({ timeout: 30_000 });

    // Volver al recomendado restaura 12/16.
    await page.getByTestId("gru-size-reset").click();
    await expect(page.getByTestId("gru-hidden")).toHaveValue("12");
    await expect(page.getByTestId("gru-fusion")).toHaveValue("16");

    // La logística no tiene capas ocultas: el control desaparece.
    await page.getByTestId("kind-logistic").click();
    await expect(size).toBeHidden();
  });
});
