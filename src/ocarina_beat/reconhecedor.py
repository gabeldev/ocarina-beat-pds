"""Reconhecimento: notas detectadas x começo de cada canção do repertório.

Uma canção é reconhecida quando as `reconhecer_primeiras` notas (consecutivas
entre as detectadas) correspondem às esperadas (até TOL_AFINACAO semitons de cada uma),
na ordem; entre duas notas certas, até MAX_PULOS notas de passagem são ignoradas. Com `exigir_ritmo` (desligado por padrão: EXIGIR_RITMO), o ritmo também precisa ser
proporcional; sem ele, só as notas decidem e o ritmo serve apenas para desempatar.
O ritmo usa o intervalo entre ataques (IOI) das N-1 primeiras notas e é conferido pela
estrutura: o que é longo na canção tem de ser claramente mais longo do que o curto, e nenhuma
relação entre dois intervalos pode ficar muito distorcida. O andamento não importa. A duração da
última nota do trecho não entra (o IOI dela depende da nota seguinte).
"""

import json
from dataclasses import dataclass
from pathlib import Path

import numpy as np

# Ritmo pela estrutura (tolerante a quem toca sem acompanhamento):
RAZAO_LONGO = 1.5  # na canção, um intervalo é "mais longo" que outro se for pelo menos 1,5x
MIN_RAZAO_TOCADA = 1.2  # tocado, o mais longo precisa durar pelo menos 1,2x o mais curto
MAX_DISTORCAO = 3.0  # nenhuma relação entre dois intervalos pode ficar distorcida mais que 3x
EXIGIR_RITMO = False  # só as notas decidem; True volta a exigir o ritmo proporcional
TOL_AFINACAO = 0.7  # semitons: a nota tocada vale como a esperada se estiver até 70 cents dela
# modo fácil (intervalos): o tom é ajustado pela média dos desvios das notas casadas, e cada nota precisa
# ficar mais perto desse ajuste. O ajuste já absorve parte do erro; com 70 cents, uma 1ª nota desafinada
# deslocava a canção inteira e um Mi passava por Fá (E12).
TOL_RELATIVA = 0.5


def altura(nota):
    """Altura fracionária (MIDI + desvio médio) de uma nota detectada."""
    return nota.midi + nota.cents_medio / 100.0


def desvio_relativo(nota, midi_esperado, ref=0.0):
    """Modo fácil: desvio da nota em relação à esperada, na oitava mais perto de `ref` (o deslocamento
    atual). A voz e o assobio pulam de oitava, e a voz grave perde a fundamental no passa-faixa e sai
    uma oitava acima; no fácil o que importa é o desenho da melodia, não a oitava de cada nota."""
    d = altura(nota) - midi_esperado
    return d - 12.0 * round((d - ref) / 12.0)


def bate(nota, midi_esperado, tol=TOL_AFINACAO):
    """A nota tocada corresponde à esperada? Compara com a nota esperada, não com o arredondamento,
    para tolerar notas que saem altas ou baixas (ex.: Dó grave da flauta doce ~40 cents alto)."""
    return abs(altura(nota) - midi_esperado) <= tol
MAX_PAUSA_S = 5.0  # intervalo entre ataques acima disso quebra a sequência

# Notas de passagem: o que a flauta real põe entre duas notas certas e não é erro do jogador.
# Medido nas gravações (E02/E07): troca de dedilhado (Ré♯5 de 40–96 ms entre Ré5 e Fá5), nota que
# afunda antes da seguinte (Lá5 caindo a -86 cents por 120–180 ms antes do Si5), sopro forte que
# sobe a nota além do semitom, e erro de oitava no ataque (Si4 de 30–60 ms junto do Si5).
MAX_PULOS = 2  # notas a mais toleradas entre duas notas esperadas consecutivas
MAX_PASSAGEM_S = 0.2  # nota mais curta que isso entre duas certas é passagem
VIZINHA_ST = 1.3  # deriva da nota anterior: até ~1 semitom (com folga de afinação)
MIN_NOTA_S = 0.05  # para contar como nota da canção; mais curta é passagem (só no modo livre)


def passagem(nota, anterior, proxima, usar_duracao=True):
    """A nota a mais, entre a esperada `anterior` (já tocada) e a `proxima` (MIDI), pode ser ignorada?

    `usar_duracao=False` no modo Aprender, onde a nota é julgada antes de terminar."""
    h = altura(nota)
    if usar_duracao and nota.duracao < MAX_PASSAGEM_S:
        return True
    if abs(h - anterior) <= VIZINHA_ST:  # a nota anterior derivando (afundou ou subiu)
        return True
    return any(abs(h - (m + d)) <= TOL_AFINACAO for m in (anterior, proxima) for d in (-12, 12))  # oitava


