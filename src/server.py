"""Web arayüzü sunucusu (FastAPI): web/index.html'i sunar, /api/chat ile Bot'u çağırır.

Kullanım:
    python src/server.py                  # http://127.0.0.1:8000  (yalnızca bu bilgisayar)
    python src/server.py --host 0.0.0.0   # aynı Wi-Fi'deki arkadaşlar: http://<bu bilgisayarın IP'si>:8000
Uzaktaki arkadaşlar için geçici bağlantı (ayrı terminalde, cloudflared kuruluysa):
    cloudflared tunnel --url http://localhost:8000

Sunucu durumsuz: konuşma geçmişi tarayıcıda tutulur, her istekte son turlar gönderilir. Model bir kez yüklenir,
istekler sırayla işlenir (tek Bot). Kötüye kullanıma karşı IP başına istek sınırı ve mesaj uzunluğu sınırı var.
"""

from __future__ import annotations

import argparse
import sys
import threading
import time
from collections import defaultdict, deque

import uvicorn
from fastapi import FastAPI, Request
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

from bot import Bot
from config import ROOT, ConfigError, load_config

WEB = ROOT / "web"
ASSETS = ROOT / "assets"
MAX_MESSAGE = 1000          # karakter
MAX_TURN_TEXT = 3000        # geçmişteki her soru/cevap için karakter
RATE_LIMIT = (30, 600)      # IP başına 10 dakikada 30 istek

LIMIT_MSG = {
    "tr": "Kısa sürede çok fazla soru gönderildi. Lütfen birkaç dakika sonra tekrar deneyin.",
    "en": "Too many questions in a short time. Please try again in a few minutes.",
}


class ChatRequest(BaseModel):
    message: str = Field(..., max_length=MAX_MESSAGE)
    history: list[list[str]] = Field(default_factory=list)   # [[soru, cevap], …] (son turlar)
    lang: str = "tr"


def create_app(bot: Bot) -> FastAPI:
    app = FastAPI(title="BAU Yönetmelik Asistanı", docs_url=None, redoc_url=None)
    lock = threading.Lock()
    hits: dict[str, deque] = defaultdict(deque)
    short = {s["title"]: s.get("short", s["title"]) for s in load_config().get("sources")}

    def allowed(ip: str) -> bool:
        n, window = RATE_LIMIT
        q, now = hits[ip], time.time()
        while q and now - q[0] > window:
            q.popleft()
        if len(q) >= n:
            return False
        q.append(now)
        return True

    def split_source(s: str) -> dict:
        """ "Bahçeşehir Üniversitesi Ana Yönetmeliği, Madde 6" → {document, short, articles} """
        doc, _, where = s.partition(", ")
        return {"document": doc, "short": short.get(doc, doc), "where": where}

    @app.get("/")
    def index():
        return FileResponse(WEB / "index.html")

    @app.get("/api/health")
    def health():
        return {"ok": True}

    @app.post("/api/chat")
    def chat(req: ChatRequest, request: Request):
        lang = req.lang if req.lang in ("tr", "en") else "tr"
        ip = request.headers.get("cf-connecting-ip") or (request.client.host if request.client else "?")
        if not allowed(ip):
            return JSONResponse({"answer": LIMIT_MSG[lang], "route": "hata", "sources": []}, status_code=429)
        message = req.message.strip()
        if not message:
            return JSONResponse({"error": "boş mesaj"}, status_code=400)
        history = [(str(t[0])[:MAX_TURN_TEXT], str(t[1])[:MAX_TURN_TEXT])
                   for t in req.history[-bot.max_turns:] if len(t) == 2]
        with lock:   # tek Bot nesnesi: geçmiş isteğe özel yüklenir, istekler sırayla
            bot.history = history
            r = bot.ask(message, lang)
        return {"answer": r.answer, "route": r.route, "found": r.found, "off_topic": r.off_topic, "small_talk": r.small_talk,
                "sources": [split_source(s) for s in r.sources]}

    ASSETS.mkdir(exist_ok=True)   # logo git'e girmiyor; klasör yoksa sayfa logosuz açılır
    app.mount("/assets", StaticFiles(directory=ASSETS), name="assets")
    return app


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--host", default="127.0.0.1", help="0.0.0.0 → aynı ağdaki cihazlar da erişir")
    ap.add_argument("--port", type=int, default=8000)
    args = ap.parse_args()
    try:
        bot = Bot()
    except ConfigError as e:
        print(f"Hata: {e}", file=sys.stderr)
        return 1
    print(f"→ http://{'localhost' if args.host in ('127.0.0.1', '0.0.0.0') else args.host}:{args.port}")
    uvicorn.run(create_app(bot), host=args.host, port=args.port, log_level="warning")
    return 0


if __name__ == "__main__":
    sys.exit(main())
