"""Fontes de áudio: cada uma devolve (fs, iterador de blocos mono)."""

import queue
import time

import numpy as np

from . import audio

BLOCO = 512
MICROFONE_PARADO_S = 1.5  # sem áudio do driver por esse tempo: o microfone travou


def _em_blocos(x):
    return (x[i : i + BLOCO] for i in range(0, len(x), BLOCO))


def simulada(cancao, bpm=100, ruido=0.0, silencio_fim=2.0):
    x = np.concatenate([np.zeros(audio.FS // 2), audio.cancao(cancao, bpm), np.zeros(int(audio.FS * silencio_fim))])
    x = x + ruido * np.random.default_rng(0).standard_normal(len(x))
    return audio.FS, _em_blocos(x)


def arquivo(caminho):
    from scipy.io import wavfile

    fs, x = wavfile.read(caminho)
    if x.dtype.kind == "i":
        x = x.astype(float) / np.iinfo(x.dtype).max
    x = x.astype(float)
    return fs, _em_blocos(x[:, 0] if x.ndim > 1 else x)


class MicrofoneParado(RuntimeError):
    """O driver parou de entregar blocos (o stream ficou preso)."""


def microfone(dispositivo=None, segundos=None, sem_bloquear=False):
    """Blocos do microfone. Com `sem_bloquear`, a captura roda num callback e o iterador entrega
    None quando ainda não há bloco novo, para quem lê (o serviço) nunca ficar preso esperando o
    driver; se o driver passar MICROFONE_PARADO_S sem entregar áudio, levanta MicrofoneParado."""
    from .captura import abrir_entrada

    if not sem_bloquear:
        stream, info = abrir_entrada(dispositivo, 48000, canais=1, bloco=BLOCO)

        def gerar():
            fim = None if segundos is None else time.time() + segundos
            with stream:
                while fim is None or time.time() < fim:
                    bloco, _ = stream.read(BLOCO)
                    yield bloco[:, 0]

        return info.fs_efetiva, gerar(), info

    fila = queue.Queue(maxsize=400)  # ~4 s de áudio; se encher, descarta (o leitor está atrasado)

    def ao_chegar(dados, n, tempo, status):
        try:
            fila.put_nowait(dados[:, 0].copy())
        except queue.Full:
            pass

    stream, info = abrir_entrada(dispositivo, 48000, canais=1, bloco=BLOCO, callback=ao_chegar)

    def gerar():
        fim = None if segundos is None else time.time() + segundos
        with stream:
            ultimo = time.time()
            while fim is None or time.time() < fim:
                try:
                    bloco = fila.get(timeout=0.02)
                except queue.Empty:
                    if time.time() - ultimo > MICROFONE_PARADO_S:
                        raise MicrofoneParado("o microfone parou de enviar áudio") from None
                    yield None
                    continue
                ultimo = time.time()
                yield bloco

    return info.fs_efetiva, gerar(), info


def em_tempo_real(fs, blocos):
    """Entrega os blocos no ritmo do relógio (para simular um microfone)."""
    inicio, n = time.time(), 0
    for b in blocos:
        n += len(b)
        atraso = inicio + n / fs - time.time()
        if atraso > 0:
            time.sleep(atraso)
        yield b
