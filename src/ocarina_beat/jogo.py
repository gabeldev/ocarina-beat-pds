"""Lógica do jogo: consome as notas detectadas e emite eventos.

Não toca em áudio nem tela; quem usa (CLI, Godot) recebe `Evento`s e decide o que
mostrar ou tocar. `Evento.para_json()` é o formato que irá para a interface 3D.

Modos:
- livre:   a cada atualização, testa se o final do histórico forma uma canção do repertório;
- aprender: confere nota a nota o trecho que identifica a canção escolhida (o mesmo do livre).
"""

import json
from dataclasses import dataclass, field

import numpy as np

from .notas import dobrar_oitava, nome_nota
from .reconhecedor import (EXIGIR_RITMO, MAX_PULOS, TOL_AFINACAO, TOL_RELATIVA, altura, bate, desvio_relativo, passagem,
                           reconhecer, relacao_ok)

REPETIR_APOS_S = 8.0  # modo livre: a mesma canção só é reconhecida de novo depois disso
CONTINUACAO_S = 1.0  # aprender: depois de completar, notas emendadas (pausa menor) são o resto da canção
TIMEOUT_S = 6.0  # sem nova nota por esse tempo, a tentativa é considerada incompleta
HISTORICO_LIVRE = 40  # modo livre: só as últimas notas entram na busca (o trecho mais longo, com passagens, cabe)


def sem_oitava(cancao):
    """A canção com as notas dobradas na oitava de referência (modo sem oitava)."""
    return {**cancao, "notes": [{**n, "midi": int(round(dobrar_oitava(n["midi"])))} for n in cancao["notes"]]}


def trecho(cancao):
    """A canção cortada nas notas que a identificam (as mesmas que o modo livre reconhece)."""
    n = cancao.get("reconhecer_primeiras") or len(cancao["notes"])
    return {**cancao, "notes": cancao["notes"][:n]}


@dataclass
class Evento:
    tipo: str  # nota | reconhecida | progresso | divergencia | completa | incompleta
    t: float
    dados: dict = field(default_factory=dict)

    def para_json(self):
        return json.dumps({"tipo": self.tipo, "t": round(self.t, 3), **self.dados}, ensure_ascii=False)


