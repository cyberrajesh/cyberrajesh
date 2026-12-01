#!/usr/bin/env python3
"""Fill profile/icons.json with simple-icons path data (24x24 viewBox) for every slug the cards use.

Run in the GitHub Action before render.py. Slugs that cannot be found are skipped; the renderer then
draws a short monogram instead of the logo, so a missing brand never breaks a card.
"""
import json, re, urllib.request
from pathlib import Path

HERE = Path(__file__).parent
CFG = json.loads((HERE / "config.json").read_text())
VERSIONS = ["13", "14", "12", "11"]


def get(url):
    return urllib.request.urlopen(url, timeout=20).read().decode("utf8")


def title_slug(title):
    t = title.lower().replace("&", "and").replace("+", "plus").replace(".", "dot")
    return re.sub(r"[^a-z0-9]", "", t)


def wanted():
    slugs = set(CFG["orbit_icons"])
    for ring in CFG["tech_rings"]:
        slugs.update(s for _, s in ring["items"] if s)
    for it in CFG["learning_cards"]:
        slugs.add(it["logo"])
    for pj in CFG["projects"]:
        slugs.update(pj["tech"])
    for lk in CFG["links"]:
        slugs.add(lk["logo"])
    for item in CFG.get("coding_platforms", []):
        if item.get("logo"):
            slugs.add(item["logo"])
    return slugs


def hex_table(version):
    try:
        data = json.loads(get(f"https://cdn.jsdelivr.net/npm/simple-icons@{version}/data/simple-icons.json"))
    except Exception:
        return {}
    return {(i.get("slug") or title_slug(i["title"])): i["hex"] for i in data}


def parse_svg(svg):
    m = re.search(r'<path[^>]*\sd="([^"]+)"', svg)
    return m.group(1) if m else None


def main():
    path = HERE / "icons.json"
    icons = json.loads(path.read_text()) if path.exists() else {}
    missing = []
    tables = {}
    for slug in sorted(wanted()):
        if slug in icons:
            continue
        for v in VERSIONS:
            try:
                d = parse_svg(get(f"https://cdn.jsdelivr.net/npm/simple-icons@{v}/icons/{slug}.svg"))
            except Exception:
                continue
            tables.setdefault(v, hex_table(v))
            hx = tables[v].get(slug)
            if d and hx:
                icons[slug] = {"path": d, "hex": hx}
                break
        else:
            missing.append(slug)
    path.write_text(json.dumps(icons, separators=(",", ":")))
    print(f"icons: {len(icons)} stored, {len(missing)} missing {missing}")


if __name__ == "__main__":
    main()
