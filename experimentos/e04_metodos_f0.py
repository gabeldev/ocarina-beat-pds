"""E04 — comparação dos estimadores de f0 (FFT, FFT interpolada, autocorrelação, YIN) no mesmo áudio.

Uso:  PYTHONPATH=src .venv/bin/python experimentos/e04_metodos_f0.py [--sinteticos]

Todo o resto do pipeline é igual (filtro FIR, janela 2048, salto 512, segmentador, reconhecedor).
Métricas (comum.avaliar_config): taxa de reconhecimento das canções, acurácia de nota e F1 de
eventos contra a partitura, notas falsas por minuto em silêncio/fala/ruído, canções reconhecidas
indevidamente (em negativos e erros de propósito), latência de reconhecimento e custo (ms por s de áudio).

Saídas: e04_metodos.csv e e04_metodos.png.
"""

import sys

import comum as C
from ocarina_beat.estimador import METODOS

COLUNAS = ["metodo", "reconhecimento", "acuracia_nota", "f1_eventos", "falsas_notas_min", "falsas_cancoes",
           "reconhecida_errada", "latencia_med_ms", "ms_por_s"]


def main(argv=None):
    rep, sess, _ = C.carregar(argv, __doc__)
    linhas = [{"metodo": m, **C.avaliar_config(sess, rep, metodo=m)} for m in METODOS]
    n = linhas[0]
    print(f"{n['n_cancoes']} canções, {n['n_negativas']} negativas (silêncio/fala/ruído), {n['n_erros']} erros de propósito")
    C.tabela(linhas, COLUNAS, "Estimadores de f0 (mesmo pipeline)")
    C.salvar_csv("e04_metodos.csv", linhas)
    with C.Figura("e04_metodos.png", 9, 3.2, ncols=3) as (fig, ax):
        nomes = [l["metodo"] for l in linhas]
        for a, chave, titulo in zip(ax, ("acuracia_nota", "falsas_notas_min", "ms_por_s"),
                                    ("Acurácia de nota", "Notas falsas por minuto (negativos)", "Custo (ms por s de áudio)")):
            a.bar(nomes, [l[chave] or 0 for l in linhas], color="tab:blue")
            a.set_title(titulo, fontsize=10)
            a.tick_params(axis="x", rotation=30)


if __name__ == "__main__":
    main(sys.argv[1:])