class Jogo:
    def __init__(self, repertorio, modo="livre", alvo=None, exigir_ritmo=EXIGIR_RITMO, oitava_livre=False,
                 dificuldade="dificil", cancao_inteira=False):
        # fácil: só o desenho da melodia (intervalos) importa, em qualquer tom e oitava;
        # difícil: as notas certas (com `oitava_livre`, em qualquer oitava)
        self.relativo = dificuldade == "facil"
        oitava_livre = oitava_livre and not self.relativo  # dobrar a oitava estragaria os intervalos
        # sem oitava, as canções são comparadas dobradas na mesma oitava que as notas tocadas
        self.oitava_livre = oitava_livre
        repertorio = [sem_oitava(c) for c in repertorio] if oitava_livre else repertorio
        if cancao_inteira:  # difícil no jogo: a música inteira, não só as notas que a identificam
            repertorio = [{**c, "reconhecer_primeiras": len(c["notes"])} for c in repertorio]
        self.rep = repertorio
        self._notas_rep = sorted({a["midi"] for c in repertorio for a in c["notes"]})  # para mostrar o nome
        self.modo = modo
        self.exigir_ritmo = exigir_ritmo  # False: só as notas decidem (livre e aprender)
        # o aprender ensina o mesmo trecho que o livre reconhece (as `reconhecer_primeiras` notas)
        self.alvo = trecho(next(c for c in repertorio if c["id"] == alvo)) if modo == "aprender" else None
        self.aprendidas = set()
        self._vistas = 0  # quantas notas já geraram evento "nota"
        self._corte = -1.0  # no modo livre, só notas com início depois disso entram no histórico
        self._ultima = (None, -1e9)  # (id, instante) da última canção reconhecida no modo livre
        self._continuacao = False  # aprender: ignorando o resto da canção depois de completar o trecho
        self._reiniciar()

    def _reiniciar(self):
        self._idx = 0
        self._onsets = []
        self._aceitas = []  # índices (na lista de notas) das notas aceitas na tentativa
        self._pulos = 0  # notas de passagem ignoradas desde a última aceita
        self._desloc = 0.0  # fácil: semitons entre a canção e o tom de quem toca (média dos desvios aceitos)
        self._desvios = []

    def _esperada(self, k):
        """Altura esperada da k-ésima nota da tentativa (no fácil, transposta para o tom do jogador)."""
        return self.alvo["notes"][k]["midi"] + self._desloc

    def atualizar(self, notas, t):
        """`notas`: todas as notas até agora (fechadas + em andamento). Devolve os eventos novos."""
        ev = []
        for i_nota, n in enumerate(notas[self._vistas :], start=self._vistas):
            midi = n.midi
            if self.modo == "aprender":
                # no modo aprender a nota esperada é conhecida: se a tocada estiver dentro da
                # tolerância, mostra a esperada (um Dó5 alto não aparece como Dó#5 na tela)
                esperado = self._esperada(self._idx)
                if (not self.relativo or self._idx > 0) and bate(n, esperado, TOL_RELATIVA if self.relativo else TOL_AFINACAO):
                    midi = int(round(esperado))
            elif not self.relativo:
                # no modo livre vale o mesmo com a nota mais próxima do repertório: o assobio raramente
                # está afinado em Lá 440, e um Ré aceito pelo reconhecedor não deve aparecer como Ré#
                perto = min(self._notas_rep, key=lambda m: abs(altura(n) - m), default=None)
                if perto is not None and bate(n, perto):
                    midi = perto
            cents = round((n.midi + n.cents_medio / 100.0 - midi) * 100, 1)
            ev.append(Evento("nota", n.inicio, {"midi": midi, "nome": nome_nota(midi), "cents": cents}))
            if self.modo == "aprender":
                if self._continuacao and i_nota > 0 and n.inicio - notas[i_nota - 1].fim < CONTINUACAO_S:
                    continue  # quem completou o trecho seguiu tocando a canção: não é nova tentativa
                self._continuacao = False
                ev += self._conferir(n, notas, i_nota)
        self._vistas = len(notas)
        if self.modo == "livre":
            ev += self._livre(notas, t)
        elif self._idx and t - self._onsets[-1] > TIMEOUT_S:
            ev.append(Evento("incompleta", t, {"tocadas": self._idx, "total": len(self.alvo["notes"])}))
            self._reiniciar()
        return ev

    # --- modo livre ---
    def _livre(self, notas, t):
        hist = [n for n in notas[-HISTORICO_LIVRE:] if n.inicio > self._corte]  # custo fixo por bloco
        r = reconhecer(hist, self.rep, self.exigir_ritmo, self.relativo)
        if r is None:
            return []
        self._corte = hist[-1].inicio  # consome tudo até aqui, evita disparar duas vezes
        if r.id == self._ultima[0] and r.inicio - self._ultima[1] < REPETIR_APOS_S:
            return []  # a canção repetindo o próprio começo (ex.: Title Theme) não conta de novo
        self._ultima = (r.id, r.fim)
        return [Evento("reconhecida", t, {"id": r.id, "nome": r.nome, "erro_ritmo": round(r.erro_ritmo, 3)})]

    # --- modo aprender ---
    def _divergir(self, n, tipo, **extra):
        esperada = int(round(self._esperada(self._idx)))
        ev = Evento("divergencia", n.inicio, {"motivo": tipo, "posicao": self._idx, "esperada": nome_nota(esperada), "tocada": nome_nota(n.midi), **extra})
        self._reiniciar()
        return ev

    def _conferir(self, n, todas=None, i_nota=None):
        notas = self.alvo["notes"]
        if self.relativo and self._idx == 0:
            self._desloc = altura(n) - notas[0]["midi"]  # fácil: a primeira nota escolhe o tom
        if self.relativo:  # fácil: o desenho da melodia, com a nota em qualquer oitava
            certa = self._idx == 0 or abs(desvio_relativo(n, notas[self._idx]["midi"], self._desloc) - self._desloc) <= TOL_RELATIVA
        else:
            certa = bate(n, self._esperada(self._idx))
        if not certa:
            if (self._idx > 0 and self._pulos < MAX_PULOS
                    and passagem(n, self._esperada(self._idx - 1), self._esperada(self._idx), usar_duracao=False)):
                self._pulos += 1  # nota de passagem (troca de dedos, nota anterior derivando): ignora
                return []
            ev = self._divergir(n, "nota")
            # a nota errada pode ser o começo de uma nova tentativa (no fácil, sempre pode)
            return [ev] + (self._conferir(n, todas, i_nota) if self.relativo or bate(n, notas[0]["midi"]) else [])
        k = len(self._onsets)  # notas já aceitas; esta é a de índice k
        if self.exigir_ritmo and k >= 2:
            # o intervalo que acabou de fechar precisa respeitar a relação com cada um dos anteriores
            ioi = np.diff(self._onsets)
            tocado = n.inicio - self._onsets[-1]
            e_novo = notas[k - 1]["beats"]
            ok_ioi = all(relacao_ok(tocado, t, e_novo, notas[i]["beats"]) for i, t in enumerate(ioi))
            # ou pela duração do som das notas (quem pausa para trocar os dedos marca o ritmo assim)
            ok_dur = False
            if todas is not None and len(self._aceitas) == k:
                durs = [todas[j].duracao for j in self._aceitas]
                ok_dur = all(relacao_ok(durs[-1], d, e_novo, notas[i]["beats"]) for i, d in enumerate(durs[:-1]))
            if not (ok_ioi or ok_dur):
                escala = ioi.sum() / sum(a["beats"] for a in notas[: k - 1])  # s/batida, só para a mensagem
                return [self._divergir(n, "ritmo", esperado_s=round(e_novo * escala, 2), tocado_s=round(float(tocado), 2))]
        if self.relativo:  # o tom é refeito a cada nota aceita: a média dos desvios
            self._desvios.append(desvio_relativo(n, notas[self._idx]["midi"], self._desloc))
            self._desloc = sum(self._desvios) / len(self._desvios)
        self._onsets.append(n.inicio)
        self._aceitas.append(i_nota)
        self._pulos = 0
        self._idx += 1
        if self._idx == len(notas):
            self.aprendidas.add(self.alvo["id"])
            self._reiniciar()
            self._continuacao = True
            return [Evento("completa", n.inicio, {"id": self.alvo["id"], "nome": self.alvo["nome"]})]
        return [Evento("progresso", n.inicio, {"tocadas": self._idx, "total": len(notas)})]
