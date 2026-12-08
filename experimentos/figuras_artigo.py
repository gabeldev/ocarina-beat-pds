"""Figuras do artigo (PDF vetorial e PNG), a partir de uma gravação real e dos CSVs dos experimentos.

Uso:  PYTHONPATH=src .venv/bin/python experimentos/figuras_artigo.py [pasta_de_saida]
Rode antes `experimentos/rodar_todos.py` (usa e02_notas.csv e e06_degradacao.csv).

Figuras:
- fig_sinal: forma de onda, espectrograma com a f0 estimada e notas segmentadas de uma execução;
- fig_quadro: um quadro de 2048 amostras de uma nota: espectro (Hann), autocorrelação e função da YIN;
- fig_filtros: resposta em magnitude do passa-faixa IIR e FIR e polos/zeros do IIR;
- fig_cents: afinação das notas acertadas por nota esperada (E02);
- fig_degradacao: reconhecimento sob atenuação e SNR (E06).
"""

import csv
import sys
from collections import defaultdict
from pathlib import Path

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt  # noqa: E402
import numpy as np  # noqa: E402
from scipy import signal  # noqa: E402

import comum as C  # noqa: E402
from ocarina_beat.estimador import f0_yin  # noqa: E402
from ocarina_beat.filtros import FiltroFluxo, projetar  # noqa: E402
from ocarina_beat.instrumento import INSTRUMENTOS, PADRAO  # noqa: E402
from ocarina_beat.notas import nome_nota  # noqa: E402

SAIDA = Path(sys.argv[1]) if len(sys.argv) > 1 else C.FIGURAS
INS = INSTRUMENTOS[PADRAO]
SESSAO = "183201_cancao_epona_song_gabriel"  # Epona's Song, sala normal, executante
AZUL, LARANJA, VERDE, VERMELHO, CINZA = "#1f77b4", "#d95f02", "#1b9e77", "#c0392b", "#7f7f7f"
SOLFEJO = {"C": "Dó", "D": "Ré", "E": "Mi", "F": "Fá", "G": "Sol", "A": "Lá", "B": "Si"}

plt.rcParams.update({
    "font.family": "serif", "font.serif": ["TeX Gyre Pagella", "DejaVu Serif"], "mathtext.fontset": "dejavuserif",
    "font.size": 9, "axes.titlesize": 9, "axes.labelsize": 9, "legend.fontsize": 8,
    "xtick.labelsize": 8, "ytick.labelsize": 8, "axes.spines.top": False, "axes.spines.right": False,
    "axes.formatter.use_locale": False, "pdf.fonttype": 42,
})


def virgula(ax, eixo="both"):
    """Separador decimal brasileiro nos rótulos dos eixos."""
    fmt = matplotlib.ticker.FuncFormatter(lambda v, _: f"{v:g}".replace(".", ",").replace("-", "\u2212"))
    if eixo in ("x", "both"):
        ax.xaxis.set_major_formatter(fmt)
    if eixo in ("y", "both"):
        ax.yaxis.set_major_formatter(fmt)


def solfejo(nome):
    return SOLFEJO[nome[0]] + ("♯" if "#" in nome else "") + nome[-1]


def salvar(fig, nome):
    SAIDA.mkdir(parents=True, exist_ok=True)
    fig.savefig(SAIDA / f"{nome}.pdf", bbox_inches="tight")
    fig.savefig(SAIDA / f"{nome}.png", dpi=200, bbox_inches="tight")
    plt.close(fig)
    print(f"Figura: {SAIDA / nome}.pdf")


def sessao(id_):
    return next(s for s in C.sessoes_gravadas() if s.id == id_)


