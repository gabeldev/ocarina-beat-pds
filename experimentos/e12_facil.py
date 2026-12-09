"""E12 — modo fácil: o desenho da melodia (intervalos), em qualquer tom e oitava.

Uso:  PYTHONPATH=src .venv/bin/python experimentos/e12_facil.py

No modo fácil a primeira nota tocada define a transposição (fracionária, em semitons) e as demais são
comparadas com a canção transposta, com a mesma tolerância de ±70 cents e as mesmas notas de passagem.
A busca da f0 usa a faixa larga (80–4000 Hz), sem dobrar a oitava (a dobra estragaria os intervalos).
Perguntas:
1. Nas gravações reais de flauta, o fácil mantém o reconhecimento e continua sem trocar canções nem
   aceitar negativos e erros de propósito? As duas gravações em outra tonalidade passam a ser reconhecidas?
2. Em outros tons (inclusive fora da afinação de 440 Hz) e timbres, o difícil recusa e o fácil reconhece?
3. Quanto sobe a falsa aceitação, já que só os intervalos importam?

Saídas: e12_gravacoes.csv, e12_transpostas.csv, e12_sintetico.csv, e12_simulacao.csv.
"""

import sys

import numpy as np

import comum as C
from e07_erros import notas_de
from e11_oitava_livre import TIMBRES
from ocarina_beat import audio
from ocarina_beat.notas import midi_para_freq
from ocarina_beat.reconhecedor import reconhecer

FS = audio.FS
NIVEIS = ("dificil", "facil")
# deslocamentos em semitons: tons diferentes, oitavas e afinação fora de Lá 440 (+0,45 st = +45 cents)
DESLOCAMENTOS = {"flauta sintética": (-5, 0.45, 3), "assobio": (7.45, 12, 17), "corda dedilhada": (-19, -12, -8.45)}


