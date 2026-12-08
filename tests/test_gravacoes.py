"""Regressão com sinal real: cada sessão gravada (dados/brutos/, local) vira um teste.

Só roda onde as gravações existem (não vão para o Git). Sessões de canção tocada certo
precisam ser reconhecidas; silêncio, fala e ruído não podem gerar canção.
"""

import json
from pathlib import Path

import pytest
from scipy.io import wavfile

from ocarina_beat.jogo import Jogo
from ocarina_beat.motor import Processador
from ocarina_beat.reconhecedor import carregar_repertorio

RAIZ = Path(__file__).resolve().parents[1]
METAS = sorted((RAIZ / "dados" / "brutos").glob("*/*.json"))
REP = carregar_repertorio(RAIZ / "repertorio") if (RAIZ / "repertorio").exists() else []


def _reconhecidas(meta):
    fs, x = wavfile.read(meta.with_suffix(".wav"))
    x = x.astype(float)
    p, j, ev = Processador(fs), Jogo(REP, "livre"), []
    for i in range(0, len(x), 512):
        p.alimentar(x[i : i + 512])
        ev += j.atualizar(p.notas, p.tempo)
    p.finalizar()
    ev += j.atualizar(p.notas, p.tempo)
    return [e.dados["id"] for e in ev if e.tipo == "reconhecida"]


@pytest.mark.skipif(not METAS or not REP, reason="sem gravações locais")
@pytest.mark.parametrize("meta", METAS, ids=[m.stem for m in METAS])
def test_gravacao(meta):
    d = json.loads(meta.read_text())
    rec = _reconhecidas(meta)
    if d["tipo"] == "cancao":
        assert d["alvo"] in rec, (d["id"], rec)
    elif d["tipo"] in ("silencio", "fala", "ruido"):
        assert rec == [], (d["id"], rec)
