import { insightsApiUrl } from "./insights";
import type { TipoMolde } from "./moldes";

/** A ideia que a pessoa escreveu, já ligada às atividades oficiais (CNAE) que disputam o mesmo cliente. */
export type IdeiaEscolhida = {
  id: string;              // ideia curada ("acai") ou CNAE oficial ("cnae-9529104"); é o que a API usa nos dados de mercado
  nome: string;
  plural: string;
  cnaes: string[];
  tipo?: TipoMolde;        // ausente quando veio da lista oficial: a pessoa escolhe
  unidade?: string;
  unidadePlural?: string;
  podeEmCasa?: boolean;
  curado: boolean;
  textoDigitado?: string;  // o que a pessoa escreveu (vira curadoria: ideias que mais pedem e ainda não temos)
  semDados?: boolean;      // "usar minha ideia assim mesmo": sem dados de mercado, só as contas
  /** Números de partida próprios da ideia (ex.: geladinho custa R$ 4, não R$ 18). Sem isso, vale o genérico do tipo. */
  numeros?: Partial<Pick<import("./moldes").Molde, "ticket" | "vendasDia" | "capacidade" | "diasMes" | "custoVariavel" | "investimento" | "fixos">>;
};

/**
 * Busca na API: primeiro ideias curadas (com sinônimos), depois a lista oficial de atividades da Receita.
 * Devolve null quando a API não respondeu (ex.: acordando no plano gratuito): não é o mesmo que "não achou".
 */
export async function buscarIdeias(texto: string, signal?: AbortSignal): Promise<(IdeiaEscolhida & { confianca: number })[] | null> {
  const base = insightsApiUrl();
  if (!base || texto.trim().length < 2) return [];
  const ctrl = new AbortController();
  const t = setTimeout(() => ctrl.abort(), 25000);   // a API gratuita leva até ~30 s para acordar
  signal?.addEventListener("abort", () => ctrl.abort());
  try {
    const r = await fetch(`${base}/v1/ideias?busca=${encodeURIComponent(texto.trim())}&limite=6`, { signal: ctrl.signal });
    return r.ok ? await r.json() : null;
  } catch {
    return signal?.aborted ? [] : null;
  } finally {
    clearTimeout(t);
  }
}

/** Como explicar cada tipo de negócio para quem escolhe da lista oficial. */
export const TIPOS: { tipo: TipoMolde; titulo: string; exemplo: string; unidade: string; unidadePlural: string }[] = [
  { tipo: "agenda", titulo: "Atendo clientes", exemplo: "serviço com hora marcada: cabelo, conserto, aula", unidade: "atendimento", unidadePlural: "atendimentos" },
  { tipo: "unidade", titulo: "Faço e vendo", exemplo: "produção própria: comida, doce, roupa sob medida", unidade: "venda", unidadePlural: "vendas" },
  { tipo: "revenda", titulo: "Compro e revendo", exemplo: "loja: roupas, bebidas, cosméticos", unidade: "venda", unidadePlural: "vendas" },
];
