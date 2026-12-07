"""POST/GET /v1/analises de ponta a ponta, com os dados reais de data/publicado/.

Roda duas vezes: banco em memória e Postgres de verdade (quando TEST_DATABASE_URL está definida, ex.:
postgresql://vinga:vinga@localhost/vinga_teste). No Postgres também testa a migration, a transação e o RLS.
"""
import json
import os
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

import api.identidade as ident
import api.main as m
from api.banco import BancoMemoria
from tests.test_decisao import PARIDADE, igual

RAIZ = Path(__file__).resolve().parent.parent
TEST_DB = os.environ.get("TEST_DATABASE_URL", "")
ANA, BETO = "11111111-1111-1111-1111-111111111111", "22222222-2222-2222-2222-222222222222"
TOKENS = {"tok-ana": ANA, "tok-beto": BETO}
CEN = {c["nome"]: c for c in PARIDADE["cenarios"]}

pytestmark = pytest.mark.skipif(not (RAIZ / "data/publicado/meta.json").exists(), reason="sem data/publicado")


def _postgres():
    import psycopg

    from api.banco import BancoPostgres
    with psycopg.connect(TEST_DB, autocommit=True) as c:
        c.execute((RAIZ / "tests/fixtures/supabase_local.sql").read_text())
        c.execute((RAIZ / "webapp/supabase/analises.sql").read_text())
        c.execute("truncate analises, resultados, explicacoes, testes_venda, acompanhamentos, consentimentos, "
                  "versoes_motor, edicoes_dados, atividades restart identity cascade")
        c.execute("insert into auth.users (id) values (%s), (%s) on conflict do nothing", (ANA, BETO))
    return BancoPostgres(TEST_DB)


@pytest.fixture(params=["memoria", "postgres"])
def cli(request, monkeypatch):
    if request.param == "postgres" and not TEST_DB:
        pytest.skip("defina TEST_DATABASE_URL para testar no Postgres")
    banco = _postgres() if request.param == "postgres" else BancoMemoria()
    banco.sincronizar(m.ATIVIDADES, m.dados()["meta"])
    original = m.app.state.banco
    m.app.state.banco = banco

    def falso(token):
        if token not in TOKENS:
            raise ident.HTTPException(401, "Login expirado ou inválido. Entre de novo.")
        return TOKENS[token]
    monkeypatch.setattr(ident, "verificar_token", falso)
    c = TestClient(m.app)
    c.banco = banco
    yield c
    m.app.state.banco = original
    if request.param == "postgres":
        banco.pool.close()


def sessao(n="a"):
    return {"X-Vinga-Sessao": f"sessao-teste-{n}-" + "0" * 24}


def login(token, n=None):
    return {"Authorization": f"Bearer {token}"} | (sessao(n) if n else {})


def criar(cli, nome="salao em casa experiente", cab=None):
    r = cli.post("/v1/analises", json=CEN[nome]["data"], headers=cab or sessao())
    assert r.status_code == 201, r.text
    return r.json()


def test_api_devolve_a_mesma_nota_do_app(cli):
    """O ciclo completo pela API dá o mesmo plano e o mesmo índice que o código do app."""
    for nome in ("salao em casa experiente", "lanchonete iniciante", "sem trabalho sem reserva", "ideia sem dados"):
        j = criar(cli, nome)
        igual(j["indice"], CEN[nome]["indice"], f"{nome}.indice")
        igual(j["plano"], CEN[nome]["plano"], f"{nome}.plano")


def test_reabrir_mostra_exatamente_o_que_foi_mostrado(cli):
    j = criar(cli)
    assert j["versoes"] == {"edicao": "2026-10", "motor": "1.0.0", "api": m.VERSAO}
    r = cli.get(f"/v1/analises/{j['id']}", headers=sessao())
    assert r.status_code == 200
    k = r.json()
    for campo in ("indice", "plano", "mercado", "versoes"):
        assert k[campo] == j[campo], campo


def test_dado_pessoal_nao_entra_no_banco(cli):
    corpo = CEN["salao em casa experiente"]["data"] | {}
    corpo["profile"] = corpo["profile"] | {"name": "Maria", "whatsapp": "82999990000", "email": "m@x.com"}
    j = cli.post("/v1/analises", json=corpo, headers=sessao()).json()
    guardado = json.dumps(cli.banco.obter(j["id"])["entrada"])
    for pessoal in ("Maria", "82999990000", "m@x.com"):
        assert pessoal not in guardado


