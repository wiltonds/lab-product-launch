"""Motor do plano de negócio (porte de webapp/shared/plano.ts e moldes.ts).

Cruza as respostas da pessoa, os dados da cidade (resposta de /v1/insights) e o molde do ramo, e devolve
o plano: resumo, 12 meses, cenários, SWOT, riscos, plano B e canvas. Cálculo puro, sem tela.

Paridade: tests/test_decisao.py compara este módulo com o TypeScript em cenários fixos
(tests/fixtures/paridade_plano.json, gerado por webapp/scripts/paridade.ts). Os moldes vêm de
lab/moldes.json, gerado pelo mesmo script, para haver uma fonte só durante a migração.
"""
from __future__ import annotations

import json
import math
import re
from pathlib import Path

_M = json.loads((Path(__file__).parent / "moldes.json").read_text(encoding="utf-8"))
MOLDES: list[dict] = _M["moldes"]
CUSTO_AJUDANTE: float = _M["custo_ajudante"]
INF = math.inf

CENARIOS = [
    {"id": "pessimista", "nome": "Se vender menos", "demanda": 0.7, "preco": 0.9},
    {"id": "provavel", "nome": "Mais provável", "demanda": 1, "preco": 1},
    {"id": "otimista", "nome": "Se vender mais", "demanda": 1.3, "preco": 1.1},
]
ROTULOS_APP = {"Lanchonete": "lanchonete", "Restaurante pequeno": "restaurante", "Marmitaria": "marmitaria",
               "Barbearia": "barbearia", "Salão de beleza": "salao", "Manicure e estética": "estetica",
               "Oficina mecânica": "oficina", "Lava-jato e serviços": "servicos-auto"}


# ---------- formatação idêntica ao app (toLocaleString pt-BR) ----------

def arred(x: float) -> int:
    """Math.round do JavaScript: metade vai para cima (o round do Python arredonda para o par)."""
    return int(math.floor(x + 0.5))


def _milhar(n: int) -> str:
    return f"{n:,}".replace(",", ".")


def brl(n: float) -> str:
    return ("−R$ " if n < 0 else "R$ ") + _milhar(arred(abs(n)))


def num1(n: float) -> str:
    if not math.isfinite(n):
        return "—"
    x = math.ceil(n * 10) / 10
    s = f"{x:,.1f}"
    if s.endswith(".0"):
        s = s[:-2]
    return s.replace(",", "§").replace(".", ",").replace("§", ".")


def js_str(x: float) -> str:
    """String(x) do JavaScript para números comuns (3.3 → '3.3', 4.0 → '4')."""
    return str(int(x)) if float(x).is_integer() else repr(float(x))


# ---------- moldes ----------

def molde_de(atividade_id: str | None) -> dict | None:
    return next((m for m in MOLDES if m["id"] == atividade_id), None)


def molde_generico(ideia: dict) -> dict:
    tipo = ideia.get("tipo") or "agenda"
    base = {
        "agenda": {"ticket": 60, "vendasDia": 5, "capacidade": 6, "diasMes": 22, "custoVariavel": 20, "investimento": {"casa": 2500, "ponto": 12000}, "fixos": {"casa": 250, "ponto": 800}},
        "unidade": {"ticket": 18, "vendasDia": 25, "capacidade": 25, "diasMes": 26, "custoVariavel": 45, "investimento": {"casa": 4000, "ponto": 18000}, "fixos": {"casa": 400, "ponto": 1200}},
        "revenda": {"ticket": 50, "vendasDia": 12, "capacidade": 25, "diasMes": 26, "custoVariavel": 60, "investimento": {"casa": 5000, "ponto": 25000}, "fixos": {"casa": 250, "ponto": 1000}},
        "mensalidade": {"ticket": 60, "vendasDia": 5, "capacidade": 6, "diasMes": 22, "custoVariavel": 20, "investimento": {"casa": 2500, "ponto": 12000}, "fixos": {"casa": 250, "ponto": 800}},
    }[tipo]
    base.update(ideia.get("numeros") or {})
    un = ideia.get("unidade") or ("atendimento" if tipo == "agenda" else "venda")
    unp = ideia.get("unidadePlural") or ("atendimentos" if tipo == "agenda" else "vendas")
    pode = ideia.get("podeEmCasa")
    if tipo == "revenda":
        passos = ["Cotar com 3 fornecedores e calcular a margem de cada produto", "Abrir MEI e ver o alvará da prefeitura",
                  "Vender para 20 conhecidos antes de comprar estoque grande", "Teste de 2 semanas: o que gira e o que encalha"]
    elif tipo == "unidade":
        passos = ["Calcular o custo de cada produto (ingredientes, embalagem)", "Abrir MEI e ver as regras da prefeitura",
                  "Vender para 20 conhecidos por encomenda", "Teste de 2 semanas e ajuste do preço"]
    else:
        passos = [f"Definir o preço de cada {un} olhando 3 concorrentes", "Abrir MEI e montar o perfil no WhatsApp Business",
                  f"Fazer 5 {unp} com desconto em troca de indicação", "Teste de 2 semanas: meta de clientes por dia"]
    return {
        "id": ideia["id"], "tipo": tipo, "unidade": un, "unidadePlural": unp, **base,
        "podeEmCasa": pode if pode is not None else tipo != "revenda",
        "rampa": [0.4, 0.7, 1], "passos": passos,
        "canvas": {
            "clientes": "Moradores do bairro e indicações", "proposta": "Atendimento próximo, preço justo e confiança",
            "canais": "WhatsApp, Instagram e indicação", "relacionamento": "Contato direto e atendimento pós-venda",
            "recursos": "Estoque e fornecedores" if tipo == "revenda" else "Habilidade da pessoa e ferramentas",
            "atividades": "Comprar bem, expor e vender" if tipo == "revenda" else "Produzir ou atender e divulgar",
            "parcerias": "Fornecedores e negócios vizinhos",
        },
        "calibrado": False,
    }


