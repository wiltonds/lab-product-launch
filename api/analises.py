"""Análises: a entrada da pessoa entra, o plano e o Índice Vinga saem, e tudo fica guardado com versão.

Rotas (todas exigem X-Vinga-Sessao ou o token de login; ver api/identidade.py):
    POST /v1/analises                         ciclo completo: entender a ideia → mercado → contas → decisão → guardar
    GET  /v1/analises                         histórico (da conta, ou da sessão anônima)
    GET  /v1/analises/{id}                    reabre exatamente o que foi mostrado
    POST /v1/analises/vincular                passa as análises da sessão anônima para a conta
    POST /v1/analises/{id}/testes-venda       registra um teste de vendas
    POST /v1/analises/{id}/acompanhamentos    resposta de 6, 12 ou 24 meses (só logado)
    POST /v1/consentimentos                   aceite com versão do termo (só logado)
    POST /v1/consentimentos/{tipo}/revogar

A entrada segue o formato que o app já guarda (AppData em webapp/shared/finance.ts). Campos que identificam
a pessoa (nome, WhatsApp, e-mail) são descartados na validação e nunca chegam ao banco.
"""
from __future__ import annotations

import math
import time
from typing import Literal

from fastapi import APIRouter, Depends, HTTPException, Query, Request
from pydantic import BaseModel, ConfigDict, Field

from api.banco import Conflito
from api.identidade import Identidade, identidade
from lab.decisao import calcular_indice
from lab.plano import alavancas_iniciais, atividade_id, gerar_plano

router = APIRouter()
DINHEIRO = Field(0, ge=0, le=100_000_000)


def _m():
    import api.main as m   # tardio: api.main inclui este router
    return m


def como_json(x):
    """Infinity e NaN viram null, como no JSON.stringify do app."""
    if isinstance(x, float) and not math.isfinite(x):
        return None
    if isinstance(x, dict):
        return {k: como_json(v) for k, v in x.items()}
    if isinstance(x, list):
        return [como_json(v) for v in x]
    return x


# ---------- entrada (mesmos nomes do app) ----------

class _Base(BaseModel):
    model_config = ConfigDict(extra="ignore")   # o app pode mandar o AppData inteiro; o resto é descartado


class Perfil(_Base):
    motivation: str = Field("", max_length=80)
    stage: str = Field("", max_length=80)
    experience: str = Field("", max_length=80)
    status: str = Field("", max_length=80)
    investable: float = DINHEIRO
    reserve: float = DINHEIRO
    personalMonthly: float = DINHEIRO


class Numeros(_Base):
    ticket: float | None = Field(None, ge=0, le=1_000_000)
    vendasDia: float | None = Field(None, ge=0, le=10_000)
    capacidade: float | None = Field(None, gt=0, le=10_000)
    diasMes: float | None = Field(None, ge=0, le=31)
    custoVariavel: float | None = Field(None, ge=0, le=100)
    investimento: dict[Literal["casa", "ponto"], float] | None = None
    fixos: dict[Literal["casa", "ponto"], float] | None = None


class IdeiaEscolhida(_Base):
    id: str = Field(..., min_length=1, max_length=60)
    nome: str = Field(..., min_length=1, max_length=80)
    plural: str = Field("", max_length=80)
    cnaes: list[str] = Field(default_factory=list, max_length=20)
    tipo: Literal["agenda", "unidade", "mensalidade", "revenda"] | None = None
    unidade: str | None = Field(None, max_length=40)
    unidadePlural: str | None = Field(None, max_length=40)
    podeEmCasa: bool | None = None
    curado: bool = False
    semDados: bool | None = None
    numeros: Numeros | None = None


class Ideia(_Base):
    activity: str = Field("", max_length=80)
    municipality: str = Field("", max_length=80)
    municipalityCode: str = Field("", pattern=r"^([0-9]{7})?$")
    municipalityUf: str | None = Field(None, max_length=2)
    neighborhood: str | None = Field(None, max_length=80)
    ideia: IdeiaEscolhida | None = None


