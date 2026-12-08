"""E02 — notas reais: acurácia de nota, eventos (precisão/revocação/F1), afinação e matriz de confusão.

Uso:  PYTHONPATH=src .venv/bin/python experimentos/e02_notas_reais.py [--sinteticos]

Sessões usadas:
- `cancao`: as notas detectadas são alinhadas com uma referência (comum.alinhar). Acerto = nota dentro
  da tolerância do jogo (±0,7 semitom). Notas a mais são inserções (falsos eventos); notas da
  referência que a execução alcançou e não apareceram são omissões. Parar no meio não conta como erro.
  Cada gravação repete a canção (ou só o trecho de reconhecimento) várias vezes, e não há anotação
  manual do que foi tocado; por isso a referência é a partitura repetida ou o trecho de reconhecimento
  repetido, a que tiver menor custo de edição. Erros do executante continuam contando como erros.
  Gravações tocadas em outro tom (`tonalidade` nos metadados) ficam de fora: não há referência absoluta;
- `nota` (alvo = nome, ex. A5): a nota mais longa detectada deve ser a do alvo.

Métrica complementar: alinhamento com recomeços (comum.alinhar_recomeco), em que a referência pode
voltar ao início da canção pagando o custo de um erro. Separa "quem toca recomeçou" de "o sistema
errou a nota"; é reportada ao lado da principal, não no lugar dela.

As trocas da métrica principal são separadas pelo intervalo entre a nota detectada e a esperada
(1 semitom, 2 semitons, oitava, 3 a 11 semitons), e conta-se quantas vezes a nota detectada pertence
à canção (indício de nota tocada fora da ordem da referência, e não de erro de estimação de altura).

Saídas: e02_sessoes.csv, e02_grupos.csv, e02_notas.csv (uma linha por nota alinhada), e02_trocas.csv,
e02_recomecos.csv, e02_confusao.png, e02_cents.png.
"""

import sys
from collections import Counter, defaultdict

import numpy as np

import comum as C


def grupo(s):
    if s.executante.startswith("youtube"):
        return "vídeos (caixa de som)"
    return "executante, sala normal" if s.condicao == "normal" else "executante, condição difícil"


def avaliar(s, rep):
    ex = C.processar(s.x, s.fs, rep)
    linhas_notas = []
    if s.tipo == "cancao":
        ref, esp, al = C.referencia(ex.notas, rep, s.alvo)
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
        completa = [x["midi"] for x in next(c for c in rep if c["id"] == s.alvo)["notes"]]
        rc = C.alinhar_recomeco(ex.notas, completa)
        res = {"sessao": s.id, "tipo": s.tipo, "alvo": s.alvo, "executante": s.executante, "condicao": s.condicao,
               "grupo": grupo(s), "referencia": ref, "detectadas": n_det, "tocadas": al.tocadas, "acertos": al.acertos, "trocas": al.trocas,
               "insercoes": len(al.insercoes), "omissoes": len(al.omissoes),
               "acuracia": C.taxa(al.acertos, al.acertos + al.trocas + len(al.omissoes)),
               "precisao": al.precisao(n_det), "revocacao": al.revocacao, "f1": al.f1(n_det),
               **{f"rc_{k}": v for k, v in rc.items()}}
    else:  # nota sustentada
        alvo = C.nome_para_midi(s.alvo or "")
        longa = max(ex.notas, key=lambda n: n.duracao, default=None)
        ok = bool(longa and alvo is not None and abs(longa.midi + longa.cents_medio / 100 - alvo) <= 0.7)
        if longa and alvo is not None:
            linhas_notas.append({"sessao": s.id, "esperada": s.alvo, "detectada": C.nome_nota(longa.midi), "acerto": ok,
                                 "cents": round(C.cents_da_nota(longa, alvo), 1), "duracao_s": round(longa.duracao, 3)})
        res = {"sessao": s.id, "tipo": s.tipo, "alvo": s.alvo, "executante": s.executante, "condicao": s.condicao,
               "grupo": grupo(s), "referencia": "nota", "detectadas": len(ex.notas), "tocadas": 1, "acertos": int(ok), "trocas": int(not ok and longa is not None),
               "insercoes": max(len(ex.notas) - 1, 0), "omissoes": int(longa is None), "acuracia": float(ok)}
    return res, linhas_notas


def _avaliar(args):
    return avaliar(*args)


