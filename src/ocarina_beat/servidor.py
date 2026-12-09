"""Serviço UDP: roda o jogo e conversa com a interface (Godot) em JSON, uma mensagem por datagrama.

    python -m ocarina_beat.servidor [--eventos 9000] [--comandos 9001]

Protocolo em jogo/PROTOCOLO.md. Eventos saem para 127.0.0.1:<eventos>;
comandos chegam em 127.0.0.1:<comandos>.
"""

import argparse
import json
import socket
import sys
import time
from pathlib import Path

import numpy as np

from . import audio, fontes
from .ganho import ControleGanho
from .instrumento import BANDA_FACIL, INSTRUMENTOS, PADRAO
from .jogo import Jogo, trecho
from .reconhecedor import EXIGIR_RITMO
from .motor import Processador
from .notas import nome_nota
from .reconhecedor import carregar_repertorio

INTERVALO_NIVEL_S = 0.05  # no máximo 20 eventos "nivel" por segundo
MARGEM_ECO_S = 0.3  # o microfone continua mudo um pouco depois do fim do som (eco da sala)
REABRIR_MICROFONE_S = 5.0  # microfone travado é reaberto, mas não mais que uma vez nesse intervalo


def _tocar_sem_bloquear(x, fs):
    audio.tocar(x, fs, bloquear=False)


