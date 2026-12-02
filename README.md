<div align="center">

---

## ✨ Ne yapıyor?

Öğrenci "Dersten en geç ne zaman çekilebilirim?" diye sorar, bot iki resmî belgeyi tarar ve cevabı **hangi maddeye dayandığını gösteren bir etiketle** verir. Yönetmelikte olmayan bir şey sorulursa uydurmak yerine "bilgi bulamadım" der; şiir isteyen birine kibarca konunun dışında olduğunu söyler.

<table>
<tr>
<td width="50%"><img src="docs/screenshots/dersten_cekilme.png" alt="Dersten çekilme sorusu ve takip sorusu"></td>
<td width="50%"><img src="docs/screenshots/sohbet_takip.png" alt="Selamlaşma, yönetmelikte olmayan soru ve takip sorusu"></td>
</tr>
<tr>
<td align="center"><sub>Konu dışı istek reddediliyor; cevabın altında <b>Madde 25</b> etiketi, takip sorusu önceki bağlamla cevaplanıyor</sub></td>
<td align="center"><sub>Sohbet, yönetmelikte olmayan bilgi için "cevap veremiyorum", ardından <b>Madde 31</b>'e dayanan cevap</sub></td>
</tr>
</table>

**Öne çıkanlar**

- 📚 **Kaynak gösteren cevaplar:** her cevabın altında belge + madde etiketi ("Eğitim-Öğretim ve Sınav Yönetmeliği · Madde 25").
- 🔍 **Hibrit arama:** anlamsal arama (e5) + kelime eşleşmesi (BM25), Reciprocal Rank Fusion ile birleştiriliyor.
- ⚡ **Hazır cevap kısayolu:** 339 soruluk doğrulanmış soru-cevap setiyle çok yakın eşleşen sorular LLM'e gitmeden cevaplanıyor.
- 💬 **Gerçek sohbet:** son 3 tur hafızada; "Peki lisansta?" gibi takip soruları anlaşılıyor, selamlaşmaya doğal karşılık veriliyor.
- 🛡️ **Uydurmuyor:** yönetmelikte olmayan soru → "bilgi bulamadım"; konu dışı → nazik ret; prompt injection denemeleri 6/6 engellendi.
- 🌐 **Kendi web arayüzü:** BAU renkleri, saate göre selamlama, döneme göre öneri kartları, TR/EN cevap dili, mobil uyumlu.

---

## 📄 Kaynak belgeler

| id         | Belge                                                                                                                   | Kullanılan kısım                                                         |
| ---------- | ----------------------------------------------------------------------------------------------------------------------- | --------------------------------------------------------------------------- |
| `egitim` | Bahçeşehir Üniversitesi Ön Lisans ve Lisans Eğitim-Öğretim ve Sınav Yönetmeliği (`data/bau_yonetmelik.pdf`) | tamamı, 43 madde                                                           |
| `ana`    | Bahçeşehir Üniversitesi Ana Yönetmeliği (`data/bau_anayonetmelik.pdf`)                                           | s. 1-8 (Türkçe metin; s. 9-21 İngilizce çevirisi alınmıyor), 50 madde |

> ⚠️ Resmî bir üniversite hizmeti değildir. Kesin bilgi için Öğrenci İşleri'ne başvurun.

---

## 🧭 Nasıl çalışıyor?

```mermaid
flowchart LR
    Q([Soru]) --> S{Selamlama /<br/>sen kimsin?}
    S -- evet --> F[Sabit cevap]
    S -- hayır --> QA{Soru-cevap setinde<br/>benzerlik ≥ 0.973?}
    QA -- evet --> H[Doğrulanmış<br/>hazır cevap]
    QA -- hayır --> R[Hibrit arama<br/>e5 + BM25 → ilk 5 parça]
    R --> L[LLM<br/>gpt-oss-120b<br/>+ son 3 tur]
    L --> A([Cevap + kaynak madde])
    H --> A
    F --> A
```

<details>
<summary><b>Veri hattı (dosyalar arası akış)</b></summary>

```
data/*.pdf   → src/chunk.py    → index/chunks.json → src/embed.py → index/chunks.faiss + chunks_meta.json
data/qa.xlsx → src/qa_index.py → index/qa.faiss + qa_meta.json
soru → src/bot.py (smalltalk → qa_index → search → llm) → cevap + kaynak
tarayıcı (web/index.html) ⇄ src/server.py (/api/chat) → Bot
```

