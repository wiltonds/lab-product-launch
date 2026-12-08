"""Testa o backend do Vinga no seu computador, com um comando só (Windows, Mac ou Linux).

    python scripts/testar_backend.py            roda a jornada da Maria e mostra o resultado
    python scripts/testar_backend.py --manter   depois deixa a API aberta em http://127.0.0.1:8000/docs

O que acontece:
  1. sobe um "Supabase falso" só com o login (GET /auth/v1/user), em 127.0.0.1:9999;
  2. sobe a API de verdade (api/main.py) em 127.0.0.1:8000, guardando em memória (sem instalar banco);
  3. faz por HTTP o que o app vai fazer: análise anônima, comparação, histórico, teste de vendas,
     criação de conta, acompanhamento com CNPJ, tentativas de acesso indevido, entradas inválidas,
     troca da versão dos pesos e 60 análises seguidas para medir o tempo.

No /docs, cada rota tem os campos x-vinga-sessao e authorization. Tokens de teste:
    Bearer token-maria     Bearer token-joao
"""
from __future__ import annotations

import os
import statistics
import sys
import threading
import time
import uuid
from pathlib import Path

RAIZ = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(RAIZ))
os.environ.setdefault("SUPABASE_URL", "http://127.0.0.1:9999")
os.environ.setdefault("SUPABASE_ANON_KEY", "anon-local")
os.environ.pop("DATABASE_URL", None)   # este teste usa o banco em memória

import httpx  # noqa: E402
import uvicorn  # noqa: E402
from fastapi import FastAPI, Header, HTTPException  # noqa: E402

TOKENS = {"token-maria": "11111111-1111-1111-1111-111111111111", "token-joao": "22222222-2222-2222-2222-222222222222"}
login_falso = FastAPI()


@login_falso.get("/auth/v1/user")
def _usuario(authorization: str = Header(""), apikey: str = Header("")):
    uid = TOKENS.get(authorization.removeprefix("Bearer ").strip())
    if apikey != "anon-local" or not uid:
        raise HTTPException(401, "invalid JWT")
    return {"id": uid}


def subir(app, porta: int) -> None:
    srv = uvicorn.Server(uvicorn.Config(app, host="127.0.0.1", port=porta, log_level="warning"))
    threading.Thread(target=srv.run, daemon=True).start()


ok = falhas = 0


def checa(desc: str, cond: bool, extra: str = "") -> None:
    global ok, falhas
    ok, falhas = ok + bool(cond), falhas + (not cond)
    print(f"  [{'OK ' if cond else 'FALHOU'}] {desc}{(' — ' + extra) if extra else ''}")


