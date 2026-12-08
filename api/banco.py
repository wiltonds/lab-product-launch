"""Onde as análises ficam guardadas.

Duas implementações com a mesma interface:
  - Postgres (Supabase): produção. Ativa quando DATABASE_URL está definida.
  - Memória: desenvolvimento local e testes. Nada sobrevive a um reinício (o /health avisa).

O esquema está em webapp/supabase/analises.sql. A API grava com a conexão do banco, que ignora o RLS;
por isso toda checagem de dono (usuário ou sessão) acontece aqui, antes de devolver qualquer linha.
"""
from __future__ import annotations

import copy
import os
import threading
import time
import uuid
from datetime import datetime, timezone

from lab.decisao import VERSAO as VERSAO_MOTOR
from lab.decisao import parametros_padrao


class Conflito(Exception):
    """Regra do banco violada (ex.: CNPJ sem consentimento, teste de vendas incoerente)."""


def _agora() -> datetime:
    return datetime.now(timezone.utc)


def _resumo(a: dict) -> dict:
    return {"id": str(a["id"]), "criada_em": a["criada_em"].isoformat(), "atividade": a["atividade_nome"],
            "municipio_codigo": a["municipio_codigo"], "indice": a["indice"], "rotulo": a["rotulo"]}


class BancoMemoria:
    tipo = "memoria"

    def __init__(self) -> None:
        self._trava = threading.Lock()
        self.analises: dict[str, dict] = {}
        self.testes: list[dict] = []
        self.acomp: dict[tuple[str, int], dict] = {}
        self.consent: list[dict] = []
        self.motor = {"versao": VERSAO_MOTOR, "parametros": parametros_padrao()}
        self.edicoes: dict[str, dict] = {}
        self.atividades: dict[str, dict] = {}

    def sincronizar(self, atividades: list[dict], meta: dict | None) -> None:
        for a in atividades:
            self.atividades[a["id"]] = a
        if meta:
            self.edicoes[meta["edicao"]] = meta

    def motor_ativo(self) -> tuple[str, dict]:
        return self.motor["versao"], copy.deepcopy(self.motor["parametros"])

    def salvar_analise(self, a: dict) -> tuple[str, datetime]:
        with self._trava:
            i, quando = str(uuid.uuid4()), _agora()
            self.analises[i] = copy.deepcopy(a) | {"id": i, "criada_em": quando}
            return i, quando

    def obter(self, id_: str) -> dict | None:
        a = self.analises.get(id_)
        return copy.deepcopy(a) if a else None

    def listar(self, usuario: str | None, sessao: str | None, limite: int) -> list[dict]:
        if usuario:
            sel = [a for a in self.analises.values() if a["usuario"] == usuario]
        else:
            sel = [a for a in self.analises.values() if a["sessao"] == sessao and a["usuario"] is None]
        return [_resumo(a) for a in sorted(sel, key=lambda a: a["criada_em"], reverse=True)[:limite]]

    def vincular(self, sessao: str, usuario: str) -> int:
        with self._trava:
            n = 0
            for a in self.analises.values():
                if a["sessao"] == sessao and a["usuario"] is None:
                    a["usuario"] = usuario
                    n += 1
            return n

    def salvar_teste_venda(self, analise_id: str, t: dict) -> dict:
        linha = t | {"id": len(self.testes) + 1, "analise_id": analise_id, "criado_em": _agora().isoformat()}
        self.testes.append(linha)
        return linha

    def consentimento_ativo(self, usuario: str, tipo: str) -> bool:
        return any(c["usuario"] == usuario and c["tipo"] == tipo and c["revogado_em"] is None for c in self.consent)

    def registrar_consentimento(self, usuario: str, tipo: str, versao_termo: str) -> dict:
        c = {"id": len(self.consent) + 1, "usuario": usuario, "tipo": tipo, "versao_termo": versao_termo,
             "aceito_em": _agora().isoformat(), "revogado_em": None}
        self.consent.append(c)
        return c

    def revogar_consentimento(self, usuario: str, tipo: str) -> int:
        n = 0
        for c in self.consent:
            if c["usuario"] == usuario and c["tipo"] == tipo and c["revogado_em"] is None:
                c["revogado_em"] = _agora().isoformat()
                n += 1
        if tipo == "cnpj_acompanhamento":   # revogar apaga o CNPJ já informado
            for a in self.acomp.values():
                if a["usuario"] == usuario:
                    a["cnpj"] = None
        return n

    def salvar_acompanhamento(self, analise_id: str, usuario: str, r: dict) -> dict:
        if r.get("cnpj") and not self.consentimento_ativo(usuario, "cnpj_acompanhamento"):
            raise Conflito("Para guardar o CNPJ, aceite antes o consentimento 'cnpj_acompanhamento'.")
        linha = r | {"analise_id": analise_id, "usuario": usuario, "respondido_em": _agora().isoformat()}
        self.acomp[(analise_id, r["meses"])] = linha   # responder de novo substitui a resposta
        return linha


