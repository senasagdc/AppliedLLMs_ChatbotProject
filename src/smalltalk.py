"""Selamlama, teşekkür, vedalaşma ve "sen kimsin / ne yapabilirsin" soruları: kuralla yakalanır, LLM'e gitmez.

Mesaj yalnızca bu kalıplardan (ve "hocam" gibi dolgu kelimelerden) oluşuyorsa sabit cevap döner.
İçinde başka bir şey varsa ("Merhaba, dersten çekilme süresi ne?") None döner ve normal akış devam eder.

    python src/smalltalk.py "Selam, nasılsın?"
"""

from __future__ import annotations

import sys

from qa_index import normalize

PHRASES = {
    "identity": ["sen kimsin", "kimsin", "adın ne", "senin adın ne", "ne yapabilirsin", "neler yapabilirsin",
                 "ne işe yararsın", "neler sorabilirim", "ne sorabilirim", "nasıl yardımcı olabilirsin", "yardım",
                 "who are you", "what can you do", "what is your name", "help"],
    "thanks": ["teşekkürler", "çok teşekkürler", "teşekkür ederim", "çok teşekkür ederim", "teşekkür", "tşk",
               "sağol", "sağ ol", "sağolun", "sağ olun", "eyvallah", "thanks", "thank you", "thank you very much"],
    "howareyou": ["nasılsın", "nasılsınız", "naber", "nbr", "ne haber", "napıyorsun", "naptın", "nasıl gidiyor",
                  "iyi misin", "keyifler nasıl", "ne var ne yok", "how are you", "how is it going"],
    "bye": ["görüşürüz", "hoşça kal", "hoşçakal", "hoşça kalın", "iyi çalışmalar", "bye", "goodbye", "see you"],
    "greeting": ["merhaba", "merhabalar", "selam", "selamlar", "slm", "mrb", "günaydın", "iyi günler",
                 "iyi akşamlar", "iyi geceler", "selamün aleyküm", "selamun aleyküm", "selamun aleykum",
                 "selamün aleykümm", "selamın aleyküm", "selamünaleyküm", "selamunaleykum", "aleyküm selam",
                 "aleykum selam", "sa", "hey", "hi", "hello", "good morning", "good evening"],
}
FILLER = {"hocam", "dostum", "bot", "asistan", "canım", "ya", "acaba", "sana", "size", "çok", "de", "da",
          "kardeş", "kardeşim", "kanka", "kankam", "abi", "abla", "arkadaşlar", "herkese", "millet",
          "peki", "o", "zaman", "ve", "and", "there", "very", "much"}
PRIORITY = ["identity", "howareyou", "thanks", "bye", "greeting"]

REPLIES = {
    "tr": {
        "greeting": "Merhaba! Ben BAU Yönetmelik Asistanı. Bahçeşehir Üniversitesi Ön Lisans ve Lisans "
                    "Eğitim-Öğretim ve Sınav Yönetmeliği ile Ana Yönetmeliği hakkındaki sorularınızı "
                    "cevaplayabilirim. Örneğin: \"Dersten en geç ne zaman çekilebilirim?\"",
        "identity": "Ben BAU Yönetmelik Asistanı'yım. Bahçeşehir Üniversitesi'nin iki yönetmeliğine (Ön Lisans ve "
                    "Lisans Eğitim-Öğretim ve Sınav Yönetmeliği, Ana Yönetmelik) dayanarak kayıt, dersler, "
                    "sınavlar, notlar, mezuniyet ve üniversitenin yönetimiyle ilgili sorularınızı cevaplarım. "
                    "Her cevabın altında dayandığım maddeyi gösteririm. Yönetmeliklerde olmayan konularda bilgi "
                    "veremem.",
        "howareyou": "Merhaba! İyiyim, teşekkür ederim, sorduğun için sağ ol! 😊 Sen nasılsın? Bahçeşehir Üniversitesi "
                     "yönetmelikleriyle ilgili merak ettiğin bir şey varsa sorabilirsin; örneğin dersten çekilme, "
                     "sınavlar, notlar veya kayıt dondurma.",
        "thanks": "Rica ederim! Başka bir sorunuz olursa yardımcı olmaya hazırım.",
        "bye": "Görüşmek üzere, iyi çalışmalar!",
    },
    "en": {
        "greeting": "Hello! I am the BAU Regulations Assistant. I can answer your questions about Bahçeşehir "
                    "University's Associate and Undergraduate Education and Examination Regulation and its Main "
                    "Regulation. For example: \"What is the deadline for withdrawing from a course?\"",
        "identity": "I am the BAU Regulations Assistant. Based on two Bahçeşehir University regulations (the "
                    "Associate and Undergraduate Education and Examination Regulation and the Main Regulation), I "
                    "answer questions about registration, courses, exams, grades, graduation and university "
                    "governance. Each answer shows the article it is based on. I cannot give information on topics "
                    "outside these regulations.",
        "howareyou": "Hi! I'm doing well, thanks for asking! 😊 How are you? If you have a question about Bahçeşehir "
                     "University's regulations, feel free to ask; for example course withdrawal, exams, grades or "
                     "freezing registration.",
        "thanks": "You're welcome! Let me know if you have another question.",
        "bye": "Goodbye, good luck with your studies!",
    },
}


def detect(text: str) -> str | None:
    """→ "identity" | "howareyou" | "thanks" | "bye" | "greeting" | None (mesajda başka içerik varsa None)."""
    words = normalize(text).split()
    if not words:
        return None
    phrases = sorted(((p.split(), kind) for kind, ps in PHRASES.items() for p in ps), key=lambda x: -len(x[0]))
    found, rest, i = set(), [], 0
    while i < len(words):
        for p, kind in phrases:
            if words[i:i + len(p)] == p:
                found.add(kind)
                i += len(p)
                break
        else:
            rest.append(words[i])
            i += 1
    if not found or any(w not in FILLER for w in rest):
        return None
    return next(k for k in PRIORITY if k in found)


def reply(text: str, language: str = "tr") -> str | None:
    kind = detect(text)
    return REPLIES[language if language in REPLIES else "tr"][kind] if kind else None


if __name__ == "__main__":
    q = " ".join(sys.argv[1:])
    print(detect(q), "→", reply(q))
