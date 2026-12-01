# BAU Yönetmelik Asistanı

[![Open In Colab](https://colab.research.google.com/assets/colab-badge.svg)](https://colab.research.google.com/github/senasagdc/AppliedLLMs_ChatbotProject/blob/main/colab.ipynb)

COP4921 Applied Large Language Models dönem projesi: **Bahçeşehir Üniversitesi Ön Lisans ve Lisans Eğitim-Öğretim ve Sınav Yönetmeliği** hakkında soru-cevap chatbotu. Durum, kararlar ve sıradaki adımlar: [PROJECT.md](PROJECT.md).

## Durum

- [x] 1 PDF'ten metin çıkarma + temizlik
- [x] 2 Madde tabanlı chunking
- [x] 3 Embedding (`intfloat/multilingual-e5-base`)
- [x] 4 Vektör veritabanı (FAISS `IndexFlatIP`)
- [x] 5 Semantik arama + retrieval test seti
- [ ] 6 Soru-cevap veri seti + ikinci FAISS indeksi (eşik üstü → hazır cevap, LLM yok)
- [ ] 7 Eşik altı → ilk n chunk + LLM çağrısı
- [ ] 8 Konuşma geçmişi (son 2-3 soru-cevap), selamlama, "cevap veremiyorum"
- [ ] 9 Arayüz (Gradio)
- [ ] 10 Rapor

`data/bau_yonetmelik.pdf → index/chunks.json → index/chunks.faiss + index/chunks_meta.json`

## Çalıştırma

Proje Google Colab'de çalışıyor.

1. Yukarıdaki **Open in Colab** düğmesine tıkla. Notebook GitHub'dan açılır ve projeyi kendisi çeker.
2. **Çalışma zamanı → Tümünü çalıştır.** Kurulum, chunking, embedding, FAISS ve test sırayla çalışır (~2-3 dk).
3. Son hücrede `ara("…")` ile soru sorup en yakın maddeleri görebilirsin.

Colab oturumu kapanınca oluşturulan dosyalar silinir. Notebook'u baştan çalıştırmak yeterli.

Bütün ayarlar `config.json`'da. Model veya chunking ayarı değişirse `embed.py` eski `chunks.json`'u kabul etmez ve önce `chunk.py`'nin yeniden çalıştırılmasını ister.

## 1. Metin hazırlığı (`src/chunk.py`)

- PDF **pdfplumber** ile okunuyor. `pdftotext` iki yana yaslı satırlarda kelimeleri alt alta dağıtıyor ve not tablosunun sırasını bozuyordu, pdfplumber ikisini de düzgün çıkardı. Belgede sayfa numarası, üst bilgi veya alt bilgi yok.
- **Yapı:** Bölüm (`İKİNCİ BÖLÜM`) > Madde (`MADDE 7 –`, başlığı bir üst satırda) > fıkra `(1)` > bent `a)`. 6 bölüm, 43 madde. Madde ve fıkra numaralarının sıralı olduğu kontrol ediliyor.
- **Satır birleştirme:** PDF satır sonları birleştiriliyor. Yeni satır yalnızca fıkra ve bent başlarında başlıyor. Satır sonundaki tire korunuyor (`eğitim-` + `öğretim` → `eğitim-öğretim`).
- **Değişiklik notları:** `(Değişik:RG-1/3/2020-31055)`, `(Ek cümle:RG-…)` gibi 43 not metinden çıkarılıp chunk metadata'sına (`amendments`) yazılıyor. Bu notlar anlam taşımıyor ama embedding'i kirletiyor. Satır sonunda bölünmüş notlar önce birleştiriliyor. Mülga bent (16. madde, ç bendi) atlanıyor.
- **Tekrarlanan cümle:** 19. maddede resmî metin aynı cümleyi art arda iki kez yazıyor ("Dönem sonu sınavlarına alınan öğrencilere NA notu verilemez."). Art arda gelen aynı cümle teke indiriliyor.
- **Tablo:** 26. maddedeki not tablosu iki satır olarak çıkıyor (harfler + katsayılar). Bu tablo `A = 4,00; A- = 3,67; …` biçiminde tek cümleye çevriliyor. Böylece "B+ kaç katsayı?" sorusu doğru chunk'ı buluyor.
- **Belge sonu:** dipnotlar atlanıyor. Resmî Gazete yayım ve değişiklik tablosu tek bir bilgi chunk'ı oluyor (`yayim-0`). "Yönetmelik ne zaman değişti?" gibi sorular bu chunk'ı buluyor.

## 2. Chunking

- **Birim madde.** Bir chunk iki maddeyi asla karıştırmıyor.
- **Etiket:** her chunk başlık yoluyla başlıyor: `DÖRDÜNCÜ BÖLÜM – … > MADDE 25 – Dersten çekilme`. Chunk tek başına okunduğunda da nereye ait olduğu belli oluyor.
- **Bölme:** 300 token'ı aşan madde önce fıkra sınırlarından bölünüyor. Fıkra da sığmazsa bent, o da sığmazsa cümle ve kelime sınırlarından bölünüyor.
- **Bağlam:** bölünen bir fıkranın bent parçaları, fıkranın bentleri tanıtan giriş cümlesiyle başlıyor. Böylece bent bağlamsız kalmıyor. Bentsiz uzun bir fıkra cümle sınırından bölünürse devam parçası yalnızca `(1) …` ile başlıyor:
  ```
  … > MADDE 25 – Dersten çekilme
  (2) … Öğrencilerin bu şekilde dersten çekilmelerinde aşağıdaki kurallar uygulanır:
  a) Bir öğrenci, ön lisans ve lisans öğretim programının ilk yılına ait derslerden çekilemez.
  ```
- **Token:** sayım embedding modelinin kendi tokenizer'ıyla yapılıyor. e5, 512 token'dan sonrasını hata vermeden kesiyor ve Türkçede karakter sayısı token sayısını tutmuyor. Sınır 300 token, başlık yolu dahil. `passage:` öneki ve özel tokenlar için yeterli pay kalıyor.
- **Overlap:** 50 token, yalnızca bölünen maddelerde. Yeni parçaya önceki parçanın son fıkrası, bendi ya da cümlesi taşınıyor.
- **Kontroller:** sınırı aşan chunk, tekrarlanan id ya da metin kaybı varsa dosya yazılmıyor. Her parçanın en az bir chunk'ta yer aldığı ve sıranın korunduğu doğrulanıyor.
- **Sonuç:** 86 chunk, 41–296 token (medyan 213). 22 madde bölündü. En uzun madde 10. madde (Ücretler), 6 parçaya bölündü. Bütün chunk'lar `index/chunks_preview.md`'de görülebilir.

## 3. Embedding (`src/embedder.py`, `src/embed.py`)

- **Model:** `intfloat/multilingual-e5-base`. 768 boyutlu, 512 token sınırlı, Türkçe destekli ve ücretsiz.
- **Çalıştırma: ONNX int8** (`Xenova/multilingual-e5-base`, ~280 MB, `onnxruntime`). Torch gerekmiyor; kurulum ~0.5 GB. int8 model fp32'ye göre vektörleri çok az yuvarlıyor; indeks ve sorular aynı backend'le embed edildiği sürece tutarlı. `sentence-transformers` backend'i `config.json`'dan seçilebilir.
- **Metinler tek tek embed ediliyor.** int8 modelde ara değerlerin ölçeği bütün batch'e bakılarak hesaplanıyor; batch'le embed edilen bir cümlenin vektörü yanındaki cümlelere göre değişiyordu (aynı soru için cosine ≈ 0.97, sıralamayı değiştirecek kadar). Tek tek embed edince aynı metin her zaman aynı vektörü veriyor. 86 chunk ~4 sn.
- **Neden large değil:** `multilingual-e5-large` da denendi. Ücretsiz Hugging Face Inference API bu model için `402 Payment Required` döndü. Yerel kurulumu ise torch ile birlikte ~3 GB tutuyor. Base sürüm aynı tokenizer'ı (XLM-R) kullandığı için chunk'lar değişmiyor.
- **Önekler:** chunk'lara `passage: `, sorulara `query: ` ekleniyor. E5 bu öneklerle eğitildi, önek olmadan kalite belirgin şekilde düşüyor.
- **Kontroller:** kaydetmeden önce şunlar doğrulanıyor:
  - `chunks.json` bu modelin tokenizer'ıyla üretilmiş mi,
  - önek dahil hiçbir chunk 512 token'ı aşmıyor mu,
  - vektör sayısı chunk sayısına eşit mi,
  - NaN değer var mı, her vektörün normu 1 mi.

  Biri başarısızsa hiçbir dosya yazılmıyor.

## 4. Vektör veritabanı

- **FAISS `IndexFlatIP`** (`faiss-cpu`): kesin arama. Vektörler normalize olduğu için iç çarpım cosine benzerliğine eşit. Puan 1'e yaklaştıkça benzerlik artıyor.
- **Neden flat:** ~90 vektörde yaklaşık arama (HNSW, IVF) hız kazandırmıyor, yalnızca sonuç kaçırma riski getiriyor.
- **Dosyalar:** vektörler `index/chunks.faiss`'te, metin ve metadata `index/chunks_meta.json`'da. Vektör `i`, `chunks[i]`'ye karşılık geliyor.
- **Kontrol:** diskten geri okunan indeksin ilk `topK` sonucu, numpy ile yapılan kesin aramayla karşılaştırılıyor. Uyum 1.000 çıkmalı.

## 5. Arama ve test (`src/search.py`, `tests/retrieval_test.py`)

- `ChunkRetriever.search(soru, k)` en yakın k chunk'ı puanı ve metadata'sıyla döndürüyor. Chatbotun "ilk n satır" adımı bunu kullanacak.
- `eval/retrieval.jsonl`: 29 öğrenci sorusu ve her birinin doğru madde numarası. Ölçüler: Hit@1/3/5 ve MRR.
- **Sonuç (e5-base, ONNX int8):**

  | Hit@1 | Hit@3 | Hit@5 | MRR |
  |---|---|---|---|
  | 0.897 | 0.966 | 1.000 | 0.934 |

  İlk 3'e giremeyen tek soru "NA notu ne anlama gelir?" (4. sırada): ilk sırayı NA'nın verildiği durumu anlatan 19. madde alıyor, tanım 26. maddede.
- Skorlar dar bir aralıkta (doğru ve yanlış sonuçlar ≈ 0.80–0.86); ilk sıralar arasındaki fark çoğu zaman binde birler düzeyinde. Soru-cevap eşiği seçilirken bu dikkate alınacak.

## Klasör yapısı

```
AppliedLLMs_ChatbotProject/
├── colab.ipynb              # Colab'de uçtan uca çalıştırma
├── PROJECT.md               # durum, karar günlüğü, sıradaki adımlar
├── config.json              # tüm ayarlar
├── requirements.txt
├── data/bau_yonetmelik.pdf
├── src/
│   ├── config.py            # config.json + yollar
│   ├── embedder.py          # e5 modeli + tokenizer
│   ├── chunk.py             # 1–2
│   ├── embed.py             # 3–4
│   └── search.py            # 5 (ChunkRetriever)
├── eval/retrieval.jsonl     # retrieval soru seti
├── tests/retrieval_test.py  # Hit@K, MRR
└── index/                   # üretilen dosyalar (git'e girmez)
```
