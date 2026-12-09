import json
import socket
import threading
import time

import pytest

from ocarina_beat.servidor import Servidor

CANCAO = {
    "id": "teste", "nome": "Teste", "reconhecer_primeiras": 4,
    "notes": [{"midi": m, "beats": b} for m, b in [(74, 1), (77, 1), (79, 2), (77, 1), (74, 1)]],
}


@pytest.fixture
def ambiente(monkeypatch):
    # simulação sem esperar o relógio: o teste não precisa de tempo real
    monkeypatch.setattr("ocarina_beat.fontes.em_tempo_real", lambda fs, blocos: blocos)
    ouvinte = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    ouvinte.bind(("127.0.0.1", 0))
    ouvinte.settimeout(0.2)
    tocados = []
    s = Servidor([CANCAO], porta_eventos=ouvinte.getsockname()[1], porta_comandos=0,
                 tocador=lambda x, fs: tocados.append(len(x) / fs))
    s.tocados = tocados
    th = threading.Thread(target=s.executar, kwargs={"max_s": 10}, daemon=True)
    th.start()
    yield s, ouvinte
    s.ativo = False
    th.join(2)
    s.fechar()
    ouvinte.close()


def comandar(s, **msg):
    c = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    c.sendto(json.dumps(msg).encode(), ("127.0.0.1", s.porta_comandos))
    c.close()


def coletar(ouvinte, ate, limite_s=8):
    """Lê mensagens até uma satisfazer `ate` (ou estourar o tempo)."""
    msgs, fim = [], time.time() + limite_s
    while time.time() < fim:
        try:
            m = json.loads(ouvinte.recv(65535))
        except socket.timeout:
            continue
        msgs.append(m)
        if ate(m):
            break
    return msgs


def test_estado_inicial(ambiente):
    s, o = ambiente
    m = coletar(o, lambda m: m["tipo"] == "estado")[-1]
    assert m["modo"] == "livre" and m["ouvindo"] is False


def test_lista_de_cancoes(ambiente):
    s, o = ambiente
    comandar(s, cmd="cancoes")
    m = coletar(o, lambda m: m["tipo"] == "cancoes")[-1]
    assert m["lista"][0]["id"] == "teste" and m["lista"][0]["notas"][0] == "D5"


def test_simular_no_modo_livre_reconhece(ambiente):
    s, o = ambiente
    comandar(s, cmd="simular", id="teste", bpm=100)
    msgs = coletar(o, lambda m: m["tipo"] == "fim_audio")
    tipos = [m["tipo"] for m in msgs]
    assert "reconhecida" in tipos and "nota" in tipos and "nivel" in tipos
    assert [m for m in msgs if m["tipo"] == "reconhecida"][0]["id"] == "teste"


def test_simular_no_modo_aprender_completa(ambiente):
    s, o = ambiente
    comandar(s, cmd="aprender", id="teste")
    comandar(s, cmd="simular", id="teste")
    msgs = coletar(o, lambda m: m["tipo"] == "fim_audio")
    assert "completa" in [m["tipo"] for m in msgs]
    comandar(s, cmd="estado")
    est = coletar(o, lambda m: m["tipo"] == "estado" and m["aprendidas"])[-1]
    assert est["aprendidas"] == ["teste"]


def test_comando_invalido_nao_derruba(ambiente):
    s, o = ambiente
    comandar(s, cmd="voar")
    comandar(s, cmd="aprender", id="nao_existe")
    erros = [m for m in coletar(o, lambda m: False, limite_s=1.0) if m["tipo"] == "erro"]
    assert len(erros) == 2
    comandar(s, cmd="estado")
    assert coletar(o, lambda m: m["tipo"] == "estado")


def test_comando_ritmo_liga_e_desliga(ambiente):
    s, o = ambiente
    comandar(s, cmd="ritmo", ativo=True)
    assert coletar(o, lambda m: m["tipo"] == "estado" and m["ritmo"] is True)[-1]["ritmo"] is True
    comandar(s, cmd="aprender", id="teste")  # o jogo novo herda a opção
    coletar(o, lambda m: m["tipo"] == "estado" and m["modo"] == "aprender")
    assert s.jogo.exigir_ritmo
    comandar(s, cmd="ritmo", ativo=False)
    assert coletar(o, lambda m: m["tipo"] == "estado" and m["ritmo"] is False)[-1]["ritmo"] is False
    assert not s.jogo.exigir_ritmo


