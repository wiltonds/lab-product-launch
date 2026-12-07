/**
 * Prova de paridade TypeScript × Python (motor do plano e Índice Vinga).
 *
 * Roda o código do app (shared/plano.ts, shared/indice.ts, shared/moldes.ts) em cenários fixos e grava:
 *   - lab/moldes.json                         → os moldes que o Python usa (uma fonte só, gerada daqui)
 *   - tests/fixtures/paridade_plano.json      → entrada + plano + índice esperados para cada cenário
 * O teste tests/test_decisao.py exige que o Python devolva exatamente o mesmo.
 *
 * Rodar (depois de python tests/fixtures/gerar_insights.py):
 *   cd webapp && pnpm exec tsx scripts/paridade.ts
 */
import { readFileSync, writeFileSync } from "node:fs";
import { resolve } from "node:path";
import { DEFAULT_APP_DATA, mergeAppData, type AppData } from "../shared/finance";
import { computeIndice, RECOMECO } from "../shared/indice";
import type { MunicipalInsights } from "../shared/insights";
import { CUSTO_AJUDANTE, FATOR_INICIANTE, todosMoldes } from "../shared/moldes";
import { alavancasIniciais, gerarPlano, type Alavancas } from "../shared/plano";

const raiz = resolve(__dirname, "..", "..");
const insights: Record<string, MunicipalInsights> = JSON.parse(readFileSync(resolve(raiz, "tests/fixtures/insights_reais.json"), "utf-8"));

type Cenario = { nome: string; data: AppData; insights: string | null; alavancas?: Alavancas; semPlano?: boolean };

const d = (p: Partial<AppData>) => mergeAppData(DEFAULT_APP_DATA, p);
const P = DEFAULT_APP_DATA.profile, I = DEFAULT_APP_DATA.idea, F = DEFAULT_APP_DATA.finance;
const arapiraca = { ...I, municipality: "Arapiraca", municipalityCode: "2700300", municipalityUf: "AL" };

