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


NEGATIVOS = [m for m in METAS if json.loads(m.read_text())["tipo"] in ("silencio", "fala", "ruido")]
CANCOES = [m for m in METAS if json.loads(m.read_text())["tipo"] == "cancao"
           and not json.loads(m.read_text()).get("tonalidade")]  # tocada em outro tom: fora do alcance do jogo
TAXA_MINIMA = 0.75  # gravações reais incluem execuções ruins (o E02 mede os erros de cada uma)


@pytest.mark.skipif(not NEGATIVOS or not REP, reason="sem gravações locais")
@pytest.mark.parametrize("meta", NEGATIVOS, ids=[m.stem for m in NEGATIVOS])
def test_negativo_nao_gera_cancao(meta):
    assert _reconhecidas(meta) == [], meta.stem


@pytest.mark.skipif(not CANCOES or not REP, reason="sem gravações locais")
def test_taxa_de_reconhecimento_das_cancoes():
    erradas = []
    for meta in CANCOES:
        d = json.loads(meta.read_text())
        rec = _reconhecidas(meta)
        assert set(rec) <= {d["alvo"]}, (d["id"], rec)  # nunca reconhece outra canção
        if d["alvo"] not in rec:
            erradas.append(d["id"])
    taxa = 1 - len(erradas) / len(CANCOES)
    assert taxa >= TAXA_MINIMA, (taxa, erradas)
