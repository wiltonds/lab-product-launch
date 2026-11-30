import { describe, expect, it } from "vitest";
import { moldeGenerico } from "../shared/moldes";

describe("molde de ideia escrita", () => {
  it("usa os números próprios da ideia quando ela tem", () => {
    const m = moldeGenerico({ id: "geladinho", tipo: "unidade", unidade: "geladinho", unidadePlural: "geladinhos", podeEmCasa: true,
      numeros: { ticket: 4, vendasDia: 40, capacidade: 80, investimento: { casa: 1500, ponto: 8000 } } });
    expect(m.ticket).toBe(4);
    expect(m.vendasDia).toBe(40);
    expect(m.investimento.casa).toBe(1500);
    expect(m.diasMes).toBe(26);          // o que a ideia não define vem do tipo
    expect(m.unidadePlural).toBe("geladinhos");
  });
  it("sem números próprios, fica o genérico do tipo (e um não contamina o outro)", () => {
    moldeGenerico({ id: "x", tipo: "unidade", numeros: { ticket: 4 } });
    expect(moldeGenerico({ id: "acai", tipo: "unidade" }).ticket).toBe(18);
  });
});
