/**
 * Testes de tela do Vinga, como uma pessoa no celular.
 * Roda em Android (Chrome) e iPhone (Safari) — ver playwright.config.ts.
 * O Supabase é simulado: os leads e eventos ficam só na memória do teste.
 */
import { expect, test, type Locator, type Page } from "@playwright/test";

type Envio = { url: string; corpo: any };

/** Supabase falso + captura do window.open (botão do WhatsApp). Devolve o que o app tentou gravar. */
async function prepara(page: Page): Promise<Envio[]> {
  const envios: Envio[] = [];
  await page.route("https://supabase.teste/**", async (route) => {
    const req = route.request();
    if (req.method() === "POST") envios.push({ url: req.url(), corpo: req.postDataJSON() });
    await route.fulfill({ status: 201, contentType: "application/json", body: "[]" });
  });
  await page.addInitScript(() => {
    (window as any).__abertos = [];
    window.open = ((u: string) => { (window as any).__abertos.push(String(u)); return null; }) as typeof window.open;
  });
  return envios;
}

/** O texto visível (o app mantém telas escondidas montadas por baixo). */
const vis = (page: Page, texto: string | RegExp): Locator =>
  page.getByText(texto, { exact: typeof texto === "string" }).filter({ visible: true }).first();

async function semRolagemLateral(page: Page) {
  const [largura, tela] = await page.evaluate(() => [document.documentElement.scrollWidth, window.innerWidth]);
  expect(largura, "a página não pode rolar para o lado no celular").toBeLessThanOrEqual(tela + 1);
}

async function foto(page: Page, nome: string) {
  await test.info().attach(nome, { body: await page.screenshot({ fullPage: true }), contentType: "image/png" });
}

type Jornada = { negocio?: string; ideia?: { texto: string; opcao: string | RegExp; tipo?: string; digitando?: { texto: string; ve: string } }; bairro?: string };

/** Do "Olá" até a tela de vendas (passo 8). */
async function ateVendas(page: Page, j: Jornada) {
  await page.goto("/?origem=teste-e2e");
  await expect(vis(page, "Começar")).toBeVisible({ timeout: 5_000 });
  await expect(vis(page, "Vamos tirar o seu negócio do papel.")).toBeVisible();
  await semRolagemLateral(page);
  await foto(page, "01-ola");
  await vis(page, "Começar").click();

  // 1. Nome: sem nome não avança
  await vis(page, "Continuar").click();
  await expect(page).toHaveURL(/onboarding/);
  await page.getByRole("textbox", { name: "Seu nome" }).fill("João");
  await vis(page, "Continuar").click();

  // 2 e 3. Motivo e fase
  await vis(page, "Perdi o emprego e preciso de renda").click();
  await vis(page, "Só tenho a ideia").click();

  // 4. Negócio: um dos 8 quadrados ou a ideia escrita
  if (j.negocio) {
    await vis(page, j.negocio).click();
  } else if (j.ideia) {
    if (j.ideia.digitando) {   // no meio da palavra a busca já sugere
      await page.getByRole("textbox", { name: "Escreva sua ideia de negócio" }).fill(j.ideia.digitando.texto);
      await expect(vis(page, j.ideia.digitando.ve)).toBeVisible();
      await foto(page, "04-ideia-digitando");
    }
    await page.getByRole("textbox", { name: "Escreva sua ideia de negócio" }).fill(j.ideia.texto);
    await vis(page, j.ideia.opcao).click();
    if (j.ideia.tipo) await vis(page, j.ideia.tipo).click();   // ideia sem par: a pessoa diz como o negócio funciona
  }

  // 5. Experiência
  await vis(page, "Nunca trabalhei nisso").click();

  // 6. Estado, cidade (busca sem acento) e bairro
  await page.getByRole("button", { name: "Alagoas" }).filter({ visible: true }).first().click();
  await page.getByRole("textbox", { name: "Buscar cidade de Alagoas" }).fill("macei");
  await vis(page, "Maceió").click();
  await vis(page, j.bairro ?? "Pular, ainda não sei o bairro").click();

  // 7. Dinheiro para investir
  await vis(page, "Até R$ 10 mil").click();
  await expect(vis(page, "Como você imagina as vendas?")).toBeVisible();
  await semRolagemLateral(page);
  await foto(page, "08-vendas");
}

/** Do passo 8 até o resultado, testando a mensagem de erro do último passo. */
async function ateResultado(page: Page) {
  await vis(page, "Continuar").click();
  await vis(page, "Cerca de R$ 1.000").click();

  await vis(page, "Ver minha análise").click();
  await expect(vis(page, /Escolha a sua reserva/)).toBeVisible();

  await vis(page, "Sem trabalho no momento").click();
  await vis(page, "Não tenho").click();
  await vis(page, "Até R$ 1.500").click();
  await vis(page, /Aceito os termos/).click();
  await semRolagemLateral(page);
  await foto(page, "10-seguranca");
  await vis(page, "Ver minha análise").click();
  await expect(vis(page, "ÍNDICE VINGA")).toBeVisible();
}