def fig_sinal(rep):
    s = sessao(SESSAO)
    ex = C.processar(s.x, s.fs, rep)
    t0 = max(ex.notas[0].inicio - 0.4, 0)
    t1 = min(ex.notas[min(5, len(ex.notas) - 1)].fim + 0.4, len(s.x) / s.fs)
    x = s.x[int(t0 * s.fs): int(t1 * s.fs)]
    t = t0 + np.arange(len(x)) / s.fs
    xf = FiltroFluxo(projetar("fir", s.fs))(s.x)[int(t0 * s.fs): int(t1 * s.fs)]

    # curva de f0 quadro a quadro, como no jogo (FIR + YIN, janela 2048, salto 512)
    from ocarina_beat.motor import Processador
    p = Processador(s.fs)
    for i in range(0, len(s.x), 512):
        p.alimentar(s.x[i: i + 512])
    q = [(qq.t, qq.midi) for qq in p.quadros if t0 <= qq.t <= t1]

    fig, ax = plt.subplots(3, 1, figsize=(6.3, 5.6), sharex=True, gridspec_kw={"height_ratios": [1, 1.5, 1.5]})
    ax[0].plot(t, xf, color=AZUL, lw=0.4)
    ax[0].set_ylabel("amplitude")
    ax[0].set_title("(a) Forma de onda depois do passa-faixa FIR")
    virgula(ax[0], "y")

    f, tt, S = signal.spectrogram(x, s.fs, window="hann", nperseg=2048, noverlap=2048 - 512)
    S_db = 10 * np.log10(S + 1e-12)
    ax[1].pcolormesh(t0 + tt, f / 1000, S_db, shading="auto", cmap="magma", vmin=S_db.max() - 80, vmax=S_db.max())
    tq = [a for a, m in q if m is not None]
    fq = [440 * 2 ** ((m - 69) / 12) / 1000 for a, m in q if m is not None]
    ax[1].plot(tq, fq, ".", color="#7fffd4", ms=1.6, label="$f_0$ (YIN)")
    ax[1].set_ylim(0, 5)
    ax[1].set_ylabel("frequência (kHz)")
    ax[1].legend(loc="upper center", frameon=False, labelcolor="white", markerscale=4)
    ax[1].set_title("(b) Espectrograma (Hann, $N=2048$, salto 512) e $f_0$ estimada")
    virgula(ax[1], "y")

    tm = [a for a, m in q]
    mm = [m if m is not None else np.nan for a, m in q]
    ax[2].plot(tm, mm, color=AZUL, lw=1.0, label="altura por quadro")
    for n in ex.notas:
        if n.fim < t0 or n.inicio > t1:
            continue
        ax[2].add_patch(plt.Rectangle((n.inicio, n.midi - 0.45), n.duracao, 0.9, color=LARANJA, alpha=0.35, lw=0))
        ax[2].text(n.inicio + n.duracao / 2, n.midi + 0.6, solfejo(nome_nota(n.midi)), ha="center", va="bottom", fontsize=8)
    marcas = sorted({n.midi for n in ex.notas if t0 <= n.inicio <= t1})
    ax[2].set_yticks(marcas, [solfejo(nome_nota(m)) for m in marcas])
    ax[2].set_ylim(min(marcas) - 1.5, max(marcas) + 2)
    ax[2].set_xlabel("tempo (s)")
    ax[2].set_ylabel("nota")
    ax[2].set_title("(c) Altura em semitons e notas segmentadas (faixas)")
    virgula(ax[2], "x")
    fig.align_ylabels(ax)
    fig.tight_layout()
    salvar(fig, "fig_sinal")


