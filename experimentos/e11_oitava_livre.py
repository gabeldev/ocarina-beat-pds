"""E11 — modo sem oitava: assobio e outros instrumentos, em qualquer oitava.

Uso:  PYTHONPATH=src .venv/bin/python experimentos/e11_oitava_livre.py

No modo sem oitava a busca da f0 vai de 80 a 4000 Hz (o passa-faixa continua 400–5000 Hz), e o segmentador e
o reconhecedor comparam só a classe da nota (a altura é dobrada numa oitava de referência). Perguntas:
1. Nas gravações reais de flauta, o modo sem oitava mantém o reconhecimento e continua sem trocar canções
   nem aceitar os negativos e os erros de propósito?
2. Em outras oitavas e timbres (flauta sintética, assobio quase senoidal, corda dedilhada), com ruído de
   sala, o modo com oitava fixa recusa e o sem oitava reconhece?
3. Quanto sobe a falsa aceitação, já que 12 classes de nota distinguem menos que 22 notas?

Saídas: e11_gravacoes.csv, e11_sintetico.csv, e11_simulacao.csv.
"""

import sys

import numpy as np

import comum as C
from e07_erros import notas_de
from ocarina_beat import audio
from ocarina_beat.jogo import sem_oitava
from ocarina_beat.notas import dobrar_oitava, midi_para_freq
from ocarina_beat.reconhecedor import reconhecer

FS = audio.FS
OITAVAS = (-2, -1, 0, 1, 2)


def assobio(midi, dur, rng):
    """Quase senoidal, com leve oscilação de altura e sopro (ruído) por cima."""
    n = int(dur * FS)
    t = np.arange(n) / FS
    f = midi_para_freq(midi) * (1 + 0.003 * np.sin(2 * np.pi * 5.5 * t))
    env = np.minimum(1, t / 0.03) * np.minimum(1, (dur - t) / 0.04)
    return env * (0.25 * np.sin(2 * np.pi * np.cumsum(f) / FS) + 0.01 * rng.standard_normal(n))


def corda(midi, dur, rng):
    """Corda dedilhada (Karplus–Strong): ataque forte, decaimento e harmônicos ricos."""
    p = max(int(round(FS / midi_para_freq(midi))), 2)
    buf, out = rng.uniform(-1, 1, p), np.zeros(int(dur * FS))
    for i in range(len(out)):
        out[i] = buf[i % p]
        buf[i % p] = 0.996 * 0.5 * (buf[i % p] + buf[(i + 1) % p])
    return 0.3 * out


def flauta(midi, dur, rng):
    return audio.nota(midi, dur, vibrato=dur > 0.4)


TIMBRES = {"flauta sintética": (flauta, (-1, 0, 1)), "assobio": (assobio, (0, 1, 2)), "corda dedilhada": (corda, (-2, -1, 0))}


