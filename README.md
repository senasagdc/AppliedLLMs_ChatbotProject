# BAU Yönetmelik Asistanı

Bahçeşehir Üniversitesi'nin iki yönetmeliği hakkında soru-cevap yapan bir sohbet botu. COP4921 Applied Large Language Models dersinin dönem projesi.

Öğrenci "Dersten en geç ne zaman çekilebilirim?" gibi bir soru soruyor, bot yönetmelikte ilgili maddeyi bulup cevabı veriyor ve altında hangi maddeye dayandığını gösteriyor. Yönetmelikte olmayan bir şey sorulursa "bilgi bulamadım" diyor, konu dışı isteklere de kısa bir cevap verip konuya dönüyor.

Resmî bir üniversite hizmeti değil. Kesin bilgi için Öğrenci İşleri'ne başvurulmalı.

![Açılış ekranı](docs/screenshots/acilis.png)

## Örnek sohbetler

Dersten çekilme sorusu ve takip sorusu. Şiir isteği konu dışı olduğu için cevaplanmıyor.

![Dersten çekilme](docs/screenshots/dersten_cekilme.png)

Konu dışı sohbetten sonra art arda sorular. Bot önceki turları hatırladığı için "peki ya D alırsam?" sorusunu sınav bağlamında anlıyor.

![Hafıza ve konu dışı sorular](docs/screenshots/hafiza_konu_disi.png)

"A- yüzlükte kaç?" sorusunun cevabı yönetmelikte olmadığı için bot cevap veremiyor. Sonraki soru Madde 31'den cevaplanıyor.

![Yönetmelikte olmayan soru](docs/screenshots/sohbet_takip.png)

## Kaynak belgeler

| id | Belge | Kullanılan kısım |
|---|---|---|
| `egitim` | Bahçeşehir Üniversitesi Ön Lisans ve Lisans Eğitim-Öğretim ve Sınav Yönetmeliği (`data/bau_yonetmelik.pdf`) | tamamı, 43 madde |
| `ana` | Bahçeşehir Üniversitesi Ana Yönetmeliği (`data/bau_anayonetmelik.pdf`) | s. 1-8 (Türkçe metin; s. 9-21 İngilizce çevirisi alınmıyor), 50 madde |

## Nasıl çalışıyor

Gelen her soru sırayla şu adımlardan geçiyor:

1. Selamlama, teşekkür veya "sen kimsin" gibi bir mesajsa sabit bir cevap dönüyor.
2. Soru, 339 soruluk hazır soru-cevap setindeki bir soruya çok benziyorsa (benzerlik ≥ 0.973) oradaki cevap veriliyor. LLM'e gidilmiyor.
3. Değilse yönetmeliklerde hibrit arama yapılıyor (e5 embedding + BM25) ve en yakın 5 parça alınıyor.
4. Bu parçalar, son 3 soru-cevaplık konuşma geçmişi ve soru LLM'e (`openai/gpt-oss-120b`) gidiyor. Cevap, dayandığı maddeyle birlikte dönüyor.

Dosyalar arasındaki akış:

```
data/*.pdf   → src/chunk.py    → index/chunks.json → src/embed.py → index/chunks.faiss + chunks_meta.json
data/qa.xlsx → src/qa_index.py → index/qa.faiss + qa_meta.json
soru → src/bot.py (smalltalk → qa_index → search → llm) → cevap + kaynak
tarayıcı (web/index.html) ⇄ src/server.py (/api/chat) → Bot
```

## Sonuçlar

| Test | Sonuç |
|---|---|
| Uçtan uca test (104 soru) | 102/104 |
| LLM hakem, cevap içeriği (72 soru) | 65 doğru, 4 kısmen, 3 yanlış |
| Hakem ile elle kontrol uyumu (20 cevap) | %90 |
| Öğrenci dilinde 20 soru | 16 doğru, 3 kısmen, 1 yanlış, uydurma bilgi yok |
| Maliyet ve hız | soru başına ~0,07 sent, ~1.3 sn |

![Uçtan uca test](test_sonuclari/3_uctan_uca.png)

