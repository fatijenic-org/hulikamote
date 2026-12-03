"""Downloads the Philippine (DPWH) road sign diagrams of Wikimedia Commons that match the overlay signs of the project.
Run: python -I training_lab/scripts/fetch_ph_sign_refs.py training_lab/datasets/_downloads/ph_sign_refs   (text and images only; nothing is executed).
Wikimedia answers 429 when asked fast: the script waits and retries; run it again to fetch what is missing."""
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path

UA = "hulikamote-sign-research/1.0 (thesis project; contact via repository)"
API = "https://commons.wikimedia.org/w/api.php"

# DPWH code -> (what it means, the project's overlay class it is the real-life sign for, or "")
SIGNS = {
    "R1-1": ("Stop", "stop_sign"),
    "R1-2": ("Give way", ""),
    "R2-1": ("No turns", ""),
    "R3-1": ("No entry for all vehicles", ""),
    "R3-2": ("No entry for cars", ""),
    "R3-3": ("No entry for jeepneys", ""),
    "R3-4": ("No entry for bicycles", ""),
    "R3-5": ("No entry for motorcycles", "no_motorcycles"),
    "R3-6": ("No entry for tricycles", "no_tricycles"),
    "R3-7": ("No entry for buses", ""),
    "R3-8": ("No entry for trucks", "no_trucks"),
    "R3-9": ("No entry for vehicles with trailer", ""),
    "R3-13": ("No right turn", "no_right_turn"),
    "R3-14": ("No left turn", "no_left_turn"),
    "R3-15": ("No U-turn", ""),
    "R5-1S": ("No parking", "sign"),
    "R5-1P": ("No parking (Bawal pumarada)", "sign"),
    "R5-2P": ("No parking, loading only", ""),
    "R5-3P": ("No parking anytime", "sign"),
    "R5-3C": ("No parking, tow-away zone", "sign"),
    "R5-4B": ("Loading zone", ""),
    "R5-4C": ("Loading and unloading zone", ""),
    "R5-5": ("No waiting anytime", ""),
    "R5-5A": ("No waiting", ""),
    "R5-6": ("No loading and unloading anytime", "no_loading"),
    "R5-6A": ("No loading and unloading (Bawal magsakay at magbaba)", "no_loading"),
    "R5-7": ("No loading unloading anytime", "no_loading"),
    "R5-8": ("No stopping anytime", ""),
    "R5-9A": ("No parking, public utility bus stop", ""),
    "R5-9B": ("No parking, public utility jeepney stop", ""),
    "R5-9C": ("No parking, public utility jeepney stop", ""),
    "R5-10": ("Do not block intersection", "keep_clear"),
    "R6-10": ("Bicycles lane", "bicycle_only"),
}

target = Path(sys.argv[1])
target.mkdir(parents=True, exist_ok=True)


def get(url: str) -> bytes:
    req = urllib.request.Request(url, headers={"User-Agent": UA})
    with urllib.request.urlopen(req, timeout=60) as r:
        return r.read()


titles = [f"File:Philippines road sign {code}.svg" for code in SIGNS]
manifest = []
for i in range(0, len(titles), 25):
    batch = titles[i:i + 25]
    q = urllib.parse.urlencode({"action": "query", "titles": "|".join(batch), "prop": "imageinfo", "iiprop": "url|size|extmetadata", "format": "json"})
    data = json.loads(get(f"{API}?{q}"))
    for page in data["query"]["pages"].values():
        info = (page.get("imageinfo") or [None])[0]
        title = page["title"]
        code = title.replace("File:Philippines road sign ", "").replace(".svg", "")
        if info is None:
            manifest.append({"code": code, "title": title, "status": "missing on Commons"})
            continue
        meta = info.get("extmetadata", {})
        manifest.append({"code": code, "title": title, "url": info["url"], "bytes": info["size"],
                         "license": meta.get("LicenseShortName", {}).get("value", ""), "author": meta.get("Artist", {}).get("value", "")[:120],
                         "means": SIGNS.get(code, ("", ""))[0], "overlay_class": SIGNS.get(code, ("", ""))[1], "status": "to download"})
    time.sleep(1)

total = 0
for m in manifest:
    if m["status"] != "to download":
        continue
    name = m["code"].replace(" ", "_") + ".svg"
    if (target / name).exists():
        m["file"], m["status"] = name, "ok"
        continue
    blob = None
    for attempt in range(5):                                   # Wikimedia asks for a slow pace: wait and try again on 429
        try:
            blob = get(m["url"])
            break
        except urllib.error.HTTPError as exc:
            if exc.code != 429:
                m["status"] = f"failed: {exc}"
                break
            time.sleep(20 * (attempt + 1))
        except Exception as exc:
            m["status"] = f"failed: {exc}"
            break
    if blob is None:
        if m["status"] == "to download":
            m["status"] = "failed: too many requests"
        continue
    (target / name).write_bytes(blob)
    m["file"] = name
    m["status"] = "ok"
    total += len(blob)
    time.sleep(4)
(target / "manifest.json").write_text(json.dumps(manifest, indent=1, ensure_ascii=False), encoding="utf-8")
ok = [m for m in manifest if m["status"] == "ok"]
print(f"downloaded {len(ok)} of {len(manifest)} files, {total / 1024:.0f} KB")
for m in manifest:
    if m["status"] != "ok":
        print("not downloaded:", m["code"], m["status"])
print("licences:", sorted({m.get("license", "") for m in ok}))