def main(argv=None):
    rep, sess, _ = C.carregar(argv, __doc__)
    fora = [s.id for s in sess if s.tipo == "transposta"]
    sess = [s for s in sess if s.tipo in ("cancao", "nota") and (s.tipo == "nota" or C.esperadas(rep, s.alvo))]
    if fora:
        print(f"Fora da avaliação (tocadas em outro tom): {', '.join(fora)}")
    if not sess:
        print("Nenhuma sessão de canção ou nota.")
        return
    resultados = C.mapear(_avaliar, [(s, rep) for s in sess])
    por_sessao = [r for r, _ in resultados]
    notas = [l for _, ls in resultados for l in ls]

    C.tabela(por_sessao, ["sessao", "referencia", "detectadas", "tocadas", "acertos", "trocas", "insercoes", "omissoes",
                          "acuracia", "precisao", "revocacao", "f1"], "Por sessão")

    # agregado (micro: soma das contagens), geral e por grupo
    def agregar(rs, rotulo):
        tot = Counter()
        for r in rs:
            tot.update({k: r[k] for k in ("detectadas", "tocadas", "acertos", "trocas", "insercoes", "omissoes")})
        prec = C.taxa(tot["acertos"], tot["detectadas"])
        rev = C.taxa(tot["acertos"], tot["tocadas"])
        return {"grupo": rotulo, "sessoes": len(rs), **tot,
                "acuracia_nota": C.taxa(tot["acertos"], tot["acertos"] + tot["trocas"] + tot["omissoes"]),
                "precisao": prec, "revocacao": rev,
                "f1": (2 * prec * rev / (prec + rev)) if prec and rev else 0.0}

    grupos = [agregar([r for r in por_sessao if r["grupo"] == g], g) for g in sorted({r["grupo"] for r in por_sessao})]
    agregado = agregar(por_sessao, "todas")
    C.tabela(grupos + [agregado], titulo="Agregado (metas: acurácia ≥ 0,90; F1 ≥ 0,85)")

    # trocas por intervalo (detectada - esperada)
    def faixa(l):
        d = abs(C.nome_para_midi(l["detectada"]) - C.nome_para_midi(l["esperada"]))
        if d == 1:
            return "1 semitom"
        if d == 2:
            return "2 semitons"
        if d in (12, 24):
            return "oitava"
        return "3 a 11 semitons"
    trocas = [l for l in notas if not l["acerto"] and "(" not in l["esperada"] + l["detectada"]
              and l["sessao"] in {r["sessao"] for r in por_sessao if r["tipo"] == "cancao"}]
    cont = Counter(faixa(l) for l in trocas)
    curtas = Counter(faixa(l) for l in trocas if l["duracao_s"] is not None and l["duracao_s"] < 0.1)
    alvo_de = {r["sessao"]: r["alvo"] for r in por_sessao}
    notas_da = {c["id"]: {x["midi"] for x in c["notes"]} for c in rep}
    na_cancao = Counter(faixa(l) for l in trocas if C.nome_para_midi(l["detectada"]) in notas_da[alvo_de[l["sessao"]]])
    ordem_f = ["1 semitom", "2 semitons", "oitava", "3 a 11 semitons"]
    tab_trocas = [{"intervalo": f, "trocas": cont[f], "fracao": C.taxa(cont[f], len(trocas)),
                   "detectada_e_nota_da_cancao": na_cancao[f], "menos_de_100ms": curtas[f]} for f in ordem_f]
    C.tabela(tab_trocas, titulo=f"Trocas por intervalo entre detectada e esperada ({len(trocas)} trocas)")
    C.salvar_csv("e02_trocas.csv", tab_trocas)

    # métrica complementar: alinhamento com recomeços
    can = [r for r in por_sessao if r["tipo"] == "cancao"]
    def agregar_rc(rs, rotulo):
        t = Counter()
        for r in rs:
            t.update({k: r[f"rc_{k}"] for k in ("acertos", "trocas", "insercoes", "omissoes", "recomecos")})
        a, sb, ins, om = t["acertos"], t["trocas"], t["insercoes"], t["omissoes"]
        prec, rev = C.taxa(a, a + sb + ins), C.taxa(a, a + sb + om)
        return {"grupo": rotulo, "sessoes": len(rs), **t, "acuracia_nota": rev, "precisao": prec,
                "f1": (2 * prec * rev / (prec + rev)) if prec and rev else 0.0}
    rc = [agregar_rc([r for r in can if r["grupo"] == g], g) for g in sorted({r["grupo"] for r in can})]
    rc.append(agregar_rc(can, "todas"))
    C.tabela(rc, titulo="Métrica complementar: alinhamento com recomeços (custo de um erro por recomeço)")
    C.salvar_csv("e02_recomecos.csv", rc)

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
    C.salvar_csv("e02_grupos.csv", grupos + [agregado])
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