def melodia(c, timbre, desloc, rng, bpm=100):
    seg = 60.0 / bpm
    partes = [np.zeros(FS // 2)]
    for n in c["notes"]:
        d = n["beats"] * seg
        partes += [timbre(n["midi"] + desloc, max(d - 0.06, 0.05), rng), np.zeros(int(0.06 * FS))]
    x = np.concatenate(partes + [np.zeros(FS)])
    return x + 0.002 * rng.standard_normal(len(x))  # ruído de sala (~ -54 dBFS)


def _sintetico(args):
    c, nome, desloc, rep = args
    rng = np.random.default_rng(abs(hash((c["id"], nome, desloc))) % 2**32)
    x = melodia(c, TIMBRES[nome][0], desloc, rng)
    linha = {"cancao": c["id"], "timbre": nome, "deslocamento_st": desloc,
             "f0_min_hz": round(min(midi_para_freq(n["midi"] + desloc) for n in c["notes"])),
             "f0_max_hz": round(max(midi_para_freq(n["midi"] + desloc) for n in c["notes"]))}
    for nivel in NIVEIS:
        rec = C.reconhecidas(C.processar(x, FS, rep, dificuldade=nivel))
        linha[nivel] = c["id"] in rec
        linha[nivel + "_errada"] = sum(1 for r in rec if r != c["id"])
    return linha


def _transposta(args):
    s, rep, nivel = args
    rec = C.reconhecidas(C.processar(s.x, s.fs, rep, dificuldade=nivel))
    return {"sessao": s.id, "alvo": s.alvo, "dificuldade": nivel, "reconhecida": s.alvo in rec,
            "outras": sum(1 for r in rec if r != s.alvo)}


def simulacao(rep, n, rng):
    """Falsa aceitação no reconhecedor, sem áudio: sequências aleatórias e com uma nota trocada,
    no tom original e transpostas (o fácil compara intervalos, então a transposição não pode ajudar)."""
    faixa = sorted({x["midi"] for c in rep for x in c["notes"]})
    linhas = []
    for nivel in NIVEIS:
        rel = nivel == "facil"
        aceitas = cromat = 0
        for _ in range(n):
            k = rng.integers(6, 13)
            dur = rng.choice([0.25, 0.4, 0.5, 0.75, 1.0, 1.5], k)
            aceitas += reconhecer(notas_de(rng.choice(faixa, k), dur), rep, relativo=rel) is not None
            cromat += reconhecer(notas_de(rng.integers(55, 100, k), dur), rep, relativo=rel) is not None
        linhas.append({"dificuldade": nivel, "caso": "aleatória (notas do repertório)", "n": n, "aceitas": aceitas})
        linhas.append({"dificuldade": nivel, "caso": "aleatória (cromática, Sol3–Ré♯7)", "n": n, "aceitas": cromat})
        tot = ac = certas = tot_c = 0
        for c in rep:
            k = c["reconhecer_primeiras"]
            midis = [x["midi"] for x in c["notes"][:k]]
            beats = np.array([x["beats"] for x in c["notes"][:k]]) * 0.4
            for desloc in (0, 5, -7):
                mm = [m + desloc for m in midis]
                r = reconhecer(notas_de(mm, beats), rep, relativo=rel)
                tot_c += 1
                certas += r is not None and r.id == c["id"]
                for pos in range(k):
                    for d in (-2, -1, 1, 2):
                        m = list(mm)
                        m[pos] += d
                        tot += 1
                        ac += reconhecer(notas_de(m, beats), rep, relativo=rel) is not None
        linhas.append({"dificuldade": nivel, "caso": "1 nota trocada (tons 0, +5, −7)", "n": tot, "aceitas": ac})
        linhas.append({"dificuldade": nivel, "caso": "canção certa (tons 0, +5, −7)", "n": tot_c, "aceitas": certas})
    return linhas


def main(argv=None):
    rep, sess, sint = C.carregar(argv, __doc__)
    # 1. gravações reais
    linhas = []
    for nivel in NIVEIS:
        m = C.avaliar_config(sess, rep, dificuldade=nivel)
        linhas.append({"dificuldade": nivel, **{k: m[k] for k in (
            "reconhecimento", "reconhecida_errada", "falsas_cancoes", "falsas_notas_min", "ms_por_s", "n_cancoes",
            "n_negativas", "n_erros")}})
    C.tabela(linhas, titulo="E12 — gravações reais de flauta")
    C.salvar_csv("e12_gravacoes", linhas)
    transp = [s for s in sess if s.tipo == "transposta"]
    if transp:
        tr = C.mapear(_transposta, [(s, rep, nivel) for s in transp for nivel in NIVEIS])
        C.tabela(tr, titulo="E12 — gravações em outra tonalidade")
        C.salvar_csv("e12_transpostas", tr)
    # 2. outros tons e timbres
    casos = [(c, nome, d, rep) for c in rep for nome, ds in DESLOCAMENTOS.items() for d in ds]
    sintet = C.mapear(_sintetico, casos)
    resumo = []
    for nome, ds in DESLOCAMENTOS.items():
        for d in ds:
            g = [l for l in sintet if l["timbre"] == nome and l["deslocamento_st"] == d]
            resumo.append({"timbre": nome, "deslocamento_st": f"{d:+g}",
                           "faixa_hz": f"{min(l['f0_min_hz'] for l in g)}–{max(l['f0_max_hz'] for l in g)}",
                           "dificil": f"{sum(l['dificil'] for l in g)}/{len(g)}",
                           "facil": f"{sum(l['facil'] for l in g)}/{len(g)}",
                           "erradas": sum(l["dificil_errada"] + l["facil_errada"] for l in g)})
    C.tabela(resumo, titulo="E12 — outros tons e timbres (sintético, com ruído de sala)")
    C.salvar_csv("e12_sintetico", sintet)
    # 3. falsa aceitação
    sim = simulacao(rep, 3000, np.random.default_rng(12))
    for l in sim:
        l["taxa"] = l["aceitas"] / l["n"]
        lo, hi = C.wilson(l["aceitas"], l["n"])
        l["ic95_sup"] = hi
    C.tabela(sim, titulo="E12 — falsa aceitação (simulação)")
    C.salvar_csv("e12_simulacao", sim)


if __name__ == "__main__":
    sys.exit(main())