class Servidor:
    def __init__(self, rep, instrumento=PADRAO, porta_eventos=9000, porta_comandos=9001, host="127.0.0.1",
                 sons=True, tocador=None, ganho=None):
        self.rep, self.instrumento = rep, instrumento
        self.por_id = {c["id"]: c for c in rep}
        self.destino = (host, porta_eventos)
        self.rx = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        self.rx.bind((host, porta_comandos))
        self.rx.setblocking(False)
        self.tx = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        self.porta_comandos = self.rx.getsockname()[1]
        self.modo, self.alvo = "livre", None
        self.ritmo = EXIGIR_RITMO  # exigir o ritmo proporcional (opção do menu do jogo)
        self.oitava_livre = False  # só a classe da nota importa: assobio e outros instrumentos (opção do menu)
        self.dificuldade = "dificil"  # "facil": só o desenho da melodia (intervalos), em qualquer tom
        self.jogo = self._jogo("livre")
        self.fonte = self.proc = None
        self._t_nivel = -1.0
        self.ativo = True
        self.sons = sons
        self.tocador = tocador or _tocar_sem_bloquear
        self._ao_vivo = False  # fonte é o microfone (precisa silenciar durante o som do jogo)
        self._microfone = None  # {"dispositivo": ...} enquanto o jogo usa o microfone (volta a ele depois de simular)
        self._mudo_ate = 0.0  # relógio (time.time) até quando o microfone é ignorado
        self._agenda = []  # [(instante, tipo, dados)] eventos a enviar no tempo certo
        self._ganho_fixo = ganho  # para testes; senão o controle é criado ao abrir o microfone
        self.ganho = None
        self._reaberto_em = 0.0  # última vez que o microfone travado foi reaberto
        # contadores do resumo periódico no log (diagnóstico de travamentos)
        self._conta = {"blocos": 0, "vazios": 0, "enviados": 0}
        self._resumo_em = time.time()

    # --- saída ---
    def enviar(self, tipo, **dados):
        msg = json.dumps({"tipo": tipo, **dados}, ensure_ascii=False)
        self.tx.sendto(msg.encode(), self.destino)
        self._conta["enviados"] += 1
        if tipo == "erro":
            registrar(f"erro enviado ao jogo: {dados.get('mensagem')}")

    def _resumir(self):
        """A cada minuto, uma linha no log: blocos de áudio, esperas sem bloco e eventos enviados."""
        if time.time() - self._resumo_em < RESUMO_S:
            return
        self._resumo_em = time.time()
        c = self._conta
        registrar(f"resumo: modo={self.modo} dificuldade={self.dificuldade} microfone={self._microfone is not None} "
                  f"fonte={self.fonte is not None} blocos={c['blocos']} vazios={c['vazios']} enviados={c['enviados']}")
        self._conta = {k: 0 for k in c}

    def estado(self):
        self.enviar("estado", modo=self.modo, alvo=self.alvo, instrumento=self.instrumento,
                    ouvindo=self.fonte is not None, microfone=self._microfone is not None and self.fonte is not None,
                    ganho_automatico=bool(self.ganho and self.ganho.ativo),
                    sons=self.sons, ritmo=self.ritmo, oitava_livre=self.oitava_livre, dificuldade=self.dificuldade,
                    aprendidas=sorted(self.jogo.aprendidas))

    # --- som do jogo ---
    def _tocar(self, x, tipo, marcas=()):
        """Toca `x` sem bloquear e silencia o microfone durante o som.
        `marcas`: [(segundos, dados)] que viram eventos `referencia` no tempo certo."""
        agora = time.time()
        dur = len(x) / audio.FS
        if self.sons:  # sem som, os eventos saem no mesmo ritmo (útil para testar a interface)
            self.tocador(x, audio.FS)
            self._mudo_ate = max(self._mudo_ate, agora + dur + MARGEM_ECO_S)
        self.enviar("audio_inicio", som=tipo, duracao=round(dur, 3))
        self._agenda += [(agora + t, "referencia", d) for t, d in marcas]
        self._agenda.append((agora + dur, "audio_fim", {"som": tipo}))
        self._agenda.sort(key=lambda e: e[0])

    def _tocar_cancao(self, c, tipo, bpm=100):
        """Toca a canção inteira e marca cada nota (evento `referencia`) no tempo certo."""
        inicio, marcas = 0.0, []
        for i, n in enumerate(c["notes"]):
            marcas.append((inicio, {"indice": i, "nome": nome_nota(n["midi"])}))
            inicio += n["beats"] * 60.0 / bpm
        self._tocar(audio.cancao(c, bpm), tipo, marcas)

    def _som_do_evento(self, ev):
        c = self.por_id.get(ev.dados.get("id"))
        if ev.tipo == "reconhecida" and c:
            self._tocar_cancao(c, "cancao")  # modo livre: toca a canção que foi reconhecida
        elif ev.tipo == "completa":
            self._tocar(audio.sucesso(), "sucesso")
        elif ev.tipo in ("divergencia", "incompleta"):
            self._tocar(audio.erro(), "erro")

    def _enviar_agendados(self):
        agora = time.time()
        while self._agenda and self._agenda[0][0] <= agora:
            _, tipo, dados = self._agenda.pop(0)
            self.enviar(tipo, **dados)

    # --- comandos ---
    def _jogo(self, modo, alvo=None):
        j = Jogo(self.rep, modo, alvo, exigir_ritmo=self.ritmo, oitava_livre=self.oitava_livre,
                 dificuldade=self.dificuldade, cancao_inteira=self.dificuldade == "dificil")
        if getattr(self, "jogo", None) is not None:
            j.aprendidas |= self.jogo.aprendidas  # trocar de modo ou de entrada não apaga o que foi aprendido
        return j

    def _processador(self, fs):
        facil = self.dificuldade == "facil"
        return Processador(fs, self.instrumento, oitava_livre=self.oitava_livre and not facil, faixa_larga=facil,
                           banda=BANDA_FACIL if facil else None)

    def _novo_jogo(self, modo, alvo=None):
        self.modo, self.alvo = modo, alvo
        self.jogo = self._jogo(modo, alvo)
        if self.proc:  # recomeça o histórico de notas junto com o jogo
            self.proc = self._processador(self.proc.fs)
            self._t_nivel = -1.0  # o tempo do processador novo volta a zero; sem isso o "nivel" some
        self.estado()

    def _iniciar_fonte(self, fs, blocos, ao_vivo=False):
        self._ao_vivo = ao_vivo
        self.proc = self._processador(fs)
        self.jogo = self._jogo(self.modo, self.alvo)
        self.fonte = iter(blocos)
        self._t_nivel = -1.0
        self.estado()

    def _abrir_microfone(self, dispositivo=None):
        fs, blocos, info = fontes.microfone(dispositivo, sem_bloquear=True)
        registrar(f"microfone aberto: {info.nome if hasattr(info, 'nome') else dispositivo} a {fs} Hz")
        self._microfone = {"dispositivo": dispositivo}
        self._iniciar_fonte(fs, blocos, ao_vivo=True)
        self.ganho = self._ganho_fixo or ControleGanho()

    def _fim_da_fonte(self):
        """A simulação acabou: com o microfone em uso, volta a ele (tecla S no meio do jogo)."""
        self.fonte = None
        if self._microfone is not None and not self._ao_vivo:
            try:
                self._abrir_microfone(self._microfone["dispositivo"])
                return
            except Exception as e:
                self._microfone = None
                self.enviar("erro", mensagem=f"microfone: {type(e).__name__}: {e}")
        self.estado()

    def comando(self, msg):
        cmd = msg.get("cmd")
        try:
            if cmd == "livre":
                self._novo_jogo("livre")
            elif cmd == "aprender":
                if msg.get("id") not in self.por_id:
                    return self.enviar("erro", mensagem=f"canção desconhecida: {msg.get('id')!r}")
                self._novo_jogo("aprender", msg["id"])
            elif cmd == "simular":
                c = self.por_id.get(msg.get("id"))
                if c is None:
                    return self.enviar("erro", mensagem=f"canção desconhecida: {msg.get('id')!r}")
                fs, blocos = fontes.simulada(c, msg.get("bpm", 100), msg.get("ruido", 0.0))
                self._iniciar_fonte(fs, fontes.em_tempo_real(fs, blocos))
            elif cmd == "microfone":
                self._abrir_microfone(msg.get("dispositivo"))
            elif cmd == "ouvir":
                c = self.por_id.get(msg.get("id") or self.alvo)
                if c is None:
                    return self.enviar("erro", mensagem=f"canção desconhecida: {msg.get('id')!r}")
                # o que o jogador vai tocar: a música inteira no difícil, o trecho que a identifica no fácil
                self._tocar_cancao(c if self.dificuldade == "dificil" else trecho(c), "referencia", msg.get("bpm", 100))
            elif cmd == "ritmo":
                self.ritmo = self.jogo.exigir_ritmo = bool(msg.get("ativo", True))
                self.estado()
            elif cmd == "oitava":
                self.oitava_livre = bool(msg.get("livre", True))
                self._novo_jogo(self.modo, self.alvo)  # refaz a busca da f0 e o repertório comparado
            elif cmd == "dificuldade":
                nivel = msg.get("nivel")
                if nivel not in ("facil", "dificil"):
                    return self.enviar("erro", mensagem=f"dificuldade desconhecida: {nivel!r}")
                self.dificuldade = nivel
                self._novo_jogo(self.modo, self.alvo)
            elif cmd == "sons":
                self.sons = bool(msg.get("ativo", True))
                self.estado()
            elif cmd == "parar":
                self.fonte, self._microfone = None, None
                self.estado()
            elif cmd == "estado":
                self.estado()
            elif cmd == "cancoes":
                self.enviar("cancoes", lista=[
                    {"id": c["id"], "nome": c["nome"], "notas": [nome_nota(n["midi"]) for n in c["notes"]],
                     "beats": [n["beats"] for n in c["notes"]], "reconhecer_primeiras": c["reconhecer_primeiras"]}
                    for c in self.rep])
            elif cmd == "sair":
                self.ativo = False
            else:
                self.enviar("erro", mensagem=f"comando desconhecido: {cmd!r}")
        except Exception as e:  # um comando ruim não derruba o serviço
            self.enviar("erro", mensagem=f"{type(e).__name__}: {e}")

    def _ler_comandos(self):
        while True:
            try:
                dados, _ = self.rx.recvfrom(65535)
            except BlockingIOError:
                return
            try:
                self.comando(json.loads(dados))
            except json.JSONDecodeError:
                self.enviar("erro", mensagem="JSON inválido")

    # --- laço principal ---
    def _passo(self):
        try:
            bloco = next(self.fonte)
            if bloco is None:  # microfone sem bloco novo ainda (a espera curta já aconteceu na fila)
                self._conta["vazios"] += 1
                return
            self._conta["blocos"] += 1
        except StopIteration:
            self.proc.finalizar()
            for ev in self.jogo.atualizar(self.proc.notas, self.proc.tempo):
                self.enviar(ev.tipo, t=round(ev.t, 3), **ev.dados)
            self.enviar("fim_audio")
            return self._fim_da_fonte()
        except fontes.MicrofoneParado:
            # o driver travou (acontece com o PipeWire): reabre o microfone, no máximo a cada 5 s
            if time.time() - self._reaberto_em >= REABRIR_MICROFONE_S:
                registrar("microfone parado: reabrindo")
                self._reaberto_em = time.time()
                try:
                    return self._abrir_microfone(self._microfone["dispositivo"])
                except Exception as e:
                    return self._falha_microfone(e)
            return self._falha_microfone(RuntimeError("o microfone parou de enviar áudio"))
        except Exception as e:  # microfone desconectado ou com defeito: avisa e continua atendendo comandos
            return self._falha_microfone(e)
        mudo = self._ao_vivo and time.time() < self._mudo_ate
        if mudo:
            bloco = np.zeros_like(bloco)  # o som do próprio jogo não pode virar nota
        quadros = self.proc.alimentar(bloco)
        if self._ao_vivo and not mudo and self.ganho is not None:
            tem_tom = any(q.midi is not None for q in quadros)
            mud = self.ganho.observar(bloco, tem_tom)
            if mud:
                self.enviar("ganho", **mud)
        for ev in self.jogo.atualizar(self.proc.notas, self.proc.tempo):
            self.enviar(ev.tipo, t=round(ev.t, 3), **ev.dados)
            self._som_do_evento(ev)
        if quadros and quadros[-1].t - self._t_nivel >= INTERVALO_NIVEL_S:
            self._t_nivel = quadros[-1].t
            q = quadros[-1]
            self.enviar("nivel", t=round(q.t, 3), dbfs=round(20 * float(np.log10(max(q.rms, 1e-9))), 1),
                        midi=None if q.midi is None else round(q.midi, 2),
                        nome=None if q.midi is None else nome_nota(int(round(q.midi))))

    def _falha_microfone(self, e):
        registrar(f"microfone desligado: {type(e).__name__}: {e}")
        self.fonte, self._microfone = None, None
        self.enviar("erro", mensagem=f"microfone: {type(e).__name__}: {e}")
        self.estado()

    def executar(self, max_s=None):
        fim = None if max_s is None else time.time() + max_s
        self.estado()
        while self.ativo and (fim is None or time.time() < fim):
            self._ler_comandos()
            self._enviar_agendados()
            self._resumir()
            if self.fonte is not None:
                self._passo()
            else:
                time.sleep(0.01)

    def fechar(self):
        self.rx.close()
        self.tx.close()


