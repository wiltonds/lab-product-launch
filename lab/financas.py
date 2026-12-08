"""Simulador financeiro determinístico (porte de webapp/shared/finance.ts).

Cenários com fatores explícitos; nada aqui é probabilidade. Os nomes dos campos seguem o app
(camelCase) para que a mesma entrada sirva aos dois lados durante a migração.
"""
from __future__ import annotations

FATORES = {
    "conservador": {"demand": 0.7, "ticket": 0.9},
    "intermediario": {"demand": 1, "ticket": 1},
    "otimista": {"demand": 1.3, "ticket": 1.1},
}

PADRAO = {"initialInvestment": 30000, "rent": 1800, "energy": 350, "water": 120, "internet": 100, "employees": 0,
          "ownerPay": 1500, "variableCostPercent": 30, "averageTicket": 45, "customersPerDay": 12, "operatingDays": 26}


def calcular_cenario(f: dict, cenario: str) -> dict:
    fat = FATORES[cenario]
    ticket = max(0, f["averageTicket"] * fat["ticket"])
    clientes = max(0, f["customersPerDay"] * fat["demand"])
    receita = ticket * clientes * max(0, f["operatingDays"])
    fixos = (max(0, f["rent"]) + max(0, f["energy"]) + max(0, f["water"]) + max(0, f["internet"])
             + max(0, f["employees"]) + max(0, f["ownerPay"]))
    taxa = min(95, max(0, f["variableCostPercent"])) / 100
    variaveis = receita * taxa
    contribuicao = ticket * (1 - taxa)
    return {
        "scenario": cenario,
        "assumptions": {"demandFactor": fat["demand"], "ticketFactor": fat["ticket"], "variableRate": taxa},
        "revenue": receita,
        "fixedCosts": fixos,
        "variableCosts": variaveis,
        "operatingResult": receita - variaveis - fixos,
        "breakEvenRevenue": fixos / (1 - taxa) if contribuicao > 0 else None,
        "breakEvenCustomersPerDay": fixos / (contribuicao * f["operatingDays"]) if contribuicao > 0 and f["operatingDays"] > 0 else None,
        "workingCapital": fixos * 3,
        "classification": "CENÁRIO SIMULADO",
    }
