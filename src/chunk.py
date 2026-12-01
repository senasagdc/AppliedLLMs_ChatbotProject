"""PDF → temizlik → yapı (Bölüm > Madde > fıkra > bent) → chunk'lar → index/chunks.json

Kullanım:
    python src/chunk.py            # token sayımı embedding modelinin tokenizer'ıyla
    python src/chunk.py --approx   # tokenizer yoksa yaklaşık sayım (yalnızca deneme; embed.py kabul etmez)

İlkeler
  - Chunk birimi MADDE'dir. Bir chunk iki maddeyi asla karıştırmaz.
  - Her chunk, bulunduğu yerin başlık yoluyla başlar:
        "İKİNCİ BÖLÜM – Eğitim-Öğretime İlişkin Esaslar > MADDE 7 – Yatay ve dikey geçiş …"
    Böylece kendi başına okunduğunda da hangi maddeye ait olduğu anlaşılır (embedding kalitesi artar).
  - Madde maxTokens'ı aşarsa önce fıkra (1), (2)… sınırlarından, fıkra da sığmazsa bent a), b)…
    sınırlarından, o da sığmazsa cümle ve kelime sınırlarından bölünür.
  - Bölünmüş bir fıkranın devam parçası, fıkranın giriş cümlesiyle başlar
    ("(2) Öğrencilerin bu şekilde dersten çekilmelerinde aşağıdaki kurallar uygulanır:") — bent tek
    başına bağlamsız kalmasın diye. Giriş contextMaxTokens'tan uzunsa yalnızca "(2) …" yazılır.
  - Ardışık parçalar arasında overlap token kadar örtüşme vardır (yalnızca bölünen maddelerde).
  - Boyut, embedding modelinin kendi tokenizer'ıyla ölçülür: model 512 tokenden sonrasını sessizce keser
    ve Türkçede karakter sayısı token sayısını tutmaz.

Temizlik
  - Satır sonları birleştirilir; yeni satır yalnızca fıkra "(n)" ve bent "a)" başlarında başlar.
  - "(Değişik:RG-1/3/2020-31055)", "(Ek cümle:RG-…)", "(Mülga:RG-…)" gibi değişiklik notları metinden
    çıkarılır, chunk metadata'sına (amendments) yazılır. Mülga bentler atlanır.
  - İki satırlık tablolar (not tablosu) "A = 4,00; A- = 3,67; …" biçimine çevrilir.
  - Art arda iki kez yazılmış aynı cümle teke indirilir (resmî metinde 19. maddede böyle bir tekrar var).
  - Belge sonundaki dipnotlar atlanır; Resmî Gazete yayım/değişiklik tablosu tek bir bilgi chunk'ı olur.
"""

from __future__ import annotations

import argparse
import json
import re
import statistics
import sys
from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Callable

from config import CHUNKS_FILE, INDEX_DIR, ROOT, ConfigError, load_config, rel

SCHEMA_VERSION = 1
Counter = Callable[[str], int]

LOWER = "a-zçğıöşü"
UPPER = "A-ZÇĞİÖŞÜ"
CHAPTER_RE = re.compile(rf"^([{UPPER}]+)\s+BÖLÜM$")
ARTICLE_RE = re.compile(r"^(?:MADDE|Madde)\s+(\d+)\s*[–-]\s*(.*)$")   # Ana Yönetmelik "Madde 5 -" yazıyor
PARA_RE = re.compile(r"^\((\d{1,2})\)\s")
ITEM_RE = re.compile(rf"^([{LOWER}])\)\s?")
FOOTNOTE_LINE_RE = re.compile(r"^_{5,}$")
# Ana Yönetmelik'te dipnot çizgisi yok; belge sonu doğrudan Resmî Gazete tablosuyla başlıyor
GAZETTE_TABLE_RE = re.compile(r"^Yönetmeliğin Yayımlandığı Resm")
# (Değişik:RG-1/3/2020-31055)  (Ek cümle:RG-…)  (Değişik ibare:RG-…)  (Mülga:RG-…)  ardından olası dipnot "(1)"
# Ana Yönetmelik biçimi: (Değişik: RG 21.08.2002-24853 RG)
AMEND_RE = re.compile(rf"\((Değişik|Ek|Mülga)(?:\s+([{LOWER}]+))?:\s*RG-?\s*"
                      rf"(\d{{1,2}}[/.]\d{{1,2}}[/.]\d{{4}}-\d+)(?:\s*RG)?\)(?:\(\d\))?")