def _pasta_do_executavel():
    """No executável empacotado (PyInstaller), a pasta do jogo: o serviço fica em <jogo>/servidor/."""
    return Path(sys.executable).resolve().parent.parent if getattr(sys, "frozen", False) else None


RESUMO_S = 60.0


def registrar(texto):
    """Uma linha com data e hora na saída (no executável, o servidor.log)."""
    print(time.strftime("%Y-%m-%d %H:%M:%S"), texto, flush=True)


def main(argv=None):
    jogo = _pasta_do_executavel()
    if jogo is not None:  # sem terminal: a saída vai para um log ao lado do serviço
        log = Path(sys.executable).resolve().parent / "servidor.log"  # <jogo>/servidor/servidor.log
        # acrescenta (o jogo reabre o serviço quando ele trava, e o log da vez anterior explica o porquê);
        # passou de 1 MB, recomeça
        modo = "a" if log.exists() and log.stat().st_size < 1_000_000 else "w"
        sys.stdout = sys.stderr = open(log, modo, encoding="utf-8", buffering=1)
        registrar("serviço iniciado")
    padrao = (jogo or Path(__file__).resolve().parents[2]) / "repertorio"
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--eventos", type=int, default=9000)
    ap.add_argument("--comandos", type=int, default=9001)
    ap.add_argument("--repertorio", type=Path, default=padrao)
    ap.add_argument("--instrumento", choices=sorted(INSTRUMENTOS), default=PADRAO)
    ap.add_argument("--mudo", action="store_true", help="não toca sons (referência, reações, erro)")
    ap.add_argument("--oitava-livre", action="store_true", help="ignora a oitava (assobio, outros instrumentos)")
    ap.add_argument("--facil", action="store_true", help="modo fácil: só o desenho da melodia, em qualquer tom")
    args = ap.parse_args(argv)
    rep = carregar_repertorio(args.repertorio)
    if not rep:
        raise SystemExit(f"repertório vazio em {args.repertorio} (rode experimentos/gerar_repertorio.py)")
    s = Servidor(rep, args.instrumento, args.eventos, args.comandos, sons=not args.mudo)
    s.oitava_livre = args.oitava_livre
    s.dificuldade = "facil" if args.facil else "dificil"
    s.jogo = s._jogo("livre")
    print(f"Eventos -> 127.0.0.1:{args.eventos} | comandos <- 127.0.0.1:{args.comandos} (Ctrl+C para sair)")
    try:
        s.executar()
    except KeyboardInterrupt:
        pass
    finally:
        s.fechar()


if __name__ == "__main__":
    main()