def melodia(c, timbre, oitavas, rng, bpm=100):
    seg = 60.0 / bpm
    partes = [np.zeros(FS // 2)]
    for n in c["notes"]:
        d = n["beats"] * seg
        partes += [timbre(n["midi"] + 12 * oitavas, max(d - 0.06, 0.05), rng), np.zeros(int(0.06 * FS))]
    x = np.concatenate(partes + [np.zeros(FS)])
    return x + 0.002 * rng.standard_normal(len(x))  # ruído de sala (~ -54 dBFS)


def _sintetico(args):
    c, nome, oit, rep = args
    rng = np.random.default_rng(abs(hash((c["id"], nome, oit))) % 2**32)
    x = melodia(c, TIMBRES[nome][0], oit, rng)
    linha = {"cancao": c["id"], "timbre": nome, "oitava": oit,
             "f0_min_hz": round(min(midi_para_freq(n["midi"] + 12 * oit) for n in c["notes"])),
             "f0_max_hz": round(max(midi_para_freq(n["midi"] + 12 * oit) for n in c["notes"]))}
    for livre in (False, True):
        rec = C.reconhecidas(C.processar(x, FS, rep, oitava_livre=livre))
        chave = "sem_oitava" if livre else "com_oitava"
        linha[chave] = c["id"] in rec
        linha[chave + "_errada"] = sum(1 for r in rec if r != c["id"])
    return linha


def simulacao(rep, n, rng):
    """Falsa aceitação no reconhecedor, sem áudio, com o repertório e as notas dobrados."""
    rep_d = [sem_oitava(c) for c in rep]
    faixa = sorted({x["midi"] for c in rep for x in c["notes"]})
    dobra = lambda ms: [int(round(dobrar_oitava(m))) for m in ms]
    linhas = []
    for livre, r in ((False, rep), (True, rep_d)):
        modo = "sem oitava" if livre else "com oitava"
        f = dobra if livre else (lambda ms: ms)
        aceitas = 0
        for _ in range(n):
            k = rng.integers(6, 13)
            notas = notas_de(f(rng.choice(faixa, k)), rng.choice([0.25, 0.4, 0.5, 0.75, 1.0, 1.5], k))
            aceitas += reconhecer(notas, r) is not None
        linhas.append({"modo": modo, "caso": "aleatória", "n": n, "aceitas": aceitas})
        tot = ac = 0
        for c in rep:
            k = c["reconhecer_primeiras"]
            midis = [x["midi"] for x in c["notes"][:k]]
            beats = np.array([x["beats"] for x in c["notes"][:k]]) * 0.4
            for pos in range(k):
                for d in (-2, -1, 1, 2):
                    m = list(midis)
                    m[pos] += d
                    tot += 1
                    ac += reconhecer(notas_de(f(m), beats), r) is not None
        linhas.append({"modo": modo, "caso": "1 nota trocada", "n": tot, "aceitas": ac})
    return linhas


def main(argv=None):
    rep, sess, sint = C.carregar(argv, __doc__)
    # 1. gravações reais
    linhas = []
    for livre in (False, True):
        m = C.avaliar_config(sess, rep, oitava_livre=livre)
        linhas.append({"modo": "sem oitava" if livre else "com oitava (padrão)", **{k: m[k] for k in (
            "reconhecimento", "reconhecida_errada", "falsas_cancoes", "falsas_notas_min", "ms_por_s", "n_cancoes",
            "n_negativas", "n_erros")}})
    C.tabela(linhas, titulo="E11 — gravações reais de flauta")
    C.salvar_csv("e11_gravacoes", linhas)
    # 2. outras oitavas e timbres
    casos = [(c, nome, o, rep) for c in rep for nome, (_, oits) in TIMBRES.items() for o in oits]
    sintet = C.mapear(_sintetico, casos)
    resumo = []
    for nome, (_, oits) in TIMBRES.items():
        for o in oits:
            g = [l for l in sintet if l["timbre"] == nome and l["oitava"] == o]
            resumo.append({"timbre": nome, "oitava": f"{o:+d}", "faixa_hz": f"{min(l['f0_min_hz'] for l in g)}–{max(l['f0_max_hz'] for l in g)}",
                           "com_oitava": f"{sum(l['com_oitava'] for l in g)}/{len(g)}",
                           "sem_oitava": f"{sum(l['sem_oitava'] for l in g)}/{len(g)}",
                           "erradas": sum(l["com_oitava_errada"] + l["sem_oitava_errada"] for l in g)})
    C.tabela(resumo, titulo="E11 — outras oitavas e timbres (sintético, com ruído de sala)")
    C.salvar_csv("e11_sintetico", sintet)
    # 3. falsa aceitação
    sim = simulacao(rep, 3000, np.random.default_rng(11))
    for l in sim:
        l["taxa"] = l["aceitas"] / l["n"]
        lo, hi = C.wilson(l["aceitas"], l["n"])
        l["ic95_sup"] = hi
    C.tabela(sim, titulo="E11 — falsa aceitação (simulação)")
    C.salvar_csv("e11_simulacao", sim)


if __name__ == "__main__":
    sys.exit(main())