AMEND_OPEN_RE = re.compile(r"\((?:Değişik|Ek|Mülga)[^)]*$")       # satır sonunda kapanmamış not
SENTENCE_SPLIT_RE = re.compile(r"(?<=[.;:])\s+")
NUMBER_CELL_RE = re.compile(r"^\d+,\d+$")
GAZETTE_RE = re.compile(r"(\d{1,2}[/.]\d{1,2}[/.]\d{4})\s+(\d{5})")


# ---------------------------------------------------------------- token sayımı

def make_token_counter(model: str) -> Counter:
    """Embedding modelinin kendi tokenizer'ıyla token sayısı (özel tokenlar ve 'passage: ' öneki hariç)."""
    from tokenizers import Tokenizer
    try:
        tok = Tokenizer.from_pretrained(model)
    except Exception as e:
        raise ConfigError(f"Tokenizer indirilemedi ({model}): {e}") from e
    tok.no_truncation()
    return lambda text: len(tok.encode(text, add_special_tokens=False).ids)


def approx_token_counter(text: str) -> int:
    """Yalnızca deneme: Türkçe mevzuat metninde XLM-R tokenizer'ı ~3.3 karakter/token civarı verir."""
    return int(len(text) / 3.0) + 1  # bilerek kötümser (fazla sayar)


# ---------------------------------------------------------------- 1) PDF → satırlar

@dataclass
class Line:
    text: str
    page: int


def read_pdf_lines(path, pages: list[int] | None = None) -> list[Line]:
    """pages: [ilk, son] (1'den başlar, ikisi dahil). Ana Yönetmelik'te yalnızca Türkçe kısım (s. 1-8) alınır."""
    import pdfplumber

    lines = []
    with pdfplumber.open(path) as pdf:
        first, last = pages or (1, len(pdf.pages))
        for no, page in enumerate(pdf.pages, start=1):
            if not first <= no <= last:
                continue
            for raw in (page.extract_text() or "").split("\n"):
                text = re.sub(r"\s+", " ", raw).strip()
                if text:
                    lines.append(Line(text, no))
    if not lines:
        raise ConfigError(f"PDF'ten metin çıkmadı (taranmış görüntü olabilir): {path}")
    return lines


def join_text(a: str, b: str) -> str:
    """PDF satır sonunu birleştirir. 'eğitim-' + 'öğretim' → 'eğitim-öğretim' (tire korunur)."""
    return a + b if a.endswith("-") else f"{a} {b}"


def merge_open_amendments(lines: list[Line]) -> list[Line]:
    """'(Değişik ibare:RG-' satır sonunda kalmışsa sonraki satırla birleştirir (not bölünmesin)."""
    out: list[Line] = []
    for ln in lines:
        if out and AMEND_OPEN_RE.search(out[-1].text):
            out[-1] = Line(join_text(out[-1].text, ln.text), out[-1].page)
        else:
            out.append(Line(ln.text, ln.page))
    return out


def strip_amendments(text: str) -> tuple[str, list[str]]:
    """Değişiklik notlarını çıkarır → (temiz metin, ['Değişik ibare: RG-1/3/2020-31055', …])."""
    notes = []

    def repl(m: re.Match) -> str:
        kind = m.group(1) + (f" {m.group(2)}" if m.group(2) else "")
        notes.append(f"{kind}: RG-{m.group(3)}")
        return " "

    clean = AMEND_RE.sub(repl, text)
    clean = re.sub(r"\s+", " ", clean).strip()
    clean = re.sub(r"\s+([,.;:)])", r"\1", clean)
    return clean, notes