class Financas(_Base):
    initialInvestment: float = Field(30000, ge=0, le=100_000_000)
    rent: float = Field(1800, ge=0, le=10_000_000)
    energy: float = Field(350, ge=0, le=10_000_000)
    water: float = Field(120, ge=0, le=10_000_000)
    internet: float = Field(100, ge=0, le=10_000_000)
    employees: float = Field(0, ge=0, le=10_000_000)
    ownerPay: float = Field(1500, ge=0, le=10_000_000)
    variableCostPercent: float = Field(30, ge=0, le=100)
    averageTicket: float = Field(45, ge=0, le=1_000_000)
    customersPerDay: float = Field(12, ge=0, le=10_000)
    operatingDays: float = Field(26, ge=0, le=31)


class Alavancas(_Base):
    preco: float = Field(..., ge=0, le=1_000_000)
    vendasDia: float = Field(..., ge=0, le=10_000)
    diasMes: float = Field(..., ge=0, le=31)
    custoVariavel: float = Field(..., ge=0, le=100)
    fixos: float = Field(..., ge=0, le=10_000_000)
    aluguel: float = Field(..., ge=0, le=10_000_000)
    retirada: float = Field(..., ge=0, le=10_000_000)
    investimento: float = Field(..., ge=0, le=100_000_000)
    ajudantes: int | None = Field(None, ge=0, le=100)


class EntradaAnalise(_Base):
    profile: Perfil = Field(default_factory=Perfil)
    idea: Ideia
    finance: Financas = Field(default_factory=Financas)
    plano: Alavancas | None = None


def _dados_do_motor(e: EntradaAnalise) -> dict:
    """Dicionário no formato do motor; None vira ausência, como os campos opcionais do app."""
    d = e.model_dump(exclude_none=True)
    if e.idea.ideia and e.idea.ideia.numeros:
        d["idea"]["ideia"]["numeros"] = e.idea.ideia.numeros.model_dump(exclude_none=True)
    return d


# ---------- rotas ----------

@router.post("/v1/analises", status_code=201)
def criar_analise(e: EntradaAnalise, request: Request, quem: Identidade = Depends(identidade)):
    t0 = time.perf_counter()
    m = _m()
    banco = request.app.state.banco
    data = _dados_do_motor(e)

    # 1. Entender a ideia → 2. dados do mercado (sem dados, a nota sai parcial, nunca inventada)
    ativ = atividade_id(data)
    mercado, edicao = None, None
    if ativ and e.idea.municipalityCode:
        try:
            mercado = m.insights(municipio=e.idea.municipalityCode, atividade=ativ, bairro=e.idea.neighborhood or "")
            edicao = m.dados()["meta"]["edicao"]
        except HTTPException as x:
            if x.status_code not in (404, 503):
                raise
    # 3. Contas → 4. Decisão, com os pesos da versão ativa do motor
    versao_motor, parametros = banco.motor_ativo()
    plano = gerar_plano(data, mercado, data.get("plano") or alavancas_iniciais(data))
    indice = calcular_indice(data, (mercado or {}).get("marketScore"), plano, parametros)
    saida = como_json({"indice": indice, "plano": plano, "mercado": mercado})
    versoes = {"edicao": edicao, "motor": versao_motor, "api": m.VERSAO}

    # 5. Guardar tudo numa transação
    id_, quando = banco.salvar_analise({
        "usuario": quem.usuario, "sessao": quem.sessao or f"conta-{quem.usuario}", "atividade_id": ativ,
        "atividade_nome": e.idea.activity or None, "municipio_codigo": e.idea.municipalityCode or None,
        "bairro": e.idea.neighborhood, "entrada": data, "edicao": edicao, "versao_motor": versao_motor,
        "versao_api": m.VERSAO, "indice": indice["score"], "rotulo": indice["label"], "parcial": indice["partial"],
        "motivo": indice["reason"], "acao": indice["action"], "saida": saida,
        "latencia_ms": int((time.perf_counter() - t0) * 1000)})
    return {"id": id_, "criada_em": quando.isoformat(), "versoes": versoes, **saida}


