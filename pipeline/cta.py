"""Schluss-Frage: eine konkrete Ja/Nein- oder Ein-Wort-Frage zum Thema des Videos (löst Kommentare aus).
Aktiv nur, wenn state/cta.json {"mode": "frage"} – sonst bleibt der bisherige feste Schluss-Satz."""
import json
from pathlib import Path

from . import llm

FILE = Path("state/cta.json")
TAIL = {("threat", "de"): "Schreib Ja oder Nein in die Kommentare. Und folg Bitey für den nächsten Bug.",
        ("threat", "en"): "Answer yes or no in the comments. And follow Bitey for the next bug.",
        ("explain", "de"): "Schreib's in die Kommentare. Und folg Bitey für das nächste Thema.",
        ("explain", "en"): "Tell me in the comments. And follow Bitey for the next topic."}
FALLBACK = {("threat", "de"): "Hast du deine Updates schon installiert?",
            ("threat", "en"): "Have you installed your updates yet?",
            ("explain", "de"): "Wusstest du das schon?",
            ("explain", "en"): "Did you know that?"}


# Modus "loop": Frage nach ca. 2/3 des Videos, Ende geht nahtlos in den Hook über (Endlosschleife)
TAIL_LOOP = {("threat", "de"): "Schreib Ja oder Nein in die Kommentare – und folg Bitey.",
             ("threat", "en"): "Answer yes or no in the comments – and follow Bitey.",
             ("explain", "de"): "Schreib's in die Kommentare – und folg Bitey.",
             ("explain", "en"): "Tell me in the comments – and follow Bitey."}
LOOP_RULE = ("ENDE ALS ENDLOSSCHLEIFE (wichtig, gilt vor jeder anderen Anweisung zum Abschluss): KEIN Abschluss-Slogan, kein „Wieder was gelernt“, keine Verabschiedung, "
             "keine Frage an die Zuschauer (die setzt das System selbst nach ca. 2/3 ein). Der LETZTE Satz bricht so ab, "
             "dass der ERSTE Satz (Hook) ihn nahtlos fortsetzt – wer nach dem Ende weiterschaut, merkt den Neustart kaum. "
             "Beispiel: letzter Satz „Und genau deshalb gilt:“ → Hook „Scann nie einen QR-Code am Parkautomaten …“. "
             "Der letzte Satz endet IMMER mit einer vollständigen Überleitung + Doppelpunkt („Und deshalb nochmal:“, „Also nochmal:“ – auf einen klingenden Laut enden, nicht auf t/s/ch), "
             "NIE mit einem einzelnen Bindewort („…, denn:“, „… und:“) – das klingt gesprochen abgehackt. "
             "NUR die letzte Szene endet offen – JEDE andere Szene besteht aus vollständigen Sätzen mit Punkt oder Fragezeichen; "
             "Szenen nie mit „und“, „weshalb“, „um“ oder Komma aneinanderketten (27.12.: ein ganzes Video wurde so zu EINEM 90-Wörter-Satz). "
             "Erste und letzte Szene zeigen Bitey groß mit gleicher Stimmung.")


def mode() -> str:
    try:
        return json.loads(FILE.read_text()).get("mode", "fest")
    except Exception:  # noqa: BLE001
        return "fest"


def active() -> bool:
    return mode() in ("frage", "loop")


def loop() -> bool:
    return mode() == "loop"


def question(de: dict, en: dict, kind: str, log=print) -> dict:
    """{'de': 'Frage?', 'en': 'Question?'} passend zum Skript; bei Fehler eine allgemeine Frage."""
    text = " ".join(s.get("text", "") for s in de.get("scenes", []) if s.get("visual") != "cta")
    prompt = f"""Du schreibst die Schluss-Frage für ein kurzes Security-Video für Laien.
Skript: {text[:1500]}
Gib JSON {{"de": "...", "en": "..."}} zurück: EINE Frage an den Zuschauer, max. 9 Wörter, direkt mit "du"/"you",
{"mit Ja oder Nein beantwortbar und auf den Tipp im Video bezogen (z. B. 'Hast du dein Handy schon aktualisiert?')"
 if kind == "threat" else "mit einem Wort oder kurz beantwortbar (z. B. 'Welches Passwort nutzt du noch doppelt?' oder 'Wusstest du, dass …?')"}.
Keine Fachbegriffe, keine Werbung, endet mit Fragezeichen."""
    try:
        d, _ = llm.generate_json(prompt)
        q = {k: str(d.get(k, "")).strip() for k in ("de", "en")}
        if all(v.endswith("?") and len(v.split()) <= 12 for v in q.values()):
            return q
    except Exception as e:  # noqa: BLE001
        log(f"Schluss-Frage: {str(e)[:120]}")
    return {"de": FALLBACK[(kind, "de")], "en": FALLBACK[(kind, "en")]}


def text(q: str, kind: str, lang: str) -> str:
    return f"{q} {(TAIL_LOOP if loop() else TAIL)[(kind, lang)]}"
