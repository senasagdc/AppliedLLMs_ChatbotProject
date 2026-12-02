"""Sohbet botu: hocanın akışının tamamı tek yerde. Arayüz (Gradio) ve testler bunu kullanır.

    soru ──► selamlama / "sen kimsin"? ──evet──► sabit cevap (LLM yok, src/smalltalk.py)
       │
       ▼
    soru-cevap FAISS ── skor ≥ eşik ──► hazır cevap + kaynak (LLM yok)
       │ skor < eşik
       ▼
    chunk araması (hibrit) ──► ilk n parça ──► LLM( parçalar + son 3 soru-cevap + soru ) ──► cevap + kaynak
                                                  (yoksa: "cevap veremiyorum" · alakasızsa: konu dışı mesajı)

Konuşma geçmişi:
  - Son `bot.historyTurns` (3) soru-cevap tutulur; toplamı `bot.historyMaxTokens`'ı geçerse en eskiler düşer.
    Token sayımı e5 tokenizer'ıyla yapılır (LLM'in tokenizer'ı değil, yaklaşık ama yeterli).
  - Geçmiş yalnızca LLM'e gider; hazır cevap yolu geçmişe bakmaz (ama hazır cevaplar da geçmişe eklenir,
    "peki ya …" diye devam edilebilsin).
  - Takip sorusu ("Peki lisansta?", "Bunun süresi ne?") tek başına aranırsa ne sorulduğu anlaşılmaz:
    kısa ya da gönderme kelimesi içeren sorularda aramaya önceki soru da eklenir.

Kullanım (terminalde sohbet):
    python src/bot.py
    python src/bot.py --lang en
Komutlar: /sıfırla (geçmişi siler), /çık
"""

from __future__ import annotations

import argparse
import sys
from dataclasses import dataclass, field

from config import ConfigError, load_config
from llm import LLMClient, LLMError
from qa_index import QARetriever, normalize, references
from search import ChunkRetriever
from smalltalk import reply as small_talk

BUSY = {
    "tr": "Şu anda cevap veremiyorum (yoğunluk veya bağlantı sorunu). Lütfen biraz sonra tekrar deneyin.",
    "en": "I cannot answer right now (service busy or connection problem). Please try again shortly.",
}
# takip sorusunu ele veren kelimeler (normalize edilmiş, küçük harf)
FOLLOW_START = {"peki", "ya", "ayrıca", "o", "bu", "şu", "onun", "bunun", "aynı", "and"}
FOLLOW_WORDS = {"bu", "bunu", "bunun", "buna", "bunda", "bundan", "bunlar", "o", "onu", "onun", "ona", "onda",
                "ondan", "onlar", "şu", "şunu", "aynı", "orada", "burada", "it", "this", "that", "they"}


@dataclass
class BotReply:
    answer: str
    route: str                          # "sabit" (selamlama) | "hazır" (qa.xlsx) | "llm" | "hata"
    sources: list[str] = field(default_factory=list)
    found: bool = True
    off_topic: bool = False             # LLM: soru yönetmeliklerle ilgisiz
    small_talk: bool = False            # LLM: kural listesinde olmayan selamlaşma/teşekkür, kısa karşılık
    refs: list[dict] = field(default_factory=list)        # LLM'in dayandığı parçalar (test için)
    hits: list[dict] = field(default_factory=list)        # LLM'e giden aday parçalar (test için)
    qa_id: str = ""                     # hazır cevabın grubu
    qa_score: float = 0.0               # en yakın veri seti sorusunun skoru
    follow_up: bool = False             # aramaya önceki soru eklendi mi
    candidates: list[str] = field(default_factory=list)   # LLM'e giden parça id'leri
    tokens: int = 0
    history_turns: int = 0              # LLM'e giden geçmiş soru-cevap sayısı
    error: str = ""
    llm_result: object = field(default=None, repr=False)  # LLMAnswer (token, süre, uyarılar; test için)


