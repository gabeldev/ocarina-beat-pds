"""Peças comuns dos experimentos E02–E09.

- carrega as sessões gravadas (dados/brutos/, gravador.py) ou, sem gravações, sessões sintéticas;
- roda o mesmo pipeline do jogo (Processador + Jogo) sobre um áudio;
- alinha as notas detectadas com a partitura (acertos, trocas, inserções, omissões);
- salva CSV/figuras em dados/resultados/ e imprime tabelas em Markdown (prontas para o artigo).
"""

import csv
import json
import os
import re
import sys
import time
from collections import Counter
from concurrent.futures import ProcessPoolExecutor
from dataclasses import dataclass, field
from pathlib import Path

import numpy as np
from scipy.io import wavfile

RAIZ = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(RAIZ / "src"))
from ocarina_beat import audio  # noqa: E402
from ocarina_beat.jogo import Jogo  # noqa: E402
from ocarina_beat.motor import Processador  # noqa: E402
from ocarina_beat.instrumento import BANDA_FACIL  # noqa: E402
from ocarina_beat.notas import nome_nota  # noqa: E402
from ocarina_beat.reconhecedor import bate, carregar_repertorio  # noqa: E402

BRUTOS = RAIZ / "dados" / "brutos"
RESULTADOS = RAIZ / "dados" / "resultados"
FIGURAS = RESULTADOS / "figuras"
BLOCO = 512  # mesmo bloco da captura ao vivo
NEGATIVOS = ("silencio", "fala", "ruido")


# --- sessões ---------------------------------------------------------------

@dataclass
class Sessao:
    id: str
    tipo: str  # cancao | erro | nota | silencio | fala | ruido | livre | sintetico
    alvo: str | None
    fs: float
    x: np.ndarray
    executante: str = ""
    condicao: str = ""
    obs: str = ""
    meta: dict = field(default_factory=dict)

    @property
    def duracao(self):
        return len(self.x) / self.fs


def ler_wav(caminho):
    fs, x = wavfile.read(caminho)
    if x.dtype.kind in "iu":
        x = x.astype(float) / np.iinfo(x.dtype).max
    x = x.astype(float)
    return float(fs), (x[:, 0] if x.ndim > 1 else x)


def sessoes_gravadas():
    out = []
    for meta in sorted(BRUTOS.glob("*/*.json")):
        d = json.loads(meta.read_text())
        wav = meta.with_suffix(".wav")
        if not wav.exists():
            continue
        fs, x = ler_wav(wav)
        # tocada em outro tom: o reconhecimento é por altura absoluta, então não há referência válida
        tipo = "transposta" if d.get("tonalidade") else d["tipo"]
        out.append(Sessao(d["id"], tipo, d.get("alvo") or None, fs, x, d.get("executante", ""),
                          d.get("condicao", ""), d.get("obs", ""), d))
    return out


def sessoes_sinteticas(rep, seed=0):
    """Substitutas quando não há gravações: canções sintetizadas com ruído de sala, silêncio e 'fala'."""
    rng = np.random.default_rng(seed)
    fs = audio.FS
    sala = lambda n: 0.002 * rng.standard_normal(n)  # ~ -54 dBFS, como o quarto gravado
    out = []
    for c in rep:
        x = np.concatenate([np.zeros(fs), audio.cancao(c, 100) * 0.5, np.zeros(fs)])
        out.append(Sessao(f"sint_{c['id']}", "cancao", c["id"], fs, x + sala(len(x)), "sintetico", "sintético"))
    t = np.arange(fs * 10) / fs
    out.append(Sessao("sint_silencio", "silencio", None, fs, sala(len(t)), "sintetico", "sintético"))
    # "fala": tom grave modulado em sílabas, com formante perto de 600 Hz
    silabas = (np.sin(2 * np.pi * 4 * t) > 0.2).astype(float)
    voz = 0.05 * silabas * (np.sin(2 * np.pi * 140 * t) + 0.5 * np.sin(2 * np.pi * 600 * t * (1 + 0.05 * np.sin(2 * np.pi * 2 * t))))
    out.append(Sessao("sint_fala", "fala", None, fs, voz + sala(len(t)), "sintetico", "sintético"))
    return out


