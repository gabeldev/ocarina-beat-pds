import numpy as np
import pytest

from ocarina_beat import audio
from ocarina_beat.jogo import Jogo, trecho
from ocarina_beat.notas import nome_nota
from ocarina_beat.motor import Processador
from ocarina_beat.segmentador import NotaDetectada, analisar, segmentar

FS = audio.FS

CANCAO = {
    "id": "teste", "nome": "Teste", "reconhecer_primeiras": 4,
    "notes": [{"midi": m, "beats": b} for m, b in [(74, 1), (77, 1), (79, 2), (77, 1), (74, 1)]],
}
OUTRA = {"id": "outra", "nome": "Outra", "reconhecer_primeiras": 4,
         "notes": [{"midi": m, "beats": 1} for m in (72, 76, 79, 83, 84)]}


def executar(jogo, midis_beats, escala=0.5, t0=1.0):
    """Alimenta o jogo nota a nota (como se o segmentador as confirmasse na hora)."""
    notas, ev, t = jogo.__dict__.setdefault("_h", []), [], t0
    for m, b in midis_beats:
        notas.append(NotaDetectada(m, t, t + b * escala * 0.9, 0.0))
        ev += jogo.atualizar(notas, t)
        t += b * escala
    return ev


def tipos(ev):
    return [e.tipo for e in ev if e.tipo != "nota"]


def test_aprender_completa():
    j = Jogo([CANCAO], "aprender", "teste")
    ev = executar(j, [(a["midi"], a["beats"]) for a in CANCAO["notes"]])
    assert "completa" in tipos(ev) and "divergencia" not in tipos(ev)
    assert "teste" in j.aprendidas


def test_aprender_nota_errada_reinicia():
    j = Jogo([CANCAO], "aprender", "teste")
    ev = executar(j, [(74, 1), (76, 1)])
    d = [e for e in ev if e.tipo == "divergencia"][0]
    assert d.dados["motivo"] == "nota" and d.dados["esperada"] == "F5" and d.dados["posicao"] == 1
    # depois do erro, recomeça do início e completa
    ev = executar(j, [(a["midi"], a["beats"]) for a in CANCAO["notes"]], t0=10)
    assert "completa" in tipos(ev)


def test_aprender_nota_errada_que_e_a_primeira_ja_conta():
    j = Jogo([CANCAO], "aprender", "teste")
    ev = executar(j, [(74, 1), (77, 1), (74, 1)])  # a terceira deveria ser G5; mas é D5, início válido
    assert tipos(ev) == ["progresso", "progresso", "divergencia", "progresso"]


def test_aprender_ignora_nota_de_passagem():
    # D5 -> (D#5 da troca de dedos) -> F5: a passagem não é erro
    j = Jogo([CANCAO], "aprender", "teste")
    ev = executar(j, [(74, 1), (75, 0.1), (77, 1)])
    assert tipos(ev) == ["progresso", "progresso"]


def test_aprender_ritmo_errado():
    # CANCAO: D5(1) F5(1) G5(2) F5(1) D5(1). A nota longa (G5) tocada curta inverte o ritmo
    j = Jogo([CANCAO], "aprender", "teste", exigir_ritmo=True)
    ev = executar(j, [(74, 1), (77, 1), (79, 0.4), (77, 1)])
    d = [e for e in ev if e.tipo == "divergencia"]
    assert d and d[0].dados["motivo"] == "ritmo" and d[0].dados["posicao"] == 3


def test_aprender_sem_ritmo_obrigatorio_aceita_ritmo_errado():
    j = Jogo([CANCAO], "aprender", "teste")
    ev = executar(j, [(74, 1), (77, 1), (79, 0.4), (77, 1)])
    assert "divergencia" not in tipos(ev)


def test_aprender_tolera_ritmo_de_iniciante():
    # curtas um pouco desiguais e a longa só 1,5x mais longa: a estrutura está certa
    j = Jogo([CANCAO], "aprender", "teste")
    ev = executar(j, [(74, 1), (77, 1.6), (79, 2.4), (77, 1.2), (74, 1)])
    assert "divergencia" not in tipos(ev) and "completa" in tipos(ev)


