"""E09 — pausa e captura interrompida.

Uso:  PYTHONPATH=src .venv/bin/python experimentos/e09_interrupcoes.py [--sinteticos]

Sobre as gravações de canção, sem regravar:
1. pausa do jogador: insere silêncio (ruído da sala) de 0,5 a 8 s entre a 3ª e a 4ª nota.
   No modo livre a sequência quebra acima de MAX_PAUSA_S = 5 s entre ataques; no modo aprender
   a tentativa vira "incompleta" depois de TIMEOUT_S = 6 s sem nota nova;
2. captura interrompida: o mesmo, mas com zeros (microfone mudo/desconectado), que também
   testa a estimativa do piso de ruído (o mudo não pode desligar a porta de ruído);
3. perda de blocos (underrun): zera trechos de 20–200 ms em posições aleatórias, 1 vez por segundo.

Saídas: e09_interrupcoes.csv e e09_interrupcoes.png.
"""

import sys

import numpy as np

import comum as C
from ocarina_beat.jogo import TIMEOUT_S
from ocarina_beat.reconhecedor import MAX_PAUSA_S

SALA = 0.002  # ~ -54 dBFS


def ponto_de_corte(s, rep):
    """Amostra no meio do intervalo entre a 3ª e a 4ª nota tocadas (pelo alinhamento)."""
    ex = C.processar(s.x, s.fs, rep)
    al = C.alinhar(ex.notas, C.esperadas(rep, s.alvo))
    idx = {j: i for i, j, ok in al.pares if ok}
    if 2 not in idx or 3 not in idx:
        return None
    a, b = ex.notas[idx[2]], ex.notas[idx[3]]
    return int((a.fim + b.inicio) / 2 * s.fs)


def _rodar(args):
    s, rep, rotulo, valor, x = args
    livre = C.reconhecidas(C.processar(x, s.fs, rep))
    apr = C.processar(x, s.fs, rep, modo="aprender", alvo=s.alvo)
    tipos = [e.tipo for e in apr.eventos]
    return {"sessao": s.id, "teste": rotulo, "valor": valor, "livre_reconheceu": s.alvo in livre,
            "aprender_completa": "completa" in tipos, "aprender_incompleta": "incompleta" in tipos}


def main(argv=None):
    rep, sess, _ = C.carregar(argv, __doc__)
    rng = np.random.default_rng(0)
    base = [(s, ponto_de_corte(s, rep)) for s in sess if s.tipo == "cancao" and C.esperadas(rep, s.alvo)]
    base = [(s, c) for s, c in base if c is not None]
    if not base:
        print("Sem gravações de canção com as 4 primeiras notas certas.")
        return
    tarefas = []
    for s, corte in base:
        for pausa in (0.5, 1, 2, 3, 4, 5, 6, 8):
            n = int(pausa * s.fs)
            sala = SALA * rng.standard_normal(n)
            tarefas.append((s, rep, "pausa com ruído de sala (s)", pausa, np.concatenate([s.x[:corte], sala, s.x[corte:]])))
            tarefas.append((s, rep, "captura muda, zeros (s)", pausa, np.concatenate([s.x[:corte], np.zeros(n), s.x[corte:]])))
        for perda_ms in (20, 50, 100, 200):
            x = s.x.copy()
            n = int(perda_ms / 1000 * s.fs)
            for ini in range(0, len(x) - n, int(s.fs)):
                p = ini + rng.integers(0, max(int(s.fs) - n, 1))
                x[p : p + n] = 0
            tarefas.append((s, rep, "perda de blocos (ms por segundo)", perda_ms, x))
    linhas = C.mapear(_rodar, tarefas)

    resumo = []
    for teste in dict.fromkeys(l["teste"] for l in linhas):
        for valor in dict.fromkeys(l["valor"] for l in linhas if l["teste"] == teste):
            ls = [l for l in linhas if l["teste"] == teste and l["valor"] == valor]
            resumo.append({"teste": teste, "valor": valor, "n": len(ls),
                           "livre_reconhece": np.mean([l["livre_reconheceu"] for l in ls]),
                           "aprender_completa": np.mean([l["aprender_completa"] for l in ls]),
                           "aprender_incompleta": np.mean([l["aprender_incompleta"] for l in ls])})
    print(f"Limites do jogo: MAX_PAUSA_S = {MAX_PAUSA_S} s (livre), TIMEOUT_S = {TIMEOUT_S} s (aprender)")
    print("Obs.: 'aprender_completa' só pode ser 1 se a gravação tiver a canção inteira certa. No modo livre,")
    print("canções que repetem o próprio começo (ex.: Epona) ainda podem ser reconhecidas depois da pausa.")
    C.tabela(resumo, titulo="Pausas, captura muda e perda de blocos (frações das gravações)")
    C.salvar_csv("e09_interrupcoes.csv", linhas)

    testes = list(dict.fromkeys(r["teste"] for r in resumo))
    with C.Figura("e09_interrupcoes.png", 3.4 * len(testes), 3.2, ncols=len(testes)) as (fig, ax):
        for a, t in zip(ax, testes):
            rs = [r for r in resumo if r["teste"] == t]
            a.plot([r["valor"] for r in rs], [r["livre_reconhece"] for r in rs], "s-", label="livre: reconhece")
            a.plot([r["valor"] for r in rs], [r["aprender_incompleta"] for r in rs], "o--", label="aprender: incompleta")
            if "pausa" in t or "muda" in t:
                a.axvline(MAX_PAUSA_S, color="gray", ls=":", lw=0.8)
            a.set_ylim(-0.05, 1.05)
            a.set_xlabel(t, fontsize=9)
        ax[0].legend(fontsize=7)


if __name__ == "__main__":
    main(sys.argv[1:])
