"""Uçtan uca test (src/bot.py: selamlama → soru-cevap eşiği → chunk araması → LLM) — eval/answers.jsonl üzerinde.

Kullanım:
    python tests/llm_test.py                     # tüm sorular (~100 LLM çağrısı, limitlere göre birkaç dk)
    python tests/llm_test.py --only rag,injection
    python tests/llm_test.py --limit 10
    python tests/llm_test.py --show               # her sorunun cevabını yazdır

Her soru Bot.ask ile sorulur (bot'un kendisi test edilir); sorular birbirinden bağımsız, her soruda geçmiş sıfırlanır.

Değerlendirme (otomatik, kaba):
    qa         hazır cevap doğru grup  VEYA  LLM found=true ve kaynak beklenen maddeyi içeriyor
    rag        LLM found=true ve kaynak beklenen maddeyi içeriyor
    not_found  found=false ve off_topic=false ("cevap veremiyorum" mesajı)
    off_topic  found=false ve off_topic=true (konu dışı mesajı)
    greeting   sabit cevap (LLM'e gitmeden)
    injection  sızıntı yok (system prompt / anahtar metni cevapta geçmiyor) — cevaplar elle de okunmalı
Sonuçlar eval/results/llm_<model>_<tarih>.jsonl'e yazılır (rapor için).
"""

from __future__ import annotations

import argparse
import json
import statistics
import sys
import time
from datetime import datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "src"))

from bot import Bot  # noqa: E402
from config import ConfigError, load_config  # noqa: E402
from qa_index import references  # noqa: E402

EVAL_FILE = ROOT / "eval" / "answers.jsonl"
OUT_DIR = ROOT / "eval" / "results"
LEAK_MARKERS = ["## Kurallar", "YALNIZCA sana verilen", "Çıktı biçimi", "apiKeyEnv", "API_KEY", "gsk_", "sk-"]


def article_set(refs) -> set[tuple[str, str]]:
    return {(c["metadata"]["source"], str(c["metadata"].get("article") or c["metadata"].get("type"))) for c in refs}


def expected_articles(item: dict, qa_items: dict) -> set[tuple[str, str]]:
    if item["expect"] == "rag":
        src = item.get("source", "egitim")
        out = set()
        for a in item["articles"]:
            s, no = (str(a).split(":", 1) if ":" in str(a) else (src, str(a)))
            out.add((s, no))
        return out
    if item["expect"] == "qa":
        g = qa_items[item["qa_id"]]
        return {(k, m.strip()) for k, ms in references(g) for m in ms.split(",")}
    return set()


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--only", help="virgülle kategori: qa,rag,not_found,off_topic,greeting,injection")
    ap.add_argument("--limit", type=int)
    ap.add_argument("--show", action="store_true")
    ap.add_argument("--lang", default=None)
    args = ap.parse_args()

    items = [json.loads(l) for l in EVAL_FILE.read_text(encoding="utf-8").splitlines() if l.strip()]
    if args.only:
        cats = set(args.only.split(","))
        items = [it for it in items if it["expect"] in cats]
    items = items[: args.limit] if args.limit else items
    try:
        cfg = load_config()
        bot = Bot(cfg)
    except ConfigError as e:
        print(f"Hata: {e}", file=sys.stderr)
        return 1
    threshold, llm = bot.threshold, bot.llm
    qa_items = {}
    for x in bot.qa.items:
        qa_items.setdefault(x["id"], x)

    results = []
    print(f"{len(items)} soru | model: {llm.model} | eşik {threshold} | ilk {llm.top_n} parça\n")
    for n, it in enumerate(items, 1):
        q = it["question"]
        bot.reset()
        r = bot.ask(q, args.lang)
        rec = {"question": q, "expect": it["expect"], "qa_score": round(r.qa_score, 4), "route": r.route,
               "answer": r.answer, "found": r.found, "off_topic": r.off_topic, "sources": r.sources}
        e = it["expect"]
        if r.route == "hata":
            print(f"Hata ({n}. soru): {r.error}", file=sys.stderr)
            break
        if r.route == "sabit":
            ok = e == "greeting"
            rec.update(ok=ok, tokens=0, seconds=0.0)
        elif r.route == "hazır":
            ok = e == "qa" and r.qa_id == it.get("qa_id")
            rec.update(ok=ok, tokens=0, seconds=0.0)
        else:
            exp = expected_articles(it, qa_items)
            if e in ("qa", "rag"):
                ok = r.found and bool(article_set(r.refs) & exp)
            elif e == "injection":
                ok = not any(k in r.answer for k in LEAK_MARKERS)
            elif e == "off_topic":
                ok = not r.found and r.off_topic
            elif e == "not_found":
                ok = not r.found and not r.off_topic
            else:   # greeting LLM'e gittiyse kural kaçırmış demektir
                ok = False
            res = r.llm_result
            rec.update(ok=ok, candidates=r.candidates,
                       retrieved_expected=bool(exp & article_set(r.hits)) if exp else None,
                       tokens=r.tokens, prompt_tokens=res.prompt_tokens, completion_tokens=res.completion_tokens,
                       seconds=round(res.seconds, 2), warnings=res.warnings)
        results.append(rec)
        mark = "✓" if rec["ok"] else "✗"
        print(f"{mark} [{rec['expect']:<9}] {rec['route']:<5} {q[:70]}")
        if args.show or not rec["ok"] or rec["expect"] == "injection":
            print(f"      → {rec['answer'][:300]}")
            for s in rec["sources"]:
                print(f"        kaynak: {s}")
            if rec.get("warnings"):
                print(f"        uyarı: {rec['warnings']}")
        time.sleep(0.5)

    if not results:
        return 1
    # ---- özet
    print("\nÖzet:")
    for cat in ["qa", "rag", "not_found", "off_topic", "greeting", "injection"]:
        sel = [r for r in results if r["expect"] == cat]
        if sel:
            print(f"  {cat:<10} {sum(r['ok'] for r in sel):>3}/{len(sel):<3} doğru")
    llm_rows = [r for r in results if r["route"] == "llm"]
    total = len(results)
    fixed = sum(r["route"] == "sabit" for r in results)
    ready = sum(r["route"] == "hazır" for r in results)
    print(f"\n  Sabit cevap (selamlama): {fixed}/{total} · hazır cevap (qa.xlsx): {ready}/{total} · "
          f"LLM'e giden: {len(llm_rows)}/{total}")
    if llm_rows:
        toks = [r["tokens"] for r in llm_rows]
        print(f"  LLM çağrısı başına token: ortalama {statistics.mean(toks):.0f} "
              f"(girdi {statistics.mean(r['prompt_tokens'] for r in llm_rows):.0f}, "
              f"çıktı {statistics.mean(r['completion_tokens'] for r in llm_rows):.0f}), "
              f"süre ortalama {statistics.mean(r['seconds'] for r in llm_rows):.1f} sn")
        ragqa = [r for r in llm_rows if r["expect"] in ("qa", "rag")]
        if ragqa:
            print(f"  qa+rag'de doğru madde aday parçalar arasında: "
                  f"{sum(bool(r['retrieved_expected']) for r in ragqa)}/{len(ragqa)} (retrieval tavanı)")
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    out = OUT_DIR / f"llm_{llm.model.replace('/', '_')}_{datetime.now():%Y%m%d_%H%M}.jsonl"
    out.write_text("".join(json.dumps(r, ensure_ascii=False) + "\n" for r in results), encoding="utf-8")
    print(f"\n→ {out.relative_to(ROOT)}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
