"""Instrumentos suportados: extensão (MIDI) e faixa de busca de f0 (Hz).

`midi_min`/`midi_max` delimitam as notas em que o repertório é colocado.
`fmin`/`fmax` são a faixa de busca dos estimadores, com folga em volta da extensão.
"""

from dataclasses import dataclass


@dataclass(frozen=True)
class Instrumento:
    nome: str
    midi_min: int
    midi_max: int
    fmin: float
    fmax: float


INSTRUMENTOS = {
    # flauta doce soprano germânica em Dó: C5 (523 Hz) a D7 (2349 Hz) nominal;
    # o repertório fica em C5..A6, onde a emissão é mais estável para iniciante
    "flauta": Instrumento("Flauta doce soprano (Dó)", 72, 93, 480.0, 2400.0),
    # ocarina Alto C de 12 furos: A4 (440 Hz) a F6 (1397 Hz) nominal
    "ocarina": Instrumento("Ocarina Alto C 12 furos", 69, 89, 400.0, 1500.0),
}
PADRAO = "flauta"

# Modo sem oitava: qualquer instrumento melódico ou assobio, em qualquer oitava. A busca da f0 se abre
# (de um violão grave a um assobio agudo) e um erro de oitava não importa, porque só a classe da nota
# (Dó, Ré, ...) é comparada. O passa-faixa continua o da flauta (400–5000 Hz): abrir o filtro deixou
# entrar ruído grave e derrubou o reconhecimento das gravações (E11); sem a fundamental de uma nota
# grave, a YIN ainda acha o período pelos harmônicos, ou acerta a classe da nota uma oitava acima.
FMIN_LIVRE, FMAX_LIVRE = 80.0, 4000.0

# Dificuldade fácil (qualquer instrumento e a voz): o passa-faixa desce a 80 Hz para manter a
# fundamental da voz masculina (~100–300 Hz). Com corte tão baixo, o FIR precisa de 1023 coeficientes
# (transição ~155 Hz, atraso 10,6 ms). Na voz sintética, 23/24 canções contra 16/24 com o filtro da
# flauta; na flauta real, 35/40 contra 37/40 (E12), por isso o difícil mantém o filtro da flauta.
BANDA_FACIL = (80.0, 5000.0, 1023)