def _dono(banco, id_: str, quem: Identidade) -> dict:
    a = banco.obter(id_)
    # 404 também para análise de outra pessoa: não confirma que o id existe.
    if not a or not ((quem.usuario and a["usuario"] == quem.usuario) or (a["usuario"] is None and quem.sessao and a["sessao"] == quem.sessao)):
        raise HTTPException(404, "Análise não encontrada.")
    return a


@router.get("/v1/analises")
def listar_analises(request: Request, limite: int = Query(20, ge=1, le=100), quem: Identidade = Depends(identidade)):
    return request.app.state.banco.listar(quem.usuario, quem.sessao, limite)


@router.post("/v1/analises/vincular")
def vincular(request: Request, quem: Identidade = Depends(identidade)):
    if not quem.usuario or not quem.sessao:
        raise HTTPException(400, "Para vincular, envie o token de login e a X-Vinga-Sessao.")
    return {"vinculadas": request.app.state.banco.vincular(quem.sessao, quem.usuario)}


@router.get("/v1/analises/{id_}")
def obter_analise(id_: str, request: Request, quem: Identidade = Depends(identidade)):
    a = _dono(request.app.state.banco, id_, quem)
    quando = a["criada_em"]
    return {"id": a["id"], "criada_em": quando.isoformat() if hasattr(quando, "isoformat") else quando,
            "versoes": {"edicao": a["edicao"], "motor": a["versao_motor"], "api": a["versao_api"]},
            **a["saida"], "entrada": a["entrada"]}


class TesteVenda(_Base):
    dias: int = Field(..., ge=1, le=365)
    abordados: int = Field(..., ge=0, le=100_000)
    interessados: int = Field(..., ge=0, le=100_000)
    compras: int = Field(..., ge=0, le=100_000)
    preco: float | None = Field(None, ge=0, le=1_000_000)


@router.post("/v1/analises/{id_}/testes-venda", status_code=201)
def teste_venda(id_: str, t: TesteVenda, request: Request, quem: Identidade = Depends(identidade)):
    if not (t.compras <= t.interessados <= t.abordados):
        raise HTTPException(422, "Precisa valer: compras ≤ interessados ≤ abordados.")
    banco = request.app.state.banco
    _dono(banco, id_, quem)
    linha = banco.salvar_teste_venda(id_, t.model_dump())
    return linha | {"aviso": "A amostra descreve só as pessoas abordadas; não é a taxa do mercado."}


class Acompanhamento(_Base):
    meses: Literal[6, 12, 24]
    abriu: bool
    aberto_hoje: bool | None = None
    cnpj: str | None = Field(None, pattern=r"^[0-9]{14}$")


@router.post("/v1/analises/{id_}/acompanhamentos", status_code=201)
def acompanhamento(id_: str, r: Acompanhamento, request: Request, quem: Identidade = Depends(identidade)):
    if not quem.usuario:
        raise HTTPException(401, "Entre na sua conta para responder o acompanhamento.")
    if not r.abriu and r.aberto_hoje:
        raise HTTPException(422, "Quem não abriu o negócio não pode estar com ele aberto.")
    banco = request.app.state.banco
    _dono(banco, id_, quem)
    try:
        return banco.salvar_acompanhamento(id_, quem.usuario, r.model_dump())
    except Conflito as x:
        raise HTTPException(409, str(x)) from x


TIPOS = Literal["termos", "contato", "marketing", "cnpj_acompanhamento"]


class Consentimento(_Base):
    tipo: TIPOS
    versao_termo: str = Field(..., min_length=1, max_length=40)


@router.post("/v1/consentimentos", status_code=201)
def consentir(c: Consentimento, request: Request, quem: Identidade = Depends(identidade)):
    if not quem.usuario:
        raise HTTPException(401, "Entre na sua conta para registrar o consentimento.")
    return request.app.state.banco.registrar_consentimento(quem.usuario, c.tipo, c.versao_termo)


@router.post("/v1/consentimentos/{tipo}/revogar")
def revogar(tipo: TIPOS, request: Request, quem: Identidade = Depends(identidade)):
    if not quem.usuario:
        raise HTTPException(401, "Entre na sua conta para revogar o consentimento.")
    return {"revogados": request.app.state.banco.revogar_consentimento(quem.usuario, tipo)}
