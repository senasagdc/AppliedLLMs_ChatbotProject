"""Embedding katmanı: config.json › embedding.backend ile seçilir.

  "sentence-transformers"  (varsayılan) klasik yol: model + torch, sentence-transformers ile.
  "hf-api" Hugging Face Inference API. Model HF sunucusunda çalışır, diske bir şey inmez.
            .env dosyasında HF_TOKEN gerekir (https://huggingface.co/settings/tokens, ücretsiz, "Read" yetkisi yeter).
  "onnx"    e5-large'ın int8 (quantized) ONNX sürümü, onnxruntime ile yerelde. ~560 MB bir kez iner,
            sonra internetsiz çalışır. Kalite fp32 modele çok yakındır.

İki backend de aynı arayüzü verir:
    emb = load_embedder(cfg)
    vecs = emb.encode(["passage: …", …])     # (n, 1024) float32, L2-normalize
    emb.count_tokens("…", special=True)      # e5 tokenizer'ıyla token sayısı

Not: backend'lerin vektörleri birebir aynı değildir (int8 ve fp32). Bu yüzden indeks hangi backend'le
kurulduysa sorular da onunla embed edilmelidir; search.py bunu kontrol eder.
"""

from __future__ import annotations

import os
import time

import numpy as np

from config import ROOT, ConfigError

MAX_SEQ_LENGTH = 512


def load_env() -> None:
    """Proje kökündeki .env dosyasını (KEY=value satırları) ortam değişkenlerine yükler."""
    env = ROOT / ".env"
    if not env.exists():
        return
    for line in env.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if line and not line.startswith("#") and "=" in line:
            key, value = line.split("=", 1)
            os.environ.setdefault(key.strip(), value.strip().strip('"').strip("'"))


def load_tokenizer(model: str):
    """Yalnızca tokenizer.json (~17 MB) indirilir; transformers/torch gerekmez."""
    try:
        from tokenizers import Tokenizer
    except ImportError as e:
        raise ConfigError("tokenizers kurulu değil: pip install -r requirements.txt") from e
    try:
        return Tokenizer.from_pretrained(model)
    except Exception as e:
        raise ConfigError(f"Tokenizer indirilemedi ({model}): {e}") from e


def make_token_counter(model: str):
    """chunk.py için: özel tokenlar ve 'passage: ' öneki hariç token sayısı."""
    tok = load_tokenizer(model)
    tok.no_truncation()
    return lambda text: len(tok.encode(text, add_special_tokens=False).ids)


def l2_normalize(x: np.ndarray) -> np.ndarray:
    x = np.asarray(x, dtype=np.float32)
    norms = np.linalg.norm(x, axis=1, keepdims=True)
    return x / np.clip(norms, 1e-12, None)


class Embedder:
    backend = "?"
    model_name = "?"
    max_seq_length = MAX_SEQ_LENGTH

    def __init__(self, model_name: str):
        self.model_name = model_name
        self.tokenizer = load_tokenizer(model_name)
        self.tokenizer.no_truncation()

    def count_tokens(self, text: str, special: bool = True) -> int:
        return len(self.tokenizer.encode(text, add_special_tokens=special).ids)

    def encode(self, texts: list[str], batch_size: int = 16, progress: bool = False) -> np.ndarray:
        raise NotImplementedError


class HFApiEmbedder(Embedder):
    backend = "hf-api"

    def __init__(self, model_name: str, provider: str = "hf-inference"):
        super().__init__(model_name)
        load_env()
        token = os.environ.get("HF_TOKEN", "")
        if "xxxx" in token:
            raise ConfigError(".env dosyasında hâlâ örnek değer var (HF_TOKEN=hf_xxxx…). "
                              "Gerçek token'ı yapıştırıp dosyayı kaydet (⌘S).")
        if not token:
            raise ConfigError("HF_TOKEN yok. Proje köküne .env dosyası aç ve içine HF_TOKEN=hf_... yaz "
                              "(https://huggingface.co/settings/tokens). Ya da config.json › embedding.backend = \"onnx\".")
        try:
            from huggingface_hub import InferenceClient
        except ImportError as e:
            raise ConfigError("huggingface_hub kurulu değil: pip install -r requirements.txt") from e
        self.client = InferenceClient(provider=provider, api_key=token)

    def _one(self, text: str, retries: int = 4) -> np.ndarray:
        for attempt in range(retries):
            try:
                out = self.client.feature_extraction(text, model=self.model_name, truncate=True)
                break
            except Exception as e:  # model ısınıyor (503) / hız sınırı (429) → bekle, tekrar dene
                msg = str(e)
                if "402" in msg:
                    raise ConfigError("HF API ücretsiz kullanıma kapalı ya da kota doldu (402). "
                                      "config.json › embedding.backend = \"sentence-transformers\" veya \"onnx\" yap.") from e
                if "401" in msg or "403" in msg:
                    raise ConfigError("HF token'ı reddedildi (401/403). .env'deki HF_TOKEN'ı kontrol et: "
                                      "token tam kopyalanmış mı, 'Read' ya da 'Make calls to Inference Providers' "
                                      "izni var mı? (https://huggingface.co/settings/tokens)") from e
                if attempt == retries - 1 or not any(c in msg for c in ("503", "429", "loading", "timed out")):
                    raise ConfigError(f"HF API hatası ({self.model_name}): {msg[:300]}\n"
                                      "Model API'de sunulmuyorsa config.json › embedding.backend = \"onnx\" yap.") from e
                time.sleep(5 * (attempt + 1))
        arr = np.asarray(out, dtype=np.float32)
        while arr.ndim > 2:          # (1, token, dim) → (token, dim)
            arr = arr[0]
        if arr.ndim == 2:
            # (1, dim) havuzlanmış cümle vektörü ya da (token, dim) → e5'in kendi yöntemi: ortalama (mean pooling)
            arr = arr[0] if arr.shape[0] == 1 else arr.mean(axis=0)
        return arr

    def encode(self, texts, batch_size=16, progress=False):
        vecs = []
        for i, t in enumerate(texts, 1):
            vecs.append(self._one(t))
            if progress and (i % 10 == 0 or i == len(texts)):
                print(f"  {i}/{len(texts)}", end="\r", flush=True)
        if progress:
            print()
        return l2_normalize(np.vstack(vecs))


