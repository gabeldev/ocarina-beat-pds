"""E07 — erros controlados e falsa aceitação.

Uso:  PYTHONPATH=src .venv/bin/python experimentos/e07_erros.py [--sinteticos] [--n 3000]

Parte 1 (gravações): matriz de confusão entre canções no modo livre. Linhas = o que foi tocado
(canções, erros de propósito, canções tocadas em outro tom e negativos); colunas = o que o jogo
reconheceu (ou "nenhuma"). Como o reconhecimento é por altura absoluta, a canção transposta não deve
ser reconhecida.
Os erros de propósito (`--tipo erro --alvo <id>`) também rodam no modo aprender com a canção-alvo:
o esperado é divergência ou incompleta, nunca "completa".

Parte 2 (simulação sobre o reconhecedor, sem áudio): taxa de falsa aceitação com
- melodias aleatórias (notas da extensão do repertório, ritmos aleatórios);
- quase-acertos: o começo certo de cada canção com 1 nota trocada (±1 ou ±2 semitons);
- ritmo errado: notas certas com todas as durações iguais ou com o ritmo invertido. O jogo hoje
  reconhece só pelas notas (EXIGIR_RITMO = False), então esses casos são aceitos de propósito; eles
  rodam também com o ritmo obrigatório, para medir o que a checagem de ritmo acrescentaria.
A meta do projeto é falsa aceitação ≤ 5%.

Saídas: e07_confusao.csv, e07_aprender.csv, e07_simulacao.csv, e07_confusao.png.
"""

import argparse
import sys
from collections import Counter

import numpy as np

import comum as C
import ocarina_beat.reconhecedor as R
from ocarina_beat.reconhecedor import reconhecer
from ocarina_beat.segmentador import NotaDetectada


def _livre(args):
    s, rep = args
    return s, C.reconhecidas(C.processar(s.x, s.fs, rep))


ABLACAO = {  # nome: (MAX_PULOS, MIN_NOTA_S, exigir_ritmo)
    "atual (só notas, com passagens)": (R.MAX_PULOS, R.MIN_NOTA_S, False),
    "sem tolerância a passagens": (0, 0.0, False),
    "ritmo obrigatório": (R.MAX_PULOS, R.MIN_NOTA_S, True),
    "ritmo obrigatório, sem passagens": (0, 0.0, True),
}


def _livre_ablacao(args):
    s, rep, nome = args
    pulos, minimo, ritmo = ABLACAO[nome]
    R.MAX_PULOS, R.MIN_NOTA_S = pulos, minimo  # cada processo do pool ajusta antes de rodar
    try:
        return nome, s, C.reconhecidas(C.processar(s.x, s.fs, rep, exigir_ritmo=ritmo))
    finally:
        R.MAX_PULOS, R.MIN_NOTA_S = ABLACAO["atual (só notas, com passagens)"][:2]


def _aprender(args):
    s, rep = args
    ex = C.processar(s.x, s.fs, rep, modo="aprender", alvo=s.alvo)
    return s, Counter(e.tipo for e in ex.eventos if e.tipo in ("completa", "divergencia", "incompleta"))


def notas_de(midis, duracoes, pausa=0.08, t0=0.5):
    out, t = [], t0
    for m, d in zip(midis, duracoes):
        out.append(NotaDetectada(int(m), t, t + d, 0.0))
        t += d + pausa
    return out


def simular(rep, n, rng):
    ids = {c["id"] for c in rep}
    faixa = sorted({x["midi"] for c in rep for x in c["notes"]})
    linhas = []

    def registrar(caso, origem, r, esperado=None):
        linhas.append({"caso": caso, "origem": origem, "aceita": r is not None,
                       "reconhecida": None if r is None else r.id, "esperado": esperado})

    for _ in range(n):
        k = rng.integers(6, 13)
        midis = rng.choice(faixa, k)
        dur = rng.choice([0.25, 0.4, 0.5, 0.75, 1.0, 1.5], k)
        registrar("aleatoria", "-", reconhecer(notas_de(midis, dur), rep))
    s_beat = 0.4
    for c in rep:
        k = c["reconhecer_primeiras"]
        midis = [x["midi"] for x in c["notes"][:k]]
        beats = np.array([x["beats"] for x in c["notes"][:k]])
        registrar("correta (controle)", c["id"], reconhecer(notas_de(midis, beats * s_beat), rep), c["id"])
        for pos in range(k):
            for d in (-2, -1, 1, 2):
                m = list(midis)
                m[pos] += d
                registrar("1 nota trocada", c["id"], reconhecer(notas_de(m, beats * s_beat), rep))
        # só conta como ritmo errado se de fato diferir do certo (ex.: 1-2-1-1-2-1 invertido é igual)
        if not np.allclose(beats[:-1], beats[:-1].mean()):
            registrar("ritmo uniforme", c["id"], reconhecer(notas_de(midis, np.full(k, 0.4)), rep))
            registrar("ritmo uniforme (ritmo obrigatório)", c["id"],
                      reconhecer(notas_de(midis, np.full(k, 0.4)), rep, exigir_ritmo=True))
        if not np.allclose(beats[::-1][:-1], beats[:-1]):
            registrar("ritmo invertido", c["id"], reconhecer(notas_de(midis, beats[::-1] * s_beat), rep))
            registrar("ritmo invertido (ritmo obrigatório)", c["id"],
                      reconhecer(notas_de(midis, beats[::-1] * s_beat), rep, exigir_ritmo=True))
    return [l for l in linhas if l["origem"] == "-" or l["origem"] in ids]


