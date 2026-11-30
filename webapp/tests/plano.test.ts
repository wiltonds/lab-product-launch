import { describe, expect, it } from "vitest";
import { DEFAULT_APP_DATA, type AppData } from "../shared/finance";
import { activityIdOf, alavancasIniciais, gerarPlano } from "../shared/plano";
import { computeIndice } from "../shared/indice";
import type { MunicipalInsights } from "../shared/insights";

function rita(): AppData {
  const d = structuredClone(DEFAULT_APP_DATA);
  d.profile = { ...d.profile, name: "Rita", investable: 10000, reserve: 0, personalMonthly: 1500, experience: "Sim, um pouco" };
  d.idea = { ...d.idea, activity: "Manicure e estética", municipality: "Campina Grande", municipalityCode: "2504009", municipalityUf: "PB", neighborhood: "Catole" };
  d.finance = { ...d.finance, rent: 0, operatingDays: 22 };   // como o cadastro deixa depois de escolher o ramo
  return d;
}

const insights: MunicipalInsights = {
  municipalityCode: "2504009", activityId: "estetica", modelVersion: "t", generatedAt: "2026-11-27",
  signals: [
    { id: "concorrencia", title: "Concorrência", verdict: "atencao", headline: "1 para cada 760 moradores", confidence: "OBSERVADO", source: "Receita Federal" },
    { id: "sobrevivencia", title: "Sobrevivência", verdict: "favoravel", headline: "76% seguem abertos após 2 anos", confidence: "ESTIMADO", source: "Receita Federal" },
    { id: "bairro", title: "No bairro Catolé", verdict: "atencao", headline: "9 negócios entre 600 empresas", confidence: "OBSERVADO", source: "Receita Federal", nearby: ["Bodocongó", "Liberdade"] },
  ],
  opportunities: { cities: [{ code: "1", name: "Queimadas", uf: "PB", active: 18, expected: 20 }], activities: [] },
  limitations: [],
};

describe("plano de negócio", () => {
  it("usa o molde do ramo, não os números iguais para todo negócio", () => {
    const a = alavancasIniciais(rita());
    expect(a.investimento).toBe(1500);   // manicure em casa, não R$ 30 mil
    expect(a.preco).toBe(35);
    expect(a.vendasDia).toBe(4);
    expect(a.aluguel).toBe(0);
  });

  it("fecha a conta da Rita com começo devagar", () => {
    const p = gerarPlano(rita(), insights);
    expect(p.resumo.paraComecar).toBe(1500 + 3 * 230);
    expect(Math.round(p.meses[2].sobra)).toBe(2234);   // 3.080 − 616 − 230
    expect(Math.round(p.meses[0].sobra)).toBe(756);
    expect(p.resumo.vendasDiaParaRetirada).toBeCloseTo(2.81, 2);
    expect(p.resumo.fecha).toBe(true);
    expect(p.meses).toHaveLength(12);
  });

  it("cenários em ordem e SWOT a partir dos dados", () => {
    const p = gerarPlano(rita(), insights);
    expect(p.cenarios[0].resultadoMes).toBeLessThan(p.cenarios[1].resultadoMes);
    expect(p.cenarios[1].resultadoMes).toBeLessThan(p.cenarios[2].resultadoMes);
    expect(p.swot.ameacas.some((x) => x.texto.includes("Concorrência"))).toBe(true);
    // Em casa: o Plano B aponta bairros da própria cidade, não outra cidade.
    expect(p.swot.oportunidades.some((x) => x.texto.includes("Bodocongó"))).toBe(true);
    expect(p.swot.oportunidades.some((x) => x.texto.includes("Queimadas"))).toBe(false);
    expect(p.planoB.some((x) => x.texto.includes("Bodocongó"))).toBe(true);
    expect(p.swot.fraquezas.some((x) => x.texto.includes("reserva"))).toBe(true);
  });

  it("avisa quando não fecha", () => {
    const d = rita();
    const p = gerarPlano(d, null, { ...alavancasIniciais(d), vendasDia: 1 });
    expect(p.resumo.fecha).toBe(false);
    expect(p.riscos.length).toBeGreaterThan(0);
    expect(p.resumo.retornoEmMeses).toBeNull();
  });

  it("ajustes do painel valem para o app todo", () => {
    const d = rita();
    d.plano = { ...alavancasIniciais(d), preco: 50 };
    expect(alavancasIniciais(d).preco).toBe(50);
    expect(gerarPlano(d, null).alavancas.preco).toBe(50);
  });

  it("caso João: lanchonete com ponto, sem dinheiro nem reserva, nunca trabalhou", () => {
    const d = structuredClone(DEFAULT_APP_DATA);
    d.profile = { ...d.profile, name: "João", investable: 10000, reserve: 0, personalMonthly: 3000, experience: "Nunca trabalhei nisso", status: "Sem trabalho no momento" };
    d.idea = { ...d.idea, activity: "Lanchonete", municipality: "Maceió", municipalityCode: "2704302", municipalityUf: "AL" };
    d.finance = { ...d.finance, rent: 1000, operatingDays: 26, customersPerDay: 25, averageTicket: 22 };   // 35 × 0,7 do iniciante
    const p = gerarPlano(d, null);
    expect(p.alavancas.ajudantes).toBe(0);
    // Sobra realista (antes: R$ 8.612/mês)
    const provavel = p.cenarios.find((c) => c.id === "provavel")!;
    expect(provavel.resultadoMes).toBeLessThan(4000);
    // Faltando dinheiro, a primeira saída é começar menor, com número
    expect(p.planoB[0].texto).toMatch(/comece em casa ou por entrega/);
    expect(p.planoB[0].texto).toMatch(/R\$ 7\.350/);   // 6.000 + 3 × 450
    // O maior risco é o dinheiro que falta, não o mercado disputado
    const ind = computeIndice(d, { market: 20, survival: 60 }, p);
    expect(ind.reason).toMatch(/não cobre/);
  });

  it("muito movimento para uma pessoa soma ajudante no custo", () => {
    const d = rita();
    d.idea.activity = "Lanchonete";
    d.finance = { ...d.finance, rent: 1000, customersPerDay: 40, averageTicket: 22 };
    const p = gerarPlano(d, null);
    expect(p.alavancas.ajudantes).toBe(1);
  });

  it("ideia escrita pela pessoa usa o molde do tipo de negócio e os CNAEs dela", () => {
    const d = rita();
    d.idea.activity = "Bicicletaria";
    d.idea.ideia = { id: "bicicletaria", nome: "Bicicletaria", plural: "bicicletarias", cnaes: ["9529104"], tipo: "agenda", unidade: "serviço", unidadePlural: "serviços", podeEmCasa: true, curado: true };
    expect(activityIdOf(d)).toBe("bicicletaria");          // a API devolve os dados de mercado desse conjunto de CNAEs
    const p = gerarPlano(d, null);
    expect(p.molde?.unidadePlural).toBe("serviços");
    expect(p.alavancas.investimento).toBe(2500);           // em casa, molde genérico de quem atende
    expect(p.passos.length).toBe(4);
  });

  it("ideia sem par nos dados: só as contas, sem pedir dados de mercado", () => {
    const d = rita();
    d.idea.activity = "Consultoria de casamento";
    d.idea.ideia = { id: "livre", nome: "Consultoria de casamento", plural: "negócios como o seu", cnaes: [], tipo: "agenda", curado: false, semDados: true };
    expect(activityIdOf(d)).toBeUndefined();
    expect(gerarPlano(d, null).resumo.paraComecar).toBeGreaterThan(0);
  });
});
