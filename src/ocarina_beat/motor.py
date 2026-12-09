"""Motor em fluxo: blocos de áudio -> quadros -> notas, com a mesma lógica para
microfone, arquivo e sinal sintético (só muda quem entrega os blocos)."""

import numpy as np

from .estimador import METODOS
from .filtros import FiltroFluxo, projetar
from .instrumento import FMAX_LIVRE, FMIN_LIVRE, INSTRUMENTOS, PADRAO
from .notas import dobrar_oitava
from .segmentador import Quadro, Segmentador, medir_quadro


MARGEM_RUIDO_DB = 10.0  # o tom precisa ficar pelo menos isso acima do ruído de fundo
QUADROS_PARA_PISO = 10  # quadros sem tom antes de confiar na estimativa do ruído
SILENCIO_DIGITAL = 1e-4  # RMS (-80 dBFS) abaixo do que um microfone real capta: é o mudo do servidor, não entra no piso


class Processador:
    def __init__(self, fs, instrumento=PADRAO, metodo="yin", janela=2048, hop=512, limiar_adaptativo=True,
                 filtro="fir", oitava_livre=False, faixa_larga=False, banda=None, **kw_segmentador):
        ins = INSTRUMENTOS[instrumento]
        self.fs, self.janela, self.hop = fs, janela, hop
        self.oitava_livre = oitava_livre  # só a classe da nota importa (assobio, outros instrumentos)
        # faixa larga: assobio e outros instrumentos (modo sem oitava ou modo fácil, que não dobra a oitava)
        self.fmin, self.fmax = (FMIN_LIVRE, FMAX_LIVRE) if (oitava_livre or faixa_larga) else (ins.fmin, ins.fmax)
        self.estimador = METODOS[metodo]
        self.segmentador = Segmentador(hop / fs, **kw_segmentador)
        # pré-filtragem passa-faixa (None, "iir" ou "fir"), aplicada a cada bloco antes do enquadramento
        # `banda`: (f_baixa, f_alta, coeficientes) para outro passa-faixa (o fácil desce até a voz grave)
        self.filtro = FiltroFluxo(projetar(filtro, fs, *banda[:2], taps=banda[2]) if banda else projetar(filtro, fs)) if filtro else None
        self.quadros = []
        self._buf = np.zeros(0)
        self._n0 = 0  # índice global da primeira amostra de _buf
        # piso de ruído (RMS dos quadros sem tom), média em dB que se adapta devagar
        self.limiar_adaptativo = limiar_adaptativo
        self.piso_db = None
        self._quadros_ruido = 0

    @property
    def limiar_db(self):
        """Nível mínimo (dBFS) para um quadro com tom contar como nota; None enquanto não há estimativa."""
        if self.piso_db is None or self._quadros_ruido < QUADROS_PARA_PISO:
            return None
        return self.piso_db + MARGEM_RUIDO_DB

    def _ajustar_por_ruido(self, q):
        db = 20 * np.log10(max(q.rms, 1e-9))
        if q.rms < SILENCIO_DIGITAL:
            return q  # zeros do mudo (som do jogo tocando): não dizem nada sobre o ruído da sala
        if q.midi is None:
            # quadro sem tom: atualiza o piso (sobe devagar, desce rápido, para não "aprender" notas)
            if self.piso_db is None:
                self.piso_db = db
            else:
                peso = 0.02 if db > self.piso_db else 0.2
                self.piso_db += peso * (db - self.piso_db)
            self._quadros_ruido += 1
        elif self.limiar_adaptativo and self.limiar_db is not None and db < self.limiar_db:
            q.midi = None  # tom fraco demais perto do ruído da sala: trata como silêncio
        return q

    @property
    def tempo(self):
        """Instante (s) do fim do último quadro processado."""
        return (self._n0 - self.hop + self.janela) / self.fs if self.quadros else 0.0  # _n0 já avançou um hop

    @property
    def notas(self):
        """Notas fechadas mais a nota em andamento, se houver."""
        a = self.segmentador.atual
        return self.segmentador.notas + ([a] if a else [])

    def alimentar(self, x):
        """Consome um bloco mono; devolve os quadros novos."""
        x = np.asarray(x, dtype=float)
        if self.filtro is not None:
            x = self.filtro(x)
        self._buf = np.concatenate([self._buf, x])
        novos = []
        while len(self._buf) >= self.janela:
            t = (self._n0 + self.janela / 2) / self.fs
            q = medir_quadro(self._buf[: self.janela], self.fs, t, self.estimador, self.fmin, self.fmax)
            q = self._ajustar_por_ruido(q)
            # sem oitava, o segmentador vê a altura dobrada numa oitava só (um salto de oitava do
            # estimador não parte a nota); o quadro guardado mantém a altura real (afinador)
            self.segmentador.alimentar(Quadro(q.t, q.rms, dobrar_oitava(q.midi)) if self.oitava_livre and q.midi is not None else q)
            novos.append(q)
            self._buf = self._buf[self.hop :]
            self._n0 += self.hop
        self.quadros += novos
        return novos

    def finalizar(self):
        self.segmentador.finalizar()
        return self.segmentador.notas
