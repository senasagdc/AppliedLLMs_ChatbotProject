"""LLM hakem (LLM-as-judge): uçtan uca testteki cevapların İÇERİĞİ doğru mu?

llm_test.py yalnızca "kaynakta beklenen madde geçiyor mu" diye bakar (kaba). Bu betik qa ve rag sorularındaki
her cevabı, ilgili maddenin tam metni (+ qa sorularında qa.xlsx'teki doğrulanmış cevap) ile karşılaştırır ve
dogru / kismen / yanlis der. Hakemin kendisi de yanılabilir: elle kontrol edilen örnekle uyumu ölçülür.

Kullanım:
    python tests/judge_test.py                          # son llm_*.jsonl sonucunu değerlendir
    python tests/judge_test.py eval/results/llm_….jsonl
    python tests/judge_test.py --manual 20              # elle kontrol tablosu: eval/manual_check.xlsx
    python tests/judge_test.py --agreement              # doldurulan tablo ↔ hakem uyumu

Hazır cevaplar (qa.xlsx'ten birebir, doğru gruba eşleşmiş) hakeme gönderilmez, "dogru" sayılır.
Hakem modeli: config.json › judge.model (yoksa llm.model). Prompt: prompts/judge.md.
"""

from __future__ import annotations

import argparse
import json
import random
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "src"))
sys.path.insert(0, str(ROOT / "tests"))

from config import ConfigError, load_config  # noqa: E402
from llm import LLMClient, LLMError, cite_sources  # noqa: E402
from llm_test import EVAL_FILE, expected_articles  # noqa: E402
from qa_index import QARetriever  # noqa: E402

RESULTS = ROOT / "eval" / "results"
MANUAL = ROOT / "eval" / "manual_check.xlsx"
VERDICTS = ("dogru", "kismen", "yanlis")


def latest_result() -> Path:
    files = sorted(RESULTS.glob("llm_*.jsonl"))
    if not files:
        raise SystemExit("eval/results/ içinde llm_*.jsonl yok; önce tests/llm_test.py")
    return files[-1]


def load_jsonl(p: Path) -> list[dict]:
    return [json.loads(l) for l in p.read_text(encoding="utf-8").splitlines() if l.strip()]


def article_text(chunks: list[dict], wanted: set[tuple[str, str]]) -> str:
    """Beklenen maddelerin tüm parçaları, belge adı + madde başlığıyla."""
    out, seen = [], set()
    for c in chunks:
        md = c["metadata"]
        key = (md["source"], str(md.get("article") or md.get("type")))
        if key in wanted and c["id"] not in seen:
            seen.add(c["id"])
            out.append(f"[{cite_sources([c])[0]} – {md.get('title', '')}]\n{c['text'].split(chr(10), 1)[-1]}")
    return "\n\n".join(out)


def judge(llm: LLMClient, system: str, question: str, answer: str, reference: str, example: str | None) -> dict:
    user = (f"SORU:\n{question}\n\nYÖNETMELİK METNİ (referans):\n{reference}\n\n"
            + (f"DOĞRULANMIŞ ÖRNEK CEVAP:\n{example}\n\n" if example else "")
            + f"CHATBOT CEVABI (değerlendirilecek):\n{answer}")
    resp, _ = llm._call([{"role": "system", "content": system}, {"role": "user", "content": user}])
    raw = resp.choices[0].message.content or ""
    try:
        data = json.loads(raw)
    except json.JSONDecodeError:
        return {"verdict": "?", "reason": f"hakem JSON döndürmedi: {raw[:120]}"}
    v = str(data.get("verdict", "?")).strip().lower()
    return {"verdict": v if v in VERDICTS else "?", "reason": str(data.get("reason", ""))}