def carregar(argv=None, descricao=""):
    """Interpreta --sinteticos e devolve (repertório, sessões, usando_sinteticos)."""
    import argparse

    ap = argparse.ArgumentParser(description=descricao)
    ap.add_argument("--sinteticos", action="store_true", help="usa sessões sintéticas mesmo havendo gravações")
    args = ap.parse_args(argv)
    rep = carregar_repertorio(RAIZ / "repertorio")
    sess = [] if args.sinteticos else sessoes_gravadas()
    sint = not sess
    if sint:
        print("(sem gravações em dados/brutos/: usando sessões sintéticas)\n")
        sess = sessoes_sinteticas(rep)
    return rep, sess, sint


# --- pipeline --------------------------------------------------------------

@dataclass
class Execucao:
    notas: list
    eventos: list  # Evento do jogo, com t no tempo do áudio
    aparicoes: list  # instante (tempo do áudio) em que cada nota apareceu pela 1ª vez
    piso_db: float | None
    ms_por_s: float
    ms_bloco: list


def processar(x, fs, rep, modo="livre", alvo=None, bloco=BLOCO, exigir_ritmo=None, oitava_livre=False,
              dificuldade="dificil", cancao_inteira=False, **kw):
    """Roda o pipeline do jogo bloco a bloco, como ao vivo. `kw` vai para o Processador."""
    facil = dificuldade == "facil"
    if facil:
        kw.setdefault("banda", BANDA_FACIL)
    p = Processador(fs, oitava_livre=oitava_livre and not facil, faixa_larga=facil, **kw)
    jkw = {"oitava_livre": oitava_livre, "dificuldade": dificuldade, "cancao_inteira": cancao_inteira}
    if exigir_ritmo is not None:
        jkw["exigir_ritmo"] = exigir_ritmo
    j = Jogo(rep, modo, alvo, **jkw) if rep else None
    ev, aparicoes, ms_bloco = [], [], []
    t0 = time.perf_counter()
    for i in range(0, len(x), bloco):
        tb = time.perf_counter()
        p.alimentar(x[i : i + bloco])
        notas = p.notas
        while len(aparicoes) < len(notas):
            aparicoes.append(p.tempo)
        if j:
            ev += j.atualizar(notas, p.tempo)
        ms_bloco.append((time.perf_counter() - tb) * 1000)
    notas = p.finalizar()
    while len(aparicoes) < len(notas):  # nota curta que só fechou no fim do sinal
        aparicoes.append(p.tempo)
    if j:
        ev += j.atualizar(notas, p.tempo)
    custo = (time.perf_counter() - t0) * 1000 / max(len(x) / fs, 1e-9)
    return Execucao(notas, ev, aparicoes[: len(notas)], p.piso_db, custo, ms_bloco)


def mapear(func, itens, processos=None):
    """Aplica `func` em paralelo (uma sessão por processo). `func` precisa ser de nível de módulo."""
    itens = list(itens)
    if len(itens) <= 1 or os.environ.get("OCARINA_SERIAL"):
        return [func(i) for i in itens]
    with ProcessPoolExecutor(processos or min(len(itens), os.cpu_count() or 2)) as ex:
        return list(ex.map(func, itens))


def reconhecidas(execucao):
    return [e.dados["id"] for e in execucao.eventos if e.tipo == "reconhecida"]


# --- alinhamento com a partitura -------------------------------------------

@dataclass
class Alinhamento:
    pares: list  # (i_detectada, j_esperada, acertou)
    insercoes: list  # índices de notas detectadas sem correspondente (falsos eventos)
    omissoes: list  # índices esperados não tocados/detectados (antes do fim da execução)
    tocadas: int  # quantas notas esperadas a execução alcançou

    @property
    def acertos(self):
        return sum(1 for _, _, ok in self.pares if ok)

    @property
    def trocas(self):
        return sum(1 for _, _, ok in self.pares if not ok)

    def precisao(self, n_detectadas):
        return self.acertos / n_detectadas if n_detectadas else 0.0

    @property
    def revocacao(self):
        return self.acertos / self.tocadas if self.tocadas else 0.0

    def f1(self, n_detectadas):
        p, r = self.precisao(n_detectadas), self.revocacao
        return 2 * p * r / (p + r) if p + r else 0.0