def jornada(c: httpx.Client, banco) -> None:
    s_maria, s_outro = {"X-Vinga-Sessao": str(uuid.uuid4())}, {"X-Vinga-Sessao": str(uuid.uuid4())}
    maria, joao = {"Authorization": "Bearer token-maria"}, {"Authorization": "Bearer token-joao"}
    salao = {
        "profile": {"name": "Maria Souza", "whatsapp": "82999990000", "email": "maria@exemplo.com",
                    "motivation": "Quero meu próprio negócio", "experience": "Sim, mais de 2 anos",
                    "stage": "Estou pesquisando e fazendo contas", "status": "Empregado(a)",
                    "investable": 18000, "reserve": 6000, "personalMonthly": 2800},
        "idea": {"activity": "Salão de beleza", "municipality": "Maceió", "municipalityCode": "2704302",
                 "municipalityUf": "AL", "neighborhood": "PONTA VERDE"},
        "finance": {"initialInvestment": 30000, "rent": 2200, "energy": 350, "water": 120, "internet": 100, "employees": 0,
                    "ownerPay": 2500, "variableCostPercent": 30, "averageTicket": 45, "customersPerDay": 12, "operatingDays": 26},
    }
    em_casa = salao | {"finance": salao["finance"] | {"rent": 0}}

    print("\n## 1. Maria, anônima, simula um salão com ponto alugado")
    r = c.post("/v1/analises", json=salao, headers=s_maria)
    a1 = r.json()
    checa("análise criada", r.status_code == 201, f"id {a1.get('id', '')[:8]}…")
    i = a1["indice"]
    print(f"     Índice Vinga: {i['score']} · {i['label']}")
    print("     Partes: " + ", ".join(f"{p['title']} {p['score']}" for p in i["parts"]))
    print(f"     Motivo: {i['reason']}\n     Ação:   {i['action']}")
    for s in a1["mercado"]["signals"]:
        print(f"     · {s['title']}: {s['headline']}")
    checa("versões na resposta", a1["versoes"]["motor"] == "1.0.0" and a1["versoes"]["edicao"] is not None, str(a1["versoes"]))

    print("\n## 2. A mesma ideia começando em casa")
    a2 = c.post("/v1/analises", json=em_casa, headers=s_maria).json()
    print(f"     Em casa: {a2['indice']['score']} · {a2['indice']['label']} (com ponto: {i['score']})")
    checa("começar em casa muda a decisão", a2["indice"]["score"] != i["score"])

    print("\n## 3. Histórico e reabertura")
    checa("histórico da sessão tem as 2", len(c.get("/v1/analises", headers=s_maria).json()) == 2)
    rea = c.get(f"/v1/analises/{a1['id']}", headers=s_maria).json()
    checa("reabrir mostra exatamente o que foi mostrado", rea["indice"] == a1["indice"] and rea["plano"] == a1["plano"])
    checa("nome, WhatsApp e e-mail não foram guardados", not {"name", "whatsapp", "email"} & set(rea["entrada"]["profile"]))

    print("\n## 4. Outra pessoa tenta ver a análise da Maria")
    checa("outra sessão: 404", c.get(f"/v1/analises/{a1['id']}", headers=s_outro).status_code == 404)
    checa("outro usuário logado: 404", c.get(f"/v1/analises/{a1['id']}", headers=joao).status_code == 404)
    checa("token falso: 401", c.get("/v1/analises", headers={"Authorization": "Bearer roubado"}).status_code == 401)
    checa("sessão previsível recusada: 400", c.get("/v1/analises", headers={"X-Vinga-Sessao": "mfz3k2a1-abcd1234"}).status_code == 400)

    print("\n## 5. Teste de vendas de 7 dias")
    r = c.post(f"/v1/analises/{a2['id']}/testes-venda", json={"dias": 7, "abordados": 40, "interessados": 15, "compras": 6, "preco": 45}, headers=s_maria)
    checa("teste registrado", r.status_code == 201)
    r = c.post(f"/v1/analises/{a2['id']}/testes-venda", json={"dias": 7, "abordados": 10, "interessados": 15, "compras": 6}, headers=s_maria)
    checa("números incoerentes recusados: 422", r.status_code == 422)

    print("\n## 6. Maria cria a conta e leva as análises")
    checa("vinculou 2", c.post("/v1/analises/vincular", headers=maria | s_maria).json() == {"vinculadas": 2})
    checa("a conta vê as 2", len(c.get("/v1/analises", headers=maria).json()) == 2)
    checa("a sessão anônima não vê mais", c.get(f"/v1/analises/{a1['id']}", headers=s_maria).status_code == 404)

    print("\n## 7. Seis meses depois: abriu em casa e continua aberta")
    url = f"/v1/analises/{a2['id']}/acompanhamentos"
    resp = {"meses": 6, "abriu": True, "aberto_hoje": True, "cnpj": "12345678000199"}
    checa("CNPJ sem consentimento: 409", c.post(url, json=resp, headers=maria).status_code == 409)
    c.post("/v1/consentimentos", json={"tipo": "cnpj_acompanhamento", "versao_termo": "2026-12"}, headers=maria)
    checa("com consentimento: registrado", c.post(url, json=resp, headers=maria).status_code == 201)
    checa("João não responde pela Maria: 404", c.post(url, json=resp, headers=joao).status_code == 404)

    print("\n## 8. Entradas inválidas")
    for desc, corpo in [("município com 3 dígitos", salao | {"idea": salao["idea"] | {"municipalityCode": "123"}}),
                        ("clientes por dia negativo", salao | {"finance": salao["finance"] | {"customersPerDay": -5}}),
                        ("custo variável de 140%", salao | {"finance": salao["finance"] | {"variableCostPercent": 140}})]:
        checa(f"{desc}: 422", c.post("/v1/analises", json=corpo, headers=s_outro).status_code == 422)

    print("\n## 9. Nova versão dos pesos (o que a calibração vai fazer)")
    banco.motor = {"versao": "1.1.0", "parametros": banco.motor["parametros"] | {
        "pesos": {"mercado": 0.2, "sobrevivencia": 0.2, "bolso": 0.45, "preparo": 0.15}}}
    novo = c.post("/v1/analises", json=salao, headers=s_outro).json()
    velho = c.get(f"/v1/analises/{a1['id']}", headers=maria).json()
    print(f"     mesma entrada: motor 1.0.0 deu {velho['indice']['score']}; motor 1.1.0 dá {novo['indice']['score']}")
    checa("a análise antiga continua com a nota do dia", velho["indice"]["score"] == i["score"] and velho["versoes"]["motor"] == "1.0.0")

    print("\n## 10. 60 análises seguidas")
    casos = [("Lanchonete", "2700300"), ("Barbearia", "2704302"), ("Oficina mecânica", "3550308"),
             ("Salão de beleza", "2927408"), ("Restaurante pequeno", "3304557"), ("Marmitaria", "2611606")]
    tempos, codigos = [], []
    for n in range(60):
        atv, mun = casos[n % len(casos)]
        t = time.perf_counter()
        rr = c.post("/v1/analises", json=salao | {"idea": {"activity": atv, "municipality": "x", "municipalityCode": mun}},
                    headers={"X-Vinga-Sessao": str(uuid.uuid4())})
        tempos.append((time.perf_counter() - t) * 1000)
        codigos.append(rr.status_code)
    tempos.sort()
    checa("60 de 60 gravadas", codigos.count(201) == 60)
    print(f"     tempo por análise: mediana {statistics.median(tempos):.0f} ms · p95 {tempos[56]:.0f} ms")


if __name__ == "__main__":
    import api.main as m
    print("Carregando os dados públicos (data/publicado/)…")
    subir(login_falso, 9999)
    subir(m.app, 8000)
    c = httpx.Client(base_url="http://127.0.0.1:8000", timeout=60)
    for _ in range(180):
        try:
            if c.get("/health").json().get("status") == "ok":
                break
        except httpx.HTTPError:
            pass
        time.sleep(1)
    else:
        sys.exit("A API não respondeu em 3 minutos. Confira se a pasta data/publicado/ existe.")
    print("API no ar:", c.get("/health").json())
    jornada(c, m.app.state.banco)
    print(f"\nRESULTADO: {ok} verificações OK, {falhas} falharam")
    if "--manter" in sys.argv:
        print("\nAPI aberta em http://127.0.0.1:8000/docs  (Ctrl+C para sair)")
        print("Cabeçalhos para testar: X-Vinga-Sessao = qualquer UUID (ex.: " + str(uuid.uuid4()) + ")")
        print("                        ou Authorization = Bearer token-maria")
        try:
            while True:
                time.sleep(1)
        except KeyboardInterrupt:
            pass
    sys.exit(1 if falhas else 0)