def convert_two_row_tables(lines: list[Line]) -> list[Line]:
    """'Ders Başarı Notu A A- … NA' + 'Katsayı Karşılığı 4,00 … 0,00' → tek satır 'etiket: A = 4,00; …'."""
    out: list[Line] = []
    i = 0
    while i < len(lines):
        if i + 1 < len(lines):
            head, vals = lines[i].text.split(), lines[i + 1].text.split()
            nums = []
            for tok in reversed(vals):
                if not NUMBER_CELL_RE.match(tok):
                    break
                nums.insert(0, tok)
            k = len(nums)
            if k >= 3 and len(head) > k and len(vals) > k:
                keys, head_label = head[-k:], " ".join(head[:-k])
                val_label = " ".join(vals[:-k])
                pairs = "; ".join(f"{a} = {b}" for a, b in zip(keys, nums))
                text = f"{head_label} ve {val_label.lower()}: {pairs}."
                out.append(Line(text, lines[i].page))
                i += 2
                continue
        out.append(lines[i])
        i += 1
    return out


# ---------------------------------------------------------------- 2) yapı

@dataclass
class Block:
    """Tek fıkra girişi, tek bent ya da numarasız paragraf; PDF satırları birleştirilmiş."""
    kind: str            # "para" | "item" | "text"
    label: str | None    # "2" (fıkra) / "ç" (bent)
    text: str
    pages: set[int]


@dataclass
class Article:
    no: int
    title: str
    chapter: str
    blocks: list[Block] = field(default_factory=list)
    amendments: list[str] = field(default_factory=list)
    repealed: list[str] = field(default_factory=list)   # mülga bentler/fıkralar
    duplicates: list[str] = field(default_factory=list) # art arda tekrar eden, teke indirilen cümleler


def drop_repeated_sentences(text: str) -> tuple[str, list[str]]:
    """Art arda iki kez yazılmış aynı cümleyi teke indirir (19. maddede resmî metinde böyle bir tekrar var)."""
    out, dropped = [], []
    for sent in SENTENCE_SPLIT_RE.split(text):
        if out and sent == out[-1] and len(sent) > 20:
            dropped.append(sent)
        else:
            out.append(sent)
    return " ".join(out), dropped


def to_blocks(lines: list[Line], art: Article) -> list[Block]:
    blocks: list[Block] = []
    for ln in lines:
        text, notes = strip_amendments(ln.text)
        art.amendments.extend(notes)
        if not text:
            continue
        if m := PARA_RE.match(text):
            blocks.append(Block("para", m.group(1), text, {ln.page}))
        elif m := ITEM_RE.match(text):
            blocks.append(Block("item", m.group(1), text, {ln.page}))
        elif blocks:
            blocks[-1].text = join_text(blocks[-1].text, text)
            blocks[-1].pages.add(ln.page)
        else:
            blocks.append(Block("text", None, text, {ln.page}))
    for b in blocks:
        b.text, dropped = drop_repeated_sentences(b.text)
        art.duplicates.extend(dropped)
    # mülga bent/fıkra: notu çıkınca geriye yalnızca "ç)" ya da "(3)" kalır
    kept = []
    for b in blocks:
        if (b.kind == "item" and re.fullmatch(rf"[{LOWER}]\)", b.text)) or \
           (b.kind == "para" and re.fullmatch(r"\(\d{1,2}\)", b.text)):
            art.repealed.append(b.text)
        else:
            kept.append(b)
    return kept