test("João, lanchonete: cadastro, nota, troca do plano pelo contato e WhatsApp", async ({ page }) => {
  const envios = await prepara(page);
  await ateVendas(page, { negocio: "Lanchonete", bairro: "Benedito Bentes" });
  await expect(vis(page, /em vendas por mês/)).toBeVisible();
  await ateResultado(page);

  // Resultado: com R$ 10 mil e um ponto alugado, o motivo da nota tem de ser o dinheiro que falta
  await expect(vis(page, /Ainda não: mude o plano antes|Dá, mas ajuste antes de investir/)).toBeVisible();
  await expect(vis(page, /O dinheiro não cobre abrir e aguentar 3 meses: faltam R\$/)).toBeVisible();
  await expect(vis(page, /AO VIVO|SALVO/)).toBeVisible({ timeout: 90_000 });   // dados da cidade chegaram
  await expect(page.getByText(/Nota parcial/).filter({ visible: true })).toHaveCount(0);
  await expect(vis(page, /NO BAIRRO BENEDITO BENTES/i)).toBeVisible();
  await semRolagemLateral(page);
  await foto(page, "11-resultado");

  // A troca: o plano completo pede nome e WhatsApp
  await vis(page, "Ver meu plano completo").click();
  await expect(vis(page, /Receba o plano completo da sua lanchonete em Maceió/)).toBeVisible();
  await expect(page.getByRole("textbox", { name: "Seu nome" }).filter({ visible: true })).toHaveValue("João");
  await vis(page, "Ver meu plano completo").click();
  await expect(vis(page, "Informe seu WhatsApp.")).toBeVisible();
  await expect(vis(page, "Marque para receber o plano.")).toBeVisible();
  await semRolagemLateral(page);
  await foto(page, "12-troca-com-erros");

  await page.getByRole("textbox", { name: "Seu WhatsApp" }).filter({ visible: true }).fill("82991234567");
  await expect(page.getByRole("textbox", { name: "Seu WhatsApp" }).filter({ visible: true })).toHaveValue("(82) 9 9123-4567");
  await vis(page, /Aceito receber meu plano/).click();
  await vis(page, "Ver meu plano completo").click();
  await expect(vis(page, "SIMULE: MEXA NOS NÚMEROS")).toBeVisible();
  await semRolagemLateral(page);
  await foto(page, "13-plano");

  // O lead foi enviado com o que importa (e só para o Supabase simulado)
  const lead = envios.find((e) => e.url.includes("/rest/v1/leads"))?.corpo;
  expect(lead, "o app precisa enviar o lead").toBeTruthy();
  expect(lead).toMatchObject({ nome: "João", whatsapp: "82991234567", aceita_contato: true, origem: "teste-e2e", atividade: "Lanchonete", municipio: "Maceió" });
  const eventos = envios.filter((e) => e.url.includes("/rest/v1/eventos")).map((e) => e.corpo.evento);
  expect(eventos).toEqual(expect.arrayContaining(["abriu", "comecou", "resultado", "lead"]));

  // Botão do WhatsApp abre a conversa com a mensagem pronta
  await vis(page, "Receber meu plano no WhatsApp").click();
  const abertos: string[] = await page.evaluate(() => (window as any).__abertos);
  expect(abertos.at(-1)).toMatch(/^https:\/\/wa\.me\/55\d{10,11}\?text=/);
  expect(decodeURIComponent(abertos.at(-1)!.split("?text=")[1])).toContain("lanchonete em Maceió");

  // Mexer no preço muda as contas
  const antes = await vis(page, /sobra no mês 3/).locator("..").innerText();
  await page.getByLabel("Aumentar Preço").filter({ visible: true }).first().click();
  await expect.poll(async () => vis(page, /sobra no mês 3/).locator("..").innerText()).not.toBe(antes);

  // O logo leva ao início
  await page.getByRole("link", { name: "Ir para o início" }).filter({ visible: true }).first().click();
  await expect(vis(page, "ÍNDICE VINGA")).toBeVisible();
});

test("Ideia escrita: geladinho começa em R$ 4, não no preço de açaí", async ({ page }) => {
  await prepara(page);
  await ateVendas(page, { ideia: { texto: "geladinho gourmet", opcao: "Geladinho e sacolé", digitando: { texto: "sorve", ve: "Açaí e sorvete" } } });
  await expect(vis(page, "R$ 4")).toBeVisible();
  await expect(page.getByText("R$ 18", { exact: true }).filter({ visible: true })).toHaveCount(0);
});

test("Ideia escrita sem par: dá para seguir só com as contas", async ({ page }) => {
  await prepara(page);
  await ateVendas(page, { ideia: { texto: "aluguel de patinete elétrico na orla", opcao: /Usar "aluguel de patinete elétrico na orla" assim mesmo/, tipo: "Atendo clientes" } });
  await expect(vis(page, /em vendas por mês/)).toBeVisible();
});

test("Teste com clientes recusa números impossíveis", async ({ page }) => {
  await prepara(page);
  await page.goto("/sales-test");
  await page.getByRole("textbox", { name: "Quantos dias durou?" }).fill("3");
  await page.getByRole("textbox", { name: "Quantas pessoas você abordou?" }).fill("10");
  await page.getByRole("textbox", { name: "Quantas demonstraram interesse?" }).fill("15");
  await page.getByRole("textbox", { name: "Quantas disseram que comprariam?" }).fill("0");
  await page.getByRole("textbox", { name: "Quantas efetivamente compraram?" }).fill("0");
  await vis(page, "Salvar teste").click();
  await expect(vis(page, "Não pode ser maior que as pessoas abordadas.")).toBeVisible();
  await expect(page).toHaveURL(/sales-test/);
  await semRolagemLateral(page);
  await foto(page, "teste-com-clientes-erro");
});

test("Abrindo uma página direto pelo link, o voltar leva ao início", async ({ page }) => {
  await prepara(page);
  await page.goto("/privacy");
  await expect(vis(page, "Seus dados pertencem a você.")).toBeVisible();
  await page.getByRole("button", { name: "Voltar" }).filter({ visible: true }).first().click();
  await expect(vis(page, "Começar")).toBeVisible();
});