class Bot:
    def __init__(self, cfg=None):
        cfg = cfg or load_config()
        self.qa = QARetriever(cfg)
        self.chunks = ChunkRetriever(cfg, model=self.qa.model)   # model bir kez yüklenir
        self.llm = LLMClient(cfg)
        self.threshold = float(cfg.get("qa.threshold"))
        self.max_turns = int(cfg.get("bot.historyTurns", 3))
        self.max_history_tokens = int(cfg.get("bot.historyMaxTokens", 800))
        self.titles = {s["id"]: s["title"] for s in cfg.get("sources")}
        self.tokenizer = self.qa.model.tokenizer
        self.history: list[tuple[str, str]] = []

    def reset(self) -> None:
        self.history = []

    # ------------------------------------------------------------ yardımcılar
    def count_tokens(self, text: str) -> int:
        return len(self.tokenizer.encode(text, add_special_tokens=False, verbose=False))

    def history_for_llm(self) -> list[tuple[str, str]]:
        """Son max_turns soru-cevap; toplam token sınırı aşılırsa en eskiden başlayarak düşer.
        En son tur tek başına sınırı aşsa bile gönderilmez (sınır kesin)."""
        turns = self.history[-self.max_turns:]
        while turns and sum(self.count_tokens(q) + self.count_tokens(a) for q, a in turns) > self.max_history_tokens:
            turns = turns[1:]
        return turns

    def is_follow_up(self, question: str) -> bool:
        if not self.history:
            return False
        words = normalize(question).split()
        return len(words) <= 2 or (bool(words) and words[0] in FOLLOW_START) or bool(FOLLOW_WORDS & set(words))

    def qa_sources(self, m: dict) -> list[str]:
        """Hazır cevabın kaynağı: qa.xlsx › kaynak + madde → belgenin tam adı."""
        refs = references(m)
        if not refs:
            return [f"{m['kaynak']}, Madde {m['madde']}"]
        return [f"{self.titles.get(k, k)}, Madde {madde}" for k, madde in refs]

    def remember(self, question: str, answer: str) -> None:
        self.history = (self.history + [(question, answer)])[-self.max_turns:]

    # ------------------------------------------------------------ akış
    def ask(self, question: str, language: str | None = None) -> BotReply:
        question = question.strip()
        language = language or self.llm.default_language

        # 0) selamlama / teşekkür / "sen kimsin": sabit cevap, geçmişe eklenmez
        fixed = small_talk(question, language)
        if fixed:
            return BotReply(answer=fixed, route="sabit")

        # 1) hazır cevap (qa.xlsx Türkçe; İngilizce sorular LLM'e gider)
        m = self.qa.match(question)
        if language == "tr" and m["score"] >= self.threshold:
            reply = BotReply(answer=m["cevap"], route="hazır", sources=self.qa_sources(m), qa_score=m["score"],
                             qa_id=m["id"])
            self.remember(question, reply.answer)
            return reply

        # 2) arama: takip sorusunda hem soru tek başına hem önceki soruyla birlikte aranır, sonuçlar sırayla
        #    harmanlanır (soru aslında bağımsızsa kendi sonuçları kaybolmasın)
        follow = self.is_follow_up(question)
        hits = self.chunks.search(question, self.llm.top_n)
        if follow:
            joint = self.chunks.search(f"{self.history[-1][0]} {question}", self.llm.top_n)
            merged, seen = [], set()
            for pair in zip(joint, hits):
                for h in pair:
                    if h["id"] not in seen:
                        seen.add(h["id"])
                        merged.append(h)
            hits = merged[: self.llm.top_n]

        # 3) LLM: parçalar + geçmiş + soru
        history = self.history_for_llm()
        try:
            res = self.llm.ask(question, hits, history=history, language=language)
        except LLMError as e:
            # hata cevabı geçmişe eklenmez
            return BotReply(answer=BUSY[language], route="hata", found=False, qa_score=m["score"],
                            follow_up=follow, error=str(e))
        reply = BotReply(answer=res.answer, route="llm", sources=res.sources, found=res.found, off_topic=res.off_topic, small_talk=res.small_talk,
                         qa_score=m["score"], follow_up=follow, candidates=[h["id"] for h in hits],
                         refs=res.refs, hits=hits, llm_result=res,
                         tokens=res.prompt_tokens + res.completion_tokens, history_turns=len(history))
        if not res.small_talk:       # sohbet karşılıkları geçmişe girmez (sabit selamlamalar gibi)
            self.remember(question, reply.answer)
        return reply


def main() -> int:
    ap = argparse.ArgumentParser(description="BAU Yönetmelik Asistanı (terminal sohbeti).")
    ap.add_argument("--lang", choices=["tr", "en"], default=None)
    args = ap.parse_args()
    try:
        bot = Bot()
    except ConfigError as e:
        print(f"Hata: {e}", file=sys.stderr)
        return 1
    print("BAU Yönetmelik Asistanı. Komutlar: /sıfırla, /çık\n")

    def lines():
        if not sys.stdin.isatty():       # dosyadan/pipe'tan okunuyorsa (test)
            yield from sys.stdin
            return
        while True:
            try:
                yield input("Siz: ")
            except (EOFError, KeyboardInterrupt):
                return

    for line in lines():
        q = line.strip()
        if not q:
            continue
        if q in ("/çık", "/exit"):
            break
        if q in ("/sıfırla", "/reset"):
            bot.reset()
            print("(geçmiş silindi)\n")
            continue
        if not sys.stdin.isatty():
            print(f"Siz: {q}")
        r = bot.ask(q, args.lang)
        print(f"Bot: {r.answer}")
        for s in r.sources:
            print(f"     Kaynak: {s}")
        info = "sabit cevap" if r.route == "sabit" else f"{r.route} · soru-cevap skoru {r.qa_score:.3f}"
        if r.route == "llm":
            info += f" · {r.tokens} token · geçmiş {r.history_turns} tur" + (" · takip sorusu" if r.follow_up else "")
        if r.error:
            info += f" · {r.error}"
        if r.route == "llm" and not r.found:
            info += " · sohbet (LLM)" if r.small_talk else (" · konu dışı" if r.off_topic else " · yönetmelikte yok")
        print(f"     [{info}]\n")
    return 0


if __name__ == "__main__":
    sys.exit(main())