def main(argv=None):
    ap = argparse.ArgumentParser(add_help=False)
    ap.add_argument("--n", type=int, default=3000)
    extra, resto = ap.parse_known_args(argv)
    rep, sess, _ = C.carregar(resto, __doc__)
    rng = np.random.default_rng(0)

    # parte 1 ---------------------------------------------------------------
    alvo_valido = lambda s: s.tipo == "cancao" and C.esperadas(rep, s.alvo)
    usadas = [s for s in sess if alvo_valido(s) or s.tipo in ("erro", *C.NEGATIVOS, "livre", "transposta")]
    res = C.mapear(_livre, [(s, rep) for s in usadas])
    rot = lambda s: s.alvo if s.tipo == "cancao" else (f"{s.tipo}: {s.alvo}" if s.tipo in ("erro", "transposta") else s.tipo)
    linhas_m = sorted({rot(s) for s, _ in res})
    colunas = [c["id"] for c in rep] + ["nenhuma"]
    M = np.zeros((len(linhas_m), len(colunas)))
    conf = []
    for s, rec in res:
        for x in rec or ["nenhuma"]:
            M[linhas_m.index(rot(s)), colunas.index(x)] += 1
        conf.append({"sessao": s.id, "tocado": rot(s), "reconhecidas": " ".join(rec) or "nenhuma",
                     "correto": (s.alvo in rec and len(set(rec)) == 1) if s.tipo == "cancao" else not rec})
    C.tabela(conf, titulo="Modo livre: o que foi reconhecido em cada gravação")
    pos = [c for c, (s, _) in zip(conf, res) if s.tipo == "cancao"]
    neg = [c for c, (s, _) in zip(conf, res) if s.tipo != "cancao"]
    print(f"Canções reconhecidas corretamente: {sum(c['correto'] for c in pos)}/{len(pos)}; "
          f"gravações sem canção com reconhecimento indevido: {sum(not c['correto'] for c in neg)}/{len(neg)}\n")
    C.salvar_csv("e07_confusao.csv", conf)
    with C.Figura("e07_confusao.png", 1.5 + 0.8 * len(colunas), 1 + 0.45 * len(linhas_m)) as (fig, ax):
        C.matriz_confusao(ax, M, linhas_m, colunas, "Tocado × reconhecido (modo livre)")

    erros = [s for s in sess if s.tipo == "erro" and C.esperadas(rep, s.alvo)]
    if erros:
        apr = [{"sessao": s.id, "alvo": s.alvo, "obs": s.obs, **{k: cnt.get(k, 0) for k in ("completa", "divergencia", "incompleta")},
                "correto": cnt.get("completa", 0) == 0} for s, cnt in C.mapear(_aprender, [(s, rep) for s in erros])]
        C.tabela(apr, titulo="Modo aprender com erros de propósito (esperado: nenhuma 'completa')")
        C.salvar_csv("e07_aprender.csv", apr)
    else:
        print("(sem gravações do tipo erro com alvo do repertório)\n")

    # ablação do reconhecedor nas gravações -------------------------------------
    alvos = [s for s in usadas if s.tipo == "cancao"]
    negs = [s for s in usadas if s.tipo != "cancao"]
    res_a = C.mapear(_livre_ablacao, [(s, rep, nome) for nome in ABLACAO for s in alvos + negs])
    abl = []
    for nome in ABLACAO:
        rs = [(s, rec) for n, s, rec in res_a if n == nome]
        certas = sum(1 for s, rec in rs if s.tipo == "cancao" and s.alvo in rec)
        erradas = sum(1 for s, rec in rs if s.tipo == "cancao" for x in rec if x != s.alvo)
        indevidas = sum(1 for s, rec in rs if s.tipo != "cancao" and rec)
        lo, hi = C.wilson(certas, len(alvos))
        abl.append({"reconhecedor": nome, "cancoes": len(alvos), "reconhecidas": certas,
                    "taxa": certas / len(alvos), "ic95": f"[{lo:.2f}; {hi:.2f}]",
                    "cancao_errada": erradas, "sem_cancao_com_reconhecimento": f"{indevidas}/{len(negs)}"})
    C.tabela(abl, titulo="Ablação do reconhecedor nas gravações (modo livre)")
    C.salvar_csv("e07_ablacao.csv", abl)

    # parte 2 ---------------------------------------------------------------
    sim = simular(rep, extra.n, rng)
    resumo = []
    for caso in dict.fromkeys(l["caso"] for l in sim):
        ls = [l for l in sim if l["caso"] == caso]
        aceitas = sum(l["aceita"] for l in ls)
        resumo.append({"caso": caso, "testes": len(ls), "aceitas": aceitas, "taxa": aceitas / len(ls)})
    C.tabela(resumo, titulo="Simulação no reconhecedor (controle deve ser 1; os demais, ≤ 0,05)")
    detalhe = Counter((l["caso"], l["origem"]) for l in sim if l["aceita"] and l["caso"] != "correta (controle)")
    if detalhe:
        C.tabela([{"caso": c, "cancao": o, "aceitas": n} for (c, o), n in detalhe.items()], titulo="Aceitações indevidas por canção")
    C.salvar_csv("e07_simulacao.csv", sim)


if __name__ == "__main__":
    main(sys.argv[1:])
