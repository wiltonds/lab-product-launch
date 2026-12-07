"""Índice Vinga (0 a 100): 1 número, 1 motivo, 1 ação (porte de webapp/shared/indice.ts).

Quatro partes, cada uma de 0 a 100 (maior = mais a favor):
  mercado e sobrevivência → vêm dos dados públicos (marketScore de /v1/insights)
  bolso                   → folga nas contas, reserva da família e dinheiro para abrir
  preparo                 → experiência no ramo e fase do plano

Os pesos e tabelas ficam em PARAMETROS, que é a versão 1.0.0 do motor. A API grava a versão usada em
cada análise; uma versão nova (calibrada com os acompanhamentos) entra pela tabela versoes_motor sem
publicar o app. A metodologia pública está em docs/metodologia.md.
"""
from __future__ import annotations

import copy

from lab.financas import calcular_cenario
from lab.plano import _milhar, arred, js_str

VERSAO = "1.0.0"
RECOMECO = "Perdi o emprego e preciso de renda"
PARTES = ("mercado", "sobrevivencia", "bolso", "preparo")
TITULOS = {"mercado": "Mercado", "sobrevivencia": "Sobrevivência", "bolso": "Bolso", "preparo": "Preparo"}

PARAMETROS = {
    "pesos": {"mercado": 0.3, "sobrevivencia": 0.25, "bolso": 0.3, "preparo": 0.15},
    "pesos_recomeco": {"mercado": 0.25, "sobrevivencia": 0.2, "bolso": 0.4, "preparo": 0.15},
    "experiencia": {"Sim, mais de 2 anos": 90, "Sim, um pouco": 60, "Nunca trabalhei nisso": 25},
    "fase": {"Só tenho a ideia": 30, "Estou pesquisando e fazendo contas": 60, "Já estou procurando o ponto": 80, "Já abri e quero melhorar": 90},
    "bolso": {"folga": 0.5, "reserva": 0.3, "capital": 0.2, "folga_cheia": 0.5, "meses_reserva_cheia": 6},
    "preparo": {"experiencia": 0.6, "fase": 0.4},
    "faixas": [[75, "Vinga, com boas chances"], [55, "Vinga, com atenção"], [35, "Dá, mas ajuste antes de investir"], [0, "Ainda não: mude o plano antes"]],
}


def parametros_padrao() -> dict:
    return copy.deepcopy(PARAMETROS)


def clip(x: float) -> int:
    return arred(min(100, max(0, x)))


def rotulo(nota: float, par: dict = PARAMETROS) -> str:
    return next(t for corte, t in par["faixas"] if nota >= corte)


def bolso(data: dict, plano: dict | None, par: dict = PARAMETROS) -> dict:
    f, p, b = data["finance"], data["profile"], par["bolso"]
    r = None if plano else calcular_cenario(f, "intermediario")
    if plano:
        v = plano["resumo"]["vendasDiaParaRetirada"]
        need = v if v is not None and v != float("inf") else None
    else:
        need = r["breakEvenCustomersPerDay"]
    vendas = plano["alavancas"]["vendasDia"] if plano else f["customersPerDay"]
    folga = 0 if need is None or vendas <= 0 else 1 - need / vendas
    meses = p["reserve"] / p["personalMonthly"] if p["personalMonthly"] > 0 else 0
    capital = p["investable"] / max(1, plano["resumo"]["paraComecar"] if plano else f["initialInvestment"] + r["workingCapital"])
    notas = {"folga": clip(folga / b["folga_cheia"] * 100), "reserva": clip(meses / b["meses_reserva_cheia"] * 100), "capital": clip(capital * 100)}
    unidade = ((plano or {}).get("molde") or {}).get("unidadePlural") or "clientes"
    return {"score": clip(b["folga"] * notas["folga"] + b["reserva"] * notas["reserva"] + b["capital"] * notas["capital"]),
            "notas": notas, "need": need, "meses": meses, "unidade": unidade}


def preparo(data: dict, par: dict = PARAMETROS) -> int | None:
    e = par["experiencia"].get(data["profile"].get("experience", ""))
    s = par["fase"].get(data["profile"].get("stage", ""))
    if e is None and s is None:
        return None
    w = par["preparo"]
    return clip(w["experiencia"] * (50 if e is None else e) + w["fase"] * (50 if s is None else s))


