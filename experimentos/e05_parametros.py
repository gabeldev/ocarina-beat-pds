"""E05 — janela, salto e confirmação: compromisso entre acerto, falsos eventos e latência.

Uso:  PYTHONPATH=src .venv/bin/python experimentos/e05_parametros.py [--sinteticos]

Três varreduras, cada uma mudando um eixo a partir da configuração do jogo (janela 2048, salto 512,
confirmação de 3 quadros depois de silêncio e 8 em legato):
1. janela (N = 1024, 2048, 4096 amostras a 48 kHz = 21, 43, 85 ms);
2. salto (256, 512, 1024): define a resolução temporal; o segmentador conta quadros, então a
   confirmação em milissegundos muda junto;
3. confirmação (min_quadros = 2, 3, 5 depois de silêncio; min_quadros_transicao = 3, 5, 8, 12 em legato).
Mais a combinação 5 + 12 quadros, a de maior acurácia numa grade 3–5 × 8–16; ela não foi adotada
porque atrasa as notas ligadas (P95 da latência de nota) e detecta menos notas certas.
A latência de nota vai do ataque à nota exposta na tela (notas acertadas).

Saídas: e05_parametros.csv e e05_parametros.png.
"""

import sys

import comum as C

FS = 48000
COLUNAS = ["varredura", "valor", "reconhecimento", "acuracia_nota", "f1_eventos", "acertos", "falsas_notas_min",
           "falsas_cancoes", "lat_nota_med_ms", "lat_nota_p95_ms", "ms_por_s"]


def main(argv=None):
    rep, sess, _ = C.carregar(argv, __doc__)
    linhas = []
    for n in (1024, 2048, 4096):
        linhas.append({"varredura": "janela", "valor": f"{n} ({n / FS * 1000:.0f} ms)", **C.avaliar_config(sess, rep, janela=n)})
    for h in (256, 512, 1024):
        linhas.append({"varredura": "salto", "valor": f"{h} ({h / FS * 1000:.1f} ms)", **C.avaliar_config(sess, rep, hop=h)})
    for q in (2, 3, 5):
        linhas.append({"varredura": "confirmação após silêncio", "valor": f"{q} quadros",
                       **C.avaliar_config(sess, rep, min_quadros=q)})
    for q in (3, 5, 8, 12):
        linhas.append({"varredura": "confirmação em legato", "valor": f"{q} quadros",
                       **C.avaliar_config(sess, rep, min_quadros_transicao=q)})
    # combinação das duas confirmações (a melhor acurácia da grade 3–5 × 8–16 quadros)
    linhas.append({"varredura": "confirmações combinadas", "valor": "5 e 12 quadros",
                   **C.avaliar_config(sess, rep, min_quadros=5, min_quadros_transicao=12)})
    C.tabela(linhas, COLUNAS, "Varredura de parâmetros (padrão do jogo: janela 2048, salto 512, 3 e 8 quadros)")
    C.salvar_csv("e05_parametros.csv", linhas)

    grupos = list(dict.fromkeys(l["varredura"] for l in linhas))
    with C.Figura("e05_parametros.png", 3.2 * len(grupos), 3.4, ncols=len(grupos)) as (fig, ax):
        for a, g in zip(ax, grupos):
            ls = [l for l in linhas if l["varredura"] == g]
            x = range(len(ls))
            a.plot(x, [l["acuracia_nota"] or 0 for l in ls], "o-", label="acurácia de nota")
            a.plot(x, [l["reconhecimento"] or 0 for l in ls], "s-", label="reconhecimento")
            a.set_ylim(0, 1.05)
            a.set_xticks(list(x), [l["valor"].split(" ")[0] for l in ls])
            a.set_title(g, fontsize=10)
            b = a.twinx()
            b.plot(x, [l["latencia_med_ms"] or 0 for l in ls], "^--", color="tab:red", label="latência (ms)")
            b.set_ylabel("latência mediana (ms)", color="tab:red", fontsize=8)
        ax[0].legend(fontsize=7, loc="lower left")


if __name__ == "__main__":
    main(sys.argv[1:])
