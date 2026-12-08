"""Gera respostas reais de /v1/insights (data/publicado/) para o teste de paridade TypeScript × Python.

Rodar: python tests/fixtures/gerar_insights.py   (depois: cd webapp && pnpm exec tsx scripts/paridade.ts)
"""
import json
import sys
from pathlib import Path

RAIZ = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(RAIZ))
from fastapi.testclient import TestClient  # noqa: E402

import api.main as m  # noqa: E402

CASOS = {
    "lanchonete_arapiraca": {"municipio": "2700300", "atividade": "lanchonete"},
    "salao_maceio_bairro": {"municipio": "2704302", "atividade": "salao", "bairro": "PONTA VERDE"},
    "oficina_maceio": {"municipio": "2704302", "atividade": "oficina"},
    "barbearia_arapiraca": {"municipio": "2700300", "atividade": "barbearia"},
}

if __name__ == "__main__":
    c = TestClient(m.app)
    saida = {}
    for nome, q in CASOS.items():
        r = c.get("/v1/insights", params=q)
        assert r.status_code == 200, (nome, r.text)
        saida[nome] = r.json()
    (Path(__file__).parent / "insights_reais.json").write_text(json.dumps(saida, ensure_ascii=False, indent=1), encoding="utf-8")
    print({k: [s["id"] for s in v["signals"]] for k, v in saida.items()})