def test_livre_reconhece_ritmo_de_iniciante():
    # tentativa real na flauta (Epona's Song): curtas desiguais, longa a mais longa
    ep = {"id": "ep", "nome": "Ep", "reconhecer_primeiras": 6,
          "notes": [{"midi": m, "beats": b} for m, b in [(86, .5), (83, .5), (81, 2), (86, .5), (83, .5), (81, 2)]]}
    j = Jogo([ep], "livre")
    inicios = [7.58, 8.35, 9.74, 11.87, 12.41, 13.16]
    notas = []
    ev = []
    for m, t in zip([86, 83, 81, 86, 83, 81], inicios):
        notas.append(NotaDetectada(m, t, t + 0.3, -30.0))
        ev += j.atualizar(notas, t)
    assert [e.dados["id"] for e in ev if e.tipo == "reconhecida"] == ["ep"]


def test_livre_recusa_notas_todas_iguais():
    ep = {"id": "ep", "nome": "Ep", "reconhecer_primeiras": 6,
          "notes": [{"midi": m, "beats": b} for m, b in [(86, .5), (83, .5), (81, 2), (86, .5), (83, .5), (81, 2)]]}
    j = Jogo([ep], "livre", exigir_ritmo=True)
    ev = executar(j, [(86, 1), (83, 1), (81, 1), (86, 1), (83, 1), (81, 1)])
    assert "reconhecida" not in tipos(ev)
    # sem ritmo obrigatório (padrão), as notas certas bastam
    j = Jogo([ep], "livre")
    assert "reconhecida" in tipos(executar(j, [(86, 1), (83, 1), (81, 1), (86, 1), (83, 1), (81, 1)]))


def test_aprender_timeout():
    j = Jogo([CANCAO], "aprender", "teste")
    executar(j, [(74, 1), (77, 1)])
    ev = j.atualizar([], 30.0)
    assert [e.tipo for e in ev] == ["incompleta"]


def test_livre_reconhece_e_nao_repete():
    j = Jogo([CANCAO, OUTRA], "livre")
    ev = executar(j, [(60, 1)] + [(a["midi"], a["beats"]) for a in CANCAO["notes"]])
    assert [e.dados["id"] for e in ev if e.tipo == "reconhecida"] == ["teste"]


def test_livre_melodia_desconhecida_nao_dispara():
    j = Jogo([CANCAO], "livre")
    assert "reconhecida" not in tipos(executar(j, [(74, 1), (77, 1), (77, 2), (74, 1), (74, 1)]))


def test_livre_duas_canções_seguidas():
    j = Jogo([CANCAO, OUTRA], "livre")
    seq = [(a["midi"], a["beats"]) for a in CANCAO["notes"][:4]] + [(m, 1) for m in (72, 76, 79, 83)]
    ev = executar(j, seq)
    assert [e.dados["id"] for e in ev if e.tipo == "reconhecida"] == ["teste", "outra"]


def test_evento_json():
    j = Jogo([CANCAO], "livre")
    ev = executar(j, [(74, 1)])
    assert '"tipo": "nota"' in ev[0].para_json() and '"nome": "D5"' in ev[0].para_json()


