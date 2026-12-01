"""Ortak ayarlar: config.json'u okur, proje klasörü yollarını verir."""

from __future__ import annotations

import json
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
CONFIG_FILE = ROOT / "config.json"
INDEX_DIR = ROOT / "index"

CHUNKS_FILE = INDEX_DIR / "chunks.json"            # chunk.py üretir
CHUNKS_INDEX = INDEX_DIR / "chunks.faiss"          # embed.py üretir (vektörler)
CHUNKS_META = INDEX_DIR / "chunks_meta.json"       # embed.py üretir (vektör i → chunks[i])

QA_FILE = ROOT / "data" / "qa.xlsx"                # elle hazırlanan soru-cevap seti
QA_INDEX = INDEX_DIR / "qa.faiss"                  # qa_index.py üretir (yalnızca soruların vektörleri)
QA_META = INDEX_DIR / "qa_meta.json"               # qa_index.py üretir (vektör i → items[i])


class ConfigError(Exception):
    pass


class Config:
    def __init__(self, data: dict):
        self.data = data

    def get(self, dotted: str, default=...):
        """'embedding.model' gibi noktalı yolla değer okur."""
        node = self.data
        for key in dotted.split("."):
            if not isinstance(node, dict) or key not in node:
                if default is ...:
                    raise ConfigError(f"config.json içinde '{dotted}' yok.")
                return default
            node = node[key]
        return node


def load_config() -> Config:
    if not CONFIG_FILE.exists():
        raise ConfigError(f"Bulunamadı: {CONFIG_FILE}")
    try:
        return Config(json.loads(CONFIG_FILE.read_text(encoding="utf-8")))
    except json.JSONDecodeError as e:
        raise ConfigError(f"config.json okunamadı: {e}") from e


def load_env(path: Path = ROOT / ".env") -> None:
    """.env'deki KEY=VALUE satırlarını ortam değişkenlerine yükler (zaten tanımlı olanları ezmez).
    Anahtarlar kodda değil .env'de durur; .env git'e girmez."""
    import os

    if not path.exists():
        return
    for line in path.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, value = line.split("=", 1)
        os.environ.setdefault(key.strip(), value.strip().strip('"').strip("'"))


def rel(path: Path) -> str:
    """Çıktılarda kısa yol göstermek için."""
    try:
        return str(path.relative_to(ROOT))
    except ValueError:
        return str(path)