def fig_quadro():
    s = sessao(SESSAO)
    fs, N = s.fs, 2048
    xf = FiltroFluxo(projetar("fir", fs))(s.x)
    # quadro no meio da nota sustentada mais longa (Lá5 em Epona's Song)
    ex = C.processar(s.x, s.fs, None)
    n = max((n for n in ex.notas if n.midi == 81), key=lambda n: n.duracao)
    c = int((n.inicio + n.duracao / 2) * fs)
    x = xf[c - N // 2: c + N // 2]
    x = x - x.mean()

    fig, ax = plt.subplots(1, 3, figsize=(6.6, 2.3))
    X = np.abs(np.fft.rfft(x * np.hanning(N)))
    fr = np.fft.rfftfreq(N, 1 / fs)
    ax[0].plot(fr / 1000, 20 * np.log10(X / X.max() + 1e-9), color=AZUL, lw=0.8)
    ax[0].set_xlim(0, 5)
    ax[0].set_ylim(-80, 3)
    ax[0].set_xlabel("frequência (kHz)")
    ax[0].set_ylabel("magnitude (dB)")
    ax[0].set_title("(a) Espectro com janela de Hann")
    virgula(ax[0])

    r = np.correlate(x, x, "full")[N - 1:]
    r = r / r[0] * N / (N - np.arange(N))
    tau_max = int(np.ceil(fs / INS.fmin))
    taus = np.arange(tau_max + 1)
    ax[1].plot(taus, r[: tau_max + 1], color=AZUL, lw=0.8)
    virgula(ax[1], "x")
    ax[1].axvspan(fs / INS.fmax, fs / INS.fmin, color=CINZA, alpha=0.12)
    ax[1].set_xlabel(r"atraso $\tau$ (amostras)")
    ax[1].set_title(r"(b) Autocorrelação $r(\tau)/r(0)$")
    virgula(ax[1], "y")

    w = N - tau_max - 1
    d = np.array([np.sum((x[:w] - x[tt: tt + w]) ** 2) for tt in range(tau_max + 2)])
    dn = np.ones_like(d)
    dn[1:] = d[1:] * np.arange(1, len(d)) / np.maximum(np.cumsum(d[1:]), 1e-12)
    f0, _ = f0_yin(x, fs, INS.fmin, INS.fmax)
    ax[2].plot(np.arange(len(dn)), dn, color=AZUL, lw=0.8)
    virgula(ax[2], "x")
    ax[2].axhline(0.15, color=VERMELHO, ls="--", lw=0.8, label="limiar 0,15")
    ax[2].axvline(fs / f0, color=VERDE, lw=0.8, label=rf"$\tau^*$ → {f0:.1f} Hz".replace(".", ","))
    ax[2].axvspan(fs / INS.fmax, fs / INS.fmin, color=CINZA, alpha=0.12)
    ax[2].set_xlabel(r"atraso $\tau$ (amostras)")
    ax[2].set_title(r"(c) YIN: $d'(\tau)$")
    ax[2].legend(loc="upper right", frameon=True, framealpha=0.95, edgecolor="none", fontsize=7)
    virgula(ax[2], "y")
    fig.tight_layout()
    salvar(fig, "fig_quadro")
    return f0


def fig_filtros():
    fs = 48000
    iir, fir = projetar("iir", fs), projetar("fir", fs)
    f = np.logspace(np.log10(20), np.log10(20000), 2000)
    fig, ax = plt.subplots(1, 2, figsize=(6.6, 2.6), gridspec_kw={"width_ratios": [1.8, 1]})
    ax[0].axvspan(midi_hz(72), midi_hz(93), color=VERDE, alpha=0.12, label="fundamentais do repertório")
    ax[0].semilogx(f, iir.resposta(f), color=LARANJA, lw=1, label="IIR Butterworth (ordem 8)")
    ax[0].semilogx(f, fir.resposta(f), color=AZUL, lw=1, label="FIR Hamming (255 coef.)")
    for fc in (400, 5000):
        ax[0].axvline(fc, color=CINZA, ls=":", lw=0.8)
    ax[0].set_ylim(-90, 5)
    ax[0].set_xlabel("frequência (Hz)")
    ax[0].set_ylabel("ganho (dB)")
    ax[0].legend(frameon=False, loc="upper left", fontsize=7)
    ax[0].set_title("(a) Resposta em magnitude")
    virgula(ax[0], "y")
    z, p, _ = signal.sos2zpk(iir.sos)
    th = np.linspace(0, 2 * np.pi, 400)
    ax[1].plot(np.cos(th), np.sin(th), color=CINZA, lw=0.8)
    ax[1].plot(z.real, z.imag, "o", mfc="none", color=AZUL, ms=5, label="zeros")
    ax[1].plot(p.real, p.imag, "x", color=VERMELHO, ms=5, label="polos")
    ax[1].set_aspect("equal")
    ax[1].set_xlim(-1.25, 1.25)
    ax[1].set_ylim(-1.25, 1.25)
    ax[1].set_xlabel("Re{z}")
    ax[1].set_ylabel("Im{z}")
    ax[1].legend(frameon=False, loc="lower left", fontsize=7)
    ax[1].set_title(f"(b) Polos e zeros do IIR ($|p|_{{máx}}$ = {np.abs(p).max():.3f})".replace(".", ","))
    virgula(ax[1])
    fig.tight_layout()
    salvar(fig, "fig_filtros")


def midi_hz(m):
    return 440 * 2 ** ((m - 69) / 12)


def fig_cents():
    linhas = list(csv.DictReader(open(C.RESULTADOS / "e02_notas.csv")))
    v = defaultdict(list)
    for l in linhas:
        if l["acerto"] == "True" and l["cents"] not in ("", "None"):
            v[l["esperada"]].append(float(l["cents"]))
    ordem = sorted((k for k in v if len(v[k]) >= 4), key=C.nome_para_midi)
    fig, ax = plt.subplots(figsize=(6.3, 2.5))
    ax.boxplot([v[k] for k in ordem], tick_labels=[f"{solfejo(k)}\n(n={len(v[k])})" for k in ordem],
               medianprops={"color": LARANJA}, flierprops={"ms": 3})
    ax.axhline(0, color=CINZA, lw=0.8)
    for lim in (-70, 70):
        ax.axhline(lim, color=VERMELHO, ls="--", lw=0.8)
    for lim in (-50, 50):
        ax.axhline(lim, color=CINZA, ls=":", lw=0.8)
    ax.set_ylabel("desvio (cents)")
    ax.set_ylim(-80, 80)
    virgula(ax, "y")
    fig.tight_layout()
    salvar(fig, "fig_cents")


def fig_degradacao():
    linhas = list(csv.DictReader(open(C.RESULTADOS / "e06_degradacao.csv")))
    fig, ax = plt.subplots(1, 2, figsize=(6.3, 2.4), sharey=True)
    for a, chave, rot in ((ax[0], "atenuação", "atenuação do sinal (dB)"), (ax[1], "SNR", "SNR (dB), ruído e fala gravados")):
        ls = [l for l in linhas if l["degradacao"].startswith(chave)]
        x = [float(l["nivel"]) for l in ls]
        a.plot(x, [float(l["reconhecimento"]) for l in ls], "s-", color=AZUL, ms=4, lw=1, label="reconhecimento")
        a.plot(x, [float(l["acuracia_nota"]) for l in ls], "o-", color=LARANJA, ms=4, lw=1, label="acurácia de nota")
        a.set_xlabel(rot)
        a.set_ylim(-0.03, 1.03)
        virgula(a)
    ax[1].invert_xaxis()
    ax[0].set_ylabel("fração")
    ax[0].legend(frameon=False, loc="lower right")
    fig.tight_layout()
    salvar(fig, "fig_degradacao")


def main():
    rep = C.carregar([], __doc__)[0]
    fig_sinal(rep)
    f0 = fig_quadro()
    print(f"f0 do quadro (YIN): {f0:.1f} Hz")
    fig_filtros()
    fig_cents()
    fig_degradacao()


if __name__ == "__main__":
    main()