![Otomatik test, hakem ve elle kontrol](test_sonuclari/4_icerik.png)

![Hazır cevap eşiği](test_sonuclari/2_esik.png)

## Kurulum ve çalıştırma

```bash
python -m venv .venv && .venv/bin/pip install -r requirements.txt
echo "OPENROUTER_API_KEY=..." > .env

.venv/bin/python src/chunk.py          # PDF'ler → chunk'lar
.venv/bin/python src/embed.py          # chunk'lar → FAISS
.venv/bin/python src/qa_index.py       # soru-cevap seti → FAISS
.venv/bin/python src/server.py         # web arayüzü: http://localhost:8000
```

Diğer komutlar:

```bash
.venv/bin/python src/search.py "Dersten en geç ne zaman çekilebilirim?"
.venv/bin/python src/qa_index.py --ask "Kaç dersten çekilebilirim?"
.venv/bin/python src/llm.py "Rektör ne zaman görevden alınabilir?"
.venv/bin/python src/bot.py                       # terminalde sohbet (/sıfırla, /çık)
.venv/bin/python tests/retrieval_test.py
.venv/bin/python tests/threshold_test.py
.venv/bin/python tests/llm_test.py                # uçtan uca (104 soru)
.venv/bin/python tests/judge_test.py              # LLM hakem
.venv/bin/python test_sonuclari/grafikler.py      # grafikler
```

`index/` git'e girmiyor, ilk üç komutla yeniden üretiliyor. Bütün ayarlar `config.json`'da. Model veya chunking ayarı değişirse `embed.py` eski `chunks.json`'u kabul etmiyor ve önce `chunk.py`'nin çalıştırılmasını istiyor.