def test_ouvir_toca_referencia_e_marca_as_notas(ambiente):
    s, o = ambiente
    comandar(s, cmd="ouvir", id="teste", bpm=240)
    msgs = coletar(o, lambda m: m["tipo"] == "audio_fim")
    inicio = [m for m in msgs if m["tipo"] == "audio_inicio"]
    assert inicio and inicio[0]["som"] == "referencia"
    refs = [m for m in msgs if m["tipo"] == "referencia"]
    assert [m["indice"] for m in refs] == [0, 1, 2, 3, 4] and refs[0]["nome"] == "D5"  # difícil: a música inteira
    assert len(s.tocados) == 1
    comandar(s, cmd="dificuldade", nivel="facil")
    comandar(s, cmd="ouvir", id="teste", bpm=240)
    msgs = coletar(o, lambda m: m["tipo"] == "audio_fim")
    assert [m["indice"] for m in msgs if m["tipo"] == "referencia"] == [0, 1, 2, 3]  # fácil: só o trecho


def test_livre_toca_a_cancao_reconhecida(ambiente):
    s, o = ambiente
    comandar(s, cmd="simular", id="teste")
    msgs = coletar(o, lambda m: m["tipo"] == "fim_audio")
    inicios = [m for m in msgs if m["tipo"] == "audio_inicio"]
    assert inicios and inicios[0]["som"] == "cancao"  # modo livre toca a canção reconhecida


def test_completa_toca_sucesso(ambiente):
    s, o = ambiente
    comandar(s, cmd="aprender", id="teste")
    comandar(s, cmd="simular", id="teste")
    msgs = coletar(o, lambda m: m["tipo"] == "audio_inicio")
    assert msgs[-1]["som"] == "sucesso"


def test_microfone_fica_mudo_durante_o_som(ambiente):
    import numpy as np

    from ocarina_beat import audio as au

    s, o = ambiente
    s.ativo = False  # para o laço; vamos chamar _passo na mão
    time.sleep(0.05)
    tom = au.nota(74, 1.0)
    s._iniciar_fonte(au.FS, iter([tom[i:i + 512] for i in range(0, len(tom), 512)]), ao_vivo=True)
    s._mudo_ate = time.time() + 60
    for _ in range(80):
        s._passo()
    assert s.proc.notas == []  # nada passou enquanto o jogo tocava
    assert all(q.midi is None for q in s.proc.quadros)
    assert np.isfinite(s.proc.tempo)


@pytest.fixture
def microfone_falso(monkeypatch):
    """Microfone que entrega silêncio sem parar (ou falha depois de `falhar_apos` blocos)."""
    import numpy as np

    from ocarina_beat.fontes import MicrofoneParado

    estado = {"aberturas": 0, "falhar_apos": None, "travar_apos": None}

    def microfone(dispositivo=None, sem_bloquear=False):
        estado["aberturas"] += 1
        abertura = estado["aberturas"]

        def gerar():
            n = 0
            while True:
                n += 1
                if estado["falhar_apos"] is not None and n > estado["falhar_apos"]:
                    raise OSError("microfone desconectado")
                if abertura == 1 and estado["travar_apos"] is not None and n > estado["travar_apos"]:
                    raise MicrofoneParado("o microfone parou de enviar áudio")  # só a primeira abertura trava
                time.sleep(0.002)
                yield None if n % 3 == 0 else np.zeros(512, dtype=np.float32)  # às vezes ainda sem bloco

        return 48000, gerar(), None

    monkeypatch.setattr("ocarina_beat.fontes.microfone", microfone)
    return estado