def atividade_id(data: dict) -> str | None:
    ideia, rotulo = data["idea"].get("ideia"), data["idea"].get("activity", "")
    if ideia and ideia.get("nome") == rotulo:
        return None if ideia.get("semDados") else ideia["id"]
    return ROTULOS_APP.get(rotulo)


def molde_da_ideia(data: dict) -> dict | None:
    m = molde_de(atividade_id(data))
    if m is not None:
        return m
    ideia = data["idea"].get("ideia")
    return molde_generico(ideia) if ideia and ideia.get("nome") == data["idea"].get("activity") else None


# ---------- alavancas e plano ----------

def alavancas_de_partida(data: dict) -> dict:
    m = molde_da_ideia(data)
    f = data["finance"]
    em_casa = f["rent"] == 0 and (m["podeEmCasa"] if m else True)
    respondeu = f["averageTicket"] != 45 or f["customersPerDay"] != 12   # 45/12 eram os padrões antigos
    return {
        "preco": f["averageTicket"] if respondeu or not m else m["ticket"],
        "vendasDia": f["customersPerDay"] if respondeu or not m else m["vendasDia"],
        "diasMes": f["operatingDays"] or (m["diasMes"] if m else 0) or 22,
        "custoVariavel": m["custoVariavel"] if m else f["variableCostPercent"],
        "fixos": (m["fixos"]["casa"] if em_casa else m["fixos"]["ponto"]) if m else f["energy"] + f["water"] + f["internet"],
        "aluguel": 0 if em_casa else f["rent"],
        "retirada": f["ownerPay"],
        "investimento": (m["investimento"]["casa"] if em_casa else m["investimento"]["ponto"]) if m and f["initialInvestment"] == 30000 else f["initialInvestment"],
        "ajudantes": max(0, math.ceil((f["customersPerDay"] if respondeu else m["vendasDia"]) / m["capacidade"]) - 1) if m else (f.get("employees") or 0),
    }


def alavancas_iniciais(data: dict) -> dict:
    return data.get("plano") or alavancas_de_partida(data)


def bairros_menos_disputados(insights: dict | None) -> list[str]:
    s = next((x for x in (insights or {}).get("signals", []) if x.get("id") == "bairro"), None)
    return list((s or {}).get("nearby") or [])[:3]


def _cidades(insights: dict | None) -> list[dict]:
    return list(((insights or {}).get("opportunities") or {}).get("cities") or [])


