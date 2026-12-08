import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "experimentos"))

import comum as C  # noqa: E402
from ocarina_beat.segmentador import NotaDetectada  # noqa: E402


def notas(midis):
    return [NotaDetectada(m, i, i + 0.5, 0.0) for i, m in enumerate(midis)]


def test_alinhamento_perfeito():
    al = C.alinhar(notas([86, 83, 81]), [86, 83, 81])
    assert (al.acertos, al.trocas, al.insercoes, al.omissoes, al.tocadas) == (3, 0, [], [], 3)


def test_parar_no_meio_nao_conta_omissao():
    al = C.alinhar(notas([86, 83, 81]), [86, 83, 81, 86, 83, 81])
    assert al.acertos == 3 and al.omissoes == [] and al.tocadas == 3


def test_insercao_troca_e_omissao():
    # nota fantasma (84) inserida, 81 trocado por 79, o 83 do meio omitido
    al = C.alinhar(notas([86, 84, 83, 79, 86, 81]), [86, 83, 81, 86, 83, 81])
    assert al.acertos == 4 and al.trocas == 1 and len(al.insercoes) == 1 and len(al.omissoes) == 1


def test_tolerancia_igual_a_do_jogo():
    # Dó5 40 cents alto ainda é Dó5 (a mesma regra `bate` do jogo)
    al = C.alinhar([NotaDetectada(72, 0, 0.5, 40.0)], [72])
    assert al.acertos == 1


def test_nome_para_midi():
    assert [C.nome_para_midi(n) for n in ("C5", "A5", "C#6", "Bb5", "x")] == [72, 81, 85, 82, None]
