"""Quem está chamando a API: a pessoa logada (Supabase Auth) e/ou a sessão anônima do aparelho.

- Logada: o app manda `Authorization: Bearer <access_token do Supabase>`. A API confirma o token no próprio
  Supabase (GET /auth/v1/user) e guarda a resposta por 60 s, para não consultar a cada chamada.
- Anônima: o app manda `X-Vinga-Sessao`, um id aleatório de 32 a 64 caracteres (crypto.randomUUID()).
  O id curto que o app usa hoje nos eventos NÃO serve: ele é previsível e aqui vale como senha. Quando a pessoa cria
  a conta, POST /v1/analises/vincular passa as análises da sessão para o usuário.
"""
from __future__ import annotations

import hashlib
import os
import re
import threading
import time
from dataclasses import dataclass

from fastapi import Header, HTTPException

# A sessão é a chave de acesso das análises anônimas: precisa ser imprevisível (crypto.randomUUID() no app).
SESSAO_OK = re.compile(r"^[A-Za-z0-9_-]{32,64}$")
_cache: dict[str, tuple[float, str]] = {}
_trava = threading.Lock()


@dataclass(frozen=True)
class Identidade:
    usuario: str | None
    sessao: str | None


def verificar_token(token: str) -> str:
    """Devolve o id do usuário dono do token ou levanta 401."""
    chave = hashlib.sha256(token.encode()).hexdigest()
    agora = time.monotonic()
    with _trava:
        hit = _cache.get(chave)
        if hit and hit[0] > agora:
            return hit[1]
    url, anon = os.environ.get("SUPABASE_URL", "").rstrip("/"), os.environ.get("SUPABASE_ANON_KEY", "")
    if not url or not anon:
        raise HTTPException(503, "Login ainda não configurado na API (SUPABASE_URL e SUPABASE_ANON_KEY).")
    import httpx
    try:
        r = httpx.get(f"{url}/auth/v1/user", headers={"apikey": anon, "Authorization": f"Bearer {token}"}, timeout=5)
    except httpx.HTTPError as e:
        raise HTTPException(503, "Não foi possível confirmar o login agora. Tente de novo.") from e
    if r.status_code != 200 or not r.json().get("id"):
        raise HTTPException(401, "Login expirado ou inválido. Entre de novo.")
    uid = str(r.json()["id"])
    with _trava:
        if len(_cache) > 2000:
            _cache.clear()
        _cache[chave] = (agora + 60, uid)
    return uid


def identidade(authorization: str | None = Header(None), x_vinga_sessao: str | None = Header(None)) -> Identidade:
    usuario = None
    if authorization:
        if not authorization.lower().startswith("bearer "):
            raise HTTPException(401, "Cabeçalho Authorization deve ser 'Bearer <token>'.")
        usuario = verificar_token(authorization[7:].strip())
    if x_vinga_sessao is not None and not SESSAO_OK.match(x_vinga_sessao):
        raise HTTPException(400, "X-Vinga-Sessao inválida: use um id aleatório de 32 a 64 caracteres (ex.: crypto.randomUUID()).")
    if not usuario and not x_vinga_sessao:
        raise HTTPException(400, "Envie X-Vinga-Sessao (anônimo) ou o token de login.")
    return Identidade(usuario, x_vinga_sessao)
