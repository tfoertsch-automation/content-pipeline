"""Einmalig: Instagram-Texte für bereits auf YouTube veröffentlichte Videos nach Telegram schicken (Reihenfolge = Upload-Plan)."""
import html, json, sys
from pathlib import Path
from . import telegram
from .handover import ig_caption

PLAN = [("2026-12-20", "threat", "So 20.12. ~12 Uhr"), ("2026-12-13", "explain", "So 20.12. ~18 Uhr"),
        ("2026-12-18", "threat", "Mo 21.12. ~12 Uhr"), ("2026-12-19", "threat", "Di 22.12. ~12 Uhr"),
        ("2026-12-19", "explain", "Mi 23.12. ~12 Uhr"), ("2026-12-14", "explain", "Do 24.12. ~12 Uhr"),
        ("2026-12-18", "explain", "Fr 25.12. ~12 Uhr")]


def script(day, kind):
    d = Path("state") / day
    p = json.loads((d / ("production_explain.json" if kind == "explain" else "production.json")).read_text())
    n = p["versions"][-1]["version"]
    return json.loads((d / ((("explain_script_v%d.json" if kind == "explain" else "script_v%d.json")) % n)).read_text())


def main():
    telegram.send("📸 <b>Instagram-Texte (neu, max. 5 Hashtags) für die Videos, die schon auf YouTube sind</b>\n"
                  "In Upload-Reihenfolge, je Video DE und EN. Video aus den früheren Übergaben hier im Chat nehmen. "
                  "Zwischen den alten Videos kommen die neuen wie gewohnt.")
    for i, (day, kind, when) in enumerate(PLAN, 1):
        s = script(day, kind)
        telegram.send(f"<b>{i}/7 · {when}</b>\n{html.escape(s['de'].get('title', '').split(' | ')[0])}")
        for lang, flag in (("de", "🇩🇪 @bitey_bug_de"), ("en", "🇬🇧 @bitey_bug_en")):
            telegram.send(f"{flag}:")
            telegram.send(f"<code>{html.escape(ig_caption(s.get(lang) or {}, lang))}</code>")
    return 0


if __name__ == "__main__":
    sys.exit(main())
