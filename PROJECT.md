# PROJECT.md — BAU Yönetmelik Asistanı

COP4921 Applied Large Language Models (BAU, 2026-27 Güz) dönem projesi. Konu: **Bahçeşehir Üniversitesi Ön Lisans ve Lisans Eğitim-Öğretim ve Sınav Yönetmeliği** üzerine soru-cevap chatbotu.

**Repo:** https://github.com/senasagdc/AppliedLLMs_ChatbotProject · **Son teslim: 6 Aralık 2026** (kod + rapor, Teams üzerinden).

## Hocanın istekleri → durum

| # | İstek | Durum |
|---|---|---|
| 1 | Veri yapısı: konu ile ilgili bilgi cümleleri + soru-cevap ikilileri | 🔶 bilgi tarafı (chunk'lar) hazır, soru-cevap seti yapılacak |
| 2 | Soru, verideki bir soruya eşik değeri veya üzerinde benziyorsa → hazır cevap, **LLM çağrısı yok** | ⬜ |
| 3 | Benzerlik için semantic search (FAISS) | ✅ chunk indeksi kuruldu; soru-cevap indeksi yapılacak |
| 4 | Eşik altıysa → tüm veriyle kurulmuş ikinci benzerlik modeli, en yakın ilk n satır | ✅ `ChunkRetriever.search(soru, n)` hazır |
| 5 | Soru + ilk n satır ile LLM çağrısı | ⬜ |
| 6 | Takip soruları: son 2-3 soru-cevap LLM çağrısına eklenecek | ⬜ |
| 7 | Veride olmayan sorulara "sorunuza cevap veremiyorum" | ⬜ |
| 8 | Selamlama, "sen kimsin" gibi basit sorular | ⬜ |
| 9 | Arayüz | ⬜ Gradio (Colab'de paylaşılabilir bağlantı) |
| 10 | Kod + rapor | 🔶 kod sürüyor, rapor için README/PROJECT.md notları tutuluyor |

## Akış (hedef)

```
soru ──► selamlama / "sen kimsin"? ──evet──► sabit cevap
   │
   ▼
soru-cevap FAISS (sorular)  ── skor ≥ eşik ──► hazır cevap (LLM yok)
   │ skor < eşik
   ▼
chunk FAISS (yönetmelik) ──► ilk n chunk
   │
   ▼
LLM( system prompt + ilk n chunk + son 2-3 soru-cevap + soru )
   │
   ▼
cevap  (chunk'larda yoksa: "Sorunuza yönetmelikte cevap bulamadım.")
```

## Şu anki boru hattı (hazır)

`data/bau_yonetmelik.pdf → src/chunk.py → index/chunks.json → src/embed.py → index/chunks.faiss + index/chunks_meta.json → src/search.py`

- **Çalıştırma ortamı:** Google Colab (`colab.ipynb`). Bilgisayarda yer olmadığı için yerelde hiçbir şey kurulu değil.
- **Chunking:** madde tabanlı, 300 token sınırı, 50 token overlap. 43 madde, 6 bölüm → **86 chunk** (41–296 token, medyan 213). 22 madde bölündü. Ayrıntılar README'de.
- **Embedding:** `intfloat/multilingual-e5-base` (768 boyut), `passage: ` / `query: ` önekleri, sentence-transformers.
- **Vektör DB:** FAISS `IndexFlatIP` (normalize vektör → cosine), kayıttan önce doğrulama.
- **Test:** `eval/retrieval.jsonl` (29 soru → doğru madde), `tests/retrieval_test.py` (Hit@1/3/5, MRR).

## Karar günlüğü

### 29.11.2026
- **PDF okuma: pdfplumber.** `pdftotext` iki yana yaslı satırlarda kelimeleri alt alta dağıtıyor ve not tablosunu karıştırıyordu, pdfplumber ikisini de düzgün okudu.
- **Chunk birimi: madde.** Yönetmelik Bölüm > Madde > fıkra > bent yapısında. Madde başlığı her zaman `MADDE n –` satırının bir üstünde. Bir chunk iki maddeyi karıştırmıyor. Uzun madde önce fıkra, sonra bent, sonra cümle sınırından bölünüyor.
- **Bağlam önekleri:** her chunk başlık yoluyla başlıyor (`DÖRDÜNCÜ BÖLÜM – … > MADDE 25 – Dersten çekilme`). Bölünen fıkranın devam parçası, bentleri tanıtan cümleyle başlıyor (`(2) … aşağıdaki kurallar uygulanır:`).
- **Değişiklik notları metinden çıkarıldı:** `(Değişik:RG-…)` gibi 43 not embedding'i kirletiyordu. Metadata'ya (`amendments`) taşındı. Mülga bent atlandı.
- **Not tablosu cümleye çevrildi:** `A = 4,00; A- = 3,67; …`. Belge sonundaki Resmî Gazete tablosu tek bir bilgi chunk'ı oldu (`yayim-0`).
- **Embedding modeli: e5-large → e5-base.**
  - İlk plan `multilingual-e5-large`'dı. Yerel kurulum (torch + 2.2 GB model) bilgisayara sığmadı.
  - HF Inference API ücretsiz hesapta `402 Payment Required` döndü.
  - ONNX int8 yolu kod olarak hazır ama denenmedi.
  - `multilingual-e5-base`'e geçildi. Tokenizer aynı (XLM-R), chunk'lar değişmedi.
- **Çalıştırma ortamı: Colab.** Disk sorunu yüzünden tüm boru hattı Colab'e taşındı. Arayüz de orada Gradio ile yapılacak. Hoca deploy veya masaüstü zorunluluğu koymadı.
- `embedder.py` üç backend destekliyor: `sentence-transformers` (varsayılan), `onnx`, `hf-api`. Hangi backend kullanıldıysa `chunks_meta.json`'a yazılıyor. Farklı backend'le arama yapılırsa `search.py` durup indeksin yeniden kurulmasını istiyor.

## Sıradaki adımlar

1. **Colab'de ilk gerçek çalıştırma**: e5-base ile retrieval test sonuçları (Hit@1/3/5, MRR). Kaçan sorular varsa chunking veya soru seti gözden geçirilecek.
2. **Soru-cevap veri seti** (`data/qa.xlsx` veya `.jsonl`): yönetmelikten öğrenci soruları ve kısa cevaplar. Her maddeden 2-4 soru, aynı sorunun farklı ifadeleri de olacak. Hocanın Harry Potter örneğindeki yapı kullanılacak.
3. **İkinci FAISS indeksi** (`index/qa.faiss`): yalnızca sorular embed edilecek. **Eşik değeri** test sorularıyla seçilecek: doğru eşleşme ve yanlış eşleşme skor dağılımlarına bakılacak.
4. **LLM**: ücretsiz API (Gemini veya Groq). System prompt + ilk n chunk + son 2-3 soru-cevap. Veride yoksa "cevap veremiyorum".
5. **Selamlama / kimlik soruları**: kural ya da küçük bir niyet listesi. LLM'e gitmeden cevaplanacak.
6. **Gradio arayüzü**: sohbet penceresi; her cevabın kaynağı (hazır cevap / LLM + hangi maddeler) ve skoru gösterilecek.
7. **Rapor**: README + bu dosyadaki kararlar ve ölçümler.

## Dosya sözleşmeleri

- `index/chunks.json`: `{chunking: {..., tokenizer}, chunks: [{id, text, tokens, metadata}]}`. `metadata` alanları: `source`, `type` (madde/yayim), `article`, `title`, `chapter`, `paragraphs`, `part`, `parts`, `pages`, `amendments`, `repealed`.
- `index/chunks_meta.json`: aynı `chunks` dizisi, embedding bilgisiyle birlikte (`model`, `backend`, `dimensions`, `prefix`'ler). FAISS vektörü `i` → `chunks[i]`, sıra değiştirilmemeli.