class OnnxEmbedder(Embedder):
    backend = "onnx"

    def __init__(self, model_name: str, repo: str, file: str):
        super().__init__(model_name)
        try:
            import onnxruntime as ort
            from huggingface_hub import hf_hub_download
        except ImportError as e:
            raise ConfigError("onnxruntime / huggingface_hub kurulu değil: pip install -r requirements.txt") from e
        print(f"ONNX modeli: {repo}/{file} (ilk seferde ~560 MB iner, sonra önbellekten)")
        try:
            path = hf_hub_download(repo, file)
        except Exception as e:
            raise ConfigError(f"ONNX modeli indirilemedi ({repo}/{file}): {e}") from e
        self.session = ort.InferenceSession(path, providers=["CPUExecutionProvider"])
        self.input_names = {i.name for i in self.session.get_inputs()}
        self.tokenizer.enable_truncation(MAX_SEQ_LENGTH)

    def encode(self, texts, batch_size=16, progress=False):
        out = []
        for start in range(0, len(texts), batch_size):
            batch = texts[start:start + batch_size]
            encs = self.tokenizer.encode_batch(batch, add_special_tokens=True)
            width = max(len(e.ids) for e in encs)
            ids = np.full((len(encs), width), self.tokenizer.token_to_id("<pad>") or 1, dtype=np.int64)
            mask = np.zeros((len(encs), width), dtype=np.int64)
            for r, e in enumerate(encs):
                ids[r, :len(e.ids)] = e.ids
                mask[r, :len(e.ids)] = 1
            feeds = {"input_ids": ids, "attention_mask": mask}
            if "token_type_ids" in self.input_names:
                feeds["token_type_ids"] = np.zeros_like(ids)
            hidden = self.session.run(None, {k: v for k, v in feeds.items() if k in self.input_names})[0]
            # e5 mean pooling: dolgu (padding) tokenları hariç ortalama
            m = mask[..., None].astype(np.float32)
            out.append((hidden * m).sum(axis=1) / np.clip(m.sum(axis=1), 1e-9, None))
            if progress:
                print(f"  {min(start + batch_size, len(texts))}/{len(texts)}", end="\r", flush=True)
        if progress:
            print()
        return l2_normalize(np.vstack(out))


class SentenceTransformersEmbedder(Embedder):
    """Klasik yol: sentence-transformers + torch, model çalışılan makinede.
    e5-base için ~1.1 GB model + torch iner; sonra internetsiz çalışır."""
    backend = "sentence-transformers"

    def __init__(self, model_name: str):
        super().__init__(model_name)
        try:
            from sentence_transformers import SentenceTransformer
        except ImportError as e:
            raise ConfigError("sentence-transformers kurulu değil: pip install sentence-transformers") from e
        print(f"Model yükleniyor: {model_name} (ilk seferde indirilir, sonra önbellekten)")
        self.model = SentenceTransformer(model_name)
        self.max_seq_length = self.model.max_seq_length

    def encode(self, texts, batch_size=16, progress=False):
        vecs = self.model.encode(texts, batch_size=batch_size, normalize_embeddings=True,
                                 convert_to_numpy=True, show_progress_bar=progress)
        return l2_normalize(vecs)


def load_embedder(cfg) -> Embedder:
    backend = cfg.get("embedding.backend", "sentence-transformers")
    model = cfg.get("embedding.model")
    if backend == "sentence-transformers":
        return SentenceTransformersEmbedder(model)
    if backend == "hf-api":
        return HFApiEmbedder(model, cfg.get("embedding.hfProvider", "hf-inference"))
    if backend == "onnx":
        return OnnxEmbedder(model, cfg.get("embedding.onnxRepo"), cfg.get("embedding.onnxFile"))
    raise ConfigError(f"embedding.backend {backend!r} bilinmiyor. "
                      "Seçenekler: \"sentence-transformers\", \"hf-api\", \"onnx\".")
