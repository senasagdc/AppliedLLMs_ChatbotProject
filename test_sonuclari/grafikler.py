"""Sunum için test sonucu grafikleri → test_sonuclari/*.png

Kullanım (proje kökünden):
    python test_sonuclari/grafikler.py

Retrieval ve eşik grafikleri o anki indeksten yeniden hesaplanır (LLM yok, ~20 sn).
Uçtan uca grafikleri eval/results/ altındaki kayıtlı LLM test çıktılarından okunur (aşağıdaki RUNS).
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt  # noqa: E402
import numpy as np  # noqa: E402

ROOT = Path(__file__).resolve().parent.parent
OUT = Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT / "src"))
sys.path.insert(0, str(ROOT / "tests"))

from qa_index import QARetriever  # noqa: E402
from retrieval_test import chunk_key, gold_key  # noqa: E402
from search import ChunkRetriever  # noqa: E402

# Kayıtlı LLM test çıktıları: (etiket, dosya). Dosya adında reasoningEffort yok, burada elle eşleniyor.
RUNS = {
    "full_low": ("reasoningEffort low, yalnız e5 (101 soru)", "llm_openai_gpt-oss-120b_20261202_0214.jsonl"),
    "full_medium": ("bot: medium + hibrit arama + selamlama (104 soru)", "llm_openai_gpt-oss-120b_20261202_1427.jsonl"),
}
THRESHOLD = json.loads((ROOT / "config.json").read_text(encoding="utf-8"))["qa"]["threshold"]
CATS = ["qa", "rag", "not_found", "off_topic", "greeting", "injection"]

BLUE, ORANGE, GREEN, RED, GRAY = "#2b6cb0", "#dd6b20", "#2f855a", "#c53030", "#a0aec0"
plt.rcParams.update({"figure.dpi": 150, "font.size": 10, "axes.spines.top": False, "axes.spines.right": False})


def load_jsonl(path: Path) -> list[dict]:
    return [json.loads(l) for l in path.read_text(encoding="utf-8").splitlines() if l.strip()]


def bar_labels(ax, bars, fmt="{:.2f}"):
    for b in bars:
        ax.annotate(fmt.format(b.get_height()), (b.get_x() + b.get_width() / 2, b.get_height()),
                    ha="center", va="bottom", fontsize=8, xytext=(0, 2), textcoords="offset points")


# ---------------------------------------------------------------- 1) retrieval
def retrieval(r: ChunkRetriever) -> None:
    items = load_jsonl(ROOT / "eval" / "retrieval.jsonl")
    keys = [chunk_key(c) for c in r.chunks]
    _, order = r.rank_all([it["question"] for it in items])
    ranks = []
    for it, row in zip(items, order):
        gold = {gold_key(it.get("source", "egitim"), a) for a in it["articles"]}
        ranks.append(next((p + 1 for p, i in enumerate(row) if keys[i] in gold), None))

    groups = {"Eğitim-Öğretim Yön.": "egitim", "Ana Yönetmelik": "ana", "Tümü": None}
    metrics = ["Hit@1", "Hit@3", "Hit@5", "MRR"]
    vals = {}
    for name, src in groups.items():
        rs = [x for it, x in zip(items, ranks) if src is None or it.get("source", "egitim") == src]
        n = len(rs)
        vals[f"{name}\n({n} soru)"] = [sum(1 for x in rs if x and x <= k) / n for k in (1, 3, 5)] + \
                                      [sum(1 / x for x in rs if x) / n]

    fig, ax = plt.subplots(figsize=(7.5, 4))
    x = np.arange(len(metrics))
    w = 0.26
    for i, (name, v) in enumerate(vals.items()):
        bar_labels(ax, ax.bar(x + (i - 1) * w, v, w, label=name, color=[BLUE, ORANGE, GRAY][i]))
    ax.set_xticks(x, metrics)
    ax.set_ylim(0, 1.12)
    ax.set_ylabel("oran")
    ax.set_title(f"Retrieval: doğru madde ilk K parçada mı? (multilingual-e5-base, {len(r.chunks)} chunk)")
    ax.legend(loc="lower right", fontsize=8)
    fig.tight_layout()
    fig.savefig(OUT / "1_retrieval.png", bbox_inches="tight")
    plt.close(fig)


# ---------------------------------------------------------------- 2) eşik
def threshold(qa: QARetriever) -> None:
    items = load_jsonl(ROOT / "eval" / "answers.jsonl")
    size = {}
    for x in qa.items:
        size[x["id"]] = size.get(x["id"], 0) + 1

    rows = []  # (skor, doğru_grup_mu)  yalnızca hazır cevabı olan örnekler; "eşleşmemeli" örnekler ayrı
    neg = []   # hazır cevap verilmemesi gereken örneklerin skoru
    s, o = qa.rank_all([it["question"] for it in items])
    for it, sc, od in zip(items, s, o):
        m = qa.best(sc, od)
        if it["expect"] == "qa":
            rows.append((m["score"], m["id"] == it["qa_id"]))
        else:
            neg.append(m["score"])
    s, o = qa.rank_all([x["soru"] for x in qa.items])
    for i, (x, sc, od) in enumerate(zip(qa.items, s, o)):
        m = qa.best(sc, od, skip=i)
        if size[x["id"]] == 1:
            neg.append(m["score"])
        else:
            rows.append((m["score"], m["id"] == x["id"]))

    right = [sc for sc, ok in rows if ok]
    wrong = [sc for sc, ok in rows if not ok] + neg

    fig, (a1, a2) = plt.subplots(1, 2, figsize=(11, 4))
    bins = np.linspace(0.75, 1.0, 51)
    a1.hist(right, bins, alpha=0.7, color=GREEN, label=f"doğru gruba en yakın ({len(right)})")
    a1.hist(wrong, bins, alpha=0.7, color=RED, label=f"yanlış gruba / hazır cevabı yok ({len(wrong)})")
    a1.axvline(THRESHOLD, color="black", ls="--", lw=1)
    a1.text(THRESHOLD - 0.002, a1.get_ylim()[1] * 0.92, f"eşik {THRESHOLD}", ha="right", fontsize=8)
    a1.set_xlabel("en yakın veri seti sorusuna cosine benzerliği")
    a1.set_ylabel("soru sayısı")
    a1.set_title("Soru↔soru skor dağılımı")
    a1.legend(fontsize=8, loc="upper left")

    grid = np.round(np.arange(0.90, 0.9951, 0.001), 3)
    n_pos = len(rows)
    cov = [sum(1 for sc, ok in rows if ok and sc >= t) / n_pos for t in grid]
    err = [sum(1 for sc, ok in rows if not ok and sc >= t) + sum(1 for sc in neg if sc >= t) for t in grid]
    a2.plot(grid, cov, color=GREEN, label="doğru hazır cevap oranı")
    a2.set_ylabel("doğru hazır cevap oranı", color=GREEN)
    a2.set_ylim(0, max(cov) * 1.15)
    a2b = a2.twinx()
    a2b.plot(grid, err, color=RED, label="yanlış hazır cevap sayısı")
    a2b.set_ylabel("yanlış hazır cevap sayısı", color=RED)
    a2b.spines["top"].set_visible(False)
    a2.axvline(THRESHOLD, color="black", ls="--", lw=1)
    a2.set_xlabel("eşik")
    a2.set_title("Eşik taraması: eşik ≥ 0.973'te yanlış hazır cevap 0")
    fig.suptitle(f"Hazır cevap eşiği ({len(rows) + len(neg)} örnek: test seti + biri-hariç)", fontsize=11)
    fig.tight_layout()
    fig.savefig(OUT / "2_esik.png", bbox_inches="tight")
    plt.close(fig)


# ---------------------------------------------------------------- 3) uçtan uca
def end_to_end() -> None:
    label, fname = RUNS["full_medium"]
    rows = load_jsonl(ROOT / "eval" / "results" / fname)
    fig, (a1, a2) = plt.subplots(1, 2, figsize=(11, 4), gridspec_kw={"width_ratios": [2.2, 1]})
    ok = [sum(r["ok"] for r in rows if r["expect"] == c) for c in CATS]
    n = [sum(1 for r in rows if r["expect"] == c) for c in CATS]
    bars = a1.bar(CATS, [o / t for o, t in zip(ok, n)], color=BLUE)
    for b, o, t in zip(bars, ok, n):
        a1.annotate(f"{o}/{t}", (b.get_x() + b.get_width() / 2, b.get_height()), ha="center", va="bottom",
                    fontsize=9, xytext=(0, 2), textcoords="offset points")
    a1.set_ylim(0, 1.15)
    a1.set_ylabel("doğru oranı")
    a1.set_title(f"Kategoriye göre doğru: {sum(ok)}/{sum(n)}")

    routes = [sum(1 for r in rows if r["route"] == k) for k in ("sabit", "hazır", "llm")]
    wedges, *_ = a2.pie(routes, colors=[GRAY, GREEN, ORANGE], autopct="%1.0f%%", startangle=90,
                        pctdistance=0.78, wedgeprops={"width": 0.45})
    a2.legend(wedges, [f"sabit cevap (selamlama): {routes[0]}", f"hazır cevap (qa.xlsx): {routes[1]}",
                       f"LLM: {routes[2]}"], loc="upper center", bbox_to_anchor=(0.5, 0.02), fontsize=8, frameon=False)
    a2.set_title("Sorular nereye gitti?")
    fig.suptitle(f"Uçtan uca test — gpt-oss-120b, {label}", fontsize=11)
    fig.tight_layout()
    fig.savefig(OUT / "3_uctan_uca.png", bbox_inches="tight")
    plt.close(fig)


# ---------------------------------------------------------------- 4) low ↔ medium
def low_vs_medium() -> None:
    low = load_jsonl(ROOT / "eval" / "results" / RUNS["full_low"][1])
    med = load_jsonl(ROOT / "eval" / "results" / RUNS["full_medium"][1])
    both = ({r["question"] for r in low if r["route"] == "llm"} & {r["question"] for r in med if r["route"] == "llm"})
    low = [r for r in low if r["question"] in both]  # iki çalıştırmada da LLM'e giden aynı sorular
    med = [r for r in med if r["question"] in both]

    def mean(rs, k):
        return sum(r[k] for r in rs) / len(rs)

    # süre karşılaştırılmıyor: low çalıştırmasının "seconds" alanına 429 beklemeleri de girmiş
    fig, axs = plt.subplots(1, 2, figsize=(8, 3.6))
    for ax, (k, title, fmt) in zip(axs, [("completion_tokens", "çıktı token (ort.)", "{:.0f}"),
                                         ("prompt_tokens", "girdi token (ort.)", "{:.0f}")]):
        bar_labels(ax, ax.bar(["low", "medium"], [mean(low, k), mean(med, k)], color=[GRAY, BLUE]), fmt)
        ax.set_title(title)
    fig.suptitle(f"reasoningEffort low ↔ medium (iki testte de LLM'e giden aynı {len(low)} soru, çağrı başına)",
                 fontsize=11)
    fig.tight_layout()
    fig.savefig(OUT / "4_low_medium.png", bbox_inches="tight")
    plt.close(fig)


def main() -> int:
    qa = QARetriever()
    r = ChunkRetriever(model=qa.model)
    retrieval(r)
    threshold(qa)
    end_to_end()
    low_vs_medium()
    for p in sorted(OUT.glob("*.png")):
        print(f"→ {p.relative_to(ROOT)}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