def alinhar(detectadas, esperadas):
    """Alinhamento de edição entre notas detectadas e a partitura (lista de MIDI).

    Acerto = `bate` (mesma tolerância do jogo). As omissões do fim da partitura são gratuitas:
    quem parou na 6ª nota não "errou" as seguintes, só não as tocou.
    """
    n, m = len(detectadas), len(esperadas)
    C = np.zeros((n + 1, m + 1))
    C[:, 0] = np.arange(n + 1)
    C[0, :] = np.arange(m + 1)
    for i in range(1, n + 1):
        for j in range(1, m + 1):
            sub = 0 if bate(detectadas[i - 1], esperadas[j - 1]) else 1
            C[i, j] = min(C[i - 1, j - 1] + sub, C[i - 1, j] + 1, C[i, j - 1] + 1)
    # escolhe o fim que minimiza o custo (omissões depois de j_fim não contam); em empate, o mais longo
    custos = C[n, :]
    j_fim = int(max(j for j in range(m + 1) if custos[j] == custos.min()))
    pares, ins, omi = [], [], []
    i, j = n, j_fim
    while i > 0 or j > 0:
        if i > 0 and j > 0 and C[i, j] == C[i - 1, j - 1] + (0 if bate(detectadas[i - 1], esperadas[j - 1]) else 1):
            pares.append((i - 1, j - 1, bate(detectadas[i - 1], esperadas[j - 1])))
            i, j = i - 1, j - 1
        elif i > 0 and C[i, j] == C[i - 1, j] + 1:
            ins.append(i - 1)
            i -= 1
        else:
            omi.append(j - 1)
            j -= 1
    return Alinhamento(pares[::-1], sorted(ins), sorted(omi), j_fim)


def alinhar_recomeco(detectadas, base, custo_recomeco=1):
    """Alinhamento em que quem toca pode recomeçar a canção: depois de qualquer nota da partitura `base`
    a referência pode voltar ao início, pagando `custo_recomeco` (o mesmo de um erro).

    Modela o ensaio real (errou, volta do começo), que o alinhamento com a partitura repetida conta
    como trocas. Devolve um Counter com acertos, trocas, insercoes, omissoes e recomecos.
    Parar no meio da canção não conta omissão, como em `alinhar`."""
    n, L = len(detectadas), len(base)
    inf = float("inf")
    D = np.full((n + 1, L + 1), inf)
    D[0, 0] = 0.0
    volta = {}
    for i in range(n + 1):
        for j in range(1, L + 1):  # recomeço: volta ao início sem consumir nota
            if D[i, j] + custo_recomeco < D[i, 0]:
                D[i, 0] = D[i, j] + custo_recomeco
                volta[(i, 0)] = ("recomecos", i, j)
        for j in range(1, L + 1):  # omissão: avança na partitura sem consumir nota
            if D[i, j - 1] + 1 < D[i, j]:
                D[i, j] = D[i, j - 1] + 1
                volta[(i, j)] = ("omissoes", i, j - 1)
        if i == n:
            break
        for j in range(L + 1):
            if D[i, j] == inf:
                continue
            if j < L:
                ok = bate(detectadas[i], base[j])
                if D[i, j] + (0 if ok else 1) < D[i + 1, j + 1]:
                    D[i + 1, j + 1] = D[i, j] + (0 if ok else 1)
                    volta[(i + 1, j + 1)] = ("acertos" if ok else "trocas", i, j)
            if D[i, j] + 1 < D[i + 1, j]:
                D[i + 1, j] = D[i, j] + 1
                volta[(i + 1, j)] = ("insercoes", i, j)
    cont = Counter(acertos=0, trocas=0, insercoes=0, omissoes=0, recomecos=0)
    i, j = n, int(np.argmin(D[n]))
    while (i, j) in volta:
        op, i, j = volta[(i, j)]
        cont[op] += 1
    return cont