const cenarios: Cenario[] = [
  { nome: "padrao sem dados", data: d({}), insights: null },
  { nome: "padrao sem plano", data: d({}), insights: null, semPlano: true },
  { nome: "lanchonete iniciante", insights: "lanchonete_arapiraca",
    data: d({ profile: { ...P, experience: "Nunca trabalhei nisso", stage: "Só tenho a ideia", investable: 20000 }, idea: { ...arapiraca, activity: "Lanchonete" } }) },
  { nome: "lanchonete recomeco", insights: "lanchonete_arapiraca",
    data: d({ profile: { ...P, motivation: RECOMECO, experience: "Sim, um pouco", stage: "Estou pesquisando e fazendo contas", investable: 20000, reserve: 3000 }, idea: { ...arapiraca, activity: "Lanchonete" } }) },
  { nome: "salao em casa experiente", insights: "salao_maceio_bairro",
    data: d({ profile: { ...P, experience: "Sim, mais de 2 anos", stage: "Já estou procurando o ponto", investable: 15000, reserve: 20000 },
              idea: { ...I, activity: "Salão de beleza", neighborhood: "PONTA VERDE" }, finance: { ...F, rent: 0 } }) },
  { nome: "oficina sem dinheiro", insights: "oficina_maceio",
    data: d({ profile: { ...P, experience: "Sim, um pouco", investable: 5000, reserve: 2000 }, idea: { ...I, activity: "Oficina mecânica" } }) },
  { nome: "sem trabalho sem reserva", insights: "barbearia_arapiraca",
    data: d({ profile: { ...P, status: "Sem trabalho no momento", reserve: 0, investable: 50000, experience: "Sim, um pouco" }, idea: { ...arapiraca, activity: "Barbearia" }, finance: { ...F, rent: 0 } }) },
  { nome: "contas apertadas", insights: "lanchonete_arapiraca",
    data: d({ profile: { ...P, experience: "Sim, um pouco", stage: "Estou pesquisando e fazendo contas", investable: 60000, reserve: 30000 },
              idea: { ...arapiraca, activity: "Lanchonete" }, finance: { ...F, customersPerDay: 3, averageTicket: 20 } }) },
  { nome: "contas apertadas sem plano", insights: "lanchonete_arapiraca", semPlano: true,
    data: d({ profile: { ...P, experience: "Sim, um pouco", stage: "Estou pesquisando e fazendo contas" }, idea: { ...arapiraca, activity: "Lanchonete" }, finance: { ...F, customersPerDay: 3 } }) },
  { nome: "ideia curada generica", insights: null,
    data: d({ profile: { ...P, experience: "Sim, um pouco", investable: 9000, reserve: 500, personalMonthly: 1800 },
              idea: { ...I, activity: "Açaí no copo", ideia: { id: "acai", nome: "Açaí no copo", plural: "açaís", cnaes: ["5611203"], tipo: "unidade", unidade: "copo", unidadePlural: "copos", podeEmCasa: true, curado: true, numeros: { ticket: 12, vendasDia: 40 } } } }) },
  { nome: "ideia sem dados", insights: null,
    data: d({ idea: { ...I, activity: "Bicicletaria", ideia: { id: "bicicletaria", nome: "Bicicletaria", plural: "bicicletarias", cnaes: [], tipo: "agenda", curado: false, semDados: true } } }) },
  { nome: "alavancas ajustadas sem margem", insights: "barbearia_arapiraca",
    data: d({ idea: { ...arapiraca, activity: "Barbearia" } }),
    alavancas: { preco: 10, vendasDia: 8, diasMes: 24, custoVariavel: 100, fixos: 300, aluguel: 0, retirada: 1500, investimento: 3000, ajudantes: 0 } },
  { nome: "barbearia respondeu preco", insights: "barbearia_arapiraca",
    data: d({ profile: { ...P, experience: "Sim, mais de 2 anos", stage: "Já abri e quero melhorar", investable: 80000, reserve: 40000, personalMonthly: 4000 },
              idea: { ...arapiraca, activity: "Barbearia" }, finance: { ...F, averageTicket: 40, customersPerDay: 25, employees: 1 } }) },
  { nome: "mercado parcial", insights: "oficina_maceio",
    data: d({ profile: { ...P, experience: "Sim, um pouco" }, idea: { ...I, activity: "Oficina mecânica" } }) },
];

// Um cenário com a nota de mercado faltando (cidade sem modelo): mesmo insights, marketScore com nulos.
insights["oficina_sem_nota"] = { ...insights["oficina_maceio"], marketScore: { market: null, survival: 55 } };
cenarios[cenarios.length - 1].insights = "oficina_sem_nota";

const saida = cenarios.map((c) => {
  const ins = c.insights ? insights[c.insights] : null;
  const alav = c.alavancas ?? alavancasIniciais(c.data);
  const plano = c.semPlano ? null : gerarPlano(c.data, ins, alav);
  const indice = computeIndice(c.data, ins?.marketScore ?? null, plano);
  return { nome: c.nome, data: c.data, insights: c.insights, alavancas: c.alavancas ?? null, semPlano: !!c.semPlano, plano, indice };
});

writeFileSync(resolve(raiz, "lab/moldes.json"),
  JSON.stringify({ gerado_por: "webapp/scripts/paridade.ts", custo_ajudante: CUSTO_AJUDANTE, fator_iniciante: FATOR_INICIANTE, moldes: todosMoldes() }, null, 1) + "\n");
// Infinity vira null no JSON (o Python faz o mesmo na resposta da API).
writeFileSync(resolve(raiz, "tests/fixtures/paridade_plano.json"),
  JSON.stringify({ insights: { oficina_sem_nota: insights["oficina_sem_nota"] }, cenarios: saida }, null, 1) + "\n");
console.log(saida.map((s) => `${s.nome}: ${s.indice.score} · ${s.indice.reason}`).join("\n"));