def test_sem_dados_de_mercado_a_nota_e_parcial(cli):
    j = criar(cli, "ideia sem dados")
    assert j["indice"]["partial"] is True and j["mercado"] is None and j["versoes"]["edicao"] is None


def test_validacao_da_entrada(cli):
    ok = CEN["salao em casa experiente"]["data"]
    assert cli.post("/v1/analises", json=ok).status_code == 400   # sem sessão nem login
    ruim = ok | {"idea": ok["idea"] | {"municipalityCode": "123"}}
    assert cli.post("/v1/analises", json=ruim, headers=sessao()).status_code == 422
    ruim = ok | {"finance": ok["finance"] | {"customersPerDay": -1}}
    assert cli.post("/v1/analises", json=ruim, headers=sessao()).status_code == 422
    assert cli.post("/v1/analises", json=ok, headers={"X-Vinga-Sessao": "curta"}).status_code == 400
    # o id de sessão que o app usa hoje nos eventos (hora + Math.random) é previsível: não serve de chave
    assert cli.post("/v1/analises", json=ok, headers={"X-Vinga-Sessao": "mfz3k2a1-abcd1234"}).status_code == 400
    assert cli.post("/v1/analises", json=ok, headers=login("tok-errado")).status_code == 401


def test_cada_um_ve_so_o_que_e_seu(cli):
    j = criar(cli, cab=sessao("a"))
    assert cli.get(f"/v1/analises/{j['id']}", headers=sessao("b")).status_code == 404
    assert cli.get(f"/v1/analises/{j['id']}", headers=login("tok-beto")).status_code == 404
    assert cli.get("/v1/analises/nao-e-uuid", headers=sessao("a")).status_code == 404
    assert [x["id"] for x in cli.get("/v1/analises", headers=sessao("a")).json()] == [j["id"]]
    assert cli.get("/v1/analises", headers=sessao("b")).json() == []


def test_vincular_passa_a_sessao_para_a_conta(cli):
    a1, a2 = criar(cli, cab=sessao("v")), criar(cli, "lanchonete iniciante", cab=sessao("v"))
    assert cli.post("/v1/analises/vincular", headers=sessao("v")).status_code == 400   # precisa do login
    assert cli.post("/v1/analises/vincular", headers=login("tok-ana", "v")).json() == {"vinculadas": 2}
    da_conta = {x["id"] for x in cli.get("/v1/analises", headers=login("tok-ana")).json()}
    assert {a1["id"], a2["id"]} <= da_conta
    assert cli.get("/v1/analises", headers=sessao("v")).json() == []             # a sessão não vê mais
    assert cli.get(f"/v1/analises/{a1['id']}", headers=sessao("v")).status_code == 404
    assert cli.get(f"/v1/analises/{a1['id']}", headers=login("tok-ana")).status_code == 200


def test_teste_de_vendas(cli):
    j = criar(cli)
    url = f"/v1/analises/{j['id']}/testes-venda"
    r = cli.post(url, json={"dias": 7, "abordados": 40, "interessados": 12, "compras": 5, "preco": 35}, headers=sessao())
    assert r.status_code == 201 and "não é a taxa do mercado" in r.json()["aviso"]
    assert cli.post(url, json={"dias": 7, "abordados": 4, "interessados": 12, "compras": 5}, headers=sessao()).status_code == 422
    assert cli.post(url, json={"dias": 7, "abordados": 40, "interessados": 12, "compras": 5}, headers=sessao("x")).status_code == 404