def parse_structure(lines: list[Line]) -> tuple[list[Article], list[Line], list[str]]:
    """→ (maddeler, belge sonu satırları [dipnot + RG tablosu], uyarılar)"""
    warnings: list[str] = []
    cut = next((i for i, ln in enumerate(lines) if FOOTNOTE_LINE_RE.match(ln.text)), None)
    if cut is not None:
        body, tail = lines[:cut], lines[cut + 1:]
    else:
        cut = next((i for i, ln in enumerate(lines) if GAZETTE_TABLE_RE.match(ln.text)), len(lines))
        body, tail = lines[:cut], lines[cut:]

    art_idx = [i for i, ln in enumerate(body) if ARTICLE_RE.match(ln.text)]
    chap_idx = [i for i, ln in enumerate(body) if CHAPTER_RE.match(ln.text)]
    if not art_idx:
        raise ConfigError("Hiç 'MADDE n –' / 'Madde n -' satırı bulunamadı.")
    title_idx = {i - 1 for i in art_idx}   # madde başlığı her zaman MADDE satırının bir üstündedir

    # bölüm adı: "X BÖLÜM" satırından ilk madde başlığına kadar olan satırlar
    chapter_at: dict[int, str] = {}
    for c in chap_idx:
        first_title = min(t for t in title_idx if t > c)
        name = " ".join(ln.text for ln in body[c + 1:first_title])
        chapter_at[c] = f"{body[c].text} – {name}" if name else body[c].text

    articles: list[Article] = []
    chapter = ""
    bounds = sorted(set(art_idx) | set(chap_idx) | title_idx) + [len(body)]
    for i in art_idx:
        prev_chaps = [c for c in chap_idx if c < i]
        chapter = chapter_at[prev_chaps[-1]] if prev_chaps else ""
        m = ARTICLE_RE.match(body[i].text)
        title, notes = strip_amendments(body[i - 1].text)
        art = Article(int(m.group(1)), title, chapter, amendments=notes)
        end = next(b for b in bounds if b > i)
        first = Line(m.group(2), body[i].page)
        art.blocks = to_blocks([first] + body[i + 1:end], art)
        articles.append(art)

        # kontroller: başlık makul mü, fıkralar sıralı mı
        if len(title) > 120 or title.endswith((".", ",", ";")):
            warnings.append(f"MADDE {art.no}: başlık şüpheli → {title[:80]!r}")
        nums = [int(b.label) for b in art.blocks if b.kind == "para"]
        if nums and nums != list(range(1, len(nums) + 1)):
            warnings.append(f"MADDE {art.no}: fıkra numaraları sıralı değil {nums}")

    nos = [a.no for a in articles]
    if nos != list(range(1, len(nos) + 1)):
        warnings.append(f"Madde numaraları sıralı değil: {nos}")
    return articles, tail, warnings


def gazette_chunk_text(tail: list[Line], doc_title: str) -> str | None:
    """Belge sonundaki Resmî Gazete tablosundan yayım/değişiklik bilgisi metni üretir."""
    pairs = GAZETTE_RE.findall(" ".join(ln.text for ln in tail))
    if not pairs:
        return None
    (d0, n0), rest = pairs[0], pairs[1:]
    text = f"{doc_title}, {d0} tarihli ve {n0} sayılı Resmî Gazete'de yayımlanmıştır."
    if rest:
        changes = ", ".join(f"{d} tarihli ve {n} sayılı" for d, n in rest)
        text += (f" Yönetmelikte değişiklik yapan yönetmelikler şu Resmî Gazetelerde yayımlanmıştır: {changes}."
                 f" Toplam {len(rest)} değişiklik yapılmıştır; son değişiklik {rest[-1][0]} tarihlidir.")
    return text


# ---------------------------------------------------------------- 3) chunking

@dataclass
class Unit:
    """Paketlenecek en küçük parça. context: bu parça chunk'ın başına düşerse önüne eklenecek bağlam."""
    text: str
    pages: set[int]
    para: str | None
    context: str | None = None
    lead_of: str | None = None   # bu parça bir fıkranın giriş metniyse fıkra no'su


def para_groups(blocks: list[Block]) -> list[list[Block]]:
    """Fıkra girişi + ona ait bentler bir grup olur."""
    groups: list[list[Block]] = []
    for b in blocks:
        if b.kind == "item" and groups:
            groups[-1].append(b)
        else:
            groups.append([b])
    return groups


