import { expect, type Page } from "@playwright/test";

export const PASSWORD = process.env.E2E_PASSWORD ?? "ClaveE2E-2026";

/** Inicia sesión como lo haría una persona: escribe en el formulario y pulsa "Entrar". */
export async function login(page: Page, org: string, email: string) {
  await page.goto("/login");
  await page.getByLabel("Código de institución").fill(org);
  await page.getByLabel("Correo").fill(email);
  await page.getByLabel("Contraseña").fill(PASSWORD);
  await page.getByRole("button", { name: "Entrar" }).click();
  await expect(page.getByRole("navigation", { name: "Módulos" })).toBeVisible();
}

export async function logout(page: Page) {
  await page.getByRole("button", { name: "Perfil" }).click();
  await page.getByRole("button", { name: "Cerrar sesión" }).click();
  await expect(page).toHaveURL(/\/login$/);
}

/** Modelos de IA: el candidato está en la vista «Candidatos»; se abre su ficha, se aprueba y se vuelve a «Publicado». */
export async function approveCandidateModel(page: Page) {
  await page.getByTestId("model-view-candidates").click();
  await page.getByRole("button", { name: /Ver ficha/ }).first().click();
  await expect(page.getByText("Candidato · requiere aprobación")).toBeVisible();
  await page.getByRole("button", { name: "Aprobar publicación" }).click();
  await page.getByRole("button", { name: "Sí, aprobar" }).click();
  await expect(page.getByTestId("model-view-active")).toContainText("(1)", { timeout: 20_000 }); // la lista se actualiza al terminar de cargar el catálogo DEMO
  await page.getByTestId("model-view-active").click();
  await expect(page.getByText("Publicado en tu institución")).toBeVisible();
}
