"""Namens-Check über die offizielle YouTube-API (channels.list forHandle) mit dem eigenen Kanal-Token."""
import json, sys, urllib.request
from pathlib import Path
from pipeline import youtube

CANDS = ["bitey_bug_de", "bitey_bug_en", "bitey.bug_de", "bitey.bug_en", "biteybug_de", "biteybug_en", "bitey.bug.en", "bitey.bug.de"]

def main():
    tok = youtube.access_token("de")
    out = {}
    for h in CANDS:
        req = urllib.request.Request(f"https://www.googleapis.com/youtube/v3/channels?part=id&forHandle=@{h}",
                                     headers={"Authorization": f"Bearer {tok}"})
        try:
            out[h] = "vergeben" if json.load(urllib.request.urlopen(req, timeout=20)).get("items") else "frei"
        except Exception as e:
            out[h] = f"unklar ({getattr(e, 'code', '?')})"
        print(h, out[h], flush=True)
    Path("state/analytics").mkdir(parents=True, exist_ok=True)
    Path("state/analytics/handles.json").write_text(json.dumps(out, indent=1))
    return 0

if __name__ == "__main__":
    sys.exit(main())