def split_long(text: str, limit: int, count: Counter) -> list[str]:
    """Sığmayan tek parçayı cümle, gerekirse kelime sınırından böler."""
    if count(text) <= limit:
        return [text]
    for sep in (SENTENCE_SPLIT_RE, re.compile(r"\s+")):
        pieces = [p for p in sep.split(text) if p]
        if len(pieces) > 1:
            out, cur = [], ""
            for p in pieces:
                cand = f"{cur} {p}".strip()
                if cur and count(cand) > limit:
                    out.append(cur)
                    cur = p
                else:
                    cur = cand
            if cur:
                out.append(cur)
            return [q for o in out for q in split_long(o, limit, count)]
    raise ConfigError(f"Bölünemeyen parça ({count(text)} token): {text[:60]}…")


def fikra_context(head: Block, para: str | None, ctx_max: int, count: Counter) -> str:
    """Bölünen fıkranın devam parçalarına eklenecek bağlam:
    giriş kısaysa tamamı, uzunsa bentleri tanıtan son cümlesi ("(2) … aşağıdaki kurallar uygulanır:")."""
    if not para:
        return "…"
    if count(head.text) <= ctx_max:
        return head.text
    last = SENTENCE_SPLIT_RE.split(head.text)[-1]
    if last != head.text and count(last) <= ctx_max:
        return f"({para}) … {last}"
    return f"({para}) …"


def article_units(art: Article, budget: int, ctx_max: int, count: Counter) -> list[Unit]:
    units: list[Unit] = []
    for group in para_groups(art.blocks):
        head = group[0]
        para = head.label if head.kind == "para" else None
        whole = "\n".join(b.text for b in group)
        pages = set().union(*(b.pages for b in group))
        if count(whole) <= budget:
            units.append(Unit(whole, pages, para))
            continue
        # fıkra sığmıyor → giriş + bentler. Bent parçalarına bentleri tanıtan giriş cümlesi bağlam olarak
        # eklenir. Girişin kendi devam parçalarına yalnızca "(n) …" eklenir: girişin son cümlesi zaten o
        # parçalarda geçiyor (bentsiz fıkrada son cümle bağlam değil, metnin kendisi).
        plain = f"({para}) …" if para else "…"
        ctx = fikra_context(head, para, ctx_max, count) if len(group) > 1 else plain
        for j, b in enumerate(group):
            b_ctx = plain if j == 0 else ctx
            pieces = split_long(b.text, budget - count(b_ctx) - 1, count)
            for k, piece in enumerate(pieces):
                is_lead = (j == 0 and k == 0)
                units.append(Unit(piece, set(b.pages), para,
                                  context=None if is_lead else b_ctx,
                                  lead_of=para if (j == 0 and len(pieces) == 1) else None))
    return units


def render(units: list[Unit]) -> str:
    """Chunk gövdesi. İlk parça bir fıkranın ortasından başlıyorsa bağlamı (fıkra girişi) öne ekler."""
    first = units[0]
    leads = {u.lead_of for u in units if u.lead_of}
    parts = []
    if first.context and first.para not in leads:
        parts.append(first.context)
    parts.extend(u.text for u in units)
    return "\n".join(parts)


def pack(units: list[Unit], header: str, max_tokens: int, overlap: int, count: Counter) -> list[list[Unit]]:
    """Parçaları sırayla max_tokens'a kadar doldurur; yeni chunk'a öncekinin sonundan ≤ overlap token taşır."""
    fits = lambda us: count(f"{header}\n{render(us)}") <= max_tokens
    chunks: list[list[Unit]] = []
    cur: list[Unit] = []
    for u in units:
        if cur and not fits(cur + [u]):
            chunks.append(cur)
            carry: list[Unit] = []
            for prev in reversed(cur):
                if count("\n".join(x.text for x in [prev] + carry)) > overlap:
                    break
                carry.insert(0, prev)
            if len(carry) == len(cur):        # örtüşme tüm chunk olmasın
                carry = carry[1:]
            cur = carry if fits(carry + [u]) else []
        cur.append(u)
        if not fits(cur):
            raise ConfigError(f"Parça sınırı aşıyor ({count(header + render(cur))} token): {u.text[:60]}…")
    if cur:
        chunks.append(cur)
    return chunks


