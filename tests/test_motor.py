import numpy as np

from ocarina_beat.motor import Processador

FS = 48000


def _alimentar(p, x, bloco=1024):
    for i in range(0, len(x), bloco):
        p.alimentar(x[i : i + bloco])


def test_microfone_mudo_nao_derruba_o_limiar_de_ruido():
    # o servidor entrega zeros enquanto o jogo toca um som; isso não é o ruído da sala
    rng = np.random.default_rng(0)
    p = Processador(FS)
    _alimentar(p, 0.002 * rng.standard_normal(2 * FS))  # 2 s de ruído da sala
    antes = p.limiar_db
    _alimentar(p, np.zeros(3 * FS))  # 3 s mudo
    assert p.limiar_db is not None and abs(p.limiar_db - antes) < 2.0


def test_ruido_logo_depois_do_mudo_nao_vira_nota():
    # ruído com um "assobio" fraco (como sopro/ventoinha) que a porta de ruído precisa barrar
    rng = np.random.default_rng(1)
    t = np.arange(FS) / FS
    ruido = lambda n: 0.002 * rng.standard_normal(n)
    fraco = ruido(FS) + 0.003 * np.sin(2 * np.pi * 880 * t)  # tom ~6 dB acima do ruído: abaixo do limiar
    p = Processador(FS)
    _alimentar(p, np.concatenate([ruido(2 * FS), np.zeros(2 * FS), fraco]))
    p.finalizar()
    assert p.notas == []


def test_tempo_e_o_fim_do_ultimo_quadro():
    p = Processador(FS, filtro=None)
    p.alimentar(np.zeros(2048 + 3 * 512 + 100))  # 4 quadros completos e uma sobra
    assert p.tempo == (3 * 512 + 2048) / FS
