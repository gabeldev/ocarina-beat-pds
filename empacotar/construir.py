"""Monta o jogo pronto para rodar: executável do Godot + serviço Python empacotado (+ repertório).

    python empacotar/construir.py --godot <executável do Godot 4.7> [--saida dist] [--sem-repertorio]
    python empacotar/construir.py --so-servidor                  # só o serviço (usado no GitHub Actions)
    python empacotar/construir.py --godot <...> --sistema Windows --servidor <pasta do serviço do Windows>

Resultado: dist/OcarinaBeat-<sistema>/ e dist/OcarinaBeat-<sistema>.zip, com
    OcarinaBeat(.exe|.x86_64)   o jogo; abre o serviço sozinho
    servidor/                   serviço Python (PyInstaller) e servidor.log
    repertorio/                 as canções (JSON), se existir a pasta repertorio/ do projeto
    LEIA-ME.txt
Precisa dos modelos de exportação do Godot instalados e do PyInstaller no ambiente Python.
"""

import argparse
import platform
import shutil
import subprocess
import sys
from pathlib import Path

RAIZ = Path(__file__).resolve().parents[1]

LEIA_ME = """Ocarina Beat — jogo de flauta doce com processamento digital de sinais
Código e artigo: https://github.com/gabeldev/ocarina-beat-pds

Como jogar
1. Abra {exe}. O serviço de áudio (pasta servidor/) é aberto sozinho e fechado junto com o jogo.
2. Menu: "Aprender uma canção" ou "Tocar livre". Toque na flauta perto do microfone.
3. Opções no menu: Entrada (microfone ou demonstração sem flauta), Ritmo (livre ou obrigatório) e
   Oitava (da flauta, ou qualquer: assobio e outros instrumentos).
Teclas: ESC menu · R ouvir de novo · T afinador · S simular a canção (sem flauta)

Se a tela ficar em "Aguardando o serviço Python", veja servidor/servidor.log.
{extra}"""

EXTRA = {
    "Linux": "No Linux o serviço precisa da biblioteca PortAudio: sudo apt install libportaudio2\n",
    "Windows": "No Windows, permita o acesso ao microfone se o sistema perguntar.\n",
}


def rodar(*cmd, **kw):
    print("$", " ".join(map(str, cmd)), flush=True)
    subprocess.run([str(c) for c in cmd], check=True, **kw)


def empacotar_servidor(trabalho):
    """Serviço Python com PyInstaller (só roda no próprio sistema de destino). Devolve a pasta gerada."""
    rodar(sys.executable, "-m", "PyInstaller", "--noconfirm", "--clean", "--name", "ocarina-servidor",
          "--paths", RAIZ / "src", "--distpath", trabalho / "pyinstaller", "--workpath", trabalho / "pyi-trabalho",
          "--specpath", trabalho, "--noconsole", "--exclude-module", "matplotlib", "--exclude-module", "pytest",
          "--exclude-module", "tkinter", "--exclude-module", "mido", RAIZ / "empacotar" / "servidor_main.py")
    return trabalho / "pyinstaller" / "ocarina-servidor"


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--godot", help="executável do Godot 4.7 (editor)")
    ap.add_argument("--saida", type=Path, default=RAIZ / "dist")
    ap.add_argument("--sem-repertorio", action="store_true", help="não inclui a pasta repertorio/")
    ap.add_argument("--sistema", choices=["Linux", "Windows"], default={"Windows": "Windows"}.get(platform.system(), "Linux"))
    ap.add_argument("--servidor", type=Path, help="pasta do serviço já empacotado (ex.: o do Windows, vindo do Actions)")
    ap.add_argument("--so-servidor", action="store_true", help="só empacota o serviço, em build/pyinstaller/")
    args = ap.parse_args(argv)
    trabalho = RAIZ / "build"
    if args.so_servidor:
        print(empacotar_servidor(trabalho))
        return
    if not args.godot:
        ap.error("--godot é obrigatório para montar o jogo")

    sistema = args.sistema
    exe = "OcarinaBeat.exe" if sistema == "Windows" else "OcarinaBeat.x86_64"
    destino = args.saida / f"OcarinaBeat-{sistema}"
    shutil.rmtree(destino, ignore_errors=True)
    destino.mkdir(parents=True)

    # 1. serviço Python -> destino/servidor/ (pasta, não arquivo único: abre mais rápido)
    servidor = args.servidor or empacotar_servidor(trabalho)
    shutil.copytree(servidor, destino / "servidor")

    # 2. jogo Godot (o .pck vai embutido no executável)
    rodar(args.godot, "--headless", "--path", RAIZ / "jogo", "--export-release", sistema, destino / exe)

    # 3. repertório e instruções
    rep = RAIZ / "repertorio"
    if rep.exists() and not args.sem_repertorio:
        destino.joinpath("repertorio").mkdir()
        for j in sorted(rep.glob("*.json")):
            shutil.copy2(j, destino / "repertorio" / j.name)
    (destino / "LEIA-ME.txt").write_text(LEIA_ME.format(exe=exe, extra=EXTRA[sistema]), encoding="utf-8")

    zip_ = shutil.make_archive(str(destino), "zip", destino.parent, destino.name)
    print(f"\npronto: {destino}\n        {zip_}")


if __name__ == "__main__":
    main()