def calcular_indice(data: dict, mercado: dict | None, plano: dict | None, par: dict = PARAMETROS) -> dict:
    """mercado = marketScore de /v1/insights ({market, survival}) ou None; plano = lab.plano.gerar_plano(...)."""
    b = bolso(data, plano, par)
    valores = {"mercado": (mercado or {}).get("market"), "sobrevivencia": (mercado or {}).get("survival"),
               "bolso": b["score"], "preparo": preparo(data, par)}
    pesos = par["pesos_recomeco"] if data["profile"].get("motivation") == RECOMECO else par["pesos"]
    soma = peso = 0.0
    for k in PARTES:
        if valores[k] is not None:
            soma += valores[k] * pesos[k]
            peso += pesos[k]
    nota = arred(soma / peso) if peso > 0 else 0
    # O motivo é a parte que mais tira pontos da nota (peso × distância de 100); empate mantém a ordem das partes.
    presentes = [k for k in PARTES if valores[k] is not None]
    pior = sorted(presentes, key=lambda k: pesos[k] * (100 - valores[k]), reverse=True)[0]
    motivo = _impedimento(data, plano) or _explicar(pior, b, data)
    return {"score": nota, "label": rotulo(nota, par), "partial": valores["mercado"] is None or valores["sobrevivencia"] is None,
            "parts": [{"id": k, "title": TITULOS[k], "score": valores[k]} for k in PARTES],
            "reason": motivo["reason"], "action": motivo["action"]}


def _impedimento(data: dict, plano: dict | None) -> dict | None:
    falta = -plano["resumo"]["sobraDoDinheiro"] if plano else 0
    if plano and falta > 0:
        risco = next((x["texto"] for x in plano["riscos"] if "não cobre" in x["texto"]), None)
        return {"reason": risco or f"O dinheiro não cobre abrir e aguentar 3 meses: faltam R$ {_milhar(arred(falta))}.",
                "action": plano["planoB"][0]["texto"] if plano["planoB"] else "Comece menor: corte o investimento para caber no que você tem."}
    p = data["profile"]
    if p.get("status") == "Sem trabalho no momento" and p["reserve"] <= 0:
        return {"reason": "Sem renda e sem reserva, qualquer mês fraco do negócio falta na mesa de casa.",
                "action": "Comece com o menor investimento possível e por encomenda, para ter renda já nas primeiras semanas."}
    return None


def _explicar(parte: str, b: dict, data: dict) -> dict:
    atv = data["idea"].get("activity")
    ramo = f"de {atv.lower()}" if atv else "desse tipo de negócio"
    if parte == "mercado":
        return {"reason": f"O mercado {ramo} em {data['idea'].get('municipality') or 'sua cidade'} está mais disputado do que o normal.",
                "action": "Visite 3 concorrentes e anote preço, fila e o que falta neles. Seu diferencial nasce daí."}
    if parte == "sobrevivencia":
        return {"reason": "Nesse ramo, na sua região, muitos fecham antes de completar 2 anos.",
                "action": "Converse com 2 pessoas que fecharam um negócio assim e pergunte o que deu errado."}
    if parte == "preparo":
        return {"reason": "Você ainda tem pouca experiência nesse tipo de negócio.",
                "action": "Trabalhe ou acompanhe uma semana num negócio do ramo antes de investir."}
    n = b["notas"]
    if n["folga"] <= n["reserva"] and n["folga"] <= n["capital"]:
        if b["need"] is None:
            reason = "Com esse preço, cada venda não cobre o próprio custo."
        else:
            reason = f"As contas ficam apertadas: você precisa de {js_str(arred(b['need'] * 10) / 10).replace('.', ',')} {b['unidade']} por dia para pagar tudo e a sua retirada."
        return {"reason": reason, "action": "Teste o preço: pergunte a 10 pessoas quanto pagariam e quantas vezes por mês viriam."}
    if n["reserva"] <= n["capital"]:
        m = int(b["meses"] // 1)
        return {"reason": "Você ainda não tem reserva para as contas da casa." if b["meses"] < 1 else f"Sua reserva cobre só {m} {'mês' if m == 1 else 'meses'} das contas da casa.",
                "action": "Separe a reserva da família antes de investir. A meta é 6 meses de contas."}
    return {"reason": "O dinheiro para abrir não cobre o investimento e o capital de giro.",
            "action": "Liste tudo o que precisa comprar e marque o que pode esperar ou ser usado."}
