import { defineConfig, devices } from "@playwright/test";

/**
 * Sobe a API (dados reais de data/publicado) e o site já montado (webapp/dist) e testa em dois celulares.
 * O Supabase é simulado nos testes (ver telas.spec.ts): nenhum lead ou evento vai para o banco de verdade.
 */
export default defineConfig({
  testDir: ".",
  timeout: 120_000,
  expect: { timeout: 30_000 },
  retries: process.env.CI ? 1 : 0,
  workers: 2,
  reporter: [["list"], ["html", { open: "never" }]],
  use: {
    baseURL: "http://127.0.0.1:4173",
    screenshot: "on",
    video: "retain-on-failure",
    trace: "retain-on-failure",
    locale: "pt-BR",
  },
  projects: [
    { name: "Android", use: { ...devices["Pixel 7"] } },
    { name: "iPhone", use: { ...devices["iPhone 13"] } },
  ],
  webServer: [
    {
      command: "python -m uvicorn api.main:app --port 8000",
      cwd: "..",
      url: "http://127.0.0.1:8000/health",
      timeout: 300_000,
      reuseExistingServer: !process.env.CI,
    },
    {
      command: "npx --yes serve@14.2.4 ../webapp/dist -l 4173 --no-clipboard",
      url: "http://127.0.0.1:4173",
      timeout: 120_000,
      reuseExistingServer: !process.env.CI,
    },
  ],
});
