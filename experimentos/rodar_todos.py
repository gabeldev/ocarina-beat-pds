"""Roda os experimentos E01–E10 em sequência (as tabelas saem no terminal; CSVs e figuras em dados/resultados/).

Uso:  PYTHONPATH=src .venv/bin/python experimentos/rodar_todos.py [--sinteticos]
"""

import runpy
import sys
import time
from pathlib import Path

PASTA = Path(__file__).resolve().parent
sys.path.insert(0, str(PASTA))
SCRIPTS = ["e01_sinteticos", "e02_notas_reais", "e03_articulacao", "e04_metodos_f0", "e05_parametros", "e06_condicoes",
           "e07_erros", "e08_latencia", "e09_interrupcoes", "e10_filtros", "e11_oitava_livre",
           "e12_facil"]

if __name__ == "__main__":
    args = sys.argv[1:]
    for nome in SCRIPTS:
        print(f"\n{'=' * 80}\n{nome}\n{'=' * 80}")
        t0 = time.time()
        sys.argv = [str(PASTA / f"{nome}.py"), *args]
        runpy.run_path(str(PASTA / f"{nome}.py"), run_name="__main__")
        print(f"({time.time() - t0:.0f} s)")
