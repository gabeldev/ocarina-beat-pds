"""E08 — latência de ponta a ponta: do som da nota até o retorno na tela.

Uso:  PYTHONPATH=src .venv/bin/python experimentos/e08_latencia.py [--sinteticos]

O áudio gravado é processado bloco a bloco como ao vivo, e cada etapa é medida separadamente:
- captura: latência de entrada informada pelo driver (metadado `latencia_s` do gravador);
- bloco: tempo para juntar um bloco de 512 amostras (10,7 ms a 48 kHz);
- algoritmo: do ataque estimado da nota até ela aparecer em `Processador.notas` (janela de análise +
  confirmação do segmentador); e do ataque da k-ésima nota até o evento "reconhecida";
- processamento: tempo de CPU por bloco (precisa ficar abaixo de 10,7 ms para rodar em tempo real);
- ponte UDP: envio de um evento JSON pelo loopback até o recebimento (medido aqui, N = 2000);
- quadro do Godot: até 16,7 ms a 60 FPS (estimado, não medido).

Limitação: o "ataque" é o estimado pelo segmentador (início do 1º quadro com tom), não uma
marcação manual do som; a latência real percebida é um pouco maior que a do algoritmo.

Saídas: e08_latencia.csv e e08_latencia.png.
"""

import json
import socket
import sys
import threading
import time

import numpy as np

import comum as C


def _medir(args):
    s, rep = args
    ex = C.processar(s.x, s.fs, rep)
    esp = C.esperadas(rep, s.alvo)
    al = C.alinhar(ex.notas, esp)
    notas = [ex.aparicoes[i] - ex.notas[i].inicio for i, _, ok in al.pares if ok]
    return {"sessao": s.id, "nota_s": notas, "reconhecimento_s": C.latencia_reconhecimento(ex, rep, s.alvo),
            "ms_bloco": ex.ms_bloco, "captura_s": (s.meta or {}).get("latencia_s")}


def latencia_udp(n=2000):
    rx = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    rx.bind(("127.0.0.1", 0))
    porta = rx.getsockname()[1]
    tx = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    chegadas = []

    def receber():
        for _ in range(n):
            dados, _ = rx.recvfrom(65535)
            chegadas.append(time.perf_counter() - json.loads(dados)["t_envio"])

    th = threading.Thread(target=receber)
    th.start()
    for i in range(n):
        msg = {"tipo": "nota", "t": i * 0.01, "midi": 81, "nome": "A5", "cents": -12.3, "t_envio": time.perf_counter()}
        tx.sendto(json.dumps(msg).encode(), ("127.0.0.1", porta))
        time.sleep(0.0005)
    th.join(5)
    rx.close()
    tx.close()
    return np.array(chegadas) * 1000


def main(argv=None):
    rep, sess, _ = C.carregar(argv, __doc__)
    can = [s for s in sess if s.tipo == "cancao" and C.esperadas(rep, s.alvo)]
    if not can:
        print("Sem gravações de canção.")
        return
    res = C.mapear(_medir, [(s, rep) for s in can], processos=1)  # 1 processo: tempo de CPU sem disputa
    nota_ms = np.array([x for r in res for x in r["nota_s"]]) * 1000
    rec_ms = np.array([r["reconhecimento_s"] for r in res if r["reconhecimento_s"] is not None]) * 1000
    bloco_ms = np.array([x for r in res for x in r["ms_bloco"]])
    captura = [r["captura_s"] for r in res if r["captura_s"] is not None]
    captura_ms = float(np.median(captura) * 1000) if captura else None
    udp = latencia_udp()
    periodo = C.BLOCO / 48000 * 1000

    def etapa(nome, v, obs=""):
        v = np.atleast_1d(np.asarray(v, dtype=float)) if v is not None else None
        if v is None or not v.size:
            return {"etapa": nome, "n": 0, "mediana_ms": None, "p95_ms": None, "max_ms": None, "obs": obs}
        return {"etapa": nome, "n": int(v.size), "mediana_ms": float(np.median(v)), "p95_ms": float(np.percentile(v, 95)),
                "max_ms": float(v.max()), "obs": obs}

    linhas = [
        etapa("captura (driver)", captura_ms, "latência de entrada do dispositivo"),
        etapa("bloco de 512 amostras", periodo, "fixo"),
        etapa("algoritmo: ataque → nota na tela", nota_ms, "janela + confirmação"),
        etapa("algoritmo: k-ésima nota → reconhecida", rec_ms, "modo livre"),
        etapa("processamento por bloco (CPU)", bloco_ms, f"tempo real se < {periodo:.1f} ms"),
        etapa("ponte UDP (loopback)", udp, "JSON até o Godot"),
        etapa("quadro do Godot", 1000 / 60, "estimado, 60 FPS"),
    ]
    C.tabela(linhas, titulo="Latência por etapa")

    soma = lambda chave, alg: sum(x for x in [captura_ms or 0, periodo, alg, np.percentile(bloco_ms, 95) if chave == "p95_ms" else np.median(bloco_ms),
                                              np.percentile(udp, 95) if chave == "p95_ms" else np.median(udp), 1000 / 60])
    total = []
    for nome, v in (("nota aparece na tela", nota_ms), ("canção reconhecida", rec_ms)):
        if v.size:
            total.append({"evento": nome, "mediana_ms": soma("mediana_ms", float(np.median(v))),
                          "p95_ms": soma("p95_ms", float(np.percentile(v, 95)))})
    C.tabela(total, titulo="Total estimado do som ao retorno visível (meta: P95 ≤ 200 ms)")
    print(f"Fator de tempo real: {np.median(bloco_ms) / periodo:.2f} (mediana), {np.percentile(bloco_ms, 99) / periodo:.2f} (P99)\n")
    C.salvar_csv("e08_latencia.csv", linhas + [{"etapa": f"TOTAL {t['evento']}", **t} for t in total])

    with C.Figura("e08_latencia.png", 9, 3.2, ncols=2) as (fig, ax):
        ax[0].hist(nota_ms, bins=25, color="tab:blue")
        ax[0].set_xlabel("ataque → nota na tela (ms)")
        ax[0].set_ylabel("notas")
        ax[0].set_title("Latência do algoritmo por nota")
        ax[1].hist(bloco_ms, bins=40, color="tab:green")
        ax[1].axvline(periodo, color="tab:red", ls="--", lw=0.8, label="período do bloco")
        ax[1].set_xlabel("processamento por bloco (ms)")
        ax[1].set_yscale("log")
        ax[1].legend(fontsize=8)
        ax[1].set_title("Custo de CPU")


if __name__ == "__main__":
    main(sys.argv[1:])