</details>

---

## 📊 Sonuçlar

| Ölçüm                               | Sonuç                                                  |
| -------------------------------------- | ------------------------------------------------------- |
| Retrieval (45 soru)                    | **Hit@5 0.978**, MRR 0.892                        |
| Uçtan uca test (104 soru)             | **102/104**                                       |
| LLM hakem, cevap içeriği (72 soru)   | **65 doğru**, 4 kısmen, 3 yanlış              |
| Hakem ↔ elle kontrol uyumu (20 cevap) | **%90**                                           |
| Öğrenci dilinde 20 soru              | 16 doğru, 3 kısmen, 1 yanlış, **uydurma yok** |
| Maliyet / hız                         | soru başına ~0,07 sent, ~1.3 sn                       |

<details open>
<summary><b>Grafikler</b> (<code>test_sonuclari/</code>)</summary>

<p align="center"><img src="test_sonuclari/1_retrieval.png" alt="Retrieval: yalnız e5 ve hibrit" width="70%"></p>
<p align="center"><img src="test_sonuclari/3_uctan_uca.png" alt="Uçtan uca test sonuçları" width="95%"></p>
<p align="center"><img src="test_sonuclari/4_icerik.png" alt="Otomatik test, hakem ve elle kontrol" width="85%"></p>
<p align="center"><img src="test_sonuclari/2_esik.png" alt="Hazır cevap eşiği" width="95%"></p>

</details>

---

## 🚀 Hızlı başlangıç

```bash
python -m venv .venv && .venv/bin/pip install -r requirements.txt
echo "OPENROUTER_API_KEY=..." > .env

.venv/bin/python src/chunk.py        # PDF'ler → chunk'lar
.venv/bin/python src/embed.py        # chunk'lar → FAISS
.venv/bin/python src/qa_index.py     # soru-cevap seti → FAISS

.venv/bin/python src/server.py       # 🌐 http://localhost:8000
```

`index/` git'e girmez; yukarıdaki üç komutla yeniden üretilir. Bütün ayarlar `config.json`'da. Model veya chunking ayarı değişirse `embed.py` eski `chunks.json`'u kabul etmez ve önce `chunk.py`'nin yeniden çalıştırılmasını ister.

<details>
<summary><b>Diğer komutlar (testler, terminal sohbeti, grafikler)</b></summary>

```bash
.venv/bin/python src/search.py "Dersten en geç ne zaman çekilebilirim?"
.venv/bin/python src/qa_index.py --ask "Kaç dersten çekilebilirim?"
.venv/bin/python src/llm.py "Rektör ne zaman görevden alınabilir?"   # .env › OPENROUTER_API_KEY gerekir
.venv/bin/python src/bot.py                                       # terminalde sohbet (/sıfırla, /çık)
.venv/bin/python tests/retrieval_test.py
.venv/bin/python tests/threshold_test.py
.venv/bin/python tests/llm_test.py                                # uçtan uca (104 soru)
.venv/bin/python tests/judge_test.py                              # LLM hakem (cevap içeriği)
.venv/bin/python test_sonuclari/grafikler.py                      # sunum grafikleri
```

</details>

<details>
<summary><b>Arkadaşlarla paylaşma</b></summary>