def gerar_plano(data: dict, insights: dict | None, alav: dict | None = None) -> dict:
    m = molde_da_ideia(data)
    a = alav or alavancas_iniciais(data)
    p = data["profile"]
    margem = a["preco"] * (1 - a["custoVariavel"] / 100)
    custo = a["fixos"] + a["aluguel"] + (a.get("ajudantes") or 0) * CUSTO_AJUDANTE
    cheio = a["preco"] * a["vendasDia"] * a["diasMes"]
    rampa = m["rampa"] if m else [0.4, 0.7, 1]

    capital_giro = 3 * custo
    para_comecar = a["investimento"] + capital_giro
    sem_retirada = custo / margem / a["diasMes"] if margem > 0 and a["diasMes"] > 0 else INF
    com_retirada = (custo + a["retirada"]) / margem / a["diasMes"] if margem > 0 and a["diasMes"] > 0 else INF

    meses, caixa = [], p["investable"] - a["investimento"]
    for i in range(1, 13):
        vendas = cheio * (rampa[i - 1] if i <= 3 else 1)
        cv = vendas * a["custoVariavel"] / 100
        sobra = vendas - cv - custo
        resultado = sobra - a["retirada"]
        caixa += resultado
        meses.append({"mes": i, "vendas": vendas, "custoVariavel": cv, "fixos": custo, "sobra": sobra,
                      "retirada": a["retirada"], "resultado": resultado, "caixa": caixa})

    acumulado, retorno = 0.0, None
    for i in range(1, 37):
        acumulado += cheio * (rampa[i - 1] if i <= 3 else 1) * (1 - a["custoVariavel"] / 100) - custo - a["retirada"]
        if acumulado >= a["investimento"]:
            retorno = i
            break

    sobra_dinheiro = p["investable"] - para_comecar
    guardado = max(0, sobra_dinheiro) + max(0, p["reserve"])
    resumo = {"paraComecar": para_comecar, "capitalGiro": capital_giro, "vendasDiaParaRetirada": com_retirada,
              "vendasDiaSemRetirada": sem_retirada, "sobraMes3": meses[2]["sobra"], "fecha": com_retirada <= a["vendasDia"],
              "folga": a["vendasDia"] - com_retirada, "sobraDoDinheiro": sobra_dinheiro,
              "mesesDeCasa": guardado / p["personalMonthly"] if p["personalMonthly"] > 0 else None, "retornoEmMeses": retorno}

    cenarios = []
    for c in CENARIOS:
        vm = a["preco"] * c["preco"] * a["vendasDia"] * c["demanda"] * a["diasMes"]
        cenarios.append({"id": c["id"], "nome": c["nome"], "vendasMes": vm,
                         "resultadoMes": vm * (1 - a["custoVariavel"] / 100) - custo - a["retirada"]})

    mercado = None
    if insights:
        sinais = []
        for s in insights["signals"]:
            x = {"titulo": s["title"], "manchete": s["headline"]}
            if "detail" in s:
                x["detalhe"] = s["detail"]
            if "comparison" in s:
                x["comparacao"] = s["comparison"]
            sinais.append(x | {"tom": s["verdict"], "fonte": s["source"]})
        mercado = {"sinais": sinais, "menosDisputadas": [c["name"] for c in _cidades(insights)[:3]],
                   "bairrosMenosDisputados": bairros_menos_disputados(insights), "limitacoes": insights["limitations"]}

    canvas = []
    if m:
        cv = m["canvas"]
        canvas = [{"bloco": "Clientes", "texto": cv["clientes"]}, {"bloco": "Proposta de valor", "texto": cv["proposta"]},
                  {"bloco": "Canais", "texto": cv["canais"]}, {"bloco": "Relacionamento", "texto": cv["relacionamento"]},
                  {"bloco": "Receita", "texto": f"{brl(a['preco'])} por {m['unidade']}"}, {"bloco": "Recursos", "texto": cv["recursos"]},
                  {"bloco": "Atividades", "texto": cv["atividades"]}, {"bloco": "Parcerias", "texto": cv["parcerias"]},
                  {"bloco": "Custos", "texto": f"{js_str(a['custoVariavel'])}% em cada venda; {brl(custo)} fixos por mês"}]

    riscos, plano_b = _riscos(data, insights, a, resumo, m)
    idea = data["idea"]
    return {
        "negocio": idea.get("activity") or "Seu negócio", "cidade": idea.get("municipality", ""),
        "uf": idea.get("municipalityUf") or "", "bairro": idea.get("neighborhood") or "",
        "emCasa": a["aluguel"] == 0, "molde": m, "alavancas": a, "resumo": resumo, "meses": meses, "cenarios": cenarios,
        "mercado": mercado, "swot": _swot(data, insights, a, resumo, m), "riscos": riscos, "planoB": plano_b,
        "passos": m["passos"] if m else [], "canvas": canvas,
    }


def _item(texto: str, fonte: str | None = None) -> dict:
    return {"texto": texto} if fonte is None else {"texto": texto, "fonte": fonte}