class BancoPostgres:
    tipo = "postgres"

    def __init__(self, url: str) -> None:
        from psycopg_pool import ConnectionPool
        # prepare_threshold=None: o pooler do Supabase (modo transação) não aceita prepared statements.
        self.pool = ConnectionPool(url, min_size=1, max_size=int(os.environ.get("DB_POOL_MAX", "4")),
                                   kwargs={"prepare_threshold": None, "autocommit": False}, open=True)
        self._motor: tuple[float, tuple[str, dict]] | None = None

    def _j(self, x):
        from psycopg.types.json import Jsonb
        return Jsonb(x)

    def sincronizar(self, atividades: list[dict], meta: dict | None) -> None:
        """Ao subir: catálogo de atividades, edição dos dados e versão padrão do motor (tudo idempotente)."""
        with self.pool.connection() as c:
            for a in atividades:
                c.execute("""insert into atividades (id, nome, cnaes, validado, aviso) values (%s, %s, %s, %s, %s)
                             on conflict (id) do update set nome = excluded.nome, cnaes = excluded.cnaes,
                               validado = excluded.validado, aviso = excluded.aviso, atualizada_em = now()""",
                          (a["id"], a["nome"], [str(x) for x in a["cnaes"]], bool(a.get("validado")), a.get("aviso")))
            if meta:
                c.execute("""insert into edicoes_dados (edicao, data_referencia, validacao) values (%s, %s, %s)
                             on conflict (edicao) do nothing""",
                          (meta["edicao"], meta.get("data_referencia"), self._j(meta.get("validacao", {}))))
                # Dois passos: o índice único de "ativa" é checado linha a linha.
                c.execute("update edicoes_dados set ativa = false where ativa and edicao <> %s", (meta["edicao"],))
                c.execute("update edicoes_dados set ativa = true where edicao = %s", (meta["edicao"],))
            existe = c.execute("select 1 from versoes_motor where ativa").fetchone()
            if not existe:
                c.execute("""insert into versoes_motor (versao, parametros, nota, ativa) values (%s, %s, %s, true)
                             on conflict (versao) do update set ativa = true""",
                          (VERSAO_MOTOR, self._j(parametros_padrao()), "Pesos iniciais publicados na metodologia (porte do app)."))

    def motor_ativo(self) -> tuple[str, dict]:
        agora = time.monotonic()
        if self._motor and agora - self._motor[0] < 60:   # troca de versão vale em até 1 minuto
            return self._motor[1][0], copy.deepcopy(self._motor[1][1])
        with self.pool.connection() as c:
            r = c.execute("select versao, parametros from versoes_motor where ativa").fetchone()
        v = (r[0], r[1]) if r else (VERSAO_MOTOR, parametros_padrao())
        self._motor = (agora, v)
        return v[0], copy.deepcopy(v[1])

    def salvar_analise(self, a: dict) -> tuple[str, datetime]:
        """Análise e resultado na mesma transação: ou fica tudo, ou nada."""
        with self.pool.connection() as c:
            with c.transaction():
                i, quando = c.execute(
                    """insert into analises (usuario, sessao, atividade_id, atividade_nome, municipio_codigo, bairro,
                                             entrada, edicao, versao_motor, versao_api)
                       values (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s) returning id, criada_em""",
                    (a["usuario"], a["sessao"], a["atividade_id"], a["atividade_nome"], a["municipio_codigo"], a["bairro"],
                     self._j(a["entrada"]), a["edicao"], a["versao_motor"], a["versao_api"])).fetchone()
                c.execute("""insert into resultados (analise_id, indice, rotulo, parcial, motivo, acao, saida, latencia_ms)
                             values (%s, %s, %s, %s, %s, %s, %s, %s)""",
                          (i, a["indice"], a["rotulo"], a["parcial"], a["motivo"], a["acao"], self._j(a["saida"]), a["latencia_ms"]))
        return str(i), quando

    def obter(self, id_: str) -> dict | None:
        try:
            uuid.UUID(id_)
        except ValueError:
            return None
        with self.pool.connection() as c:
            r = c.execute("""select a.id, a.usuario, a.sessao, a.atividade_id, a.atividade_nome, a.municipio_codigo, a.bairro,
                                    a.entrada, a.edicao, a.versao_motor, a.versao_api, a.criada_em,
                                    r.indice, r.rotulo, r.parcial, r.motivo, r.acao, r.saida, r.latencia_ms
                             from analises a join resultados r on r.analise_id = a.id where a.id = %s""", (id_,)).fetchone()
        if not r:
            return None
        k = ("id", "usuario", "sessao", "atividade_id", "atividade_nome", "municipio_codigo", "bairro", "entrada", "edicao",
             "versao_motor", "versao_api", "criada_em", "indice", "rotulo", "parcial", "motivo", "acao", "saida", "latencia_ms")
        d = dict(zip(k, r))
        d["id"], d["usuario"] = str(d["id"]), (str(d["usuario"]) if d["usuario"] else None)
        return d

    def listar(self, usuario: str | None, sessao: str | None, limite: int) -> list[dict]:
        cond, arg = ("a.usuario = %s", usuario) if usuario else ("a.sessao = %s and a.usuario is null", sessao)
        with self.pool.connection() as c:
            rows = c.execute(f"""select a.id, a.criada_em, a.atividade_nome, a.municipio_codigo, r.indice, r.rotulo
                                 from analises a join resultados r on r.analise_id = a.id
                                 where {cond} order by a.criada_em desc limit %s""", (arg, limite)).fetchall()
        return [_resumo(dict(zip(("id", "criada_em", "atividade_nome", "municipio_codigo", "indice", "rotulo"), x))) for x in rows]

    def vincular(self, sessao: str, usuario: str) -> int:
        with self.pool.connection() as c:
            return c.execute("update analises set usuario = %s where sessao = %s and usuario is null", (usuario, sessao)).rowcount

    def salvar_teste_venda(self, analise_id: str, t: dict) -> dict:
        import psycopg
        try:
            with self.pool.connection() as c:
                i, quando = c.execute("""insert into testes_venda (analise_id, dias, abordados, interessados, compras, preco)
                                         values (%s, %s, %s, %s, %s, %s) returning id, criado_em""",
                                      (analise_id, t["dias"], t["abordados"], t["interessados"], t["compras"], t.get("preco"))).fetchone()
        except psycopg.errors.CheckViolation as e:
            raise Conflito("Números do teste de vendas incoerentes.") from e
        return t | {"id": i, "analise_id": analise_id, "criado_em": quando.isoformat()}

    def consentimento_ativo(self, usuario: str, tipo: str) -> bool:
        with self.pool.connection() as c:
            return c.execute("select 1 from consentimentos where usuario = %s and tipo = %s and revogado_em is null",
                             (usuario, tipo)).fetchone() is not None

    def registrar_consentimento(self, usuario: str, tipo: str, versao_termo: str) -> dict:
        with self.pool.connection() as c:
            i, quando = c.execute("""insert into consentimentos (usuario, tipo, versao_termo) values (%s, %s, %s)
                                     returning id, aceito_em""", (usuario, tipo, versao_termo)).fetchone()
        return {"id": i, "usuario": usuario, "tipo": tipo, "versao_termo": versao_termo, "aceito_em": quando.isoformat(), "revogado_em": None}

    def revogar_consentimento(self, usuario: str, tipo: str) -> int:
        with self.pool.connection() as c:
            with c.transaction():
                n = c.execute("update consentimentos set revogado_em = now() where usuario = %s and tipo = %s and revogado_em is null",
                              (usuario, tipo)).rowcount
                if tipo == "cnpj_acompanhamento":   # revogar apaga o CNPJ já informado
                    c.execute("update acompanhamentos set cnpj = null where usuario = %s", (usuario,))
        return n

    def salvar_acompanhamento(self, analise_id: str, usuario: str, r: dict) -> dict:
        with self.pool.connection() as c:
            with c.transaction():
                if r.get("cnpj") and not c.execute(
                        "select 1 from consentimentos where usuario = %s and tipo = 'cnpj_acompanhamento' and revogado_em is null",
                        (usuario,)).fetchone():
                    raise Conflito("Para guardar o CNPJ, aceite antes o consentimento 'cnpj_acompanhamento'.")
                quando = c.execute("""insert into acompanhamentos (analise_id, usuario, meses, abriu, aberto_hoje, cnpj)
                                      values (%s, %s, %s, %s, %s, %s)
                                      on conflict (analise_id, meses) do update set abriu = excluded.abriu,
                                        aberto_hoje = excluded.aberto_hoje, cnpj = excluded.cnpj, respondido_em = now()
                                      returning respondido_em""",
                                   (analise_id, usuario, r["meses"], r["abriu"], r.get("aberto_hoje"), r.get("cnpj"))).fetchone()[0]
        return r | {"analise_id": analise_id, "usuario": usuario, "respondido_em": quando.isoformat()}


def abrir_banco() -> BancoMemoria | BancoPostgres:
    url = os.environ.get("DATABASE_URL", "").strip()
    return BancoPostgres(url) if url else BancoMemoria()