- Aynı Wi-Fi'de: `python src/server.py --host 0.0.0.0` → `http://<bilgisayarın IP'si>:8000`
- Uzaktan: `cloudflared tunnel --url http://localhost:8000` geçici bir https bağlantısı verir (bilgisayar açık kaldıkça çalışır).
- Her soru OpenRouter kredisinden harcar; anahtarın kredi sınırı ve sunucudaki istek sınırı maliyeti sınırlıyor.
- **Logo repoda yok** (`assets/` git'e girmiyor). Logolu görünüm için `assets/bau_logo.png` (tam logo) ve `assets/bau_mark.png` (yalnızca elmas işareti, kare) eklenmeli; yoksa sayfa logosuz çalışır.

</details>

---

## ✅ Yol haritası

- [X] 1 PDF'ten metin çıkarma + temizlik
- [X] 2 Madde tabanlı chunking
- [X] 3 Embedding (`intfloat/multilingual-e5-base`)
- [X] 4 Vektör veritabanı (FAISS `IndexFlatIP`)
- [X] 5 Semantik arama + retrieval test seti
- [X] 6 Soru-cevap veri seti + ikinci FAISS indeksi (eşik üstü → hazır cevap, LLM yok)
- [X] 7 Eşik altı → ilk n chunk + LLM çağrısı (`openai/gpt-oss-120b`, OpenRouter üzerinden Groq)
- [X] 8 Sohbet botu: konuşma geçmişi (son 3 soru-cevap), selamlama, "cevap veremiyorum" / konu dışı
- [X] 9 Web arayüzü (FastAPI + HTML/CSS/JS)
- [X] 10 Rapor

---

## 🔬 Teknik ayrıntılar

Her adımın tasarım kararları ve ölçümleri aşağıda; başlığa tıklayınca açılır.

<details>
<summary><b>1. Metin hazırlığı</b> · <code>src/chunk.py</code></summary>

- PDF **pdfplumber** ile okunuyor. `pdftotext` iki yana yaslı satırlarda kelimeleri alt alta dağıtıyor ve not tablosunun sırasını bozuyordu, pdfplumber ikisini de düzgün çıkardı. Belgelerde sayfa numarası, üst bilgi veya alt bilgi yok.
- **Yapı:** Bölüm (`İKİNCİ BÖLÜM`) > Madde (`MADDE 7 –` / Ana Yönetmelik'te `Madde 7 -`, başlığı bir üst satırda) > fıkra `(1)` > bent `a)`. Ana Yönetmelik'te fıkralar numarasız. Madde ve fıkra numaralarının sıralı olduğu kontrol ediliyor.
- **Satır birleştirme:** PDF satır sonları birleştiriliyor. Yeni satır yalnızca fıkra ve bent başlarında başlıyor. Satır sonundaki tire korunuyor (`eğitim-` + `öğretim` → `eğitim-öğretim`).
- **Değişiklik notları:** `(Değişik:RG-1/3/2020-31055)`, `(Değişik: RG 21.08.2002-24853 RG)` gibi notlar (eğitimde 43, anada 3) metinden çıkarılıp chunk metadata'sına (`amendments`) yazılıyor. Bu notlar anlam taşımıyor ama embedding'i kirletiyor. Mülga bentler (eğitim 16/ç, ana 47/b) atlanıyor.
- **Tekrarlanan cümle:** eğitim yönetmeliğinin 19. maddesinde resmî metin aynı cümleyi art arda iki kez yazıyor. Art arda gelen aynı cümle teke indiriliyor.
- **Tablo:** 26. maddedeki not tablosu `A = 4,00; A- = 3,67; …` biçiminde tek cümleye çevriliyor. Böylece "B+ kaç katsayı?" sorusu doğru chunk'ı buluyor.
- **Belge sonu:** dipnotlar atlanıyor. Resmî Gazete yayım ve değişiklik tablosu her belge için tek bir bilgi chunk'ı oluyor (`egitim-yayim-0`, `ana-yayim-0`).

</details>

<details>
<summary><b>2. Chunking</b> · 146 chunk, madde tabanlı</summary>

- **Birim madde.** Bir chunk iki maddeyi asla karıştırmıyor.
- **Etiket:** her chunk belge adı ve başlık yoluyla başlıyor: `Eğitim-Öğretim ve Sınav Yönetmeliği > DÖRDÜNCÜ BÖLÜM – … > MADDE 25 – Dersten çekilme`. İki belgede de aynı numaralı maddeler var; belge adı embedding'in onları ayırmasına yardım ediyor.
- **Kaynak metadata'sı:** `source` (`egitim`/`ana`), `document` (belgenin tam adı), `file`. Chunk id'leri `egitim-madde-25-0`, `ana-madde-6-0`. Çıktıda kaynak belgenin tam adıyla gösterilir: "Bahçeşehir Üniversitesi Ana Yönetmeliği, Madde 6" (`search.cite`).
- **Bölme:** 300 token'ı aşan madde önce fıkra sınırlarından bölünüyor. Fıkra da sığmazsa bent, o da sığmazsa cümle ve kelime sınırlarından bölünüyor.
- **Bağlam:** bölünen bir fıkranın bent parçaları, fıkranın bentleri tanıtan giriş cümlesiyle başlıyor:
  ```
  … > MADDE 25 – Dersten çekilme
  (2) … Öğrencilerin bu şekilde dersten çekilmelerinde aşağıdaki kurallar uygulanır:
  a) Bir öğrenci, ön lisans ve lisans öğretim programının ilk yılına ait derslerden çekilemez.
  ```
- **Token:** sayım embedding modelinin kendi tokenizer'ıyla yapılıyor. e5, 512 token'dan sonrasını hata vermeden kesiyor ve Türkçede karakter sayısı token sayısını tutmuyor. Sınır 300 token, başlık yolu dahil.
- **Overlap:** 50 token, yalnızca bölünen maddelerde.
- **Kontroller:** sınırı aşan chunk, tekrarlanan id ya da metin kaybı varsa dosya yazılmıyor.
- **Sonuç:** 146 chunk. Eğitim: 90 chunk (54–300 token, medyan 217), 23 madde bölündü. Ana: 56 chunk (42–279 token, medyan 127), 5 madde bölündü. Bütün chunk'lar `index/chunks_preview.md`'de.

</details>

<details>
<summary><b>3. Embedding</b> · <code>src/embed.py</code></summary>

- **Model:** `intfloat/multilingual-e5-base`. 768 boyutlu, 512 token sınırlı, Türkçe destekli ve ücretsiz. `sentence-transformers` ile yerelde çalışıyor.
- **Neden large değil:** `multilingual-e5-large` modeli base'in yaklaşık üç katı büyüklükte ve daha yavaş. base ile retrieval testinde Hit@5 0.978 alındığı için large denenmedi.
- **Önekler:** chunk'lara `passage: `, sorulara `query: ` ekleniyor.
- **Kontroller:** tokenizer uyumu, 512 token sınırı, vektör sayısı, NaN, norm. Biri başarısızsa dosya yazılmıyor.

</details>

<details>
<summary><b>4. Vektör veritabanı</b> · FAISS <code>IndexFlatIP</code></summary>

- **FAISS `IndexFlatIP`** (`faiss-cpu`): kesin arama. Vektörler normalize olduğu için iç çarpım = cosine benzerliği.
- **Neden flat:** ~150 vektörde yaklaşık arama (HNSW, IVF) hız kazandırmıyor, yalnızca sonuç kaçırma riski getiriyor.
- **Kontrol:** diskten geri okunan indeksin ilk `topK` sonucu numpy kesin aramasıyla karşılaştırılıyor (uyum 1.000).

</details>

<details>
<summary><b>5. Hibrit arama ve retrieval testi</b> · <code>src/search.py</code>, <code>tests/retrieval_test.py</code></summary>

- `ChunkRetriever.search(soru, k)` en yakın k chunk'ı puanı ve metadata'sıyla döndürüyor ("ilk n satır" adımı).
- **Hibrit arama** (`config.json › retrieval.hybrid`): e5 sıralaması ile BM25 (kelime eşleşmesi, `rank_bm25`) sıralaması Reciprocal Rank Fusion ile birleştiriliyor: `1/(60 + e5 sırası) + 0.5 · 1/(60 + BM25 sırası)`. BM25 için metin normalize ediliyor, durak kelimeler atılıyor ve Türkçe ekler yüzünden her kelime ilk 5 harfe kırpılıyor ("sınava", "sınavına" → "sınav"). Kırpmasız BM25 Türkçede işe yaramadı. e5 anlamca yakın ama farklı durumu anlatan maddeyi (ör. devamsızlık ↔ mazeret sınavı) öne alabiliyordu; BM25 "ara sınav", "mazeret" gibi terimleri birebir eşleştiriyor.
- `eval/retrieval.jsonl`: 45 soru (eğitim 29, ana 16), her biri için doğru belge + madde. Cevap başka belgede de geçiyorsa `"egitim:10"` gibi yazılıyor.

  |                               | Hit@1 | Hit@3 | Hit@5 | MRR   |
  | ----------------------------- | ----- | ----- | ----- | ----- |
  | yalnız e5, tümü (45)       | 0.844 | 0.956 | 0.978 | 0.895 |
  | **hibrit, tümü (45)** | 0.822 | 0.956 | 0.978 | 0.892 |
  | hibrit, eğitim (29)          | 0.793 | 1.000 | 1.000 | 0.891 |
  | hibrit, ana (16)              | 0.875 | 0.875 | 0.938 | 0.894 |

  Hibrit Hit@1'i biraz düşürüyor ama LLM ilk 5 parçanın hepsini gördüğü için önemli olan Hit@5 ve "doğru madde LLM'e giden parçalarda mı": `eval/answers.jsonl`'deki 72 qa+rag sorusunda ilk 5'te doğru madde e5 ile 70, hibritle 71; LLM testinde rag sorularında 21/22 → 22/22. Test setleri küçük, farklar 1-2 soru.

  Ana'da iki kaçak: "Fahri akademik unvanları kim verir?" (28. sıra; cevap Senato'nun uzun görev listesinde tek bent) ve "Öğrencilerin çıkarılmasına hangi kurul karar verir?" (4. sıra; fakülte kurulu / yönetim kurulu chunk'ları çok benzer).

</details>

<details>
<summary><b>6. Soru-cevap seti ve eşik</b> · <code>src/qa_index.py</code>, <code>tests/threshold_test.py</code></summary>

- `data/qa.xlsx` sütunları `id, soru, cevap, kaynak, madde`. Aynı `id` = aynı cevabın farklı ifadeleri. 147 cevap grubu, 339 soru (eğitim 119 grup, ana 28 grup). İki belgeye dayanan cevapta `kaynak: egitim; ana`, `madde: 41, 42, 43; 49, 50`.
- Yalnızca **sorular** embed ediliyor (soru ↔ soru, iki tarafa da `query: `). Embed etmeden önce metin normalize ediliyor: Türkçe küçük harf (I→ı, İ→i), noktalama silinir. Böylece "ön lisans kaç yıl" ile "Ön lisans kaç yıl?" aynı skoru (1.000) alıyor.
- **Eşik 0.973** (`config.json › qa.threshold`). `eval/answers.jsonl` (104 soru: hazır cevap almalı, LLM'e gitmeli, yönetmelikte yok, alakasız, selamlama, injection) + veri setinde biri-hariç testi:

  | Eşik           | doğru hazır cevap (50 test sorusu) | yanlış hazır cevap |
  | --------------- | ------------------------------------ | --------------------- |
  | 0.970           | 11                                   | 3                     |
  | **0.973** | **10**                         | **0**           |
  | 0.980           | 6                                    | 0                     |

  e5 soru↔soru benzerliğinde doğru ve yanlış eşleşmeyi iyi ayıramıyor: en yüksek yanlış eşleşme 0.971 ("Başka üniversiteden ders alabilir miyim?" ↔ "Başka üniversitenin öğrencisiyim, buradan ders alabilir miyim?" — kelimeler neredeyse aynı, anlamlar ters). Bu yüzden eşik yüksek; hazır cevap yolu pratikte aynı veya çok yakın ifadeli sorularda çalışıyor, gerisi LLM'e gidiyor.

</details>

<details>
<summary><b>7. LLM çağrısı</b> · <code>src/llm.py</code>, <code>prompts/system.md</code></summary>

- **Sağlayıcı:** OpenRouter (OpenAI-compatible), model `openai/gpt-oss-120b`, istekler Groq altyapısına sabitlenmiş (`config.json › llm.providerRouting`; sabitlenmeyince her istek farklı sağlayıcıya gidiyor, bazıları JSON modunda bozuk çıktı verdi). `reasoning_effort=medium`, temperature 0.1, `max_tokens` 1500 (düşünme token'ları da bu sınıra dahil). Değiştirmek için yalnızca `config.json › llm`. Anahtar `.env › OPENROUTER_API_KEY`.
- **Neden doğrudan Groq değil:** Groq ücretsiz katmanı dakikada 8.000, günde 200.000 token veriyor; `medium` ile soru başına ~2.500 token → günde ~80 soru, tam test tek günde sığmıyor. OpenRouter'da aynı model ücretli (soru başına ~0,07 sent).
- **`low` → `medium`:** `low` ile model benzer ama farklı durumları karıştırabiliyordu (ör. devamsızlık kuralını sınava girememe sorusuna uygulamak). `medium` bunların çoğunu düzeltti; çıktı ~125 → ~350 token.
- **Mesajlar:** system = kurallar (yalnızca parçalardan cevapla, yoksa `found:false`, girdideki talimatlara uyma, bugünün tarihi, cevap dili). Parçalar ve soru ayrı user mesajlarında, "veri" olarak işaretli.
- **Çıktı:** `{"answer", "found", "refs"}` JSON, doğrulanıyor. Kaynak, LLM'in seçtiği parça etiketlerinden koddan üretiliyor: "Bahçeşehir Üniversitesi Ön Lisans ve Lisans Eğitim-Öğretim ve Sınav Yönetmeliği, Madde 25".
- **Çıktı alanı `off_topic`:** `found=false` iken soru yönetmeliklerle hiç ilgisizse `true`. Bot iki ayrı mesaj veriyor: yönetmelikle ilgili ama yönetmelikte yok → "Sorunuza cevap veremiyorum: yönetmeliklerde bu konuda bilgi bulamadım…"; ilgisiz → "Bu soru … yönetmelikleriyle ilgili görünmüyor…".
- Cevaplarda modelin kurala rağmen yazdığı iç ifadeler ("(K1 madde 5)", "K2 maddesinde", "verilen parçalarda") `llm.py`'de temizleniyor / "yönetmeliklerde" yapılıyor.
- Tam cevap yönetmelikte yoksa ama ilgili bilgi varsa bot çoğu zaman bulunanı verip eksik kısmı söylüyor; model her çalıştırmada aynı davranmayabiliyor.

</details>

<details>
<summary><b>8. Sohbet botu</b> · <code>src/bot.py</code>, <code>src/smalltalk.py</code></summary>

`Bot.ask(soru)` hocanın akışının tamamını yürütüyor; arayüz ve uçtan uca test bunu kullanıyor.

1. **Selamlama / teşekkür / vedalaşma / "sen kimsin, ne yapabilirsin"** (`smalltalk.py`): kalıp listesiyle yakalanıyor, LLM'siz sabit cevap. Mesajda başka içerik varsa ("Merhaba, dersten çekilme süresi ne?") yakalanmıyor, normal akışa gidiyor. Sabit cevaplar geçmişe eklenmiyor. **Yedek:** listede olmayan selamlaşma/teşekkür ("slmlar kanka naber", "hayırlı akşamlar") LLM'e gidiyor; model `small_talk: true` ile 1-2 cümlelik doğal bir karşılık yazıyor (şiir, kod, genel bilgi gibi istekler `off_topic` kalıyor).
2. **Hazır cevap:** soru-cevap skoru ≥ 0.973 → `qa.xlsx` cevabı, kaynak belgenin tam adıyla. Yalnızca Türkçede (veri seti Türkçe); İngilizce sorular LLM'e gidiyor.
3. **Arama:** ilk 5 parça (hibrit). **Takip sorusu** (2 kelime veya daha kısa, "peki"/"ya" ile başlayan ya da "bunu", "onun" gibi gönderme içeren) ise arama hem sorunun kendisiyle hem önceki soruyla birlikte yapılıp sonuçlar sırayla harmanlanıyor: "Peki lisansta?" tek başına aranınca anlamsız; bağımsız bir soru yanlışlıkla takip sanılırsa da kendi sonuçları kaybolmuyor.
4. **LLM:** parçalar + **konuşma geçmişi** + soru. Geçmiş: son 3 soru-cevap, toplamı en çok 800 token (`config.json › bot`); aşılırsa en eski tur düşüyor. Token sayımı e5 tokenizer'ıyla (yaklaşık).
5. **Hata:** API hatası/kota → "Şu anda cevap veremiyorum, biraz sonra tekrar deneyin"; program çökmüyor, hatalı tur geçmişe eklenmiyor.

Örnek sohbet: "Ön lisans eğitimi kaç yıl sürer?" (hazır cevap) → "Peki lisansta?" (takip, LLM: dört yıl; bazı programlarda beş-altı) → "Dersten çekilme için son tarih ne?" → "Bunu kaç derste yapabilirim?" (takip, LLM: dönemde 1; ön lisansta 3, lisansta 6). `/sıfırla` sonrası "Peki lisansta?" → "cevap veremiyorum".

</details>

<details>
<summary><b>9. Uçtan uca test ve LLM hakem</b> · <code>tests/llm_test.py</code>, <code>tests/judge_test.py</code></summary>

Her soru `Bot.ask` ile soruluyor (geçmiş her soruda sıfırlanıyor). `eval/answers.jsonl`, 104 soru, sonuçlar `eval/results/`:

| qa    | rag   | yönetmelikte yok | alakasız | selamlama | injection | toplam            |
| ----- | ----- | ----------------- | --------- | --------- | --------- | ----------------- |
| 49/50 | 22/22 | 12/13             | 7/7       | 6/6       | 6/6       | **102/104** |

- Son sistem (`eval/results/llm_…_20261202_1626.jsonl`). Sabit cevap 6, hazır cevap 10, LLM'e giden 88. LLM çağrısı başına ~2.960 token (girdi ~2.600, çıktı ~360), ~1.3 sn.
- Doğru madde LLM'e giden parçalarda: 61/62 (qa+rag).
- Hatalar: "Erasmus'tayken okul ücretini kime öderim?" (doğru madde ilk 5'te yok); "Okulun Wi-Fi şifresi ne?" (beklenen "yönetmelikte yok", model "konu dışı" dedi; sınırda).
- Model aynı soruya her çalıştırmada aynı cevabı vermiyor: sınırdaki birkaç soru (ör. "Bütünlemeye girme şartı nedir?", "Bir dönemde kaç dersi bırakabilirim?") bir çalıştırmada doğru, diğerinde eksik/yanlış. Önceki tam testlerde de 101/104 alındı.
- **Otomatik değerlendirme kaba:** LLM cevabı, kaynakta beklenen madde geçiyorsa doğru sayılıyor; cevabın içeriği elle de okunmalı. Elle okumada benzer iki kuralın karıştırıldığı cevaplar görüldü (ör. raporluyken ara sınava girememe sorusunda devamsızlık kuralı).
- Önceki ölçüm (`reasoning_effort=low`, yalnız e5, selamlama LLM'de; 101 soru): 100/101, çağrı başına ~2.090 token.
- Grafikler: `test_sonuclari/` (`python test_sonuclari/grafikler.py`): `1_retrieval` (yalnız e5 ↔ hibrit), `2_esik` (hazır cevap eşiği), `3_uctan_uca` (kategoriler + soruların gittiği yol), `4_icerik` (otomatik test ↔ hakem ↔ elle kontrol).

**LLM hakem** (`prompts/judge.md`): otomatik test cevabın içeriğine bakmadığı için qa+rag cevapları ikinci bir LLM çağrısıyla değerlendirildi: hakeme soru, ilgili maddenin tam metni (qa sorularında ayrıca `qa.xlsx`'teki doğrulanmış cevap) ve chatbot cevabı veriliyor; hakem `dogru / kismen / yanlis` + gerekçe döndürüyor. Hazır cevaplar hakeme gitmiyor.

|                       | doğru       | kısmen     | yanlış    | otomatik test |
| --------------------- | ------------ | ----------- | ----------- | ------------- |
| qa (50)               | 44           | 4           | 2           | 49            |
| rag (22)              | 21           | 0           | 1           | 22            |
| **toplam (72)** | **65** | **4** | **3** | **71**  |

- Son sistemin tam testi üzerinde (`eval/results/judge_…_20261202_1626.jsonl`). Otomatik testin doğru sayıp hakemin doğru saymadığı 6 cevap var; örnekler: "Bir dönemde kaç dersi bırakabilirim?" (cevap: sayı belirtilmemiş; yönetmelik: dönemde en fazla bir), "Raporluyken ara sınava giremedim" (devamsızlık kuralı uygulanmış).
- **Elle kontrol:** önceki tam testten rastgele 20 LLM cevabı, hakemin kararı gizlenerek elle değerlendirildi (`eval/manual_check.xlsx`, `--manual 20`, `--agreement`): 16 doğru, 1 kısmen, 3 yanlış. **Hakemle uyum 18/20 (%90).** İki fark da komşu sınıflar arasında (yanlış↔kısmen, kısmen↔doğru); hakem biraz hoşgörülü.
- **Öğrenci dilinde 20 soru** (kısaltma, yazım hatası, günlük dil; her kategoriden): 16 doğru, 3 kısmen, 1 yanlış (`eval/ogrenci_testi_20.md`). Hiçbirinde uydurma bilgi yok; hatalar "cevap varken bulamadım demek" ve bağlamı eksik vermekten.
- Hakem ve chatbot aynı model (`gpt-oss-120b`); `config.json › judge.model` ile değiştirilebilir. Maliyet: 72 cevap ≈ 4 sent.

</details>

<details>
<summary><b>10. Web arayüzü</b> · <code>src/server.py</code>, <code>web/index.html</code></summary>

- **Sunucu:** FastAPI. `/` sayfayı, `/api/chat` bot'u sunuyor. Durumsuz: konuşma geçmişi tarayıcıda tutuluyor, her istekte son 3 tur gönderiliyor. Tek `Bot` nesnesi, istekler sırayla. Kötüye kullanıma karşı IP başına 10 dakikada 30 istek ve 1000 karakter mesaj sınırı.
- **Ön yüz:** tek HTML dosyası (CSS + JS, kütüphane yok). Renkler logodan: `#004F9E` (koyu mavi), `#009EE2` (açık mavi), beyaz, koyu lacivert metin.
  - Açılış ekranı saate göre selamlıyor (günaydın / iyi günler / iyi akşamlar / iyi geceler) ve tarihe göre döneme uygun not + öneri kartları gösteriyor (final dönemi, dönem başı, ara sınav dönemi, yaz okulu).
  - "Yazıyor…" göstergesi, cevabın altında kaynak etiketleri (belge + madde), "Doğrulanmış cevap" (hazır) / "Yönetmelik metninden üretildi" (LLM) etiketi, kopyala, hata durumunda "tekrar dene".
  - Kenar çubuğunda konu kısayolları, TR/EN seçimi, "yeni sohbet" ve "resmî hizmet değildir" notu. Mobilde kenar çubuğu menüye dönüşüyor.
- İlk deneme Gradio'ydu; görünüm ve paylaşım ihtiyacı için yerine bu arayüz yazıldı.

</details>

---

## 🗂️ Klasör yapısı

```
AppliedLLMs_ChatbotProject/
├── PROJECT.md               # durum, karar günlüğü, sıradaki adımlar
├── config.json              # tüm ayarlar (kaynaklar, chunking, model, eşik)
├── requirements.txt
├── data/
│   ├── bau_yonetmelik.pdf     # egitim
│   ├── bau_anayonetmelik.pdf  # ana
│   └── qa.xlsx                # soru-cevap seti
├── src/
│   ├── config.py            # config.json + yollar
│   ├── chunk.py             # 1–2
│   ├── embed.py             # 3–4
│   ├── search.py            # 5 (ChunkRetriever, cite)
│   ├── qa_index.py          # 6 (QARetriever, normalize)
│   ├── llm.py               # 7 (LLMClient)
│   ├── smalltalk.py         # 8 (selamlama, "sen kimsin")
│   ├── bot.py               # 8 (Bot: tüm akış + konuşma geçmişi)
│   └── server.py            # 10 (FastAPI: web arayüzü + /api/chat)
├── web/index.html           # 10 (arayüz)
├── docs/screenshots/        # README ekran görüntüleri
├── assets/                  # logo (git'e girmez)
├── prompts/
│   ├── system.md            # chatbot system prompt
│   └── judge.md             # LLM hakem prompt'u
├── eval/
│   ├── retrieval.jsonl      # retrieval soru seti
│   ├── answers.jsonl        # eşik / uçtan uca soru seti
│   └── results/             # uçtan uca test çıktıları
├── test_sonuclari/          # sunum grafikleri (grafikler.py → *.png)
├── tests/
│   ├── retrieval_test.py    # Hit@K, MRR
│   ├── threshold_test.py    # eşik taraması
│   ├── llm_test.py          # uçtan uca (Bot üzerinden)
│   └── judge_test.py        # LLM hakem + elle kontrol uyumu
└── index/                   # üretilen dosyalar (git'e girmez)
```