def _casar(notas, i, midis, relativo=False, oitava_livre=False):
    """Índices das notas que casam com `midis` a partir de notas[i], pulando passagens; ou None.

    `relativo` (modo fácil): a canção é transposta para começar na altura de notas[i], de modo que
    só os intervalos entre as notas (o desenho da melodia) importam, em qualquer tom e oitava."""
    if relativo:
        desloc = altura(notas[i]) - midis[0]
        idx = _casar(notas, i, [m + desloc for m in midis], oitava_livre=True)
        if idx is None:
            return None
        # o tom de quem toca é a média dos desvios (a 1ª nota sozinha pode ser um ataque desafinado)
        desvios = [desvio_relativo(notas[j], m, desloc) for j, m in zip(idx, midis)]
        media = sum(desvios) / len(desvios)
        return idx if all(abs(d - media) <= TOL_RELATIVA for d in desvios) else None
    if oitava_livre:  # (fácil, já transposto) a nota vale em qualquer oitava
        conta = lambda nota, m: abs(desvio_relativo(nota, m)) <= TOL_AFINACAO and nota.duracao >= MIN_NOTA_S
    else:
        conta = lambda nota, m: bate(nota, m) and nota.duracao >= MIN_NOTA_S
    if not conta(notas[i], midis[0]):
        return None
    idx, j = [i], i + 1
    for k in range(1, len(midis)):
        pulos = 0
        while j < len(notas) and not conta(notas[j], midis[k]):
            if pulos >= MAX_PULOS or not passagem(notas[j], midis[k - 1], midis[k]):
                return None
            pulos, j = pulos + 1, j + 1
        if j >= len(notas):
            return None
        idx.append(j)
        j += 1
    return idx


@dataclass
class Resultado:
    id: str
    nome: str
    erro_ritmo: float  # maior erro relativo entre os intervalos (0 = perfeito)
    inicio: float  # s, ataque da primeira nota reconhecida
    fim: float  # s, fim da última nota reconhecida


def carregar_repertorio(pasta):
    return [json.loads(p.read_text()) for p in sorted(Path(pasta).glob("*.json"))]


def relacao_ok(t_a, t_b, e_a, e_b):
    """Dois intervalos tocados (t) respeitam a relação dos esperados (e)?"""
    rt, re = t_a / t_b, e_a / e_b
    if not (1 / MAX_DISTORCAO <= rt / re <= MAX_DISTORCAO):
        return False
    if re >= RAZAO_LONGO:
        return rt >= MIN_RAZAO_TOCADA
    if 1 / re >= RAZAO_LONGO:
        return 1 / rt >= MIN_RAZAO_TOCADA
    return True


def ritmo_ok(ioi, esperado):
    """Todas as relações entre pares de intervalos respeitam o ritmo da canção."""
    n = len(ioi)
    return all(relacao_ok(ioi[i], ioi[j], esperado[i], esperado[j]) for i in range(n) for j in range(i + 1, n))


def _erro_ritmo(notas, esperado):
    """Maior erro relativo dos IOIs normalizados; None se o ritmo é inviável."""
    n = len(esperado)
    if n < 2:
        return 0.0
    ioi = np.diff([x.inicio for x in notas])
    if np.any(ioi <= 0) or np.any(ioi > MAX_PAUSA_S):
        return None
    esp = np.array(esperado[:-1], dtype=float)
    return float(np.max(np.abs(ioi / ioi.sum() - esp / esp.sum()) / (esp / esp.sum())))


def reconhecer(notas, repertorio, exigir_ritmo=EXIGIR_RITMO, relativo=False):
    """Devolve o melhor Resultado (menor erro de ritmo) ou None.

    Procura o trecho em qualquer posição de `notas`, para tolerar notas soltas antes. Com `relativo`
    (modo fácil), compara os intervalos: a canção pode começar em qualquer nota.
    """
    melhor = None
    for c in repertorio:
        n = c["reconhecer_primeiras"]
        alvo = c["notes"][:n]
        midis = [a["midi"] for a in alvo]
        beats = [a["beats"] for a in alvo]
        for i in range(len(notas) - n + 1):
            idx = _casar(notas, i, midis, relativo)
            if idx is None:
                continue
            trecho = [notas[k] for k in idx]
            e = _erro_ritmo(trecho, beats)
            # ritmo pela estrutura, medido pelo intervalo entre ataques (quem toca ligado) OU pela
            # duração das notas (iniciante que pausa para trocar os dedos e marca o ritmo pelo som)
            ioi = np.diff([x.inicio for x in trecho])
            duracoes = [x.duracao for x in trecho[:-1]]
            if e is None:  # pausa longa demais (ou ataques fora de ordem): não é uma sequência
                continue
            if exigir_ritmo and not (ritmo_ok(ioi, beats[:-1]) or ritmo_ok(duracoes, beats[:-1])):
                continue
            if melhor is None or e < melhor.erro_ritmo:
                melhor = Resultado(c["id"], c["nome"], e, trecho[0].inicio, trecho[-1].fim)
    return melhor
