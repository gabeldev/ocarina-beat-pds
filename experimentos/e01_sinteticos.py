"""E01: estimadores de f0 em sinais sintéticos e em silêncio.

Varre as notas cromáticas da faixa do repertório na flauta doce soprano (Dó5 a Lá6), com
três desvios por nota (0, +20 e -20 cents), e compara FFT, FFT com interpolação,
autocorrelação e YIN para várias janelas, taxas de amostragem, níveis de ruído e dois timbres:
- senoide pura;
- harmônicos fortes: 2º harmônico 1,6x mais forte que a fundamental e 3º com 0,6x (caso
  adverso para o pico da FFT, que tende a escolher o harmônico: erro de oitava).
A faixa de busca é a do instrumento usado no jogo (480 a 2400 Hz).

Uso: PYTHONPATH=src .venv/bin/python experimentos/e01_sinteticos.py
Saída: e01_sinteticos.csv
"""

import sys
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
import comum as C  # noqa: E402
from ocarina_beat.estimador import METODOS  # noqa: E402
from ocarina_beat.instrumento import INSTRUMENTOS, PADRAO  # noqa: E402
from ocarina_beat.notas import cents, midi_para_freq  # noqa: E402

INS = INSTRUMENTOS[PADRAO]
FMIN, FMAX = INS.fmin, INS.fmax
NOTAS = range(72, 94)  # Dó5 .. Lá6, a extensão do repertório
SNRS_DB = [None, 20, 10]
TIMBRES = {"senoide": [1.0], "harmônicos fortes": [1.0, 1.6, 0.6]}


def gerar(f, fs, n, snr_db, amps, rng):
    t = np.arange(n) / fs
    fase = rng.uniform(0, 2 * np.pi, len(amps))
    x = sum(a * np.sin(2 * np.pi * (h + 1) * f * t + p) for h, (a, p) in enumerate(zip(amps, fase)))
    x = 0.5 * x / np.max(np.abs(x))
    if snr_db is not None:
        pot_ruido = np.mean(x**2) / 10 ** (snr_db / 10)
        x = x + rng.normal(0, np.sqrt(pot_ruido), n)
    return x


def main():
    rng = np.random.default_rng(0)
    linhas = []
    for timbre, amps in TIMBRES.items():
        for fs in (48000, 44100):
            for n in (1024, 2048, 4096):
                for snr in SNRS_DB:
                    for nome, metodo in METODOS.items():
                        erros, vazios, oitavas = [], 0, 0
                        for k in NOTAS:
                            for desvio in (0, 20, -20):
                                f = midi_para_freq(k) * 2 ** (desvio / 1200)
                                f0, _ = metodo(gerar(f, fs, n, snr, amps, rng), fs, FMIN, FMAX)
                                if f0 is None:
                                    vazios += 1
                                    continue
                                e = cents(f0, f)
                                if abs(abs(e) - 1200) < 100 or abs(abs(e) - 1902) < 100 or abs(abs(e) - 2400) < 100:
                                    oitavas += 1  # oitava, 12ª (3º harmônico) ou duas oitavas
                                else:
                                    erros.append(abs(e))
                        linhas.append({
                            "timbre": timbre, "fs_hz": fs, "N": n, "janela_ms": round(1000 * n / fs, 1),
                            "snr": "sem ruído" if snr is None else f"{snr} dB", "metodo": nome,
                            "erro_medio_cents": round(float(np.mean(erros)), 2) if erros else None,
                            "erro_max_cents": round(float(np.max(erros)), 2) if erros else None,
                            "sem_estimativa": vazios, "erro_harmonico": oitavas, "total": 3 * len(NOTAS),
                        })
    C.tabela([l for l in linhas if l["fs_hz"] == 48000], titulo="Estimadores em sinais sintéticos (fs = 48 kHz)")
    C.salvar_csv("e01_sinteticos.csv", linhas)

    # silêncio e ruído sem tom: não podem virar nota
    print("\nSilêncio e ruído branco (esperado: nenhuma estimativa):")
    for nome, metodo in METODOS.items():
        falsos, total = 0, 0
        for amp in (0.0, 0.0005, 0.05):
            for _ in range(66):
                x = rng.normal(0, amp, 2048) if amp else np.zeros(2048)
                falsos += metodo(x, 48000, FMIN, FMAX)[0] is not None
                total += 1
        print(f"- {nome}: {falsos} falsas estimativas em {total} janelas")


if __name__ == "__main__":
    main()
