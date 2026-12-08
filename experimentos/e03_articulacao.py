"""E03 — repetição, legato e pausas: como o segmentador separa (ou junta) as notas.

Uso:  PYTHONPATH=src .venv/bin/python experimentos/e03_articulacao.py [--sinteticos]

Parte 1 (gravações de canção): distribuição dos intervalos entre notas consecutivas
(ligado < 30 ms, pausa curta < 250 ms, pausa longa) e da duração das notas; notas curtas
inseridas (fantasmas de troca de dedilhado) com e sem a confirmação de legato de 8 quadros.

Parte 2 (sintético, controlado):
- reataque: uma nota longa com um "vale" de energia de profundidade variável no meio
  (de oscilação do sopro, ~12 dB, até um "tu" de língua, > 20 dB). Esperado: 1 nota abaixo de 20 dB, 2 acima;
- nota de passagem: troca Lá5 -> Si5 passando por Dó6 por um tempo variável. Esperado: a passagem
  só vira nota quando dura mais que a confirmação de legato (8 quadros ≈ 85 ms).

Saídas: e03_intervalos.csv, e03_reataque.csv, e03_passagem.csv, e03_intervalos.png, e03_reataque.png.
"""

import sys

import numpy as np

import comum as C
from ocarina_beat.notas import midi_para_freq
from ocarina_beat.segmentador import Segmentador

FS = 48000
HOP = 512


def _ruido(n, rng):
    return 0.002 * rng.standard_normal(n)


def tom(midi, dur, amp=0.2):
    t = np.arange(int(dur * FS)) / FS
    env = np.minimum(1, t / 0.01) * np.minimum(1, (dur - t) / 0.01)
    return amp * env * np.sin(2 * np.pi * midi_para_freq(midi) * t)


def nota_com_vale(prof_db, dur=1.2, vale_s=0.06, midi=81):
    """Nota contínua cuja amplitude desce `prof_db` no meio e volta (rampa de 30 ms em cada lado)."""
    t = np.arange(int(dur * FS)) / FS
    g = np.ones_like(t)
    meio, r = dur / 2, 0.03
    a = 10 ** (-prof_db / 20)
    desc = (t > meio - vale_s / 2 - r) & (t <= meio - vale_s / 2)
    g[desc] = 1 - (1 - a) * (t[desc] - (meio - vale_s / 2 - r)) / r
    g[(t > meio - vale_s / 2) & (t < meio + vale_s / 2)] = a
    sob = (t >= meio + vale_s / 2) & (t < meio + vale_s / 2 + r)
    g[sob] = a + (1 - a) * (t[sob] - (meio + vale_s / 2)) / r
    return tom(midi, dur) * g


def passagem(ms, de=81, via=84, para=83):
    return np.concatenate([tom(de, 0.5), tom(via, ms / 1000), tom(para, 0.5)])


def contar_notas(x, rng, **kw):
    x = np.concatenate([np.zeros(FS // 2), x, np.zeros(FS // 2)])
    x = x + _ruido(len(x), rng)
    return [C.nome_nota(n.midi) for n in C.processar(x, FS, None, **kw).notas]


def _intervalos(args):
    s, rep = args
    ex = C.processar(s.x, s.fs, rep)
    ex8 = ex.notas
    ex3 = C.processar(s.x, s.fs, rep, min_quadros_transicao=3).notas  # sem a confirmação de legato
    esp = C.esperadas(rep, s.alvo)
    al8, al3 = C.alinhar(ex8, esp), C.alinhar(ex3, esp)
    linhas = []
    for a, b in zip(ex8, ex8[1:]):
        gap = b.inicio - a.fim
        linhas.append({"sessao": s.id, "intervalo_s": round(gap, 4), "duracao_s": round(a.duracao, 3),
                       "classe": "ligado" if gap < 0.03 else ("pausa curta" if gap < 0.25 else "pausa longa")})
    return linhas, {"sessao": s.id, "insercoes_legato8": len(al8.insercoes), "insercoes_legato3": len(al3.insercoes),
                    "notas_legato8": len(ex8), "notas_legato3": len(ex3)}


def main(argv=None):
    rep, sess, _ = C.carregar(argv, __doc__)
    cancoes = [s for s in sess if s.tipo == "cancao" and C.esperadas(rep, s.alvo)]

    # parte 1 ---------------------------------------------------------------
    res = C.mapear(_intervalos, [(s, rep) for s in cancoes])
    linhas = [l for ls, _ in res for l in ls]
    comp = [c for _, c in res]
    if linhas:
        gaps = np.array([l["intervalo_s"] for l in linhas])
        classes = {c: sum(1 for l in linhas if l["classe"] == c) for c in ("ligado", "pausa curta", "pausa longa")}
        print("### Intervalos entre notas consecutivas (gravações)\n")
        print(f"{len(gaps)} intervalos: " + ", ".join(f"{k}: {v} ({v / len(gaps):.0%})" for k, v in classes.items()))
        med, p95 = C.mediana_p95(gaps)
        print(f"mediana {med * 1000:.0f} ms, P95 {p95 * 1000:.0f} ms\n")
        C.tabela(comp, titulo="Notas inseridas com e sem a confirmação de legato (8 × 3 quadros)")
        C.salvar_csv("e03_intervalos.csv", linhas)
        with C.Figura("e03_intervalos.png", 9, 3.4, ncols=2) as (fig, ax):
            ax[0].hist(gaps * 1000, bins=30, color="tab:blue")
            ax[0].axvline(30, color="gray", ls="--", lw=0.8)
            ax[0].set_xlabel("intervalo entre notas (ms)")
            ax[0].set_ylabel("ocorrências")
            ax[0].set_title("Pausas para trocar o dedilhado")
            ax[1].hist([l["duracao_s"] for l in linhas], bins=30, color="tab:orange")
            ax[1].set_xlabel("duração da nota (s)")
            ax[1].set_title("Duração das notas")

    # parte 2 ---------------------------------------------------------------
    rng = np.random.default_rng(0)
    rea = []
    for prof in (3, 6, 9, 12, 15, 18, 21, 24, 30, 40):
        n = contar_notas(nota_com_vale(prof), rng)
        rea.append({"profundidade_db": prof, "notas": len(n), "detectadas": " ".join(n),
                    "esperado": 2 if prof > 20 else 1})
    C.tabela(rea, titulo="Reataque: vale de energia no meio de uma nota (limiar do segmentador = 20 dB)")
    C.salvar_csv("e03_reataque.csv", rea)

    pas = []
    for ms in (20, 40, 60, 80, 100, 120, 160, 200):
        n = contar_notas(passagem(ms), rng)
        n3 = contar_notas(passagem(ms), rng, min_quadros_transicao=3)
        pas.append({"passagem_ms": ms, "notas_legato8": " ".join(n), "notas_legato3": " ".join(n3)})
    C.tabela(pas, titulo="Nota de passagem (Lá5 → Dó6 por X ms → Si5)")
    C.salvar_csv("e03_passagem.csv", pas)

    with C.Figura("e03_reataque.png", 5, 3.2) as (fig, ax):
        ax.step([r["profundidade_db"] for r in rea], [r["notas"] for r in rea], where="mid", marker="o")
        ax.axvline(20, color="tab:red", ls="--", lw=0.8, label="limiar (queda = 0,1)")
        ax.set_xlabel("profundidade do vale (dB)")
        ax.set_ylabel("notas detectadas")
        ax.set_yticks([1, 2])
        ax.legend()
        ax.set_title("Oscilação do sopro × reataque")


if __name__ == "__main__":
    main(sys.argv[1:])