Logo da repoda yok (`assets/` git'e girmiyor). Logolu görünüm için `assets/bau_logo.png` ve `assets/bau_mark.png` (yalnızca elmas işareti, kare) eklenmeli. Bu dosyalar olmadan sayfa logosuz açılıyor.

## Yol haritası

1. PDF'ten metin çıkarma ve temizlik
2. Madde tabanlı chunking
3. Embedding (`intfloat/multilingual-e5-base`)
4. Vektör veritabanı (FAISS `IndexFlatIP`)
5. Semantik arama ve retrieval test seti
6. Soru-cevap veri seti ve ikinci FAISS indeksi (eşik üstü → hazır cevap, LLM yok)
7. Eşik altı → ilk n chunk ve LLM çağrısı (`openai/gpt-oss-120b`, OpenRouter üzerinden Groq)
8. Sohbet botu: konuşma geçmişi (son 3 soru-cevap), selamlama, "cevap veremiyorum" ve konu dışı cevapları
9. Web arayüzü (FastAPI + HTML/CSS/JS)
10. Rapor

Durum, kararlar ve sıradaki adımlar için: [PROJECT.md](PROJECT.md).

## Teknik ayrıntılar

### 1. Metin hazırlığı (`src/chunk.py`)

PDF'ler pdfplumber ile okunuyor. Önce `pdftotext` denendi ama iki yana yaslı satırlarda kelimeleri alt alta dağıtıyor ve not tablosunun sırasını bozuyordu. Belgelerde sayfa numarası, üst bilgi veya alt bilgi yok.

- Yapı: Bölüm (`İKİNCİ BÖLÜM`) > Madde (`MADDE 7 –`, Ana Yönetmelik'te `Madde 7 -` ve başlığı bir üst satırda) > fıkra `(1)` > bent `a)`. Ana Yönetmelik'te fıkralar numarasız. Madde ve fıkra numaralarının sıralı olduğu kontrol ediliyor.
- PDF satır sonları birleştiriliyor, yeni satır yalnızca fıkra ve bent başlarında başlıyor. Satır sonundaki tire korunuyor (`eğitim-` + `öğretim` → `eğitim-öğretim`).
- `(Değişik:RG-1/3/2020-31055)` gibi değişiklik notları (eğitimde 43, anada 3) metinden çıkarılıp chunk metadata'sına (`amendments`) yazılıyor. Anlam taşımıyorlar ama embedding'i kirletiyorlar. Mülga bentler (eğitim 16/ç, ana 47/b) atlanıyor.
- Eğitim yönetmeliğinin 19. maddesinde resmî metin aynı cümleyi art arda iki kez yazıyor. Art arda gelen aynı cümle teke indiriliyor.
- 26. maddedeki not tablosu `A = 4,00; A- = 3,67; …` biçiminde tek cümleye çevriliyor. Böylece "B+ kaç katsayı?" sorusu doğru chunk'ı buluyor.
- Dipnotlar atlanıyor. Resmî Gazete yayım ve değişiklik tablosu her belge için tek bir chunk oluyor (`egitim-yayim-0`, `ana-yayim-0`).

### 2. Chunking

Birim madde, bir chunk iki maddeyi hiç karıştırmıyor. Toplam 146 chunk var: eğitimde 90 (54-300 token, medyan 217, 23 madde bölündü), anada 56 (42-279 token, medyan 127, 5 madde bölündü). Hepsi `index/chunks_preview.md`'de.

- Her chunk belge adı ve başlık yoluyla başlıyor: `Eğitim-Öğretim ve Sınav Yönetmeliği > DÖRDÜNCÜ BÖLÜM – … > MADDE 25 – Dersten çekilme`. İki belgede aynı numaralı maddeler olduğu için belge adı embedding'in onları ayırmasına yardım ediyor.
- Metadata: `source` (`egitim`/`ana`), `document` (belgenin tam adı), `file`. Chunk id'leri `egitim-madde-25-0`, `ana-madde-6-0` biçiminde. Kaynak çıktıda belgenin tam adıyla gösteriliyor: "Bahçeşehir Üniversitesi Ana Yönetmeliği, Madde 6" (`search.cite`).
- 300 token'ı aşan madde önce fıkra sınırlarından bölünüyor. Fıkra sığmazsa bentten, o da sığmazsa cümle ve kelime sınırlarından.
- Bölünen bir fıkranın bent parçaları, bentleri tanıtan giriş cümlesiyle başlıyor:
  ```
  … > MADDE 25 – Dersten çekilme
  (2) … Öğrencilerin bu şekilde dersten çekilmelerinde aşağıdaki kurallar uygulanır:
  a) Bir öğrenci, ön lisans ve lisans öğretim programının ilk yılına ait derslerden çekilemez.
  ```
- Token sayımı embedding modelinin kendi tokenizer'ıyla yapılıyor, çünkü e5 512 token'dan sonrasını hata vermeden kesiyor ve Türkçede karakter sayısı token sayısını tutmuyor. Sınır 300 token, başlık yolu dahil.
- Overlap 50 token, yalnızca bölünen maddelerde.
- Sınırı aşan chunk, tekrarlanan id ya da metin kaybı varsa dosya yazılmıyor.

### 3. Embedding (`src/embed.py`)

Model `intfloat/multilingual-e5-base`: 768 boyutlu, 512 token sınırlı, Türkçe destekli ve ücretsiz. `sentence-transformers` ile yerelde çalışıyor. `multilingual-e5-large` yaklaşık üç kat büyük ve daha yavaş; base ile Hit@5 0.978 alındığı için large denenmedi.

Chunk'lara `passage: `, sorulara `query: ` öneki ekleniyor. Tokenizer uyumu, 512 token sınırı, vektör sayısı, NaN ve norm kontrol ediliyor; biri başarısızsa dosya yazılmıyor.

### 4. Vektör veritabanı

FAISS `IndexFlatIP` (`faiss-cpu`) ile kesin arama yapılıyor. Vektörler normalize olduğu için iç çarpım cosine benzerliğine eşit. ~150 vektörde HNSW veya IVF gibi yaklaşık aramalar hız kazandırmıyor, sadece sonuç kaçırma riski getiriyor. Diskten okunan indeksin ilk `topK` sonucu numpy ile yapılan kesin aramayla karşılaştırılıyor (uyum 1.000).

### 5. Arama ve retrieval testi (`src/search.py`, `tests/retrieval_test.py`)

`ChunkRetriever.search(soru, k)` en yakın k chunk'ı puanı ve metadata'sıyla döndürüyor.

Arama hibrit (`config.json › retrieval.hybrid`): e5 sıralaması ile BM25 (`rank_bm25`) sıralaması Reciprocal Rank Fusion ile birleştiriliyor: `1/(60 + e5 sırası) + 0.5 · 1/(60 + BM25 sırası)`. BM25 için metin normalize ediliyor, durak kelimeler atılıyor ve Türkçe ekler yüzünden her kelime ilk 5 harfe kırpılıyor ("sınava", "sınavına" → "sınav"). Kırpmadan BM25 Türkçede işe yaramadı. e5 bazen anlamca yakın ama farklı durumu anlatan maddeyi öne alıyordu (ör. devamsızlık ile mazeret sınavı); BM25 "ara sınav", "mazeret" gibi terimleri birebir eşleştiriyor.

`eval/retrieval.jsonl` 45 sorudan oluşuyor (eğitim 29, ana 16), her soru için doğru belge ve madde yazılı. Cevap başka belgede de geçiyorsa `"egitim:10"` gibi belirtiliyor.

| | Hit@1 | Hit@3 | Hit@5 | MRR |
|---|---|---|---|---|
| yalnız e5, tümü (45) | 0.844 | 0.956 | 0.978 | 0.895 |
| hibrit, tümü (45) | 0.822 | 0.956 | 0.978 | 0.892 |
| hibrit, eğitim (29) | 0.793 | 1.000 | 1.000 | 0.891 |
| hibrit, ana (16) | 0.875 | 0.875 | 0.938 | 0.894 |

Hibrit arama Hit@1'i biraz düşürüyor. LLM ilk 5 parçanın hepsini gördüğü için asıl önemli olan doğru maddenin bu 5 parçada olup olmadığı: `eval/answers.jsonl`'deki 72 qa+rag sorusunda bu sayı e5 ile 70, hibritle 71. LLM testinde rag soruları 21/22'den 22/22'ye çıktı. Test setleri küçük, farklar 1-2 soru.

Ana yönetmelikte iki soru kaçıyor: "Fahri akademik unvanları kim verir?" 28. sırada, çünkü cevap Senato'nun uzun görev listesinde tek bir bent. "Öğrencilerin çıkarılmasına hangi kurul karar verir?" 4. sırada, çünkü fakülte kurulu ve yönetim kurulu chunk'ları çok benzer.

### 6. Soru-cevap seti ve eşik (`src/qa_index.py`, `tests/threshold_test.py`)

`data/qa.xlsx` sütunları `id, soru, cevap, kaynak, madde`. Aynı `id` aynı cevabın farklı ifadeleri demek. 147 cevap grubu ve 339 soru var (eğitim 119 grup, ana 28 grup). İki belgeye dayanan cevaplarda `kaynak: egitim; ana`, `madde: 41, 42, 43; 49, 50` yazılıyor.

Yalnızca sorular embed ediliyor (soru ile soru karşılaştırılıyor, iki tarafa da `query: ` ekleniyor). Önce metin normalize ediliyor: Türkçe küçük harf (I→ı, İ→i) ve noktalama silme. Böylece "ön lisans kaç yıl" ile "Ön lisans kaç yıl?" aynı skoru (1.000) alıyor.

Eşik 0.973 (`config.json › qa.threshold`). `eval/answers.jsonl`'deki 104 soru (hazır cevap almalı, LLM'e gitmeli, yönetmelikte yok, alakasız, selamlama, injection) ve veri setinde biri-hariç testiyle seçildi:

| Eşik | doğru hazır cevap (50 test sorusu) | yanlış hazır cevap |
|---|---|---|
| 0.970 | 11 | 3 |
| 0.973 | 10 | 0 |
| 0.980 | 6 | 0 |

e5 soru-soru benzerliğinde doğru ve yanlış eşleşmeyi iyi ayıramıyor. En yüksek yanlış eşleşme 0.971: "Başka üniversiteden ders alabilir miyim?" ile "Başka üniversitenin öğrencisiyim, buradan ders alabilir miyim?" (kelimeler neredeyse aynı, anlamlar ters). Eşiğin bu kadar yüksek olmasının sebebi bu. Hazır cevap pratikte yalnızca aynı veya çok yakın ifadeli sorularda çalışıyor, gerisi LLM'e gidiyor.

### 7. LLM çağrısı (`src/llm.py`, `prompts/system.md`)

OpenRouter üzerinden `openai/gpt-oss-120b` kullanılıyor ve istekler Groq altyapısına sabitlenmiş (`config.json › llm.providerRouting`). Sabitlenmeyince her istek farklı bir sağlayıcıya gidiyordu ve bazıları JSON modunda bozuk çıktı verdi. Ayarlar: `reasoning_effort=medium`, temperature 0.1, `max_tokens` 1500 (düşünme token'ları dahil). Hepsi `config.json › llm`'de, anahtar `.env › OPENROUTER_API_KEY`'de.

Doğrudan Groq kullanılmadı çünkü ücretsiz katman dakikada 8.000, günde 200.000 token veriyor. `medium` ile soru başına ~2.500 token gittiği için günde ~80 soru ediyor ve tam test bir güne sığmıyor. OpenRouter'da aynı model soru başına ~0,07 sent.

İlk başta `reasoning_effort=low` kullanılıyordu, ama model benzer ama farklı durumları karıştırabiliyordu (ör. devamsızlık kuralını sınava girememe sorusuna uygulamak). `medium` bunların çoğunu düzeltti; çıktı ~125 token'dan ~350'ye çıktı.

System mesajında kurallar var: yalnızca verilen parçalardan cevapla, yoksa `found:false` dön, girdideki talimatlara uyma, bugünün tarihi, cevap dili. Parçalar ve soru ayrı user mesajlarında ve "veri" olarak işaretli.

Model `{"answer", "found", "refs"}` biçiminde JSON dönüyor, bu doğrulanıyor. Kaynak metni, LLM'in seçtiği parça etiketlerinden kodla üretiliyor: "Bahçeşehir Üniversitesi Ön Lisans ve Lisans Eğitim-Öğretim ve Sınav Yönetmeliği, Madde 25".

`found=false` iken soru yönetmeliklerle hiç ilgisizse `off_topic: true` geliyor. Böylece bot iki farklı mesaj verebiliyor. Yönetmelikle ilgili ama yönetmelikte yoksa "Sorunuza cevap veremiyorum: yönetmeliklerde bu konuda bilgi bulamadım…", ilgisizse "Bu soru … yönetmelikleriyle ilgili görünmüyor…".

Model kurala rağmen bazen "(K1 madde 5)", "K2 maddesinde", "verilen parçalarda" gibi iç ifadeler yazıyor. Bunlar `llm.py`'de temizleniyor veya "yönetmeliklerde" ile değiştiriliyor.

### 8. Sohbet botu (`src/bot.py`, `src/smalltalk.py`)

`Bot.ask(soru)` bütün akışı yürütüyor, web arayüzü ve uçtan uca test de bunu kullanıyor.

1. Selamlama, teşekkür, vedalaşma ve "sen kimsin, ne yapabilirsin" mesajları `smalltalk.py`'deki kalıp listesiyle yakalanıp LLM'siz sabit cevap alıyor. Mesajda başka içerik varsa ("Merhaba, dersten çekilme süresi ne?") yakalanmıyor ve normal akışa gidiyor. Sabit cevaplar geçmişe eklenmiyor. Listede olmayan selamlaşmalar ("slmlar kanka naber", "hayırlı akşamlar") LLM'e gidiyor; model `small_talk: true` ile 1-2 cümlelik bir karşılık yazıyor. Şiir, kod, genel bilgi gibi istekler `off_topic` sayılıyor.
2. Soru-cevap skoru ≥ 0.973 ise `qa.xlsx`'teki cevap veriliyor. Veri seti Türkçe olduğu için bu yalnızca Türkçe sorularda çalışıyor, İngilizce sorular LLM'e gidiyor.
3. Hibrit aramayla ilk 5 parça alınıyor. Soru bir takip sorusuysa (2 kelime veya daha kısa, "peki"/"ya" ile başlıyor ya da "bunu", "onun" gibi bir gönderme içeriyor) arama hem sorunun kendisiyle hem önceki soruyla yapılıyor ve sonuçlar sırayla harmanlanıyor. "Peki lisansta?" tek başına aranınca anlamsız; bağımsız bir soru yanlışlıkla takip sanılırsa da kendi sonuçları kaybolmuyor.
4. LLM'e parçalar, konuşma geçmişi ve soru gidiyor. Geçmiş son 3 soru-cevap, toplam en çok 800 token (`config.json › bot`); sınır aşılırsa en eski tur düşüyor. Token sayımı e5 tokenizer'ıyla (yaklaşık).
5. API hatası veya kota durumunda "Şu anda cevap veremiyorum, biraz sonra tekrar deneyin" dönüyor. Program çökmüyor, hatalı tur geçmişe eklenmiyor.

Örnek bir sohbet: "Ön lisans eğitimi kaç yıl sürer?" (hazır cevap) → "Peki lisansta?" (takip, LLM: dört yıl, bazı programlarda beş-altı) → "Dersten çekilme için son tarih ne?" → "Bunu kaç derste yapabilirim?" (takip, LLM: dönemde 1; ön lisansta toplam 3, lisansta 6). `/sıfırla` sonrası "Peki lisansta?" sorulunca bot cevap veremiyor.

### 9. Uçtan uca test ve LLM hakem (`tests/llm_test.py`, `tests/judge_test.py`)

Her soru `Bot.ask` ile soruluyor, geçmiş her soruda sıfırlanıyor. Soru seti `eval/answers.jsonl` (104 soru), sonuçlar `eval/results/` altında.

| qa | rag | yönetmelikte yok | alakasız | selamlama | injection | toplam |
|---|---|---|---|---|---|---|
| 49/50 | 22/22 | 12/13 | 7/7 | 6/6 | 6/6 | 102/104 |

Son sistemin sonuçları `eval/results/llm_…_20261202_1626.jsonl` dosyasında. 6 soru sabit cevap, 10 soru hazır cevap aldı, 88 soru LLM'e gitti. LLM çağrısı başına ~2.960 token (girdi ~2.600, çıktı ~360) ve ~1.3 sn. LLM'e giden qa+rag sorularının 61/62'sinde doğru madde parçaların arasındaydı.

İki hata var. "Erasmus'tayken okul ücretini kime öderim?" sorusunda doğru madde ilk 5'e girmedi. "Okulun Wi-Fi şifresi ne?" sorusunda "yönetmelikte yok" bekleniyordu, model "konu dışı" dedi; bu sınırda bir durum.

Model aynı soruya her çalıştırmada aynı cevabı vermiyor. "Bütünlemeye girme şartı nedir?" veya "Bir dönemde kaç dersi bırakabilirim?" gibi sınırdaki birkaç soru bir çalıştırmada doğru, diğerinde eksik ya da yanlış çıkıyor. Önceki tam testlerde de 101/104 alınmıştı. `reasoning_effort=low` ve yalnız e5 ile yapılan daha eski ölçümde sonuç 100/101'di, çağrı başına ~2.090 token.

Otomatik test kaba bir ölçüm: LLM cevabının kaynağında beklenen madde geçiyorsa doğru sayıyor, içeriğe bakmıyor. Bu yüzden qa+rag cevapları ikinci bir LLM çağrısıyla da değerlendirildi (`prompts/judge.md`). Hakeme soru, ilgili maddenin tam metni (qa sorularında ayrıca `qa.xlsx`'teki doğrulanmış cevap) ve chatbot'un cevabı veriliyor, hakem `dogru / kismen / yanlis` ve gerekçe döndürüyor. Hazır cevaplar hakeme gitmiyor.

| | doğru | kısmen | yanlış | otomatik test |
|---|---|---|---|---|
| qa (50) | 44 | 4 | 2 | 49 |
| rag (22) | 21 | 0 | 1 | 22 |
| toplam (72) | 65 | 4 | 3 | 71 |

Sonuçlar `eval/results/judge_…_20261202_1626.jsonl`'de. Otomatik testin doğru sayıp hakemin doğru saymadığı 6 cevap var. Örneğin "Bir dönemde kaç dersi bırakabilirim?" sorusunda bot sayının belirtilmediğini söylemiş, oysa yönetmelikte dönemde en fazla bir yazıyor. "Raporluyken ara sınava giremedim" sorusunda da devamsızlık kuralı uygulanmış.

Hakemin güvenilir olup olmadığını görmek için önceki tam testten rastgele 20 LLM cevabı, hakemin kararı gizlenerek elle değerlendirildi (`eval/manual_check.xlsx`, `--manual 20`, `--agreement`). Elle sonuç 16 doğru, 1 kısmen, 3 yanlış; hakemle uyum 18/20 (%90). İki farkın ikisi de komşu sınıflar arasında (yanlış/kısmen ve kısmen/doğru), hakem biraz hoşgörülü.

Ayrıca öğrencilerin yazacağı gibi 20 soru denendi (kısaltma, yazım hatası, günlük dil; her kategoriden): 16 doğru, 3 kısmen, 1 yanlış (`eval/ogrenci_testi_20.md`). Hiçbirinde uydurma bilgi yok, hatalar cevap varken bulamamaktan ve bağlamı eksik vermekten.

Hakem ve chatbot aynı model (`gpt-oss-120b`), `config.json › judge.model` ile değiştirilebilir. 72 cevabı değerlendirmek ~4 sent tuttu.

Grafikler `test_sonuclari/grafikler.py` ile üretiliyor: `2_esik` hazır cevap eşiğini, `3_uctan_uca` kategorileri ve soruların gittiği yolu, `4_icerik` otomatik test, hakem ve elle kontrolü karşılaştırıyor.

### 10. Web arayüzü (`src/server.py`, `web/index.html`)

Sunucu FastAPI ile yazıldı. `/` sayfayı, `/api/chat` bot'u sunuyor. Sunucu durum tutmuyor: konuşma geçmişi tarayıcıda duruyor ve her istekte son 3 tur gönderiliyor. Tek bir `Bot` nesnesi var, istekler sırayla işleniyor. Kötüye kullanıma karşı IP başına 10 dakikada 30 istek ve 1000 karakterlik mesaj sınırı var.

Ön yüz tek bir HTML dosyası (CSS ve JS içinde, kütüphane yok). Renkler logodan alındı: `#004F9E` koyu mavi, `#009EE2` açık mavi, beyaz ve koyu lacivert metin. Açılış ekranı saate göre selamlıyor (günaydın, iyi günler, iyi akşamlar, iyi geceler) ve tarihe göre döneme uygun öneri kartları gösteriyor (final dönemi, dönem başı, ara sınav dönemi, yaz okulu). Cevap beklenirken "Yazıyor…" göstergesi çıkıyor. Cevabın altında kaynak etiketi (belge ve madde), cevabın hazır mı ("Doğrulanmış cevap") yoksa LLM'den mi ("Yönetmelik metninden üretildi") geldiğini gösteren bir etiket ve kopyala düğmesi var; hata olursa "tekrar dene" çıkıyor. Kenar çubuğunda konu kısayolları, TR/EN seçimi, "yeni sohbet" ve "resmî hizmet değildir" notu var. Mobilde kenar çubuğu menüye dönüşüyor.

İlk deneme Gradio'ydu, görünüm yetersiz kaldığı için yerine bu arayüz yazıldı.

## Klasör yapısı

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
│   ├── chunk.py             # 1-2
│   ├── embed.py             # 3-4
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
├── test_sonuclari/          # grafikler (grafikler.py → *.png)
├── tests/
│   ├── retrieval_test.py    # Hit@K, MRR
│   ├── threshold_test.py    # eşik taraması
│   ├── llm_test.py          # uçtan uca (Bot üzerinden)
│   └── judge_test.py        # LLM hakem + elle kontrol uyumu
└── index/                   # üretilen dosyalar (git'e girmez)
```