def test_acompanhamento_e_consentimento_do_cnpj(cli):
    j = criar(cli, cab=login("tok-ana", "c"))
    url = f"/v1/analises/{j['id']}/acompanhamentos"
    resp = {"meses": 6, "abriu": True, "aberto_hoje": True, "cnpj": "12345678000199"}
    assert cli.post(url, json=resp, headers=sessao("c")).status_code == 401          # só logado
    assert cli.post(url, json=resp, headers=login("tok-ana")).status_code == 409     # CNPJ sem consentimento
    assert cli.post(url, json={"meses": 6, "abriu": False, "aberto_hoje": True}, headers=login("tok-ana")).status_code == 422
    assert cli.post(url, json=resp | {"meses": 5}, headers=login("tok-ana")).status_code == 422
    assert cli.post("/v1/consentimentos", json={"tipo": "cnpj_acompanhamento", "versao_termo": "2026-12"},
                    headers=login("tok-ana")).status_code == 201
    assert cli.post(url, json=resp, headers=login("tok-ana")).status_code == 201
    assert cli.post(url, json=resp | {"aberto_hoje": False}, headers=login("tok-ana")).status_code == 201   # responder de novo substitui
    assert cli.post(url, json=resp, headers=login("tok-beto")).status_code == 404    # análise de outra pessoa
    assert cli.post("/v1/consentimentos/cnpj_acompanhamento/revogar", headers=login("tok-ana")).json() == {"revogados": 1}
    if cli.banco.tipo == "postgres":
        with cli.banco.pool.connection() as c:
            linhas = c.execute("select meses, aberto_hoje, cnpj from acompanhamentos").fetchall()
        assert linhas == [(6, False, None)]   # uma resposta por período; revogar apagou o CNPJ
    else:
        assert [(a["aberto_hoje"], a["cnpj"]) for a in cli.banco.acomp.values()] == [(False, None)]


def test_nova_versao_do_motor_vale_sem_publicar_o_app(cli):
    novos = {"mercado": 1.0, "sobrevivencia": 0.0, "bolso": 0.0, "preparo": 0.0}
    if cli.banco.tipo == "postgres":
        from psycopg.types.json import Jsonb

        from lab.decisao import parametros_padrao
        par = parametros_padrao() | {"pesos": novos}
        with cli.banco.pool.connection() as c:
            c.execute("update versoes_motor set ativa = false where ativa")
            c.execute("insert into versoes_motor (versao, parametros, nota, ativa) values ('1.1.0-teste', %s, 'teste', true)", (Jsonb(par),))
        cli.banco._motor = None   # o cache de 1 minuto
    else:
        cli.banco.motor = {"versao": "1.1.0-teste", "parametros": cli.banco.motor["parametros"] | {"pesos": novos}}
    j = criar(cli, "barbearia respondeu preco")
    assert j["versoes"]["motor"] == "1.1.0-teste"
    assert j["indice"]["score"] == j["mercado"]["marketScore"]["market"]
    assert cli.banco.obter(j["id"])["versao_motor"] == "1.1.0-teste"


@pytest.mark.skipif(not TEST_DB, reason="só no Postgres")
def test_postgres_transacao_e_rls(cli):
    if cli.banco.tipo != "postgres":
        pytest.skip("só no Postgres")
    import psycopg
    antes = len(cli.get("/v1/analises", headers=sessao("t")).json())
    with pytest.raises(psycopg.errors.CheckViolation):   # resultado inválido desfaz a análise inteira
        cli.banco.salvar_analise({"usuario": None, "sessao": sessao("t")["X-Vinga-Sessao"], "atividade_id": "salao", "atividade_nome": "x",
                                  "municipio_codigo": "2704302", "bairro": None, "entrada": {}, "edicao": None,
                                  "versao_motor": "1.0.0", "versao_api": "t", "indice": 200, "rotulo": "x", "parcial": True,
                                  "motivo": "x", "acao": "x", "saida": {}, "latencia_ms": 1})
    assert len(cli.get("/v1/analises", headers=sessao("t")).json()) == antes
    criar(cli, cab=login("tok-ana", "r1"))
    criar(cli, cab=login("tok-beto", "r2"))
    with psycopg.connect(TEST_DB) as c:   # o app falando direto com o Supabase, como a Ana
        c.execute("set local role authenticated")
        c.execute("select set_config('request.jwt.claim.sub', %s, true)", (ANA,))
        donos = {r[0] for r in c.execute("select usuario::text from analises").fetchall()}
        n_res = c.execute("select count(*) from resultados").fetchone()[0]
        with pytest.raises(psycopg.errors.InsufficientPrivilege):
            c.execute("select * from versoes_motor")
    assert donos == {ANA} and n_res == 1