def test_aprendidas_sobrevivem_a_troca_de_entrada(ambiente, microfone_falso):
    s, o = ambiente
    comandar(s, cmd="aprender", id="teste")
    comandar(s, cmd="simular", id="teste")
    coletar(o, lambda m: m["tipo"] == "fim_audio")
    comandar(s, cmd="microfone")  # voltar ao menu e começar de novo reabre o microfone
    est = coletar(o, lambda m: m["tipo"] == "estado" and m["microfone"])[-1]
    assert est["aprendidas"] == ["teste"]


def test_simular_com_microfone_volta_ao_microfone(ambiente, microfone_falso):
    # tecla S no meio do jogo com a flauta: a simulação não pode desligar o microfone
    s, o = ambiente
    comandar(s, cmd="microfone")
    coletar(o, lambda m: m["tipo"] == "estado" and m["microfone"])
    comandar(s, cmd="simular", id="teste")
    msgs = coletar(o, lambda m: m["tipo"] == "fim_audio")
    assert "reconhecida" in [m["tipo"] for m in msgs]
    assert all(m["microfone"] for m in msgs if m["tipo"] == "estado")  # o jogo não vê o microfone cair
    est = coletar(o, lambda m: m["tipo"] == "estado")[-1]
    assert est["microfone"] and est["ouvindo"]
    assert microfone_falso["aberturas"] == 2


def test_falha_do_microfone_nao_derruba_o_servico(ambiente, microfone_falso):
    s, o = ambiente
    microfone_falso["falhar_apos"] = 20
    comandar(s, cmd="microfone")
    msgs = coletar(o, lambda m: m["tipo"] == "erro")
    assert "microfone desconectado" in msgs[-1]["mensagem"]
    comandar(s, cmd="estado")
    est = coletar(o, lambda m: m["tipo"] == "estado")[-1]
    assert est["ouvindo"] is False and est["microfone"] is False


def test_microfone_travado_e_reaberto(ambiente, microfone_falso):
    s, o = ambiente
    microfone_falso["travar_apos"] = 20
    comandar(s, cmd="microfone")
    coletar(o, lambda m: False, limite_s=0.5)
    assert microfone_falso["aberturas"] == 2
    comandar(s, cmd="estado")
    est = coletar(o, lambda m: m["tipo"] == "estado")[-1]
    assert est["ouvindo"] is True and est["microfone"] is True


def test_nivel_continua_depois_de_trocar_de_cancao(ambiente, microfone_falso):
    # o processador novo recomeça o tempo em zero: o "nivel" (o pulso que o jogo vigia) não pode sumir
    s, o = ambiente
    comandar(s, cmd="microfone")
    assert any(m["tipo"] == "nivel" for m in coletar(o, lambda m: False, limite_s=2.0))  # ~7 s de áudio
    comandar(s, cmd="aprender", id="teste")
    coletar(o, lambda m: m["tipo"] == "estado")
    assert any(m["tipo"] == "nivel" for m in coletar(o, lambda m: False, limite_s=0.4))


def test_comando_dificuldade(ambiente):
    s, o = ambiente
    comandar(s, cmd="dificuldade", nivel="facil")
    est = coletar(o, lambda m: m["tipo"] == "estado" and m.get("dificuldade") == "facil")[-1]
    assert est["dificuldade"] == "facil"
    comandar(s, cmd="simular", id="teste")
    msgs = coletar(o, lambda m: m["tipo"] == "fim_audio")
    assert [m["id"] for m in msgs if m["tipo"] == "reconhecida"] == ["teste"]
    comandar(s, cmd="dificuldade", nivel="impossivel")
    assert "dificuldade desconhecida" in coletar(o, lambda m: m["tipo"] == "erro")[-1]["mensagem"]


def test_comando_oitava_livre(ambiente):
    s, o = ambiente
    comandar(s, cmd="oitava", livre=True)
    est = coletar(o, lambda m: m["tipo"] == "estado" and m.get("oitava_livre"))[-1]
    assert est["oitava_livre"] is True
    comandar(s, cmd="simular", id="teste")  # a canção na oitava original também vale
    msgs = coletar(o, lambda m: m["tipo"] == "fim_audio")
    assert [m["id"] for m in msgs if m["tipo"] == "reconhecida"] == ["teste"]
