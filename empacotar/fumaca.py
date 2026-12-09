"""Teste de fumaça do serviço empacotado: sobe o executável, simula uma canção e espera o reconhecimento.

    python empacotar/fumaca.py <executável do serviço>

Usa uma canção de teste (não precisa do repertório) e portas 9200/9201, sem som.
"""

import json
import socket
import subprocess
import sys
import tempfile
import time
from pathlib import Path

CANCAO = {"id": "teste", "nome": "Teste", "reconhecer_primeiras": 4,
          "notes": [{"midi": m, "beats": b} for m, b in [(74, 1), (77, 1), (79, 2), (77, 1), (74, 1)]]}


def main(exe):
    rep = Path(tempfile.mkdtemp()) / "repertorio"
    rep.mkdir()
    (rep / "teste.json").write_text(json.dumps(CANCAO))
    ouvinte = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    ouvinte.bind(("127.0.0.1", 9200))
    ouvinte.settimeout(0.5)
    envio = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    enviar = lambda **m: envio.sendto(json.dumps(m).encode(), ("127.0.0.1", 9201))
    srv = subprocess.Popen([exe, "--repertorio", str(rep), "--eventos", "9200", "--comandos", "9201", "--mudo"])
    try:
        inicio = time.time()
        fim, ok = time.time() + 240, False  # a 1ª abertura no Windows pode ser lenta (antivírus)
        enviar(cmd="estado")
        while time.time() < fim and not ok:
            try:
                m = json.loads(ouvinte.recv(65535))
            except socket.timeout:
                enviar(cmd="estado")
                continue
            if m["tipo"] == "estado" and not m["ouvindo"]:
                enviar(cmd="simular", id="teste")
            print(f"{time.time() - inicio:6.1f}s", m["tipo"], m.get("id", ""), flush=True)
            ok = m["tipo"] == "reconhecida" and m["id"] == "teste"
        enviar(cmd="sair")
        srv.wait(15)
    finally:
        if srv.poll() is None:
            srv.kill()
    log = Path(exe).resolve().parent / "servidor.log"
    if log.exists():
        print("--- servidor.log ---\n" + log.read_text(encoding="utf-8", errors="replace"))
    print("OK: canção reconhecida pelo serviço empacotado" if ok else "FALHOU")
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main(sys.argv[1]))