def article_header(art: Article, doc_short: str) -> str:
    """"Ana Yönetmelik > ÜÇÜNCÜ BÖLÜM – Akademik Teşkilat > MADDE 6 – Rektör".
    Belge adı başta: iki belgede de aynı numaralı maddeler var, embedding onları ayırabilsin."""
    head = f"MADDE {art.no} – {art.title}"
    path = [doc_short, art.chapter, head] if art.chapter else [doc_short, head]
    return " > ".join(path)


def source_metadata(src: dict) -> dict:
    return {"source": src["id"], "document": src["title"], "file": src["path"]}


def chunk_articles(articles: list[Article], cfg, src: dict, count: Counter) -> list[dict]:
    max_tokens = cfg.get("chunking.maxTokens")
    overlap = cfg.get("chunking.overlap", 0)
    ctx_max = cfg.get("chunking.contextMaxTokens", 60)
    out = []
    for art in articles:
        header = article_header(art, src["short"])
        budget = max_tokens - count(header) - 2   # başlık + "\n" birleşince 1-2 token kayabilir
        if budget < 60:
            raise ConfigError(f"MADDE {art.no}: başlık yolu çok uzun, maxTokens'ı büyüt.")
        units = article_units(art, budget, ctx_max, count)
        groups = pack(units, header, max_tokens, overlap, count)
        # metin kaybı kontrolü: her parça en az bir chunk'ta olmalı ve sıra korunmalı
        first_seen = list(dict.fromkeys(id(u) for us in groups for u in us))
        if first_seen != [id(u) for u in units]:
            raise ConfigError(f"MADDE {art.no}: chunking sırasında metin kaybı/karışması oldu.")
        for part, us in enumerate(groups):
            text = f"{header}\n{render(us)}"
            paras = sorted({int(u.para) for u in us if u.para}, key=int)
            out.append({
                "id": f"{src['id']}-madde-{art.no}-{part}",
                "text": text,
                "tokens": count(text),
                "metadata": {
                    **source_metadata(src),
                    "type": "madde",
                    "article": art.no,
                    "title": art.title,
                    "chapter": art.chapter,
                    "paragraphs": paras,
                    "part": part,
                    "parts": len(groups),
                    "pages": sorted(set().union(*(u.pages for u in us))),
                    "amendments": sorted(set(art.amendments)),
                    "repealed": art.repealed,
                },
            })
    return out


# ---------------------------------------------------------------- main

