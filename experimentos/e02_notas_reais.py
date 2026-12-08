"""E02 — notas reais: acurácia de nota, eventos (precisão/revocação/F1), afinação e matriz de confusão.

Uso:  PYTHONPATH=src .venv/bin/python experimentos/e02_notas_reais.py [--sinteticos]

Sessões usadas:
- `cancao`: as notas detectadas são alinhadas com a partitura (comum.alinhar). Acerto = nota dentro
  da tolerância do jogo (±0,7 semitom). Notas a mais são inserções (falsos eventos); notas da
  partitura que a execução alcançou e não apareceram são omissões. Parar no meio não conta como erro;
- `nota` (alvo = nome, ex. A5): a nota mais longa detectada deve ser a do alvo.

Saídas: e02_sessoes.csv, e02_notas.csv (uma linha por nota alinhada), e02_confusao.png, e02_cents.png.
"""

import sys
from collections import Counter, defaultdict

import numpy as np

import comum as C


def avaliar(s, rep):
    ex = C.processar(s.x, s.fs, rep)
    linhas_notas = []
    if s.tipo == "cancao":
        esp = C.esperadas(rep, s.alvo)
        al = C.alinhar(ex.notas, esp)
        for i, j, ok in al.pares:
            n = ex.notas[i]
            linhas_notas.append({"sessao": s.id, "esperada": C.nome_nota(esp[j]), "detectada": C.nome_nota(n.midi),
                                 "acerto": ok, "cents": round(C.cents_da_nota(n, esp[j]), 1),
                                 "duracao_s": round(n.duracao, 3)})
        for i in al.insercoes:
            n = ex.notas[i]
            linhas_notas.append({"sessao": s.id, "esperada": "(nenhuma)", "detectada": C.nome_nota(n.midi),
                                 "acerto": False, "cents": None, "duracao_s": round(n.duracao, 3)})
        for j in al.omissoes:
            linhas_notas.append({"sessao": s.id, "esperada": C.nome_nota(esp[j]), "detectada": "(omitida)",
                                 "acerto": False, "cents": None, "duracao_s": None})
        n_det = len(ex.notas)
        res = {"sessao": s.id, "tipo": s.tipo, "alvo": s.alvo, "executante": s.executante, "condicao": s.condicao,
               "detectadas": n_det, "tocadas": al.tocadas, "acertos": al.acertos, "trocas": al.trocas,
               "insercoes": len(al.insercoes), "omissoes": len(al.omissoes),
               "acuracia": C.taxa(al.acertos, al.acertos + al.trocas + len(al.omissoes)),
               "precisao": al.precisao(n_det), "revocacao": al.revocacao, "f1": al.f1(n_det)}
    else:  # nota sustentada
        alvo = C.nome_para_midi(s.alvo or "")
        longa = max(ex.notas, key=lambda n: n.duracao, default=None)
        ok = bool(longa and alvo is not None and abs(longa.midi + longa.cents_medio / 100 - alvo) <= 0.7)
        if longa and alvo is not None:
            linhas_notas.append({"sessao": s.id, "esperada": s.alvo, "detectada": C.nome_nota(longa.midi), "acerto": ok,
                                 "cents": round(C.cents_da_nota(longa, alvo), 1), "duracao_s": round(longa.duracao, 3)})
        res = {"sessao": s.id, "tipo": s.tipo, "alvo": s.alvo, "executante": s.executante, "condicao": s.condicao,
               "detectadas": len(ex.notas), "tocadas": 1, "acertos": int(ok), "trocas": int(not ok and longa is not None),
               "insercoes": max(len(ex.notas) - 1, 0), "omissoes": int(longa is None), "acuracia": float(ok)}
    return res, linhas_notas


def _avaliar(args):
    return avaliar(*args)


