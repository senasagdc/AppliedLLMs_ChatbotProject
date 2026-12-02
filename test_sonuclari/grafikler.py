"""Sunum için test sonucu grafikleri → test_sonuclari/*.png

Kullanım (proje kökünden):
    python test_sonuclari/grafikler.py

Retrieval ve eşik grafikleri o anki indeksten yeniden hesaplanır (LLM yok, ~20 sn).
Uçtan uca ve içerik grafikleri eval/results/ altındaki kayıtlı çıktılardan okunur (aşağıdaki RUNS / JUDGE).

    1_retrieval.png   yalnız e5 ↔ hibrit (BM25 + e5), Hit@K ve MRR (eval/retrieval.jsonl, 45 soru)
    2_esik.png        soru↔soru skor dağılımı + eşik taraması (hazır cevap eşiği 0.973)
    3_uctan_uca.png   kategoriye göre doğru + soruların gittiği yol (sabit / hazır / LLM)
    4_icerik.png      cevap içeriği: otomatik test ↔ LLM hakem ↔ elle kontrol
"""

from __future__ import annotations

import copy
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

from config import load_config  # noqa: E402
from qa_index import QARetriever  # noqa: E402
from retrieval_test import chunk_key, gold_key  # noqa: E402
from search import ChunkRetriever  # noqa: E402

# Kayıtlı LLM test çıktıları: (etiket, dosya). Dosya adında reasoningEffort yok, burada elle eşleniyor.
RUNS = {
    "final": ("son sistem: medium + hibrit arama + selamlama (104 soru)", "llm_openai_gpt-oss-120b_20261202_1626.jsonl"),
}
JUDGE = "judge_openai_gpt-oss-120b_20261202_1626.jsonl"   # aynı çalıştırmanın hakem sonucu
MANUAL = ROOT / "eval" / "manual_check.xlsx"                 # 20 cevaplık elle kontrol (hakem kararı gizli)
MANUAL_JUDGE = "judge_openai_gpt-oss-120b_20261202_1427.jsonl"  # elle kontrolün yapıldığı çalıştırma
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
def ranks_for(r: ChunkRetriever, items: list[dict]) -> list:
    keys = [chunk_key(c) for c in r.chunks]
    _, order = r.rank_all([it["question"] for it in items])
    out = []
    for it, row in zip(items, order):
        gold = {gold_key(it.get("source", "egitim"), a) for a in it["articles"]}
        out.append(next((p + 1 for p, i in enumerate(row) if keys[i] in gold), None))
    return out


def retrieval(model) -> None:
    items = load_jsonl(ROOT / "eval" / "retrieval.jsonl")
    cfg = load_config()
    vals = {}
    for name, on in (("yalnız e5 (anlamsal)", False), ("hibrit: BM25 + e5 (kullanılan)", True)):
        c = copy.deepcopy(cfg)
        c.data["retrieval"]["hybrid"]["enabled"] = on
        rs = ranks_for(ChunkRetriever(c, model=model), items)
        n = len(rs)
        vals[name] = [sum(1 for x in rs if x and x <= k) / n for k in (1, 3, 5)] + [sum(1 / x for x in rs if x) / n]

    metrics = ["Hit@1", "Hit@3", "Hit@5", "MRR"]
    fig, ax = plt.subplots(figsize=(7.5, 4))
    x = np.arange(len(metrics))
    w = 0.36
    for i, (name, v) in enumerate(vals.items()):
        bar_labels(ax, ax.bar(x + (i - 0.5) * w, v, w, label=name, color=[GRAY, BLUE][i]))
    ax.set_xticks(x, metrics)
    ax.set_ylim(0, 1.12)
    ax.set_ylabel("oran")
    ax.set_title(f"Retrieval: doğru madde ilk K parçada mı? ({len(items)} soru, 146 chunk)")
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
    label, fname = RUNS["final"]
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


# ---------------------------------------------------------------- 4) içerik değerlendirmesi
def content() -> None:
    import openpyxl
    judged = load_jsonl(ROOT / "eval" / "results" / JUDGE)
    n = len(judged)
    auto_ok = sum(x["auto_ok"] for x in judged)
    j = [sum(x["verdict"] == v for x in judged) for v in ("dogru", "kismen", "yanlis")]

    earlier = {x["question"]: x["verdict"] for x in load_jsonl(ROOT / "eval" / "results" / MANUAL_JUDGE)}
    human, agree = [], 0
    for row in openpyxl.load_workbook(MANUAL).active.iter_rows(min_row=2, values_only=True):
        v = (row[6] or "").strip().lower().replace("ğ", "g").replace("ı", "i").replace("ş", "s")
        if v in ("dogru", "kismen", "yanlis"):
            human.append(v)
            agree += earlier.get(row[1]) == v
    h = [human.count(v) for v in ("dogru", "kismen", "yanlis")]

    labels = [f"Otomatik test\n(kaynakta doğru madde var mı)", f"LLM hakem\n(içerik, {n} cevap)",
              f"Elle kontrol\n({len(human)} cevap, önceki test)"]
    data = [[auto_ok, 0, n - auto_ok], j, h]
    fig, ax = plt.subplots(figsize=(9, 3.4))
    for i, (row, tot) in enumerate(zip(data, [n, n, len(human)])):
        left = 0
        for k, (val, col, name) in enumerate(zip(row, [GREEN, ORANGE, RED], ["doğru", "kısmen", "yanlış"])):
            frac = val / tot
            ax.barh(i, frac, left=left, color=col, label=name if i == 1 else None, height=0.55)
            if val:
                ax.text(left + frac / 2, i, str(val), ha="center", va="center", color="white", fontsize=9, fontweight="bold")
            left += frac
    ax.set_yticks(range(3), labels)
    ax.invert_yaxis()
    ax.set_xlim(0, 1)
    ax.set_xlabel("oran")
    ax.legend(loc="upper center", fontsize=8, ncol=3, bbox_to_anchor=(0.5, -0.22), frameon=False)
    ax.set_title(f"Cevap içeriği (qa + rag)  ·  hakem ↔ elle kontrol uyumu: {agree}/{len(human)} "
                 f"({agree / max(len(human), 1):.0%})", loc="left", fontsize=10)
    fig.tight_layout()
    fig.savefig(OUT / "4_icerik.png", bbox_inches="tight")
    plt.close(fig)


def main() -> int:
    qa = QARetriever()
    retrieval(qa.model)
    threshold(qa)
    end_to_end()
    content()
    for p in sorted(OUT.glob("*.png")):
        print(f"→ {p.relative_to(ROOT)}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