def main() -> int:
    ap = argparse.ArgumentParser(description="Yönetmelik PDF'ini madde tabanlı chunk'lara böler.")
    ap.add_argument("--approx", action="store_true",
                    help="tokenizer yerine yaklaşık token sayımı (yalnızca deneme)")
    args = ap.parse_args()

    try:
        cfg = load_config()
        sources = cfg.get("sources")
        model = cfg.get("embedding.model")
        max_tokens = cfg.get("chunking.maxTokens")
        if not cfg.get("chunking.stripAmendmentNotes", True):
            raise ConfigError("stripAmendmentNotes=false henüz desteklenmiyor.")
        if len({s["id"] for s in sources}) != len(sources):
            raise ConfigError("config.json › sources: id'ler benzersiz olmalı.")
        count = approx_token_counter if args.approx else make_token_counter(model)
        tokenizer = "approx" if args.approx else model

        chunks, reports = [], []
        for src in sources:
            src_path = ROOT / src["path"]
            if not src_path.exists():
                raise ConfigError(f"Kaynak belge bulunamadı: {rel(src_path)}")
            lines = read_pdf_lines(src_path, src.get("pages"))
            lines = merge_open_amendments(lines)
            lines = convert_two_row_tables(lines)
            articles, tail, warnings = parse_structure(lines)
            doc_chunks = chunk_articles(articles, cfg, src, count)
            if gz := gazette_chunk_text(tail, src["title"]):
                text = f"{src['short']} > Yayım ve değişiklik bilgileri\n{gz}"
                doc_chunks.append({"id": f"{src['id']}-yayim-0", "text": text, "tokens": count(text),
                                   "metadata": {**source_metadata(src), "type": "yayim",
                                                "title": "Yayım ve değişiklik bilgileri",
                                                "pages": sorted({ln.page for ln in tail})}})
            chunks.extend(doc_chunks)
            reports.append((src, articles, doc_chunks, warnings))
    except (ConfigError, KeyError) as e:
        print(f"Hata: {e}", file=sys.stderr)
        return 1

    # ---- doğrulama
    errors = [f"{c['id']}: {c['tokens']} token > {max_tokens}" for c in chunks if c["tokens"] > max_tokens]
    ids = [c["id"] for c in chunks]
    if len(ids) != len(set(ids)):
        errors.append("Tekrarlanan chunk id'si var.")
    if errors:
        print("Doğrulama BAŞARISIZ, dosya yazılmadı:", file=sys.stderr)
        for e in errors[:20]:
            print(f"  - {e}", file=sys.stderr)
        return 2

    INDEX_DIR.mkdir(exist_ok=True)
    out = {
        "schemaVersion": SCHEMA_VERSION,
        "createdAt": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "sources": sources,
        "chunking": {**cfg.get("chunking"), "unit": "madde", "tokenizer": tokenizer},
        "chunks": chunks,
    }
    CHUNKS_FILE.write_text(json.dumps(out, ensure_ascii=False, indent=1), encoding="utf-8")
    write_preview(chunks, INDEX_DIR / "chunks_preview.md")

    print(f"tokenizer: {tokenizer}")
    for src, articles, doc_chunks, warnings in reports:
        toks = [c["tokens"] for c in doc_chunks]
        per_article = lambda no: sum(1 for c in doc_chunks if c["metadata"].get("article") == no)
        split = [a for a in articles if per_article(a.no) > 1]
        pages = f", sayfa {src['pages'][0]}-{src['pages'][1]}" if src.get("pages") else ""
        print(f"\n[{src['id']}] {rel(ROOT / src['path'])}{pages}")
        print(f"  {len(articles)} madde, {len({a.chapter for a in articles})} bölüm; "
              f"{sum(len(a.amendments) for a in articles)} değişiklik notu metinden çıkarılıp metadata'ya yazıldı, "
              f"{sum(len(a.repealed) for a in articles)} mülga bent atlandı, "
              f"{sum(len(a.duplicates) for a in articles)} tekrarlanan cümle teke indirildi.")
        print(f"  {len(doc_chunks)} chunk | token: en az {min(toks)}, medyan {int(statistics.median(toks))}, "
              f"en fazla {max(toks)} (sınır {max_tokens})")
        print(f"  {len(split)} madde bölündü: " + ", ".join(f"{a.no}→{per_article(a.no)}" for a in split))
        for w in warnings:
            print(f"  uyarı: {w}")
    print(f"\nToplam {len(chunks)} chunk")
    if args.approx:
        print("NOT: --approx ile üretildi; embed.py bu dosyayı kabul etmez. Gerçek tokenizer ile yeniden çalıştır.")
    print(f"→ {rel(CHUNKS_FILE)}\n→ {rel(INDEX_DIR / 'chunks_preview.md')}")
    return 0


def write_preview(chunks: list[dict], path) -> None:
    """İnsan gözüyle kontrol için tüm chunk'ları tek markdown dosyasına yazar."""
    lines = [f"# Chunk önizleme ({len(chunks)} chunk)\n"]
    for c in chunks:
        md = c["metadata"]
        info = f"{c['tokens']} token · sayfa {md.get('pages')}"
        if md.get("parts", 1) > 1:
            info += f" · parça {md['part'] + 1}/{md['parts']}"
        if md.get("amendments"):
            info += f" · {len(md['amendments'])} değişiklik notu"
        lines.append(f"## {c['id']}  \n_{info}_\n\n```\n{c['text']}\n```\n")
    path.write_text("\n".join(lines), encoding="utf-8")


if __name__ == "__main__":
    sys.exit(main())