# --- áudio e motor ---
def test_motor_em_fluxo_igual_ao_lote():
    x = audio.cancao(CANCAO, bpm=100)
    x = np.concatenate([np.zeros(FS // 2), x, np.zeros(FS)])
    lote = segmentar(analisar(x, FS, hop=512), 512 / FS)
    p = Processador(FS, filtro=None)  # o lote não filtra; aqui só se compara fluxo x lote
    for i in range(0, len(x), 700):  # blocos de tamanho irregular
        p.alimentar(x[i : i + 700])
    fluxo = p.finalizar()
    assert [n.midi for n in fluxo] == [n.midi for n in lote] == [74, 77, 79, 77, 74]
    assert all(abs(a.inicio - b.inicio) < 1e-9 for a, b in zip(fluxo, lote))


@pytest.mark.parametrize("vibrato", [True, False])
def test_timbre_sintetico_e_detectado_nas_alturas_certas(vibrato):
    for m in range(72, 94):
        p = Processador(FS)
        p.alimentar(np.concatenate([np.zeros(FS // 4), audio.nota(m, 0.5, vibrato=vibrato), np.zeros(FS // 4)]))
        assert [n.midi for n in p.finalizar()] == [m], m


@pytest.mark.parametrize("bpm", [60, 100, 160])
def test_ponta_a_ponta_aprender_com_audio(bpm):
    x = np.concatenate([np.zeros(FS // 2), audio.cancao(CANCAO, bpm), np.zeros(FS)])
    p, j, ev = Processador(FS), Jogo([CANCAO], "aprender", "teste"), []
    for i in range(0, len(x), 512):
        p.alimentar(x[i : i + 512])
        ev += j.atualizar(p.notas, p.tempo)
    p.finalizar()
    ev += j.atualizar(p.notas, p.tempo)
    assert "completa" in tipos(ev), tipos(ev)


def test_ponta_a_ponta_livre_com_audio_e_ruido():
    x = np.concatenate([np.zeros(FS // 2), audio.cancao(CANCAO, 100), np.zeros(FS)])
    x = x + 0.01 * np.random.default_rng(1).standard_normal(len(x))
    p, j, ev = Processador(FS), Jogo([CANCAO, OUTRA], "livre"), []
    for i in range(0, len(x), 512):
        p.alimentar(x[i : i + 512])
        ev += j.atualizar(p.notas, p.tempo)
    assert [e.dados["id"] for e in ev if e.tipo == "reconhecida"] == ["teste"]


# --- repertório real (só roda onde o repertório local existe) ---
from pathlib import Path  # noqa: E402

from ocarina_beat.reconhecedor import carregar_repertorio  # noqa: E402

REP = Path(__file__).parent.parent / "repertorio"
# o repertório (melodias com direitos autorais) é local: sem ele, estes testes são pulados, não "passam vazios"
precisa_rep = pytest.mark.skipif(not list(REP.glob("*.json")), reason="repertório local ausente")


def _rodar(rep, modo, alvo, cancao, bpm):
    x = np.concatenate([np.zeros(FS // 2), audio.cancao(cancao, bpm), np.zeros(FS)])
    x = x + 0.01 * np.random.default_rng(2).standard_normal(len(x))
    p, j, ev = Processador(FS), Jogo(rep, modo, alvo), []
    for i in range(0, len(x), 512):
        p.alimentar(x[i : i + 512])
        ev += j.atualizar(p.notas, p.tempo)
    p.finalizar()
    return ev + j.atualizar(p.notas, p.tempo)


@pytest.mark.skipif(not list(REP.glob("*.json")), reason="repertório local ausente")
@pytest.mark.parametrize("bpm", [70, 120])
def test_repertorio_real_nos_dois_modos(bpm):
    rep = carregar_repertorio(REP)
    for c in rep:
        livre = [e.dados["id"] for e in _rodar(rep, "livre", None, c, bpm) if e.tipo == "reconhecida"]
        assert livre == [c["id"]], (c["id"], livre)
        ap = _rodar(rep, "aprender", c["id"], trecho(c), bpm)  # o jogador toca o trecho ensinado
        assert "completa" in tipos(ap) and "divergencia" not in tipos(ap), c["id"]



def test_aprender_completa_no_trecho_que_identifica_a_cancao():
    # CANCAO tem 5 notas e reconhecer_primeiras = 4: o aprender completa na 4ª, como o livre
    j = Jogo([CANCAO], "aprender", "teste")
    ev = executar(j, [(a["midi"], a["beats"]) for a in CANCAO["notes"][:4]])
    assert tipos(ev) == ["progresso"] * 3 + ["completa"]


def test_aprender_aceita_nota_alta_e_mostra_a_esperada():
    j = Jogo([CANCAO], "aprender", "teste")
    notas = [NotaDetectada(75, 1.0, 1.4, -45.0)]  # D5 esperado (74) tocado +55 cents: lido como D#5 -45
    ev = j.atualizar(notas, 1.0)
    assert [e.tipo for e in ev] == ["nota", "progresso"]
    assert ev[0].dados["nome"] == "D5" and ev[0].dados["cents"] == 55.0


def test_aprender_ignora_o_resto_da_cancao_depois_de_completar():
    # quem completa o trecho e segue tocando a canção não deve ver "divergência"
    j = Jogo([OUTRA], "aprender", "outra")
    ev = executar(j, [(m, 1) for m in (72, 76, 79, 83, 84, 81, 79)])
    assert "completa" in tipos(ev) and "divergencia" not in tipos(ev)
    # depois de uma pausa, começa uma nova tentativa e os erros voltam a contar
    ev = executar(j, [(74, 1), (76, 1)], t0=j._h[-1].fim + 2.0)
    assert "divergencia" in tipos(ev)


def test_livre_olha_so_as_notas_recentes(monkeypatch):
    # sem reconhecer nada por muito tempo, o histórico não pode crescer o custo de cada bloco
    import ocarina_beat.jogo as J

    tamanhos = []
    original = J.reconhecer
    monkeypatch.setattr(J, "reconhecer", lambda hist, *a: tamanhos.append(len(hist)) or original(hist, *a))
    j = Jogo([CANCAO, OUTRA], "livre")
    notas = [NotaDetectada(60 + i % 5, 0.5 * i, 0.5 * i + 0.3, 0.0) for i in range(300)]  # fora do repertório
    for k in range(1, len(notas) + 1):
        j.atualizar(notas[:k], notas[k - 1].fim)
    assert max(tamanhos) <= J.HISTORICO_LIVRE
    t = notas[-1].fim + 1.0
    ev = []
    for m in (74, 77, 79, 77):
        notas.append(NotaDetectada(m, t, t + 0.4, 0.0))
        ev += j.atualizar(notas, t + 0.4)
        t += 0.5
    assert [e.dados["id"] for e in ev if e.tipo == "reconhecida"] == ["teste"]


def _assobio(c, oitavas, bpm=100):
    """A canção numa oitava diferente com timbre de assobio (quase senoidal, sem 2º harmônico)."""
    seg = 60.0 / bpm
    partes = []
    for n in c["notes"]:
        d = n["beats"] * seg
        partes += [0.25 * audio.nota(n["midi"] + 12 * oitavas, max(d - 0.06, 0.05), vibrato=False) / 1.12,
                   np.zeros(int(0.06 * FS))]
    return np.concatenate(partes)


def _rodar_x(rep, modo, alvo, x, oitava_livre):
    x = np.concatenate([np.zeros(FS // 2), x, np.zeros(FS)])
    x = x + 0.003 * np.random.default_rng(5).standard_normal(len(x))
    p, j, ev = Processador(FS, oitava_livre=oitava_livre), Jogo(rep, modo, alvo, oitava_livre=oitava_livre), []
    for i in range(0, len(x), 512):
        p.alimentar(x[i : i + 512])
        ev += j.atualizar(p.notas, p.tempo)
    p.finalizar()
    return ev + j.atualizar(p.notas, p.tempo)


@precisa_rep
@pytest.mark.parametrize("oitavas", [-1, 1])
def test_sem_oitava_reconhece_em_outra_oitava(oitavas):
    # assobio uma oitava acima, ou instrumento grave uma oitava abaixo: com a oitava livre, vale
    rep = carregar_repertorio(REP)
    for c in rep:
        ev = _rodar_x(rep, "livre", None, _assobio(c, oitavas), oitava_livre=True)
        assert [e.dados["id"] for e in ev if e.tipo == "reconhecida"][:1] == [c["id"]], c["id"]
        ev = _rodar_x(rep, "aprender", c["id"], _assobio(c, oitavas), oitava_livre=True)
        assert "completa" in [e.tipo for e in ev] and "divergencia" not in [e.tipo for e in ev], c["id"]


@precisa_rep
def test_com_oitava_fixa_outra_oitava_nao_vale():
    rep = carregar_repertorio(REP)
    c = rep[0]
    ev = _rodar_x(rep, "livre", None, _assobio(c, 1), oitava_livre=False)
    assert "reconhecida" not in [e.tipo for e in ev]


@precisa_rep
@pytest.mark.parametrize("oitava_livre", [False, True])
def test_livre_mostra_a_nota_do_repertorio_dentro_da_tolerancia(oitava_livre):
    j = Jogo([CANCAO], "livre", oitava_livre=oitava_livre)
    base = CANCAO["notes"][0]["midi"]
    alta = NotaDetectada(base + 1, 1.0, 1.4, -40.0)  # 60 cents acima da nota da canção
    ev = [e for e in j.atualizar([alta], 2.0) if e.tipo == "nota"]
    assert ev[0].dados["nome"][:-1] == nome_nota(base)[:-1] and ev[0].dados["cents"] == 60.0
    longe = NotaDetectada(base + 1, 3.0, 3.4, 0.0)  # um semitom inteiro acima: é outra nota
    ev = [e for e in j.atualizar([alta, longe], 4.0) if e.tipo == "nota"]
    assert ev[0].dados["nome"][:-1] == nome_nota(base + 1)[:-1]


def _em_outro_tom(c, desloc, bpm=100):
    """A canção deslocada `desloc` semitons (pode ser fracionário: fora da afinação de Lá 440)."""
    seg = 60.0 / bpm
    partes = []
    for n in c["notes"]:
        d = n["beats"] * seg
        partes += [0.25 * audio.nota(n["midi"] + desloc, max(d - 0.06, 0.05), vibrato=False) / 1.12,
                   np.zeros(int(0.06 * FS))]
    return np.concatenate(partes)


def _rodar_dificuldade(rep, modo, alvo, x, dificuldade):
    x = np.concatenate([np.zeros(FS // 2), x, np.zeros(FS)])
    x = x + 0.003 * np.random.default_rng(5).standard_normal(len(x))
    facil = dificuldade == "facil"
    p, j, ev = Processador(FS, faixa_larga=facil), Jogo(rep, modo, alvo, dificuldade=dificuldade), []
    for i in range(0, len(x), 512):
        p.alimentar(x[i : i + 512])
        ev += j.atualizar(p.notas, p.tempo)
    p.finalizar()
    return ev + j.atualizar(p.notas, p.tempo)


@precisa_rep
@pytest.mark.parametrize("desloc", [-7, 5.45, 12])
def test_facil_reconhece_em_qualquer_tom(desloc):
    # assobio ou outro instrumento num tom qualquer (até fora de Lá 440): só o desenho da melodia importa
    rep = carregar_repertorio(REP)
    for c in rep:
        ev = _rodar_dificuldade(rep, "livre", None, _em_outro_tom(c, desloc), "facil")
        assert [e.dados["id"] for e in ev if e.tipo == "reconhecida"][:1] == [c["id"]], c["id"]
        ev = _rodar_dificuldade(rep, "aprender", c["id"], _em_outro_tom(c, desloc), "facil")
        assert "completa" in tipos(ev) and "divergencia" not in tipos(ev), c["id"]


@precisa_rep
def test_dificil_outro_tom_nao_vale():
    rep = carregar_repertorio(REP)
    ev = _rodar_dificuldade(rep, "livre", None, _em_outro_tom(rep[0], 5), "dificil")
    assert "reconhecida" not in tipos(ev)


def test_facil_primeira_nota_desafinada_nao_desloca_a_cancao():
    # Lá-Ré-Mi (em vez de Lá-Ré-Fá) com o 1º Lá 38 cents baixo: ancorar o tom só nele levaria o Mi a
    # passar por Fá; com o tom ajustado pela média das notas, não passa (caso real do E12)
    toc = [(81, -38), (74, 5), (76, 13), (81, -3), (74, 11), (76, 0)]
    alvo = {"id": "tempo", "nome": "Tempo", "reconhecer_primeiras": 6,
            "notes": [{"midi": m, "beats": 1} for m in (81, 74, 77, 81, 74, 77)]}
    notas = [NotaDetectada(m, 1.0 + 0.6 * i, 1.5 + 0.6 * i, c) for i, (m, c) in enumerate(toc)]
    assert "reconhecida" not in tipos(Jogo([alvo], "livre", dificuldade="facil").atualizar(notas, 6.0))
    certas = [NotaDetectada(m + (1 if m == 76 else 0), n.inicio, n.fim, n.cents_medio) for n, (m, _) in zip(notas, toc)]
    assert "reconhecida" in tipos(Jogo([alvo], "livre", dificuldade="facil").atualizar(certas, 6.0))


def test_facil_aprender_intervalo_errado_diverge():
    j = Jogo([CANCAO], "aprender", "teste", dificuldade="facil")
    base = [m for m, _ in [(74, 1), (77, 1), (79, 2), (77, 1)]]
    ev = executar(j, [(m + 3, 1) for m in base[:2]] + [(base[2] + 4, 2)])  # 3ª nota um semitom acima
    assert "divergencia" in tipos(ev) and "completa" not in tipos(ev)
    j = Jogo([CANCAO], "aprender", "teste", dificuldade="facil")
    assert "completa" in tipos(executar(j, [(m + 3, 1) for m in base]))


def test_cancao_inteira_exige_todas_as_notas():
    # difícil no jogo: o trecho que identifica a canção (4 notas) não basta, só a música inteira (5)
    j = Jogo([CANCAO], "livre", cancao_inteira=True)
    notas = [(m["midi"], m["beats"]) for m in CANCAO["notes"]]
    resto = 1.0 + 0.5 * sum(b for _, b in notas[:4])  # a 5ª nota continua de onde a 4ª parou
    assert "reconhecida" not in tipos(executar(j, notas[:4]))
    assert "reconhecida" in tipos(executar(j, notas[4:], t0=resto))
    j = Jogo([CANCAO], "aprender", "teste", cancao_inteira=True)
    assert "completa" not in tipos(executar(j, notas[:4]))
    assert "completa" in tipos(executar(j, notas[4:], t0=resto))


def _cantar(c, desloc, rng, bpm=90):
    """Voz sintética em legato: pulsos glotais, formante da vogal "a", deslize entre notas e vibrato."""
    from scipy.signal import lfilter

    seg = 60 / bpm
    m = np.concatenate([np.full(int(n["beats"] * seg * FS), n["midi"] + desloc) for n in c["notes"]])
    w = int(0.06 * FS)
    m = np.convolve(np.pad(m, (w, w), mode="edge"), np.ones(w) / w, "same")[w:-w]
    t = np.arange(len(m)) / FS
    m = m + 0.4 * np.sin(2 * np.pi * 5.5 * t)
    fase = np.cumsum(440 * 2 ** ((m - 69) / 12)) / FS % 1.0
    pulso = (fase < 0.4) * np.sin(np.pi * fase / 0.4) ** 2
    x = lfilter([1], [1, -0.97], np.diff(np.concatenate([[0], pulso])))
    r, th = np.exp(-np.pi * 80 / FS), 2 * np.pi * 700 / FS
    x = lfilter([1 - r], [1, -2 * r * np.cos(th), r * r], x)
    return 0.3 * x / np.abs(x).max() + 0.003 * rng.standard_normal(len(x))


@precisa_rep
def test_facil_reconhece_cantando_com_voz_grave():
    # voz masculina (Ré4 a Lá3, ~130–300 Hz): no fácil o passa-faixa desce a 80 Hz e a busca se abre
    from ocarina_beat.instrumento import BANDA_FACIL

    rep = carregar_repertorio(REP)
    c = next(c for c in rep if c["id"] == "epona_song")
    x = np.concatenate([np.zeros(FS // 2), _cantar(c, -24, np.random.default_rng(3)), np.zeros(FS)])
    for modo, alvo, esperado in (("livre", None, "reconhecida"), ("aprender", c["id"], "completa")):
        p, j, ev = Processador(FS, faixa_larga=True, banda=BANDA_FACIL), Jogo(rep, modo, alvo, dificuldade="facil"), []
        for i in range(0, len(x), 512):
            p.alimentar(x[i : i + 512])
            ev += j.atualizar(p.notas, p.tempo)
        p.finalizar()
        ev += j.atualizar(p.notas, p.tempo)
        assert esperado in tipos(ev), modo