def run(result_file: Path) -> int:
    cfg = load_config()
    qa = QARetriever(cfg)
    from search import ChunkRetriever
    chunks = ChunkRetriever(cfg, model=qa.model).chunks
    qa_items = {}
    for x in qa.items:
        qa_items.setdefault(x["id"], x)
    gold = {it["question"]: it for it in load_jsonl(EVAL_FILE)}
    llm = LLMClient(cfg)
    llm.model = cfg.get("judge.model", None) or llm.model
    system = (ROOT / "prompts" / "judge.md").read_text(encoding="utf-8")

    rows = [r for r in load_jsonl(result_file) if r["expect"] in ("qa", "rag")]
    print(f"{result_file.relative_to(ROOT)} | {len(rows)} qa+rag cevabı | hakem: {llm.model}\n")
    out = []
    for r in rows:
        it = gold[r["question"]]
        rec = {"question": r["question"], "expect": r["expect"], "route": r["route"], "answer": r["answer"],
               "sources": r["sources"], "auto_ok": r["ok"]}
        if r["route"] == "hazır":
            rec.update(verdict="dogru" if r["ok"] else "yanlis", reason="hazır cevap (qa.xlsx), hakeme gönderilmedi")
        else:
            reference = article_text(chunks, expected_articles(it, qa_items))
            example = qa_items[it["qa_id"]]["cevap"] if it["expect"] == "qa" else None
            try:
                rec.update(judge(llm, system, r["question"], r["answer"], reference, example))
            except LLMError as e:
                print(f"Hata: {e}", file=sys.stderr)
                break
            rec.update(reference=reference, example=example)
        out.append(rec)
        mark = {"dogru": "✓", "kismen": "~", "yanlis": "✗"}.get(rec["verdict"], "?")
        print(f"{mark} [{r['expect']:<3}] {'oto ✓' if r['ok'] else 'oto ✗'}  {r['question'][:70]}")
        if rec["verdict"] != "dogru":
            print(f"      cevap: {r['answer'][:200]}\n      hakem: {rec['reason']}")

    print("\nÖzet (hakem):")
    for cat in ("qa", "rag", None):
        sel = [x for x in out if cat is None or x["expect"] == cat]
        counts = {v: sum(x["verdict"] == v for x in sel) for v in VERDICTS}
        name = cat or "toplam"
        print(f"  {name:<7} doğru {counts['dogru']:>2} · kısmen {counts['kismen']:>2} · yanlış {counts['yanlis']:>2}"
              f"  / {len(sel)}   (otomatik test: {sum(x['auto_ok'] for x in sel)}/{len(sel)})")
    disagree = [x for x in out if x["auto_ok"] and x["verdict"] != "dogru"]
    print(f"\n  Otomatik testin doğru sayıp hakemin doğru saymadığı: {len(disagree)}")
    path = RESULTS / f"judge_{result_file.stem.removeprefix('llm_')}.jsonl"
    path.write_text("".join(json.dumps(x, ensure_ascii=False) + "\n" for x in out), encoding="utf-8")
    print(f"\n→ {path.relative_to(ROOT)}")
    return 0


def latest_judge() -> Path:
    files = sorted(RESULTS.glob("judge_*.jsonl"))
    if not files:
        raise SystemExit("Önce hakemi çalıştır: python tests/judge_test.py")
    return files[-1]


def manual(n: int) -> int:
    """Elle kontrol tablosu: LLM'e giden cevaplardan rastgele n tanesi, hakemin kararı GİZLİ."""
    import openpyxl
    from openpyxl.styles import Alignment, Font
    jf = latest_judge()
    rows = [x for x in load_jsonl(jf) if x["route"] == "llm"]
    random.Random(42).shuffle(rows)
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = "elle kontrol"
    ws.append(["no", "soru", "chatbot cevabı", "gösterilen kaynak", "yönetmelik metni (referans)",
               "doğrulanmış örnek cevap", "KARARIN (dogru / kismen / yanlis)", "not"])
    for i, x in enumerate(rows[:n], 1):
        ws.append([i, x["question"], x["answer"], "\n".join(x["sources"]), x.get("reference", ""),
                   x.get("example") or "", "", ""])
    for col, w in zip("ABCDEFGH", (5, 35, 60, 35, 90, 45, 18, 30)):
        ws.column_dimensions[col].width = w
    for row in ws.iter_rows(min_row=2):
        for c in row:
            c.alignment = Alignment(wrap_text=True, vertical="top")
    for c in ws[1]:
        c.font = Font(bold=True)
    ws.freeze_panes = "B2"
    wb.save(MANUAL)
    print(f"→ {MANUAL.relative_to(ROOT)} ({min(n, len(rows))} soru; kaynak: {jf.name}). "
          "G sütununu doldur, sonra: python tests/judge_test.py --agreement")
    return 0


def agreement() -> int:
    import openpyxl
    judged = {x["question"]: x for x in load_jsonl(latest_judge())}
    ws = openpyxl.load_workbook(MANUAL).active
    pairs = []
    for row in ws.iter_rows(min_row=2, values_only=True):
        q, mine = row[1], (row[6] or "").strip().lower().replace("ğ", "g").replace("ı", "i").replace("ş", "s")
        if q and mine in VERDICTS:
            pairs.append((q, mine, judged[q]["verdict"]))
    if not pairs:
        print("Tabloda doldurulmuş karar yok (G sütunu: dogru / kismen / yanlis).")
        return 1
    same = sum(m == j for _, m, j in pairs)
    print(f"Elle kontrol: {len(pairs)} cevap")
    for v in VERDICTS:
        print(f"  sen {v:<7} {sum(m == v for _, m, _ in pairs):>2}   hakem {v:<7} {sum(j == v for _, _, j in pairs):>2}")
    print(f"\n  Uyum: {same}/{len(pairs)} ({same / len(pairs):.0%})")
    for q, m, j in pairs:
        if m != j:
            print(f"  farklı: sen {m}, hakem {j} — {q}")
    return 0


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("result", nargs="?", help="eval/results/llm_*.jsonl (varsayılan: en sonuncusu)")
    ap.add_argument("--manual", type=int, metavar="N", help="elle kontrol tablosu oluştur (N soru)")
    ap.add_argument("--agreement", action="store_true", help="elle kontrol ↔ hakem uyumu")
    args = ap.parse_args()
    try:
        if args.manual:
            return manual(args.manual)
        if args.agreement:
            return agreement()
        return run(Path(args.result).resolve() if args.result else latest_result())
    except ConfigError as e:
        print(f"Hata: {e}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
