"""Paridade TypeScript × Python: o plano e o Índice Vinga calculados na API são os mesmos do app.

Os valores esperados saem do próprio código do app (webapp/scripts/paridade.ts) rodado sobre respostas
reais de /v1/insights (tests/fixtures/insights_reais.json). Se alguém mudar a regra de um lado só, este
teste quebra. Para regenerar depois de uma mudança intencional nos dois lados:
    python tests/fixtures/gerar_insights.py && (cd webapp && pnpm exec tsx scripts/paridade.ts)
"""
import json
import math
from pathlib import Path

import pytest

from lab.decisao import calcular_indice, clip, parametros_padrao, rotulo
from lab.plano import alavancas_iniciais, brl, gerar_plano, num1

FIX = Path(__file__).parent / "fixtures"
PARIDADE = json.loads((FIX / "paridade_plano.json").read_text(encoding="utf-8"))
INSIGHTS = json.loads((FIX / "insights_reais.json").read_text(encoding="utf-8")) | PARIDADE["insights"]


def como_json(x):
    """O que o app recebe: Infinity vira null, como no JSON.stringify."""
    if isinstance(x, float) and not math.isfinite(x):
        return None
    if isinstance(x, dict):
        return {k: como_json(v) for k, v in x.items()}
    if isinstance(x, list):
        return [como_json(v) for v in x]
    return x


def igual(py, ts, caminho="$"):
    if isinstance(ts, dict):
        assert isinstance(py, dict) and set(py) == set(ts), f"{caminho}: chaves {sorted(set(py) ^ set(ts))}"
        for k in ts:
            igual(py[k], ts[k], f"{caminho}.{k}")
    elif isinstance(ts, list):
        assert isinstance(py, list) and len(py) == len(ts), f"{caminho}: tamanho {len(py)} × {len(ts)}"
        for i, (a, b) in enumerate(zip(py, ts)):
            igual(a, b, f"{caminho}[{i}]")
    elif isinstance(ts, (int, float)) and not isinstance(ts, bool):
        assert isinstance(py, (int, float)) and not isinstance(py, bool), f"{caminho}: {py!r} × {ts!r}"
        assert math.isclose(py, ts, rel_tol=1e-12, abs_tol=1e-9), f"{caminho}: {py!r} × {ts!r}"
    else:
        assert py == ts, f"{caminho}: {py!r} × {ts!r}"


@pytest.mark.parametrize("c", PARIDADE["cenarios"], ids=[c["nome"] for c in PARIDADE["cenarios"]])
def test_paridade_com_o_app(c):
    ins = INSIGHTS[c["insights"]] if c["insights"] else None
    plano = None if c["semPlano"] else gerar_plano(c["data"], ins, c["alavancas"] or alavancas_iniciais(c["data"]))
    indice = calcular_indice(c["data"], (ins or {}).get("marketScore"), plano)
    igual(como_json(plano), c["plano"], "plano")
    igual(indice, c["indice"], "indice")


def test_cenarios_cobrem_os_caminhos_da_regra():
    """Os cenários precisam passar por cada motivo possível; senão a paridade não prova muita coisa."""
    motivos = " | ".join(c["indice"]["reason"] for c in PARIDADE["cenarios"])
    for trecho in ("não cobre", "Sem renda e sem reserva", "disputado", "contas ficam apertadas"):
        assert trecho in motivos, trecho
    assert any(c["plano"] and c["plano"]["resumo"]["vendasDiaParaRetirada"] is None for c in PARIDADE["cenarios"]), "falta cenário sem margem"
    assert any(c["indice"]["partial"] for c in PARIDADE["cenarios"]) and any(not c["indice"]["partial"] for c in PARIDADE["cenarios"])


def test_formatacao_igual_ao_app():
    assert brl(7110) == "R$ 7.110" and brl(-1234.5) == "−R$ 1.235" and brl(0.5) == "R$ 1"
    assert num1(3.25) == "3,3" and num1(4) == "4" and num1(1234.51) == "1.234,6" and num1(float("inf")) == "—"
    assert clip(74.5) == 75 and clip(-3) == 0 and clip(140) == 100


def test_pesos_vem_dos_parametros():
    """A versão do motor muda o resultado sem mudar código: é assim que a calibração entra."""
    c = next(c for c in PARIDADE["cenarios"] if c["nome"] == "barbearia respondeu preco")
    ins = INSIGHTS[c["insights"]]
    plano = gerar_plano(c["data"], ins, alavancas_iniciais(c["data"]))
    par = parametros_padrao()
    par["pesos"] = {"mercado": 1.0, "sobrevivencia": 0.0, "bolso": 0.0, "preparo": 0.0}
    so_mercado = calcular_indice(c["data"], ins["marketScore"], plano, par)
    assert so_mercado["score"] == ins["marketScore"]["market"]
    assert rotulo(80) == "Vinga, com boas chances" and rotulo(20) == "Ainda não: mude o plano antes"