def main(argv=None):
    rep, sess, _ = C.carregar(argv, __doc__)
    sess = [s for s in sess if s.tipo in ("cancao", "nota") and (s.tipo == "nota" or C.esperadas(rep, s.alvo))]
    if not sess:
        print("Nenhuma sessão de canção ou nota.")
        return
    resultados = C.mapear(_avaliar, [(s, rep) for s in sess])
    por_sessao = [r for r, _ in resultados]
    notas = [l for _, ls in resultados for l in ls]

    C.tabela(por_sessao, ["sessao", "detectadas", "tocadas", "acertos", "trocas", "insercoes", "omissoes",
                          "acuracia", "precisao", "revocacao", "f1"], "Por sessão")

    # agregado (micro: soma das contagens)
    tot = Counter()
    for r in por_sessao:
        tot.update({k: r[k] for k in ("detectadas", "tocadas", "acertos", "trocas", "insercoes", "omissoes")})
    prec = C.taxa(tot["acertos"], tot["detectadas"])
    rev = C.taxa(tot["acertos"], tot["tocadas"])
    agregado = {"sessoes": len(por_sessao), **tot,
                "acuracia_nota": C.taxa(tot["acertos"], tot["acertos"] + tot["trocas"] + tot["omissoes"]),
                "precisao": prec, "revocacao": rev,
                "f1": (2 * prec * rev / (prec + rev)) if prec and rev else 0.0}
    C.tabela([agregado], titulo="Agregado (metas: acurácia ≥ 0,90; F1 ≥ 0,85)")

    # afinação por nota esperada
    cents = defaultdict(list)
    for l in notas:
        if l["acerto"] and l["cents"] is not None:
            cents[l["esperada"]].append(l["cents"])
    ordem = sorted(cents, key=C.nome_para_midi)
    afin = []
    for nome in ordem:
        v = np.array(cents[nome])
        med, p95 = C.mediana_p95(np.abs(v))
        afin.append({"nota": nome, "n": len(v), "media_cents": float(v.mean()), "desvio_padrao": float(v.std()),
                     "mediana_abs": med, "p95_abs": p95})
    C.tabela(afin, titulo="Afinação das notas acertadas, em cents (em relação ao temperamento igual)")

    # inserções curtas: quantas são "notas de passagem" (< 100 ms)
    ins = [l for l in notas if l["esperada"] == "(nenhuma)"]
    curtas = sum(1 for l in ins if l["duracao_s"] is not None and l["duracao_s"] < 0.1)
    print(f"Inserções: {len(ins)} ({curtas} com menos de 100 ms)\n")

    C.salvar_csv("e02_sessoes.csv", por_sessao + [{"sessao": "TOTAL", **agregado}])
    C.salvar_csv("e02_notas.csv", notas)

    # figuras
    esperadas = sorted({l["esperada"] for l in notas if l["esperada"] != "(nenhuma)"}, key=C.nome_para_midi)
    linhas = esperadas + ["(nenhuma)"]
    detect = sorted({l["detectada"] for l in notas if l["detectada"] != "(omitida)"}, key=C.nome_para_midi)
    colunas = detect + ["(omitida)"]
    M = np.zeros((len(linhas), len(colunas)))
    for l in notas:
        M[linhas.index(l["esperada"]), colunas.index(l["detectada"])] += 1
    with C.Figura("e02_confusao.png", 1 + 0.45 * len(colunas), 1 + 0.4 * len(linhas)) as (fig, ax):
        C.matriz_confusao(ax, M, linhas, colunas, "Nota esperada × detectada")
        ax.set_xlabel("detectada")
        ax.set_ylabel("esperada")
    if afin:
        with C.Figura("e02_cents.png", 1.5 + 0.6 * len(ordem), 3.6) as (fig, ax):
            ax.boxplot([cents[n] for n in ordem], tick_labels=ordem)
            ax.axhline(0, color="gray", lw=0.8)
            for lim in (-70, 70):
                ax.axhline(lim, color="tab:red", lw=0.8, ls="--")
            ax.set_ylabel("desvio (cents)")
            ax.set_title("Afinação por nota (tolerância do jogo: ±70 cents)")


if __name__ == "__main__":
    main(sys.argv[1:])