def referencia(notas, rep, cid):
    """Referência para alinhar uma gravação de canção: a partitura ou o trecho de reconhecimento,
    repetidos o bastante para cobrir a execução, o que tiver menor custo de edição.

    Cada gravação repete a canção (ou só o trecho) várias vezes e não há anotação manual do que foi
    tocado; comparar com uma única passagem contaria as repetições como inserções. Erros do executante
    continuam contando como erros. Devolve (nome, esperadas, Alinhamento)."""
    c = next(c for c in rep if c["id"] == cid)
    completa = [n["midi"] for n in c["notes"]]
    trecho = completa[: c["reconhecer_primeiras"]]
    melhor = None
    for nome, base in (("partitura", completa), ("trecho", trecho)):
        esp = base * (len(notas) // len(base) + 2)
        al = alinhar(notas, esp)
        custo = al.trocas + len(al.insercoes) + len(al.omissoes)
        if melhor is None or custo < melhor[0]:
            melhor = (custo, nome, esp, al)
    return melhor[1:]


def esperadas(rep, cid):
    c = next((c for c in rep if c["id"] == cid), None)
    return None if c is None else [n["midi"] for n in c["notes"]]


def latencia_reconhecimento(execucao, rep, cid):
    """Tempo entre o ataque da última nota necessária (a k-ésima) e o evento 'reconhecida'."""
    ev = next((e for e in execucao.eventos if e.tipo == "reconhecida" and e.dados["id"] == cid), None)
    c = next((c for c in rep if c["id"] == cid), None)
    if ev is None or c is None:
        return None
    al = alinhar(execucao.notas, [n["midi"] for n in c["notes"]])
    k = c["reconhecer_primeiras"] - 1
    i = next((i for i, j, ok in al.pares if j == k and ok), None)
    return None if i is None else ev.t - execucao.notas[i].inicio


# --- notas -----------------------------------------------------------------

_NOMES = {"C": 0, "D": 2, "E": 4, "F": 5, "G": 7, "A": 9, "B": 11}


def nome_para_midi(nome):
    m = re.fullmatch(r"([A-G])(#|b)?(-?\d)", nome.strip())
    if not m:
        return None
    k = _NOMES[m.group(1)] + {"#": 1, "b": -1, None: 0}[m.group(2)]
    return 12 * (int(m.group(3)) + 1) + k


def cents_da_nota(n, esperado):
    """Desvio (cents) da altura média da nota em relação à nota esperada (temperamento igual)."""
    return (n.midi + n.cents_medio / 100.0 - esperado) * 100.0


# --- saída -----------------------------------------------------------------

def salvar_csv(nome, linhas):
    if not linhas:
        return None
    RESULTADOS.mkdir(parents=True, exist_ok=True)
    caminho = RESULTADOS / nome
    campos = list(dict.fromkeys(k for l in linhas for k in l))
    with open(caminho, "w", newline="") as fh:
        w = csv.DictWriter(fh, fieldnames=campos)
        w.writeheader()
        w.writerows(linhas)
    print(f"CSV: {caminho.relative_to(RAIZ)}")
    return caminho


def _fmt(v):
    if v is None:
        return "–"
    if isinstance(v, float):
        return f"{v:.3g}" if abs(v) < 1000 else f"{v:.0f}"
    return str(v)


def tabela(linhas, colunas=None, titulo=None):
    """Imprime uma tabela Markdown."""
    if titulo:
        print(f"\n### {titulo}\n")
    if not linhas:
        print("(sem dados)\n")
        return
    colunas = colunas or list(linhas[0].keys())
    print("| " + " | ".join(colunas) + " |")
    print("|" + "---|" * len(colunas))
    for l in linhas:
        print("| " + " | ".join(_fmt(l.get(c)) for c in colunas) + " |")
    print()


def wilson(k, n, z=1.96):
    """Intervalo de confiança de Wilson (95%) para a proporção k/n."""
    if n == 0:
        return (float("nan"), float("nan"))
    p = k / n
    den = 1 + z * z / n
    centro = (p + z * z / (2 * n)) / den
    meia = z * np.sqrt(p * (1 - p) / n + z * z / (4 * n * n)) / den
    return (max(0.0, centro - meia), min(1.0, centro + meia))


def mediana_p95(v):
    v = [x for x in v if x is not None]
    if not v:
        return None, None
    return float(np.median(v)), float(np.percentile(v, 95))


def taxa(parte, total):
    return None if not total else parte / total


class Figura:
    """`with Figura('e02_confusao.png', 6, 5) as (fig, ax): ...` salva em dados/resultados/figuras/."""

    def __init__(self, nome, largura=6.4, altura=4.2, ncols=1, nrows=1):
        self.nome, self.tam, self.grade = nome, (largura, altura), (nrows, ncols)

    def __enter__(self):
        import matplotlib

        matplotlib.use("Agg")
        import matplotlib.pyplot as plt

        self.plt = plt
        self.fig, self.ax = plt.subplots(*self.grade, figsize=self.tam)
        return self.fig, self.ax

    def __exit__(self, tipo, *_):
        if tipo is None:
            FIGURAS.mkdir(parents=True, exist_ok=True)
            self.fig.tight_layout()
            self.fig.savefig(FIGURAS / self.nome, dpi=150)
            print(f"Figura: {(FIGURAS / self.nome).relative_to(RAIZ)}")
        self.plt.close(self.fig)
        return False


def matriz_confusao(ax, matriz, rotulos_linhas, rotulos_colunas, titulo=""):
    m = np.asarray(matriz, dtype=float)
    ax.imshow(m, cmap="Blues", aspect="auto")
    ax.set_xticks(range(len(rotulos_colunas)), rotulos_colunas, rotation=45, ha="right")
    ax.set_yticks(range(len(rotulos_linhas)), rotulos_linhas)
    lim = m.max() / 2 if m.size else 0
    for i in range(m.shape[0]):
        for j in range(m.shape[1]):
            if m[i, j]:
                ax.text(j, i, f"{m[i, j]:.0f}", ha="center", va="center", color="white" if m[i, j] > lim else "black", fontsize=8)
    ax.set_title(titulo)



# --- avaliação de uma configuração do pipeline -------------------------------

def _avaliar_sessao(args):
    s, rep, kw = args
    ex = processar(s.x, s.fs, rep, **kw)
    rec = reconhecidas(ex)
    r = {"sessao": s.id, "tipo": s.tipo, "alvo": s.alvo, "segundos": s.duracao, "notas": len(ex.notas),
         "reconhecidas": rec, "ms_por_s": ex.ms_por_s}
    esp = esperadas(rep, s.alvo) if s.tipo == "cancao" else None
    if esp:
        _, _, al = referencia(ex.notas, rep, s.alvo)
        r.update(acertos=al.acertos, tocadas=al.tocadas, trocas=al.trocas, omissoes=len(al.omissoes),
                 latencia=latencia_reconhecimento(ex, rep, s.alvo),
                 latencias_nota=[ex.aparicoes[i] - ex.notas[i].inicio for i, _, ok in al.pares if ok])
    return r


def avaliar_config(sessoes, rep, **kw):
    """Métricas agregadas de uma configuração (kw vai para o Processador) sobre todas as sessões."""
    rs = mapear(_avaliar_sessao, [(s, rep, kw) for s in sessoes])
    can = [r for r in rs if "acertos" in r]
    neg = [r for r in rs if r["tipo"] in NEGATIVOS]
    err = [r for r in rs if r["tipo"] == "erro"]
    det = sum(r["notas"] for r in can)
    ac = sum(r["acertos"] for r in can)
    toc = sum(r["tocadas"] for r in can)
    prec, rev = taxa(ac, det), taxa(ac, toc)
    min_neg = sum(r["segundos"] for r in neg) / 60
    lat_med, lat_p95 = mediana_p95([r["latencia"] for r in can if r.get("latencia") is not None])
    nota_med, nota_p95 = mediana_p95([x for r in can for x in r["latencias_nota"]])
    return {
        "reconhecimento": taxa(sum(1 for r in can if r["alvo"] in r["reconhecidas"]), len(can)),
        "reconhecida_errada": sum(1 for r in can for x in r["reconhecidas"] if x != r["alvo"]),
        "acuracia_nota": taxa(ac, ac + sum(r["trocas"] + r["omissoes"] for r in can)),
        "f1_eventos": (2 * prec * rev / (prec + rev)) if prec and rev else (None if not can else 0.0),
        "falsas_notas_min": (sum(r["notas"] for r in neg) / min_neg) if neg else None,
        "falsas_cancoes": sum(len(r["reconhecidas"]) for r in neg + err) if (neg or err) else None,
        "latencia_med_ms": None if lat_med is None else lat_med * 1000,
        "latencia_p95_ms": None if lat_p95 is None else lat_p95 * 1000,
        "lat_nota_med_ms": None if nota_med is None else nota_med * 1000,
        "lat_nota_p95_ms": None if nota_p95 is None else nota_p95 * 1000,
        "acertos": ac,
        "ms_por_s": float(np.mean([r["ms_por_s"] for r in rs])) if rs else None,
        "n_cancoes": len(can), "n_negativas": len(neg), "n_erros": len(err),
    }
