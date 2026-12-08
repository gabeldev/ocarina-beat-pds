"""E06 — distância, intensidade e ruído: robustez da aquisição e do reconhecimento.

Uso:  PYTHONPATH=src .venv/bin/python experimentos/e06_condicoes.py [--sinteticos]

Parte 1 (gravações reais): métricas agrupadas pela condição anotada no gravador (--condicao),
com nível RMS, pico e saturação registrados nos metadados.

Parte 2 (degradação controlada das gravações de canção, mesmo áudio em todos os níveis):
- distância/intensidade: sinal atenuado de 0 a -40 dB sobre o ruído de sala (-54 dBFS);
- ruído aditivo: SNR de 30 a -5 dB, com ruído das sessões `ruido`/`fala` gravadas
  (ou, sem elas, ruído rosa sintético);
- saturação: ganho de 1× a 32× com corte em ±1 (como um microfone saturado).

Saídas: e06_condicoes.csv, e06_degradacao.csv e e06_degradacao.png.
"""

import sys
from collections import defaultdict

import numpy as np

import comum as C

COLS = ["condicao", "n", "reconhecimento", "acuracia_nota", "f1_eventos", "falsas_notas_min", "rms_dbfs", "pico_dbfs", "saturou"]
SALA_DBFS = -54.0


def ruido_rosa(n, rng):
    b = np.fft.rfft(rng.standard_normal(n))
    f = np.arange(len(b))
    b[1:] /= np.sqrt(f[1:])
    x = np.fft.irfft(b, n)
    return x / np.sqrt(np.mean(x**2))


def potencia_tom(x, fs, limiar_db=-40):
    """Potência média só nos quadros com som (onde a nota está), para definir a SNR."""
    q = 2048
    blocos = [x[i : i + q] for i in range(0, len(x) - q, q)]
    p = [np.mean(b**2) for b in blocos if 10 * np.log10(np.mean(b**2) + 1e-20) > limiar_db]
    return float(np.mean(p)) if p else float(np.mean(x**2))


def variante(s, x, rotulo, valor):
    return C.Sessao(f"{s.id}|{rotulo}={valor}", s.tipo, s.alvo, s.fs, x, s.executante, f"{rotulo} {valor}")


def main(argv=None):
    rep, sess, _ = C.carregar(argv, __doc__)
    rng = np.random.default_rng(0)

    # parte 1 ---------------------------------------------------------------
    grupos = defaultdict(list)
    for s in sess:
        grupos[s.condicao or "(sem anotação)"].append(s)
    linhas = []
    for cond, ss in sorted(grupos.items()):
        m = [s.meta for s in ss if s.meta]
        linhas.append({"condicao": cond, "n": len(ss), **C.avaliar_config(ss, rep),
                       "rms_dbfs": float(np.mean([d["rms_dbfs"] for d in m])) if m else None,
                       "pico_dbfs": float(np.max([d["pico_dbfs"] for d in m])) if m else None,
                       "saturou": sum(bool(d.get("saturou")) for d in m) if m else None})
    C.tabela(linhas, COLS, "Gravações por condição")
    C.salvar_csv("e06_condicoes.csv", linhas)

    # parte 2 ---------------------------------------------------------------
    base = [s for s in sess if s.tipo == "cancao" and C.esperadas(rep, s.alvo) and s.condicao in ("", "normal", "sintético")]
    if not base:
        print("Sem gravações de canção em condição normal para degradar.")
        return
    fontes_ruido = [s.x for s in sess if s.tipo in ("ruido", "fala")]
    ruido = np.concatenate(fontes_ruido) if fontes_ruido else ruido_rosa(48000 * 30, rng)
    ruido = ruido / np.sqrt(np.mean(ruido**2))
    origem_ruido = "gravado (ruido/fala)" if fontes_ruido else "rosa sintético"
    sala = 10 ** (SALA_DBFS / 20)

    deg = []
    for g_db in (0, -10, -20, -25, -30, -35, -40):
        vs = [variante(s, s.x * 10 ** (g_db / 20) + sala * rng.standard_normal(len(s.x)), "atenuacao_db", g_db) for s in base]
        deg.append({"degradacao": "atenuação (dB)", "nivel": g_db, **C.avaliar_config(vs, rep)})
    for snr in (30, 20, 15, 10, 5, 0, -5):
        vs = []
        for s in base:
            r = np.resize(np.roll(ruido, rng.integers(len(ruido))), len(s.x))
            vs.append(variante(s, s.x + r * np.sqrt(potencia_tom(s.x, s.fs) / 10 ** (snr / 10)), "snr_db", snr))
        deg.append({"degradacao": f"SNR (dB), ruído {origem_ruido}", "nivel": snr, **C.avaliar_config(vs, rep)})
    for ganho in (1, 2, 4, 8, 16, 32):
        vs = [variante(s, np.clip(s.x * ganho, -1, 1), "ganho", ganho) for s in base]
        deg.append({"degradacao": "saturação (ganho ×)", "nivel": ganho, **C.avaliar_config(vs, rep)})
    print(f"{len(base)} gravações de canção degradadas")
    C.tabela(deg, ["degradacao", "nivel", "reconhecimento", "acuracia_nota", "f1_eventos", "latencia_med_ms"],
             "Degradação controlada")
    C.salvar_csv("e06_degradacao.csv", deg)

    tipos = list(dict.fromkeys(d["degradacao"] for d in deg))
    with C.Figura("e06_degradacao.png", 3.3 * len(tipos), 3.3, ncols=len(tipos)) as (fig, ax):
        for a, t in zip(ax, tipos):
            ds = [d for d in deg if d["degradacao"] == t]
            x = [d["nivel"] for d in ds]
            a.plot(x, [d["reconhecimento"] or 0 for d in ds], "s-", label="reconhecimento")
            a.plot(x, [d["acuracia_nota"] or 0 for d in ds], "o-", label="acurácia de nota")
            a.set_ylim(-0.05, 1.05)
            a.set_xlabel(t, fontsize=9)
            if "SNR" in t:
                a.invert_xaxis()
            if "saturação" in t:
                a.set_xscale("log", base=2)
        ax[0].legend(fontsize=8)


if __name__ == "__main__":
    main(sys.argv[1:])