def _swot(data, insights, a, r, m) -> dict:
    forcas, fraquezas, oport, ameacas = [], [], [], []
    p, idea = data["profile"], data["idea"]
    exp = p.get("experience", "")
    un = m["unidadePlural"] if m else "vendas"
    if re.search("2 anos", exp):
        forcas.append(_item("Experiência de mais de 2 anos no ramo"))
    elif re.search("pouco", exp):
        forcas.append(_item("Já tem alguma experiência no ramo"))
    elif exp:
        fraquezas.append(_item("Nunca trabalhou no ramo: aprenda antes de investir alto"))
    if a["aluguel"] == 0:
        forcas.append(_item("Começa em casa: custo fixo baixo e risco menor"))
    if r["fecha"] and r["folga"] >= 1:
        forcas.append(_item(f"Folga de {num1(r['folga'])} {un} por dia acima do necessário"))
    if not r["fecha"]:
        fraquezas.append(_item(f"Precisa de {num1(r['vendasDiaParaRetirada'])} {un} por dia e espera {num1(a['vendasDia'])}"))
    if p["reserve"] <= 0:
        fraquezas.append(_item("Sem reserva para as contas da casa"))
    if r["sobraDoDinheiro"] < 0:
        fraquezas.append(_item(f"Faltam {brl(-r['sobraDoDinheiro'])} para abrir e aguentar 3 meses"))
    for s in (insights or {}).get("signals", []):
        it = _item(f"{s['title']}: {s['headline']}", s["source"])
        if s["verdict"] == "favoravel":
            oport.append(it)
        elif s["verdict"] in ("risco", "atencao"):
            ameacas.append(it)
    viz = bairros_menos_disputados(insights)
    if viz:
        oport.append(_item(f"Bairros de {idea.get('municipality', '')} com menos concorrência: {', '.join(viz)}", "Receita Federal (CNPJ)"))
    cid = _cidades(insights)
    if cid and a["aluguel"] > 0:
        uf = idea.get("municipalityUf")
        oport.append(_item(f"Cidades {'de ' + uf + ' ' if uf else ''}com menos concorrência para o ramo: {', '.join(c['name'] for c in cid[:3])}",
                           "Receita Federal (CNPJ) e IBGE"))
    return {"forcas": forcas, "fraquezas": fraquezas, "oportunidades": oport, "ameacas": ameacas}


def _riscos(data, insights, a, r, m) -> tuple[list, list]:
    riscos, plano_b = [], []
    p, idea = data["profile"], data["idea"]
    un = m["unidadePlural"] if m else "vendas"
    if not r["fecha"]:
        riscos.append(_item(f"O movimento que você espera não paga a sua retirada ({num1(a['vendasDia'])} de {num1(r['vendasDiaParaRetirada'])} {un}/dia)."))
    if r["sobraDoDinheiro"] < 0:
        riscos.append(_item(f"O dinheiro não cobre abrir e aguentar 3 meses: faltam {brl(-r['sobraDoDinheiro'])}."))
    if r["mesesDeCasa"] is not None and r["mesesDeCasa"] < 3:
        riscos.append(_item("A reserva sustenta a casa por menos de 3 meses: negócio novo demora a pagar o dono."))
    sinais = (insights or {}).get("signals", [])
    conc = next((s for s in sinais if s.get("id") == "concorrencia"), None)
    if conc and conc["verdict"] != "favoravel":
        riscos.append(_item(f"Concorrência: {conc['headline']}.", conc["source"]))
    sob = next((s for s in sinais if s.get("id") == "sobrevivencia"), None)
    if sob and sob["verdict"] == "risco":
        riscos.append(_item(f"Sobrevivência baixa no ramo: {sob['headline']}.", sob["source"]))
    if r["sobraDoDinheiro"] < 0 and a["aluguel"] > 0 and m and m["podeEmCasa"]:
        menor = m["investimento"]["casa"] + 3 * m["fixos"]["casa"]
        plano_b.append(_item(
            f"Com {brl(p['investable'])}, comece em casa ou por entrega: {brl(menor)} para abrir e aguentar 3 meses. Alugue o ponto quando passar de {num1(m['capacidade'] * 0.8)} {un} por dia."
            if p["investable"] >= menor else
            f"Comece em casa ou por entrega ({brl(menor)} para abrir e aguentar 3 meses) e junte o que falta vendendo por encomenda."))
    elif r["sobraDoDinheiro"] < 0:
        plano_b.append(_item("Comece menor: corte o investimento para caber no seu dinheiro e deixe 3 meses de contas guardados antes de abrir."))
    meta = max(1, arred(a["vendasDia"] * 0.5))
    plano_b.append(_item(f"Teste de 2 semanas: se vier menos de {meta} {un} por dia, mude uma coisa só (preço, público ou bairro) e teste de novo."))
    viz = bairros_menos_disputados(insights)
    if a["aluguel"] == 0 and viz:
        plano_b.append(_item(f"Divulgue e atenda também nos bairros com menos concorrência: {', '.join(viz)}."))
    if a["aluguel"] > 0 and viz:
        plano_b.append(_item(f"Antes de assinar o aluguel, compare pontos nos bairros com menos concorrência: {', '.join(viz)}."))
    cid = _cidades(insights)
    if a["aluguel"] > 0 and not viz and cid:
        plano_b.append(_item(f"Se a cidade estiver disputada, compare com cidades do estado com menos concorrência: {' ou '.join(c['name'] for c in cid[:2])}."))
    if a["aluguel"] > 0 and m and m["podeEmCasa"] and r["sobraDoDinheiro"] >= 0:
        plano_b.append(_item("Comece em casa ou a domicílio e só alugue o ponto quando a agenda lotar."))
    return riscos, plano_b
