#!/usr/bin/env python3
"""Render the animated SVG profile cards into profile/cards/.

Env: GITHUB_TOKEN (live data), STATIC=1 (final frame only, no animation).
Every card is a self-contained SVG: inline <style>, CSS keyframes and SMIL only,
fonts subset with fontTools and embedded as base64 WOFF data URIs.
"""
import base64, io, json, math, os, random, re, sys, urllib.request, urllib.error
from datetime import date, datetime, timedelta
from pathlib import Path
from fontTools.ttLib import TTFont
from fontTools import subset

HERE = Path(__file__).parent
OUT = HERE / "cards"
CFG = json.loads((HERE / "config.json").read_text())
ICONS = json.loads((HERE / "icons.json").read_text()) if (HERE / "icons.json").exists() else {}
STATIC = os.environ.get("STATIC") == "1"
TOKEN = os.environ.get("GITHUB_TOKEN", "")
USER = CFG["username"]

BG, BORDER, TXT, MUT = "#0F1012", "#26292E", "#F3EEE6", "#A29C94"
TANG, BUT, SAGE, BLUSH = "#FF8A3D", "#FFD45C", "#8FD694", "#FFD1DA"
BLUSH = "#FF9EB1"
HEAT = ["#1C1E22", "#2E4429", "#4C7A38", "#8FD694", "#FFD45C", "#FF8A3D"]
W_FULL, W_HALF = 1280, 630

# ---------------------------------------------------------------- fonts
FONTS = {  # key: (fontsource package, file stem, weight, local fallback)
    "b5": ("bricolage-grotesque", "bricolage-grotesque-latin-500-normal", 500, "/usr/share/fonts/truetype/lato/Lato-Medium.ttf"),
    "b7": ("bricolage-grotesque", "bricolage-grotesque-latin-700-normal", 700, "/usr/share/fonts/truetype/lato/Lato-Bold.ttf"),
    "b8": ("bricolage-grotesque", "bricolage-grotesque-latin-800-normal", 800, "/usr/share/fonts/truetype/lato/Lato-Bold.ttf"),
    "m4": ("fragment-mono", "fragment-mono-latin-400-normal", 400, "/usr/share/fonts/truetype/liberation/LiberationMono-Regular.ttf"),
}
FAMILY = {"b5": "Bricolage", "b7": "Bricolage", "b8": "Bricolage", "m4": "Frag"}
_fonts, FONT_NOTES = {}, set()


def font(key):
    if key in _fonts:
        return _fonts[key]
    pkg, stem, _, fallback = FONTS[key]
    cache = HERE / "fonts" / f"{stem}.woff"
    data = None
    if cache.exists():
        data = cache.read_bytes()
    else:
        try:
            url = f"https://cdn.jsdelivr.net/npm/@fontsource/{pkg}@5/files/{stem}.woff"
            data = urllib.request.urlopen(url, timeout=20).read()
            cache.parent.mkdir(exist_ok=True)
            cache.write_bytes(data)
        except Exception as e:  # offline: fall back to a local font, clearly reported
            FONT_NOTES.add(f"{pkg}: download failed ({type(e).__name__}); using local fallback")
    tt = TTFont(io.BytesIO(data)) if data else TTFont(fallback)
    _fonts[key] = tt
    return tt


def tw(text, key, size):
    """Exact text width from the font's hmtx table."""
    tt = font(key)
    cmap, hmtx, upem = tt.getBestCmap(), tt["hmtx"], tt["head"].unitsPerEm
    total = 0
    for ch in text:
        g = cmap.get(ord(ch))
        total += hmtx[g][0] if g else upem * 0.5
    return total / upem * size


def embed(key, chars):
    opts = subset.Options()
    opts.flavor = "woff"
    opts.layout_features = ["kern"]
    opts.name_IDs = []
    opts.notdef_outline = True
    sub = subset.Subsetter(opts)
    tmp = TTFont(io.BytesIO(_raw(key)))
    sub.populate(text="".join(sorted(chars)) or " ")
    sub.subset(tmp)
    tmp.flavor = "woff"
    buf = io.BytesIO()
    tmp.save(buf)
    return base64.b64encode(buf.getvalue()).decode()


def _raw(key):
    b = io.BytesIO()
    font(key).save(b)
    return b.getvalue()


def esc(s):
    return str(s).replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;").replace('"', "&quot;")


# ---------------------------------------------------------------- icons
def icon_info(slug):
    return ICONS.get(slug) if slug else None


def darken(hexcol, floor=0.55):
    h = hexcol.lstrip("#")
    r, g, b = (int(h[i:i + 2], 16) for i in (0, 2, 4))
    lum = (0.299 * r + 0.587 * g + 0.114 * b) / 255
    if lum > floor:
        k = floor / lum
        r, g, b = int(r * k), int(g * k), int(b * k)
    return f"#{r:02X}{g:02X}{b:02X}"


SHORT = {"amazonwebservices": "AWS", "amazonec2": "EC2", "amazons3": "S3", "amazonecr": "ECR", "docker": "Dk", "jenkins": "Jk",
         "git": "Git", "github": "GH", "linux": "Lx", "kalilinux": "Kali", "windows": "Win", "powershell": "PS", "android": "An", "python": "Py", "gmail": "@", "html5": "H5", "css3": "C3", "javascript": "JS", "google": "G"}


def logo(slug, label, x, y, size, color=None, key="b7"):
    """simple-icons path scaled into size x size at (x,y); falls back to a monogram."""
    info = icon_info(slug)
    if info:
        col = color or "#" + info["hex"]
        return f'<path transform="translate({x:.1f} {y:.1f}) scale({size / 24:.4f})" d="{info["path"]}" fill="{col}"/>', ""
    letter = SHORT.get(slug) or (label or "?")[:3]
    fs = size * (.62 if len(letter) <= 2 else .46)
    return (f'<text x="{x + size / 2:.1f}" y="{y + size * (.5 + fs / size * .36):.1f}" text-anchor="middle" font-family="Bricolage" '
            f'font-weight="800" font-size="{fs:.1f}" fill="{color or TXT}">{esc(letter)}</text>'), letter


# ---------------------------------------------------------------- card base
class Card:
    def __init__(self, name, w, h):
        self.name, self.w, self.h = name, w, h
        self.defs, self.body, self.css = [], [], []
        self.chars = {k: set() for k in FONTS}
        self.sample = False

    def txt(self, x, y, s, size, key="b7", fill=TXT, anchor="start", extra="", cls=""):
        self.chars[key].update(s)
        c = f' class="{cls}"' if cls else ""
        self.body.append(
            f'<text x="{x:.1f}" y="{y:.1f}" font-family="{FAMILY[key]}" font-weight="{FONTS[key][2]}" '
            f'font-size="{size}" fill="{fill}" text-anchor="{anchor}"{c} {extra}>{esc(s)}</text>')

    def add(self, s):
        self.body.append(s)

    def render(self):
        if self.sample:
            self.chars["m4"].update("sample data")
        faces = ""
        for k, chars in self.chars.items():
            if chars:
                faces += (f"@font-face{{font-family:'{FAMILY[k]}';font-weight:{FONTS[k][2]};"
                          f"src:url(data:font/woff;base64,{embed(k, chars)}) format('woff');}}")
        base = ("*{box-sizing:border-box}.fx{transform-box:fill-box;transform-origin:center}"
                "@media (prefers-reduced-motion:reduce){*{animation:none!important}.smil{display:none}.still{display:inline!important}}"
                ".still{display:none}")
        if STATIC:
            base += "*{animation:none!important}.smil{display:none}.still{display:inline!important}"
        css = faces + base + "".join(self.css)
        tag = ""
        if self.sample:
            self.chars["m4"].update("sample data")
        out = (f'<svg xmlns="http://www.w3.org/2000/svg" width="{self.w}" height="{self.h}" viewBox="0 0 {self.w} {self.h}" '
               f'role="img" aria-label="{esc(self.name)}"><style>{css}</style><defs>{"".join(self.defs)}</defs>'
               f'<rect x=".5" y=".5" width="{self.w - 1}" height="{self.h - 1}" rx="18" fill="{BG}" stroke="{BORDER}"/>'
               f'{"".join(self.body)}')
        if self.sample:
            out += (f'<text x="{self.w - 20}" y="{self.h - 14}" text-anchor="end" font-family="Frag" font-size="11" '
                    f'fill="{MUT}" opacity=".7">sample data</text>')
        return out + "</svg>"

    def save(self):
        # second pass so the 'sample data' tag glyphs are in the subset
        OUT.mkdir(parents=True, exist_ok=True)
        svg = self.render()
        (OUT / f"{self.name}.svg").write_text(svg, encoding="utf-8")
        print(f"  {self.name}.svg  {len(svg) // 1024} KB")


def anim(name, dur, delay=0, ease="ease-out", count="infinite", fill="both"):
    return f"animation:{name} {dur}s {ease} {delay}s {count} {fill};" if not STATIC else ""


def smil(s):
    return "" if STATIC else s


# ---------------------------------------------------------------- data
def sample_data():
    rnd = random.Random(7)
    today = date.today()
    start = today - timedelta(days=today.weekday() + 1 + 52 * 7)
    days = []
    for i in range(53 * 7):
        d = start + timedelta(days=i)
        if d > today:
            break
        wk = d.weekday() < 5
        n = max(0, int(rnd.gauss(3 if wk else 1, 3))) if rnd.random() < (.62 if wk else .3) else 0
        days.append({"date": d.isoformat(), "count": n, "wd": (d.weekday() + 1) % 7})
    return {
        "sample": True, "name": CFG["name"], "login": USER, "avatar": None, "created": "2025-01-01",
        "followers": 12, "following": 20, "repos": 9, "stars": 14, "prs": 6, "issues": 3, "contributed": 5,
        "commits": 312, "years": 1,
        "total": sum(d["count"] for d in days), "days": days,
        "langs": [("Python", 42, "#FFD45C"), ("HTML", 24, "#FF9EB1"), ("Shell", 16, "#8FD694"),
                  ("Dockerfile", 11, "#FF8A3D"), ("CSS", 7, "#A29C94")],
        "achievements": [("Pull Shark", 2), ("Quickdraw", 1), ("YOLO", 1), ("Starstruck", 1)],
    }


GQL = """query($login:String!){user(login:$login){name login avatarUrl createdAt
followers{totalCount} following{totalCount}
repositories(ownerAffiliations:OWNER,isFork:false,first:100,orderBy:{field:STARGAZERS,direction:DESC}){totalCount
 nodes{stargazerCount languages(first:10,orderBy:{field:SIZE,direction:DESC}){edges{size node{name color}}}}}
repositoriesContributedTo(first:1,contributionTypes:[COMMIT,PULL_REQUEST,ISSUE,REPOSITORY]){totalCount}
pullRequests{totalCount} issues{totalCount}
contributionsCollection{totalCommitContributions restrictedContributionsCount
 contributionCalendar{totalContributions weeks{contributionDays{date contributionCount weekday}}}}}}"""


def fetch_data():
    d = sample_data()
    if not TOKEN:
        print("  no GITHUB_TOKEN: using labelled sample data")
        return d
    try:
        req = urllib.request.Request("https://api.github.com/graphql",
                                     json.dumps({"query": GQL, "variables": {"login": USER}}).encode(),
                                     {"Authorization": f"bearer {TOKEN}", "Content-Type": "application/json"})
        u = json.load(urllib.request.urlopen(req, timeout=30))["data"]["user"]
        days = [{"date": x["date"], "count": x["contributionCount"], "wd": x["weekday"]}
                for w in u["contributionsCollection"]["contributionCalendar"]["weeks"] for x in w["contributionDays"]]
        langs = {}
        for r in u["repositories"]["nodes"]:
            for e in r["languages"]["edges"]:
                n = e["node"]["name"]
                langs.setdefault(n, [0, e["node"]["color"] or MUT])[0] += e["size"]
        tot = sum(v[0] for v in langs.values()) or 1
        pal = [BUT, BLUSH, SAGE, TANG, MUT]
        top = sorted(langs.items(), key=lambda kv: -kv[1][0])[:5]
        created = u["createdAt"][:10]
        d.update(sample=False, name=u["name"] or u["login"], login=u["login"], avatar=u["avatarUrl"], created=created,
                 followers=u["followers"]["totalCount"], following=u["following"]["totalCount"],
                 repos=u["repositories"]["totalCount"], stars=sum(r["stargazerCount"] for r in u["repositories"]["nodes"]),
                 prs=u["pullRequests"]["totalCount"], issues=u["issues"]["totalCount"],
                 contributed=u["repositoriesContributedTo"]["totalCount"],
                 commits=u["contributionsCollection"]["totalCommitContributions"] + u["contributionsCollection"]["restrictedContributionsCount"],
                 years=max(1, (date.today() - date.fromisoformat(created)).days // 365),
                 total=u["contributionsCollection"]["contributionCalendar"]["totalContributions"], days=days,
                 langs=[(n, round(v[0] * 100 / tot), pal[i]) for i, (n, v) in enumerate(top)] or d["langs"])
        d["achievements"] = fetch_achievements() or d["achievements"]
    except Exception as e:
        print(f"  live data failed ({type(e).__name__}: {e}); using labelled sample data")
        d = sample_data()
    return d


def fetch_achievements():
    try:
        html = urllib.request.urlopen(f"https://github.com/{USER}?tab=achievements", timeout=20).read().decode("utf8", "ignore")
        out = []
        for m in re.finditer(r'<h3[^>]*>\s*([^<]+?)\s*</h3>(.{0,500}?)</', html, re.S):
            name = m.group(1).strip()
            tier = re.search(r'x(\d+)', m.group(2))
            if name and len(name) < 30 and (name, int(tier.group(1)) if tier else 1) not in out:
                out.append((name, int(tier.group(1)) if tier else 1))
        return out[:12]
    except Exception:
        return None


def avatar_image(data):
    """returns a PIL image (RGB) of the avatar, or a generated placeholder."""
    from PIL import Image, ImageDraw
    if data["avatar"]:
        try:
            raw = urllib.request.urlopen(f"https://avatars.githubusercontent.com/{USER}?s=240", timeout=20).read()
            return Image.open(io.BytesIO(raw)).convert("RGB").resize((240, 240))
        except Exception:
            pass
    im = Image.new("RGB", (240, 240), "#1C1E22")
    dr = ImageDraw.Draw(im)
    for i in range(240):
        t = i / 240
        dr.line([(0, i), (240, i)], fill=(int(255 * (.35 + .4 * t)), int(138 * (1 - .3 * t) + 60 * t), int(61 + 40 * t)))
    dr.ellipse([70, 40, 170, 140], fill="#F3EEE6")
    dr.pieslice([30, 130, 210, 290], 180, 360, fill="#F3EEE6")
    return im


def levels(days):
    mx = max([d["count"] for d in days] + [1])
    return [0 if d["count"] == 0 else min(5, 1 + int(d["count"] / mx * 4.999)) for d in days]


def streaks(days):
    cur = best = run = 0
    best_rng = cur_rng = None
    start = None
    for i, d in enumerate(days):
        if d["count"] > 0:
            if run == 0:
                start = i
            run += 1
            if run > best:
                best, best_rng = run, (start, i)
        else:
            run = 0
    # current streak: allow today to be empty
    i = len(days) - 1
    if days[i]["count"] == 0:
        i -= 1
    j = i
    while j >= 0 and days[j]["count"] > 0:
        j -= 1
    cur = i - j
    cur_rng = (j + 1, i) if cur else None
    return cur, cur_rng, best, best_rng


def fmt_range(days, rng, year=False):
    if not rng:
        return "no streak yet"
    a, b = (datetime.fromisoformat(days[k]["date"]) for k in rng)
    y = lambda d: f", {d.year}" if year else ""
    return f'{a:%b} {a.day}{y(a)} \u2013 {b:%b} {b.day}{y(b)}'


# ================================================================ cards
def b64jpeg(im, size):
    b = io.BytesIO()
    im.resize((size, size)).save(b, "JPEG", quality=82)
    return base64.b64encode(b.getvalue()).decode()


def small_icon(kind, x, y, color, delay):
    d = {"pin": "M8 1C4.7 1 2 3.6 2 6.8 2 11 8 15 8 15s6-4 6-8.2C14 3.6 11.3 1 8 1zM8 4.6a2.2 2.2 0 1 0 .01 0z",
         "cap": "M8 2 1 5.5 8 9l7-3.5L8 2zM4 8v3.2c0 1 2 2 4 2s4-1 4-2V8",
         "book": "M2 3h5a1 1 0 0 1 1 1v9a2 2 0 0 0-2-2H2V3zM14 3H9a1 1 0 0 0-1 1v9a2 2 0 0 1 2-2h4V3z"}[kind]
    return (f'<g transform="translate({x} {y})"><path d="{d}" pathLength="1" fill="none" stroke="{color}" stroke-width="1.5" '
            f'stroke-linejoin="round" stroke-dasharray="1" style="{anim("draw", 1.4, delay, "ease-out", 1)}"/></g>')


def card_header(D):
    c = Card("header", W_FULL, 440)
    c.sample = D["sample"]
    cx, cy = 250, 220
    img = avatar_image(D)
    # --- keyframes
    c.css.append(
        "@keyframes tile{0%{transform:translate(var(--dx),var(--dy)) rotate(var(--r));opacity:0}18%,30%{transform:none;opacity:1}"
        "38%,68%{transform:none;opacity:0}70%{transform:none;opacity:1}84%,100%{transform:translate(var(--dx),var(--dy)) rotate(var(--r));opacity:0}}"
        "@keyframes photo{0%,27%{opacity:0}38%,68%{opacity:1}70%,100%{opacity:0}}"
        "@keyframes scan{0%,40%{transform:translateX(-130px);opacity:0}42%{opacity:1}50%{transform:translateX(130px);opacity:1}51%,100%{transform:translateX(130px);opacity:0}}"
        "@keyframes spin{to{transform:rotate(360deg)}}@keyframes grow{from{transform:scaleY(0)}}"
        "@keyframes draw{from{stroke-dashoffset:1}to{stroke-dashoffset:0}}@keyframes pulse{50%{opacity:.35}}"
        "@keyframes pop{from{opacity:0;transform:translateY(10px)}to{opacity:1;transform:none}}"
        ".t{" + ("opacity:0;" if STATIC else "") + "transform-box:fill-box;transform-origin:center}"
        ".bar{transform-box:fill-box;transform-origin:50% 100%}.dot{" + anim("pulse", 2, 0, "ease-in-out") + "}")
    # --- halo: 52 weekly bars
    days = D["days"][-364:]
    wk = [sum(x["count"] for x in days[i:i + 7]) for i in range(0, len(days) - 6, 7)][-52:]
    wk = ([0] * (52 - len(wk))) + wk
    mx = max(wk + [1])
    for i, v in enumerate(wk):
        a = -90 + i * 360 / 52
        ln = 6 + 40 * (v / mx)
        col = HEAT[0 if v == 0 else min(5, 1 + int(v / mx * 4.999))]
        if v == 0:
            col = "#2A2D32"
        c.add(f'<g transform="translate({cx} {cy}) rotate({a + 90:.2f})"><rect class="bar" x="-3" y="{-(124 + ln):.1f}" width="6" '
              f'height="{ln:.1f}" rx="3" fill="{col}" style="{anim("grow", 1.1, i * .02, "cubic-bezier(.2,.8,.2,1)", 1)}"/></g>')
    # --- gradient spinning ring
    c.defs.append(f'<linearGradient id="ring" x1="0" y1="0" x2="1" y2="1"><stop offset="0" stop-color="{TANG}"/>'
                  f'<stop offset=".5" stop-color="{BUT}"/><stop offset="1" stop-color="{SAGE}"/></linearGradient>'
                  f'<clipPath id="av"><circle cx="{cx}" cy="{cy}" r="100"/></clipPath>'
                  '<linearGradient id="sweep" x1="0" x2="1"><stop offset="0" stop-color="#fff" stop-opacity="0"/>'
                  '<stop offset=".5" stop-color="#fff" stop-opacity=".45"/><stop offset="1" stop-color="#fff" stop-opacity="0"/></linearGradient>')
    c.add(f'<g style="transform-origin:{cx}px {cy}px;{anim("spin", 12, 0, "linear")}"><circle cx="{cx}" cy="{cy}" r="110" fill="none" '
          f'stroke="url(#ring)" stroke-width="5" stroke-dasharray="520 172" stroke-linecap="round"/></g>')
    # --- avatar: photo + tiles
    c.add(f'<g clip-path="url(#av)"><image href="data:image/jpeg;base64,{b64jpeg(img, 200)}" x="{cx - 100}" y="{cy - 100}" width="200" height="200" '
          f'style="{anim("photo", 14, 0, "ease-in-out")}"/>')
    small = img.resize((24, 24))
    rnd = random.Random(3)
    ts = 200 / 24
    n = 0
    for gy in range(24):
        for gx in range(24):
            px, py = cx - 100 + gx * ts, cy - 100 + gy * ts
            if math.hypot(px + ts / 2 - cx, py + ts / 2 - cy) > 100:
                continue
            r, g, b = small.getpixel((gx, gy))
            n += 1
            c.add(f'<rect class="t" x="{px:.1f}" y="{py:.1f}" width="{ts + .5:.1f}" height="{ts + .5:.1f}" fill="#{r:02x}{g:02x}{b:02x}" '
                  f'style="--dx:{rnd.randint(-160, 160)}px;--dy:{rnd.randint(-160, 160)}px;--r:{rnd.randint(-200, 200)}deg;'
                  f'{anim("tile", 14, rnd.random() * 1.4, "cubic-bezier(.2,.8,.2,1)")}"/>')
    c.add(f'<rect x="{cx - 20}" y="{cy - 100}" width="40" height="200" fill="url(#sweep)" opacity="0" style="{anim("scan", 14, 0, "linear")}"/></g>')
    # --- orbiting logos on a dashed circle
    c.add(f'<circle cx="{cx}" cy="{cy}" r="192" fill="none" stroke="{BORDER}" stroke-dasharray="3 7" stroke-width="1.5"/>')
    orb = []
    ic = CFG["orbit_icons"]
    for i, slug in enumerate(ic):
        a = math.radians(-90 + i * 360 / len(ic))
        x, y = cx + 192 * math.cos(a), cy + 192 * math.sin(a)
        lg, letter = logo(slug, SHORT.get(slug, slug[:2]), x - 11, y - 11, 22, darken("#" + icon_info(slug)["hex"], .75) if icon_info(slug) else TXT)
        if letter:
            c.chars["b8"].update(letter)
        orb.append(f'<g class="cnt" style="transform-origin:{x:.1f}px {y:.1f}px;{anim("spin", 60, 0, "linear")}animation-direction:reverse;">'
                   f'<circle cx="{x:.1f}" cy="{y:.1f}" r="19" fill="#17181B" stroke="{BORDER}"/>{lg}</g>')
    c.add(f'<g style="transform-origin:{cx}px {cy}px;{anim("spin", 60, 0, "linear")}">{"".join(orb)}</g>')
    # --- status bubble
    sw = tw(CFG["status"], "m4", 13) + 38
    c.add(f'<g transform="translate({cx + 70} {cy + 150})"><rect width="{sw:.0f}" height="30" rx="15" fill="#17181B" stroke="{BORDER}"/>'
          f'<circle class="dot" cx="16" cy="15" r="5" fill="{SAGE}"/></g>')
    c.txt(cx + 70 + 28, cy + 150 + 20, CFG["status"], 13, "m4", TXT)
    # --- right column
    X = 520
    c.txt(X, 70, f"~/github $ whoami", 18, "m4", SAGE)
    c.txt(X, 150, D["name"], 70, "b8", TXT)
    ty = 212
    cover_w = 640
    roles = CFG["roles"]
    for i, role in enumerate(roles):
        w = tw(role, "m4", 28)
        a = i * 25
        k = f"ty{i}"
        n_ch = len(role)
        c.css.append(f"@keyframes {k}{{0%,{a}%{{transform:translateX(0)}}{a + 9}%,{a + 21}%{{transform:translateX({w:.1f}px)}}"
                     f"{a + 24.9}%,100%{{transform:translateX(0)}}}}"
                     f"@keyframes {k}o{{0%,{a - .1 if a else 0}%{{opacity:0}}{a + .1}%,{a + 24.9}%{{opacity:1}}{a + 25}%,100%{{opacity:0}}}}")
        c.chars["m4"].update(role)
        first = STATIC and i == 0
        parts = [f'<text x="{X}" y="{ty}" font-family="Frag" font-size="28" fill="{TXT}" font-weight="400">{esc(role)}</text>']
        if not STATIC:
            parts.append(f'<rect x="{X - 2}" y="{ty - 28}" width="{w + 10:.0f}" height="38" fill="{BG}" '
                         f'style="animation:{k} 26s steps({n_ch}) infinite both"/>'
                         f'<rect x="{X}" y="{ty - 24}" width="14" height="30" fill="{TANG}" '
                         f'style="animation:{k} 26s steps({n_ch}) infinite both"/>')
            c.add(f'<g style="animation:{k}o 26s linear infinite both">{"".join(parts)}</g>')
        elif first:
            c.add(parts[0] + f'<rect x="{X + w + 2:.0f}" y="{ty - 24}" width="14" height="30" fill="{TANG}"/>')
    # --- info lines
    rows = [("pin", CFG["location"], SAGE), ("cap", CFG["college"], BUT), ("book", CFG["learning"], BLUSH)]
    for i, (k, t, col) in enumerate(rows):
        y = 262 + i * 34
        c.add(small_icon(k, X, y - 14, col, .6 + i * .25))
        c.txt(X + 28, y, t, 20, "b5", TXT)
    # --- stats
    stats = [(D["followers"], "followers", TANG), (D["stars"], "stars", BUT), (D["repos"], "repos", SAGE),
             (D["total"], "contributions this year", BLUSH)]
    x = X
    for v, lab, col in stats:
        c.txt(x, 392, f"{v:,}", 38, "b8", col)
        c.txt(x, 418, lab, 13, "m4", MUT)
        x += max(tw(f"{v:,}", "b8", 38), tw(lab, "m4", 13)) + 44
    c.save()


def card_about(D):
    c = Card("about", W_FULL, 560)
    c.add(f'<rect x="0" y="0" width="{W_FULL}" height="76" rx="18" fill="#17181B"/><rect x="0" y="58" width="{W_FULL}" height="18" fill="#17181B"/>'
          f'<line x1="0" y1="76" x2="{W_FULL}" y2="76" stroke="{BORDER}"/>')
    img = avatar_image(D)
    c.defs.append('<clipPath id="mini"><circle cx="64" cy="38" r="22"/></clipPath>')
    c.add(f'<image href="data:image/jpeg;base64,{b64jpeg(img, 48)}" x="42" y="16" width="44" height="44" clip-path="url(#mini)"/>'
          f'<circle cx="82" cy="56" r="6" fill="{SAGE}" stroke="#17181B" stroke-width="3"/>')
    c.txt(108, 36, D["name"], 20, "b7", TXT)
    c.txt(108, 58, "online \u00b7 usually replies in a commit", 13, "m4", SAGE)
    chat = CFG["chat"]
    items = []
    for q, a in chat:
        items += [("q", q), ("a", a)]
    n = len(items)
    cyc, slot = 22.0, 22.0 / (n + 1)
    c.css.append("@keyframes dots{0%,100%{transform:translateY(0);opacity:.35}50%{transform:translateY(-5px);opacity:1}}")
    y = 112
    fs = 21
    for i, (side, t) in enumerate(items):
        wdt = tw(t, "b5", fs) + 44
        h = 46
        x = 40 if side == "q" else W_FULL - 40 - wdt
        fill, col = ("#1E2024", TXT) if side == "q" else (TANG, "#1A1208")
        t0 = i * slot / cyc * 100
        t1 = t0 + 2.2
        tend = 96
        k = f"m{i}"
        # dots show between t0 and t1, bubble from t1 to end of loop
        c.css.append(f"@keyframes {k}d{{0%,{t0:.2f}%{{opacity:0}}{t0 + .3:.2f}%,{t1:.2f}%{{opacity:1}}{t1 + .2:.2f}%,100%{{opacity:0}}}}"
                     f"@keyframes {k}b{{0%,{t1:.2f}%{{opacity:0;transform:translateY(8px) scale(.96)}}{t1 + 1.2:.2f}%,{tend}%{{opacity:1;transform:none}}"
                     f"{tend + 3}%,100%{{opacity:0;transform:none}}}}")
        c.add(f'<g class="fx" style="{"" if STATIC else f"animation:{k}b {cyc}s ease-out infinite both;"}">'
              f'<rect x="{x:.0f}" y="{y}" width="{wdt:.0f}" height="{h}" rx="23" fill="{fill}"/></g>')
        c.txt(x + 22, y + 30, t, fs, "b5", col, extra=f'class="fx" style="{"" if STATIC else f"animation:{k}b {cyc}s ease-out infinite both;"}"')
        if not STATIC:
            dx = x + 18 if side == "q" else x + 18
            dots = "".join(f'<circle cx="{dx + 12 * j + 8:.0f}" cy="{y + 23}" r="4" fill="{MUT}" style="animation:dots .9s ease-in-out {j * .15}s infinite"/>' for j in range(3))
            c.add(f'<g style="animation:{k}d {cyc}s linear infinite both"><rect x="{x:.0f}" y="{y}" width="64" height="{h}" rx="23" fill="#1E2024"/>{dots}</g>')
        y += 62 if i % 2 == 0 else 74
    c.h = y + 10
    c.save()



# ---------------------------------------------------------------- tech stack (3D rings)
def ball(c, cid, slug, label, r, brand):
    """glossy cream 3D ball with a brand coloured logo; returns svg group centred on 0,0"""
    col = darken("#" + icon_info(slug)["hex"], .5) if icon_info(slug) else brand
    lg, letter = logo(slug, label, -r * .5, -r * .5, r, col)
    if letter:
        c.chars["b8"].update(letter)
    return (f'<ellipse cx="0" cy="{r * 1.05:.1f}" rx="{r * .8:.1f}" ry="{r * .2:.1f}" fill="#000" opacity=".35"/>'
           f'<circle r="{r:.1f}" fill="url(#ballg)" stroke="#8C8272" stroke-width="1"/>'
           f'<ellipse cx="{-r * .3:.1f}" cy="{-r * .42:.1f}" rx="{r * .38:.1f}" ry="{r * .22:.1f}" fill="#fff" opacity=".75"/>{lg}')


def card_techstack(D):
    c = Card("techstack", W_FULL, 540)
    cx, cy = 640, 300
    c.defs.append('<radialGradient id="ballg" cx=".35" cy=".3" r=".85"><stop offset="0" stop-color="#FFFFFF"/><stop offset=".55" stop-color="#E4DCCD"/>'
                  '<stop offset="1" stop-color="#B7AD9E"/></radialGradient>')
    c.txt(40, 58, "tech stack", 26, "b8", TXT)
    c.txt(40, 84, "tools I have used in projects and at work", 14, "m4", MUT)
    rings = CFG["tech_rings"]
    geo = [(430, 92, 0), (300, 66, 0), (170, 40, 0)]  # a, b, y offset
    geo = [(430, 62, 190), (340, 52, 318), (250, 40, 436)]
    DUR = 36
    still = []
    for ri, ring in enumerate(rings):
        a, b, ycen = geo[ri]
        n = len(ring["items"])
        direction = 1 if ri % 2 == 0 else -1
        c.add(f'<ellipse cx="{cx}" cy="{ycen}" rx="{a}" ry="{b}" fill="none" stroke="{ring["color"]}" stroke-opacity=".28" stroke-dasharray="2 8" stroke-width="2"/>')
        c.txt(40, ycen + 4, ring["title"], 13, "m4", ring["color"])
        path = (f"M{cx + a},{ycen} " + (f"A{a},{b} 0 1 {1 if direction == 1 else 0} {cx - a},{ycen} A{a},{b} 0 1 {1 if direction == 1 else 0} {cx + a},{ycen}"))
        back, front = [], []
        for i, (label, slug) in enumerate(ring["items"]):
            phase = DUR * i / n
            r = 26 if ri < 2 else 24
            g = ball(c, f"{ri}{i}", slug, label, r, darken(ring["color"], .45))
            # depth cues sampled over the loop: scale and opacity follow sin (front = bottom of the ellipse)
            K = 24
            sc, op = [], []
            for k in range(K + 1):
                th = 2 * math.pi * k / K * direction
                depth = math.sin(th)  # +1 front (bottom), -1 back
                sc.append(f"{.72 + .38 * (depth + 1) / 2:.3f}")
                op.append(f"{.45 + .55 * (depth + 1) / 2:.3f}")
            kt = ";".join(f"{k / K:.4f}" for k in range(K + 1))
            def mover(inner):
                return (f'<g class="smil"><g><animateMotion dur="{DUR}s" repeatCount="indefinite" begin="-{phase:.2f}s" path="{path}"/>'
                        f'<g><animateTransform attributeName="transform" type="scale" dur="{DUR}s" repeatCount="indefinite" begin="-{phase:.2f}s" '
                        f'values="{";".join(sc)}" keyTimes="{kt}"/><animate attributeName="opacity" dur="{DUR}s" repeatCount="indefinite" '
                        f'begin="-{phase:.2f}s" values="{";".join(op)}" keyTimes="{kt}"/>{inner}</g></g></g>')
            if not STATIC:
                back.append(mover(g)); front.append(mover(g))
            ang = 2 * math.pi * i / n + math.pi / 2 * .5
            still.append(f'<g transform="translate({cx + a * math.cos(ang):.1f} {ycen + b * math.sin(ang):.1f})">{g}</g>')
        c.defs.append(f'<clipPath id="bk{ri}"><rect x="0" y="0" width="{W_FULL}" height="{ycen}"/></clipPath>'
                      f'<clipPath id="fr{ri}"><rect x="0" y="{ycen}" width="{W_FULL}" height="{c.h}"/></clipPath>')
        c.add(f'<g clip-path="url(#bk{ri})">{"".join(back)}</g>')
        c.ring_front = getattr(c, "ring_front", []) + [f'<g clip-path="url(#fr{ri})">{"".join(front)}</g>']
    c.add("".join(c.ring_front))
    c.add(f'<g class="still">{"".join(still)}</g>')
    c.save()


# ---------------------------------------------------------------- stats (isometric bars + coin) and languages (3D donut)
def iso(x, y, z, ox, oy):
    """simple isometric projection, returns screen coordinates"""
    return ox + (x - y) * .866, oy + (x + y) * .5 - z


def rank_of(D):
    score = D["commits"] * .3 + D["prs"] * 4 + D["issues"] * 2 + D["stars"] * 3 + D["followers"] * 2 + D["repos"] * 2 + D["contributed"] * 3
    for lab, th in (("S", 1500), ("A+", 900), ("A", 500), ("A-", 300), ("B+", 150)):
        if score >= th:
            return lab, score
    return "B", score


def card_stats(D):
    c = Card("stats", W_HALF, 440)
    c.sample = D["sample"]
    c.txt(32, 52, "github stats", 24, "b8", TXT)
    items = [("commits", D["commits"], TANG), ("PRs", D["prs"], BUT), ("issues", D["issues"], SAGE),
             ("stars", D["stars"], BLUSH), ("repos", D["repos"], TANG), ("followers", D["followers"], BUT)]
    c.css.append("@keyframes rise{from{transform:scaleY(0)}}@keyframes pop{0%,55%{opacity:0;transform:translateY(8px)}75%,100%{opacity:1;transform:none}}"
                 "@keyframes flip{0%,70%{transform:scaleX(1)}85%{transform:scaleX(-1)}100%{transform:scaleX(1)}}"
                 "@keyframes float{50%{transform:translateY(-6px)}}")
    mx = math.log10(max(v for _, v, _ in items) + 1) or 1
    base = 326
    c.add(f'<polygon points="30,{base - 16} 440,{base - 16} 462,{base + 20} 52,{base + 20}" fill="#15161A" stroke="{BORDER}"/>')
    for i, (lab, v, col) in enumerate(items):
        h = 26 + 150 * math.log10(v + 1) / mx
        bx = 56 + i * 66
        by = base
        top = f"{bx},{by - h} {bx + 18},{by - h - 10} {bx + 36},{by - h} {bx + 18},{by - h + 10}"
        left = f"{bx},{by - h} {bx + 18},{by - h + 10} {bx + 18},{by + 10} {bx},{by}"
        right = f"{bx + 36},{by - h} {bx + 18},{by - h + 10} {bx + 18},{by + 10} {bx + 36},{by}"
        c.add(f'<g style="transform-box:fill-box;transform-origin:50% 100%;{anim("rise", 1.2, i * .12, "cubic-bezier(.2,.8,.2,1)", 1)}">'
              f'<polygon points="{left}" fill="{col}" opacity=".78"/><polygon points="{right}" fill="{col}" opacity=".55"/>'
              f'<polygon points="{top}" fill="{col}"/></g>')
        c.add(f'<text x="{bx + 18}" y="{by - h - 20}" text-anchor="middle" font-family="Bricolage" font-weight="800" font-size="18" fill="{TXT}" '
              f'style="{anim("pop", 6, i * .12, "ease-out", 1)}">{v:,}</text>')
        c.chars["b8"].update(f"{v:,}")
        c.txt(bx + 18, base + 46, lab, 12, "m4", MUT, "middle")
    # rank coin
    rk, score = rank_of(D)
    kx, ky = 536, 190
    c.defs.append('<radialGradient id="coin" cx=".35" cy=".3" r=".9"><stop offset="0" stop-color="#FFF1B0"/><stop offset=".5" stop-color="#FFD45C"/>'
                  '<stop offset="1" stop-color="#B8801C"/></radialGradient>')
    c.add(f'<g style="{anim("float", 4, 0, "ease-in-out")}"><g class="fx" style="{anim("flip", 6, 0, "ease-in-out")}">'
          f'<ellipse cx="{kx}" cy="{ky + 62}" rx="46" ry="9" fill="#000" opacity=".35"/>'
          f'<circle cx="{kx}" cy="{ky + 7}" r="52" fill="#8A5E12"/><circle cx="{kx}" cy="{ky}" r="52" fill="url(#coin)" stroke="#E0A93A" stroke-width="2"/>'
          f'<circle cx="{kx}" cy="{ky}" r="41" fill="none" stroke="#B8801C" stroke-width="2" stroke-dasharray="2 5"/></g></g>')
    c.txt(kx, ky + 15, rk, 44, "b8", "#4A3208", "middle", extra='opacity=".95"')
    c.txt(kx, ky + 96, "rank", 13, "m4", MUT, "middle")
    c.txt(32, 414, "ranked from commits, PRs, issues, stars and followers", 12, "m4", MUT)
    c.save()


def card_languages(D):
    c = Card("languages", W_HALF, 440)
    c.sample = D["sample"]
    c.txt(32, 52, "most used languages", 24, "b8", TXT)
    c.css.append("@keyframes drop{0%{transform:translateY(-34px);opacity:0}30%,100%{transform:none;opacity:1}}"
                 "@keyframes lift{0%,60%{transform:none}70%,85%{transform:translateY(-14px)}95%,100%{transform:none}}")
    cx, cy, rx, ry, ri, depth = 190, 230, 128, 62, 70, 26
    langs = D["langs"]
    tot = sum(p for _, p, _ in langs) or 1
    a = -math.pi / 2
    slices = []
    for name, pct, col in langs:
        da = 2 * math.pi * pct / tot
        slices.append((name, pct, col, a, a + da))
        a += da

    def pt(rxx, ryy, ang, dy=0):
        return cx + rxx * math.cos(ang), cy + ryy * math.sin(ang) + dy

    def arc(a0, a1, dy=0):
        n = max(2, int((a1 - a0) / .08))
        outer = [pt(rx, ry, a0 + (a1 - a0) * k / n, dy) for k in range(n + 1)]
        inner = [pt(ri, ri * ry / rx, a0 + (a1 - a0) * k / n, dy) for k in range(n, -1, -1)]
        return outer, inner

    for i, (name, pct, col, a0, a1) in enumerate(slices):
        # extruded front wall: only angles in the lower half (sin > 0) face the viewer
        w0, w1 = max(a0, 0), min(a1, math.pi)
        if a1 > 2 * math.pi - 1e-6 or a0 < 0:
            pass
        # normalise angle into [0, 2pi) for wall detection
        wall = ""
        for lo, hi in ((0, math.pi), (2 * math.pi, 3 * math.pi)):
            s0, s1 = max(a0 + math.pi / 2 + math.pi / 2, lo), min(a1 + math.pi / 2 + math.pi / 2, hi)
            # shift so that angle measured from +x axis 0..2pi
        A0, A1 = a0 % (2 * math.pi), (a1 - 1e-9) % (2 * math.pi)
        spans = [(A0, A1)] if A0 <= A1 else [(A0, 2 * math.pi), (0, A1)]
        for s0, s1 in spans:
            f0, f1 = max(s0, 0), min(s1, math.pi)
            if f1 - f0 > 1e-4:
                o_top, _ = arc(f0, f1)
                o_bot = [(x, y + depth) for x, y in o_top]
                poly = o_top + o_bot[::-1]
                wall += f'<polygon points="{" ".join(f"{x:.1f},{y:.1f}" for x, y in poly)}" fill="{darken(col, .3)}"/>'
        outer, inner = arc(a0, a1)
        top = " ".join(f"{x:.1f},{y:.1f}" for x, y in outer + inner)
        top_lift = (anim("lift", 9, 0, "ease-in-out") if i == 0 else "")
        c.add(f'<g class="fx" style="{anim("drop", 1.1, i * .18, "cubic-bezier(.2,.8,.2,1)", 1)}"><g style="{top_lift}">{wall}'
              f'<polygon points="{top}" fill="{col}" stroke="{BG}" stroke-width="2" stroke-linejoin="round"/></g></g>')
    # legend
    ly = 150
    for name, pct, col, *_ in slices:
        c.add(f'<rect x="392" y="{ly - 13}" width="14" height="14" rx="4" fill="{col}"/>')
        c.txt(416, ly, name, 17, "b7", TXT)
        c.txt(W_HALF - 32, ly, f"{round(pct * 100 / tot)}%", 17, "m4", MUT, "end")
        ly += 36
    c.txt(32, 410, "by bytes of code in my own repositories", 12, "m4", MUT)
    c.save()



# ---------------------------------------------------------------- streak
def card_streak(D):
    c = Card("streak", W_FULL, 316)
    c.sample = D["sample"]
    days = D["days"]
    cur, cur_r, best, best_r = streaks(days)
    c.css.append("@keyframes flame{0%,100%{transform:scale(1,1) rotate(-2deg)}50%{transform:scale(1.07,1.12) rotate(2deg)}}"
                 "@keyframes ringdraw{from{stroke-dashoffset:var(--len)}}@keyframes count{from{opacity:0;transform:translateY(10px)}}")
    cols = [(W_FULL / 6, "total contributions", f"{D['total']:,}", fmt_range(days, (0, len(days) - 1), True), BUT),
            (W_FULL / 2, "current streak", str(cur), fmt_range(days, cur_r), TANG),
            (W_FULL * 5 / 6, "longest streak", str(best), fmt_range(days, best_r), SAGE)]
    for x, lab, val, rng, col in cols:
        c.txt(x, 166, val, 72, "b8", col, "middle", extra=f'style="{anim("count", 1, .2, "ease-out", 1)}"')
        c.txt(x, 262, lab, 20, "b7", TXT, "middle")
        c.txt(x, 288, rng, 14, "m4", MUT, "middle")
    for x in (W_FULL / 3, W_FULL * 2 / 3):
        c.add(f'<line x1="{x}" y1="70" x2="{x}" y2="270" stroke="{BORDER}"/>')
    # current streak: progress ring toward the longest streak, flame above
    cx, cy, r = W_FULL / 2, 142, 84
    circ = 2 * math.pi * r
    frac = min(1, cur / max(best, 1))
    c.add(f'<circle cx="{cx}" cy="{cy}" r="{r}" fill="none" stroke="#1E2024" stroke-width="8"/>'
          f'<circle cx="{cx}" cy="{cy}" r="{r}" fill="none" stroke="{TANG}" stroke-width="8" stroke-linecap="round" '
          f'stroke-dasharray="{circ:.1f}" stroke-dashoffset="{circ * (1 - frac):.1f}" transform="rotate(-90 {cx} {cy})" '
          f'style="--len:{circ:.1f};{anim("ringdraw", 1.6, 0, "ease-out", 1)}"/>')
    c.add(f'<g class="fx" style="transform-origin:{cx}px {cy - 50}px;{anim("flame", 1.6, 0, "ease-in-out")}">'
          f'<path transform="translate({cx - 14} {cy - 76})" d="M14 0c3 7 11 11 11 21 0 7-5 12-11 12S3 28 3 21c0-4 2-7 4-9 0 4 2 6 4 6C9 11 11 5 14 0z" fill="{TANG}"/>'
          f'<path transform="translate({cx - 14} {cy - 76})" d="M14 15c1 4 6 6 6 11 0 4-3 7-6 7s-6-3-6-7c0-3 2-5 3-6 0 2 1 3 2 3 0-3 0-5 1-8z" fill="{BUT}"/></g>')
    c.txt(40, 52, "streak", 24, "b8", TXT)
    c.save()


# ---------------------------------------------------------------- contribution tetris
def card_tetris(D):
    days = D["days"]
    lv = levels(days)
    weeks = [[] for _ in range(53)]
    start_wd = days[0]["wd"]
    for i, (d, l) in enumerate(zip(days, lv)):
        weeks[(i + start_wd) // 7].append((d, l, (i + start_wd) % 7))
    weeks = [w for w in weeks if w]
    nw = len(weeks)
    cs, gap = 17, 4.5
    gx, gy = 70, 150
    H = 400
    c = Card("tetris", W_FULL, H)
    c.sample = D["sample"]
    gw = nw * (cs + gap)
    CY = 16.0
    c.css.append("@keyframes tdrop{0%{transform:translateY(-300px);opacity:0}"
                 "var(--a){transform:translateY(-300px);opacity:0}"
                 "var(--b){transform:translateY(0);opacity:1}}")
    # keyframes are built per column so percentages can be fixed numbers
    colpct = lambda k: 2 + 44 * k / max(nw - 1, 1)
    for k in range(nw):
        a = colpct(k); b = a + 2.2; bn = b + 1.2
        c.css.append(f"@keyframes cl{k}{{0%,{a:.2f}%{{transform:translateY(-280px);opacity:0}}{b:.2f}%{{transform:translateY(5px);opacity:1}}"
                     f"{bn:.2f}%,70%{{transform:none;opacity:1}}79%{{transform:scale(1.35);opacity:1}}86%,100%{{transform:scale(0);opacity:0}}}}")
    c.css.append(".cell{transform-box:fill-box;transform-origin:center}")
    c.css.append(f"@keyframes trolley{{0%{{transform:translateX(0)}}{colpct(nw - 1) + 3:.2f}%{{transform:translateX({gw - cs - gap:.1f}px)}}"
                 f"72%{{transform:translateX({gw - cs - gap:.1f}px)}}88%,100%{{transform:translateX(0)}}}}"
                 "@keyframes today{0%,48%{opacity:0}52%,60%{opacity:1}64%{opacity:.3}68%,74%{opacity:1}78%,100%{opacity:0}}@keyframes sweep{0%{transform:translateX(-120px)}100%{transform:translateX(" + str(int(gw) + 120) + "px)}}"
                 "@keyframes tip{0%,50%{opacity:0}56%,70%{opacity:1}76%,100%{opacity:0}}")
    c.txt(40, 56, "contribution tetris", 24, "b8", TXT)
    c.txt(40, 82, f"{D['total']:,} contributions in the last year", 14, "m4", MUT)
    # gantry crane: rail, trolley, cable, claw holding a block
    rail_y = 108
    c.add(f'<rect x="{gx - 14}" y="{rail_y}" width="{gw + 28}" height="8" rx="4" fill="#2A2D32"/>'
          f'<rect x="{gx - 14}" y="{rail_y - 4}" width="8" height="{gy - rail_y + 8 * 7 * 3}" fill="#2A2D32" opacity=".0"/>')
    c.add(f'<g style="{anim("trolley", 16, 0, "linear")}"><g transform="translate({gx} 0)">'
          f'<rect x="-9" y="{rail_y - 6}" width="30" height="16" rx="3" fill="{BUT}"/>'
          f'<line x1="6" y1="{rail_y + 10}" x2="6" y2="{gy - 22}" stroke="{MUT}" stroke-width="2"/>'
          f'<path d="M-2 {gy - 22} h16 l-3 12 h-10z" fill="{BUT}"/><rect x="-1" y="{gy - 10}" width="14" height="10" rx="2" fill="{TANG}"/></g></g>')
    # grid
    mask_id = "sw"
    c.defs.append(f'<linearGradient id="swg" x1="0" x2="1"><stop offset="0" stop-color="#fff" stop-opacity="0"/><stop offset=".5" stop-color="#fff" stop-opacity=".9"/>'
                  f'<stop offset="1" stop-color="#fff" stop-opacity="0"/></linearGradient>'
                  f'<mask id="{mask_id}"><rect x="0" y="0" width="{W_FULL}" height="{H}" fill="#000"/>'
                  f'<g style="{anim("sweep", 16, 0, "linear")}"><rect x="{gx - 100}" y="{gy - 10}" width="90" height="{7 * (cs + gap) + 20}" fill="url(#swg)"/></g></mask>')
    best = max(range(len(days)), key=lambda i: days[i]["count"])
    tip = None
    cells = []
    for k, w in enumerate(weeks):
        for d, l, wd in w:
            x, y = gx + k * (cs + gap), gy + wd * (cs + gap)
            col = HEAT[l]
            is_today = d["date"] == days[-1]["date"]
            cells.append(f'<rect class="cell" x="{x:.1f}" y="{y:.1f}" width="{cs}" height="{cs}" rx="4" fill="{col}" style="{"" if STATIC else f"animation:cl{k} 16s cubic-bezier(.3,1.4,.5,1) infinite both;"}"/>')
            if d["date"] == days[best]["date"]:
                tip = (x + cs / 2, y)
            if is_today:
                cells.append(f'<rect x="{x - 2:.1f}" y="{y - 2:.1f}" width="{cs + 4}" height="{cs + 4}" rx="6" fill="none" stroke="{TXT}" stroke-width="2" style="{anim("today", 16, 0, "ease-in-out")}"/>')
    c.add("".join(cells))
    if not STATIC:
        white = "".join(f'<rect x="{gx + k * (cs + gap):.1f}" y="{gy + wd * (cs + gap):.1f}" width="{cs}" height="{cs}" rx="4" fill="#fff"/>'
                        for k, w in enumerate(weeks) for d, l, wd in w if l)
        c.add(f'<g mask="url(#{mask_id})" opacity=".5">{white}</g>')
    # busiest day tooltip
    if tip and not STATIC:
        label = f"{days[best]['count']} contributions"
        tw_ = tw(label, "m4", 13) + 20
        tx = min(max(tip[0] - tw_ / 2, 10), W_FULL - tw_ - 10)
        c.add(f'<g style="{anim("tip", 16, 0, "ease-out")}"><rect x="{tx:.0f}" y="{tip[1] - 38:.0f}" width="{tw_:.0f}" height="26" rx="8" fill="{TXT}"/>'
              f'<path d="M{tip[0] - 6:.0f} {tip[1] - 12:.0f} h12 l-6 7z" fill="{TXT}"/></g>')
        c.txt(tx + tw_ / 2, tip[1] - 20, label, 13, "m4", "#1A1208", "middle", extra=f'style="{anim("tip", 16, 0, "ease-out")}"')
    # labels
    seen, last = set(), -9
    for k, w in enumerate(weeks):
        m = datetime.fromisoformat(w[-1][0]["date"]).strftime("%b")
        if m not in seen and k - last >= 4 and k + 3 < nw:
            seen.add(m)
            last = k
            c.txt(gx + k * (cs + gap), gy - 16, m, 12, "m4", MUT)
    for r_, lab in ((1, "Mon"), (3, "Wed"), (5, "Fri")):
        c.txt(gx - 12, gy + r_ * (cs + gap) + 13, lab, 11, "m4", MUT, "end")
    # legend
    lx = W_FULL - 40 - (6 * 22 + 84)
    ly = gy + 7 * (cs + gap) + 30
    c.txt(lx - 10, ly + 12, "Less", 12, "m4", MUT, "end")
    for i, col in enumerate(HEAT):
        c.add(f'<rect x="{lx + i * 22}" y="{ly}" width="16" height="16" rx="4" fill="{col}"/>')
    c.txt(lx + 6 * 22 + 4, ly + 12, "More", 12, "m4", MUT)
    c.save()



# ---------------------------------------------------------------- activity ribbon (last 60 days)
def card_activity(D):
    c = Card("activity", W_FULL, 420)
    c.sample = D["sample"]
    days = D["days"][-60:]
    vals = [d["count"] for d in days]
    mx = max(vals + [1])
    c.txt(40, 56, "contribution activity", 24, "b8", TXT)
    c.txt(40, 82, "last 60 days, taller means more contributions", 14, "m4", MUT)
    x0, floor, step, dx, dy, hmax = 96, 350, 17.5, 36, -22, 170
    pts = [(x0 + i * step, floor - 8 - hmax * v / mx) for i, v in enumerate(vals)]
    # smooth the ridge a little so the ribbon reads as a ribbon
    sm = [(p[0], (pts[max(i - 1, 0)][1] + 2 * p[1] + pts[min(i + 1, len(pts) - 1)][1]) / 4) for i, p in enumerate(pts)]
    c.defs.append(f'<linearGradient id="face" x1="0" y1="0" x2="0" y2="1"><stop offset="0" stop-color="{TANG}"/><stop offset="1" stop-color="{TANG}" stop-opacity=".05"/></linearGradient>')
    c.css.append("@keyframes ribbon{from{transform:scaleY(0)}}.rb{transform-box:view-box;transform-origin:0 " + str(floor) + "px}")
    # floor grid
    c.add(f'<polygon points="{x0 - 20},{floor} {x0 + 60 * step + 20},{floor} {x0 + 60 * step + 20 + dx},{floor + dy} {x0 - 20 + dx},{floor + dy}" fill="#14151A" stroke="{BORDER}"/>')
    for i in range(0, 61, 5):
        c.add(f'<line x1="{x0 + i * step:.1f}" y1="{floor}" x2="{x0 + i * step + dx:.1f}" y2="{floor + dy}" stroke="{BORDER}"/>')
    for k in (1, 2):
        yy = floor + dy * k / 3
        c.add(f'<line x1="{x0 - 20 + dx * k / 3:.1f}" y1="{yy:.1f}" x2="{x0 + 60 * step + 20 + dx * k / 3:.1f}" y2="{yy:.1f}" stroke="{BORDER}"/>')
    # ribbon
    g = []
    front = " ".join(f"{x:.1f},{y:.1f}" for x, y in sm) + f" {sm[-1][0]:.1f},{floor} {sm[0][0]:.1f},{floor}"
    g.append(f'<polygon points="{front}" fill="url(#face)"/>')
    for i in range(len(sm) - 1):
        (xa, ya), (xb, yb) = sm[i], sm[i + 1]
        t = 1 - (min(ya, yb) - (floor - 8 - hmax)) / hmax  # 0 low .. 1 high
        t = max(0, min(1, t))
        r1, g1, b1 = (int(BUT[k:k + 2], 16) for k in (1, 3, 5))
        r2, g2, b2 = (int(TANG[k:k + 2], 16) for k in (1, 3, 5))
        col = f"#{int(r1 + (r2 - r1) * t):02x}{int(g1 + (g2 - g1) * t):02x}{int(b1 + (b2 - b1) * t):02x}"
        g.append(f'<polygon points="{xa:.1f},{ya:.1f} {xb:.1f},{yb:.1f} {xb + dx:.1f},{yb + dy:.1f} {xa + dx:.1f},{ya + dy:.1f}" fill="{col}" stroke="{col}" stroke-width=".8" stroke-linejoin="round"/>')
    g.append(f'<polyline points="{" ".join(f"{x:.1f},{y:.1f}" for x, y in sm)}" fill="none" stroke="{BUT}" stroke-width="2.5" stroke-linejoin="round"/>')
    c.add(f'<g class="rb" style="{anim("ribbon", 1.6, 0, "cubic-bezier(.2,.8,.2,1)", 1)}">{"".join(g)}</g>')
    # dot riding the ridge
    ridge = "M" + " L".join(f"{x:.1f},{y:.1f}" for x, y in sm)
    c.add(f'<g class="smil"><circle r="7" fill="{TXT}" stroke="{TANG}" stroke-width="3"><animateMotion dur="9s" repeatCount="indefinite" path="{ridge}"/></circle></g>')
    pk = max(range(len(vals)), key=lambda i: vals[i])
    px, py = sm[pk]
    label = f"peak {vals[pk]}"
    wd = tw(label, "m4", 13) + 20
    c.add(f'<g><rect x="{px - wd / 2:.0f}" y="{py - 52:.0f}" width="{wd:.0f}" height="26" rx="8" fill="{TXT}"/><path d="M{px - 6:.0f} {py - 26:.0f} h12 l-6 7z" fill="{TXT}"/></g>')
    c.txt(px, py - 34, label, 13, "m4", "#1A1208", "middle")
    c.txt(x0, floor + 34, days[0]["date"], 12, "m4", MUT)
    c.txt(x0 + 60 * step, floor + 34, days[-1]["date"], 12, "m4", MUT, "end")
    c.save()


# ---------------------------------------------------------------- trophy cabinet
METALS = {"gold": ("#FFF0B0", "#E0A93A", "#8A5E12", "G"), "silver": ("#FFFFFF", "#B5B8BD", "#5E6168", "S"),
          "bronze": ("#F7C79E", "#C57A44", "#6E3F1D", "B"), "none": ("#4A4D52", "#33363B", "#1E2024", "")}


def tier(v, th):
    if v >= th[2]:
        return "gold", None
    if v >= th[1]:
        return "silver", th[2]
    if v >= th[0]:
        return "bronze", th[1]
    return "none", th[0]


def card_trophies(D):
    c = Card("trophies", W_FULL, 440)
    c.sample = D["sample"]
    c.txt(40, 56, "trophy cabinet", 24, "b8", TXT)
    c.txt(40, 82, "ranked automatically from my GitHub numbers", 14, "m4", MUT)
    items = [("commits", D["commits"], (100, 500, 1500)), ("stars", D["stars"], (1, 10, 50)), ("pull requests", D["prs"], (1, 10, 50)),
             ("repos", D["repos"], (1, 10, 30)), ("followers", D["followers"], (1, 10, 50)), ("issues", D["issues"], (1, 10, 30)),
             ("years", D["years"], (1, 3, 6))]
    c.css.append("@keyframes spot{50%{opacity:.5}}@keyframes shine{0%,100%{transform:translateX(0)}50%{transform:translateX(6px)}}")
    slot = (W_FULL - 80) / len(items)
    for i, (lab, v, th) in enumerate(items):
        cx = 40 + slot * (i + .5)
        tr, nxt = tier(v, th)
        hi, mid, lo, letter = METALS[tr]
        gid = f"m{i}"
        c.defs.append(f'<linearGradient id="{gid}" x1="0" x2=".5" spreadMethod="reflect"><stop offset="0" stop-color="{lo}"/><stop offset=".35" stop-color="{hi}"/>'
                      f'<stop offset=".7" stop-color="{mid}"/><stop offset="1" stop-color="{lo}"/>'
                      + smil('<animateTransform attributeName="gradientTransform" type="translate" from="0 0" to="1 0" dur="6s" repeatCount="indefinite"/>')
                      + f'</linearGradient><linearGradient id="cone{i}" x1="0" y1="0" x2="0" y2="1"><stop offset="0" stop-color="{mid}" stop-opacity=".35"/>'
                      f'<stop offset="1" stop-color="{mid}" stop-opacity="0"/></linearGradient>')
        top = 112
        c.add(f'<polygon points="{cx - 20},{top} {cx + 20},{top} {cx + 74},{top + 230} {cx - 74},{top + 230}" fill="url(#cone{i})" style="{anim("spot", 5, i * .5, "ease-in-out")}"/>')
        # pedestal (3D box)
        pb = top + 238
        c.add(f'<polygon points="{cx - 60},{pb - 18} {cx},{pb - 36} {cx + 60},{pb - 18} {cx},{pb}" fill="#2A2D32"/>'
              f'<polygon points="{cx - 60},{pb - 18} {cx},{pb} {cx},{pb + 22} {cx - 60},{pb + 4}" fill="#1E2024"/>'
              f'<polygon points="{cx + 60},{pb - 18} {cx},{pb} {cx},{pb + 22} {cx + 60},{pb + 4}" fill="#17181B"/>')
        # trophy: base, stem, cup, handles
        yb = pb - 24
        c.add(f'<g style="{anim("shine", 6, i * .4, "ease-in-out")}">'
              f'<path d="M{cx - 28},{yb} h56 v-10 h-56z" fill="url(#{gid})"/><rect x="{cx - 7}" y="{yb - 40}" width="14" height="32" fill="url(#{gid})"/>'
              f'<path d="M{cx - 18},{yb - 38} h36 v-6 h-36z" fill="url(#{gid})"/>'
              f'<path d="M{cx - 36},{yb - 128} h72 v34 c0,26 -16,46 -36,50 c-20,-4 -36,-24 -36,-50z" fill="url(#{gid})"/>'
              f'<path d="M{cx - 36},{yb - 116} c-22,0 -22,30 2,34" fill="none" stroke="url(#{gid})" stroke-width="7" stroke-linecap="round"/>'
              f'<path d="M{cx + 36},{yb - 116} c22,0 22,30 -2,34" fill="none" stroke="url(#{gid})" stroke-width="7" stroke-linecap="round"/>'
              f'<ellipse cx="{cx - 14}" cy="{yb - 96}" rx="5" ry="22" fill="#fff" opacity=".35"/></g>')
        if letter:
            c.txt(cx, yb - 80, letter, 30, "b8", lo, "middle", extra='opacity=".85"')
        c.txt(cx, pb + 52, f"{v:,}", 26, "b8", TXT if tr != "none" else MUT, "middle")
        c.txt(cx, pb + 72, lab, 13, "m4", MUT, "middle")
        # progress to next tier
        bw = 110
        frac = 1 if nxt is None else min(1, v / nxt)
        c.add(f'<rect x="{cx - bw / 2}" y="{pb + 82}" width="{bw}" height="6" rx="3" fill="#1E2024"/>'
              f'<rect x="{cx - bw / 2}" y="{pb + 82}" width="{bw * frac:.0f}" height="6" rx="3" fill="{TANG if tr != "gold" else BUT}"/>')
    c.h = 112 + 238 + 112
    c.save()


# ---------------------------------------------------------------- achievements (hexagon badges)
def star_pts(r1, r2, n=5):
    return " ".join(f"{(r1 if k % 2 == 0 else r2) * math.sin(math.pi * k / n):.1f},{-(r1 if k % 2 == 0 else r2) * math.cos(math.pi * k / n):.1f}" for k in range(2 * n))


def glyph(name, col):
    n = name.lower()
    st = f'fill="none" stroke="{col}" stroke-width="3.2" stroke-linecap="round" stroke-linejoin="round"'
    if "shark" in n:
        return f'<path d="M-15 14C-15 -2 -5 -14 7 -19 3 -8 11 0 15 14 8 10 -4 10 -15 14z" fill="{col}"/><path d="M-18 20q18 -7 36 0" {st}/>'
    if "quick" in n:
        return f'<path d="M5 -19-11 3H-1L-5 19 12 -4H2z" fill="{col}"/>'
    if "yolo" in n:
        return f'<circle r="15" {st}/><circle r="4" fill="{col}"/><path d="M0 -22v8M0 14v8M-22 0h8M14 0h8" {st}/>'
    if "star" in n:
        return f'<polygon points="{star_pts(19, 8)}" fill="{col}"/>'
    if "galaxy" in n or "brain" in n:
        return f'<path d="M0 0m-3 0a3 3 0 1 1 6 0a9 9 0 1 1 -18 0a15 15 0 1 1 30 0" {st}/>'
    if "pair" in n:
        return f'<circle cx="-7" r="12" {st}/><circle cx="7" r="12" {st}/>'
    if "arctic" in n or "vault" in n:
        return f'<path d="M0 -19v38M-16 -9.5l32 19M-16 9.5l32 -19" {st}/>'
    if "heart" in n or "sponsor" in n:
        return f'<path d="M0 17C-22 2 -16 -14 -7 -14 -3 -14 0 -11 0 -8 0 -11 3 -14 7 -14 16 -14 22 2 0 17z" fill="{col}"/>'
    if "open" in n or "source" in n:
        return f'<path d="M-9 -14-19 0-9 14M9 -14 19 0 9 14M4 -18-4 18" {st}/>'
    return f'<polygon points="0,-17 15,-8.5 15,8.5 0,17 -15,8.5 -15,-8.5" {st}/><circle r="4" fill="{col}"/>'


def card_achievements(D):
    c = Card("achievements", W_FULL, 300)
    c.sample = D["sample"]
    c.txt(40, 56, "github achievements", 24, "b8", TXT)
    ach = D["achievements"][:8]
    c.css.append("@keyframes spin3{0%{transform:rotate(-200deg) scale(.2);opacity:0}12%,100%{transform:none;opacity:1}}"
                 "@keyframes flipb{0%,70%,100%{transform:scaleX(1)}78%{transform:scaleX(0)}86%{transform:scaleX(1)}}")
    cols = [TANG, BUT, SAGE, BLUSH]
    slot = (W_FULL - 80) / max(len(ach), 4)
    for i, (name, t) in enumerate(ach):
        cx, cy = 40 + slot * (i + .5), 160
        col = cols[i % 4]
        hexp = " ".join(f"{cx + 52 * math.cos(math.radians(60 * k - 90)):.1f},{cy + 52 * math.sin(math.radians(60 * k - 90)):.1f}" for k in range(6))
        c.add(f'<g class="fx" style="transform-origin:{cx:.0f}px {cy}px;{anim("spin3", 12, i * .15, "cubic-bezier(.2,.8,.2,1)")}">'
              f'<g class="fx" style="transform-origin:{cx:.0f}px {cy}px;{anim("flipb", 12, i * 1.1, "ease-in-out")}">'
              f'<polygon points="{hexp}" fill="#17181B" stroke="{col}" stroke-width="3" stroke-linejoin="round"/>'
              f'<g transform="translate({cx:.1f} {cy})">{glyph(name, col)}</g></g></g>')
        if t > 1:
            c.add(f'<g><rect x="{cx + 24:.0f}" y="{cy + 24}" width="38" height="24" rx="12" fill="{col}"/></g>')
            c.txt(cx + 43, cy + 41, f"x{t}", 14, "b8", "#1A1208", "middle")
        c.txt(cx, cy + 82, name, 15, "b7", TXT, "middle")
    c.save()


# ---------------------------------------------------------------- learning cards, projects, links, footer
def wrap(text, key, size, maxw):
    lines, cur = [], ""
    for word in text.split():
        t = (cur + " " + word).strip()
        if tw(t, key, size) <= maxw:
            cur = t
        else:
            lines.append(cur)
            cur = word
    return lines + [cur] if cur else lines


def solid_card(c, x, y, w, h, color, clip_id, delay=0):
    c.defs.append(f'<clipPath id="{clip_id}"><rect x="{x}" y="{y}" width="{w}" height="{h}" rx="18"/></clipPath>')


def card_learning(D):
    items = CFG["learning_cards"]
    n = len(items)
    gap = 16
    cw = (W_FULL - 2 * 24 - gap * (n - 1)) / n
    c = Card("learning", W_FULL, 230)
    c.add('')
    c.css.append("@keyframes bob{50%{transform:translateY(-5px)}}@keyframes shine{0%,55%{transform:translateX(-160px) skewX(-18deg)}100%{transform:translateX(" + str(int(cw) + 160) + "px) skewX(-18deg)}}")
    c.txt(24, 40, "learning path", 22, "b8", TXT)
    for i, it in enumerate(items):
        x, y, h = 24 + i * (cw + gap), 62, 150
        cid = f"lc{i}"
        c.defs.append(f'<clipPath id="{cid}"><rect x="{x:.1f}" y="{y}" width="{cw:.1f}" height="{h}" rx="16"/></clipPath>')
        wm, letter = logo(it["logo"], it["title"], x + cw - 120, y + 14, 110, "#000")
        inner = [f'<rect x="{x:.1f}" y="{y}" width="{cw:.1f}" height="{h}" fill="{it["color"]}"/>', "" if letter else f'<g opacity=".14">{wm}</g>']
        c.add(f'<g style="{anim("bob", 5, i * .6, "ease-in-out")}"><g clip-path="url(#{cid})">{"".join(inner)}' +
              (f'<rect x="{x:.1f}" y="{y}" width="60" height="{h}" fill="#fff" opacity=".28" style="{anim("shine", 7, i * .5, "ease-in-out")}"/>' if not STATIC else "") + '</g></g>')
        c.txt(x + 20, y + 44, it["title"], 22, "b8", "#1A1208")
        for k, ln in enumerate(wrap(it["line"], "b5", 15, cw - 40)):
            c.txt(x + 20, y + 74 + k * 20, ln, 15, "b5", "#2B2113")
    c.save()


def card_projects(D):
    for i, pj in enumerate(CFG["projects"]):
        c = Card(f"project_{i + 1}", W_HALF, 250)
        c.css.append("@keyframes bob{50%{transform:translateY(-4px)}}@keyframes shine{0%,60%{transform:translateX(-120px) skewX(-18deg)}100%{transform:translateX(780px) skewX(-18deg)}}")
        c.defs.append(f'<clipPath id="pc"><rect x="0" y="0" width="{W_HALF}" height="250" rx="18"/></clipPath>')
        inner = (f'<rect width="{W_HALF}" height="250" fill="{pj["color"]}"/>'
                 + (f'<rect x="0" y="0" width="50" height="250" fill="#fff" opacity=".25" style="{anim("shine", 7, i * .8, "ease-in-out")}"/>' if not STATIC else ""))
        c.add(f'<g style="{anim("bob", 5, i * .7, "ease-in-out")}"><g clip-path="url(#pc)">{inner}</g></g>')
        c.txt(28, 52, pj["name"], 22, "b8", "#1A1208")
        visibility = pj.get("visibility", "Public")
        wchip = tw(visibility, "m4", 13) + 22
        c.add(f'<rect x="28" y="66" width="{wchip:.0f}" height="24" rx="12" fill="none" stroke="#1A1208" stroke-opacity=".6"/>')
        c.txt(28 + wchip / 2, 83, visibility, 13, "m4", "#1A1208", "middle")
        for k, ln in enumerate(wrap(pj["desc"], "b5", 16, W_HALF - 56)[:2]):
            c.txt(28, 124 + k * 22, ln, 16, "b5", "#2B2113")
        lw = tw(pj["lang"], "b7", 14) + 38
        c.add(f'<rect x="28" y="188" width="{lw:.0f}" height="30" rx="15" fill="#1A1208"/><circle cx="46" cy="203" r="6" fill="{pj["langcolor"]}"/>')
        c.txt(60, 208, pj["lang"], 14, "b7", "#F3EEE6")
        x = W_HALF - 28
        for slug in reversed(pj["tech"]):
            x -= 38
            lg, letter = logo(slug, slug, x + 7, 196, 18, "#1A1208")
            if letter:
                c.chars["b8"].update(letter)
            c.add(f'<rect x="{x}" y="188" width="32" height="30" rx="10" fill="#1A1208" fill-opacity=".14"/>{lg}')
        c.save()



def card_coding(D):
    """Competitive-programming panel; never invent platform counts or handles."""
    items = CFG.get("coding_platforms", [])
    c = Card("coding", W_FULL, 230)
    c.txt(28, 42, "competitive programming", 23, "b8", TXT)
    c.txt(28, 64, "profile links and solved counts can be added in profile/config.json", 12, "m4", MUT)
    colors = [TANG, BLUSH, SAGE, BUT]
    gap, x0, y0, h = 14, 24, 82, 126
    cw = (W_FULL - 48 - gap * 3) / 4
    c.css.append("@keyframes cpfloat{50%{transform:translateY(-4px)}}@keyframes cpshine{0%,65%{transform:translateX(-100px)}100%{transform:translateX(360px)}}")
    for i, it in enumerate(items[:4]):
        x = x0 + i * (cw + gap)
        cid = f"cp{i}"
        c.defs.append(f'<clipPath id="{cid}"><rect x="{x:.1f}" y="{y0}" width="{cw:.1f}" height="{h}" rx="14"/></clipPath>')
        c.add(f'<g style="{anim("cpfloat", 4.5, i * .25, "ease-in-out")}"><g clip-path="url(#{cid})"><rect x="{x:.1f}" y="{y0}" width="{cw:.1f}" height="{h}" fill="{colors[i]}"/>')
        c.add(f'<rect x="{x+cw-76:.1f}" y="{y0+4}" width="84" height="84" fill="#1A1208" opacity=".08"/>')
        lg, letter = logo(it.get("logo"), it["name"], x + 18, y0 + 17, 30, "#1A1208")
        if letter: c.chars["b8"].update(letter)
        c.add(lg)
        c.txt(x + 58, y0 + 40, it["name"], 17, "b8", "#1A1208")
        count = it.get("count")
        label = f'{count:,} solved' if isinstance(count, int) else "count not provided"
        c.txt(x + 18, y0 + 78, label, 14, "m4", "#1A1208")
        c.add(f'<rect x="{x+18:.1f}" y="{y0+96}" width="{cw-36:.1f}" height="7" rx="3.5" fill="#1A1208" opacity=".18"/>')
        if isinstance(count, int) and count > 0:
            pct = min(1, count / 1000)
            c.add(f'<rect x="{x+18:.1f}" y="{y0+96}" width="{(cw-36)*pct:.1f}" height="7" rx="3.5" fill="#1A1208"/>')
        c.add('</g></g>')
    c.save()


def card_links(D):
    for i, lk in enumerate(CFG["links"]):
        h = 64
        w = max(172, int(math.ceil(58 + tw(lk["label"], "b7", 18) + 18)))
        c = Card(f"link_{i + 1}", w, h)
        c.css.append("@keyframes glow{0%,100%{opacity:.35}50%{opacity:1}}")
        lg, letter = logo(lk["logo"], lk["label"], 18, 17, 28, lk["color"])
        if letter:
            c.chars["b8"].update(letter)
        c.add(lg)
        c.txt(58, 38, lk["label"], 18, "b7", TXT)
        c.add(f'<rect x="18" y="{h - 14}" width="{w - 36}" height="3" rx="1.5" fill="{lk["color"]}" style="filter:blur(2px);{anim("glow", 3, i * .4, "ease-in-out")}"/>'
              f'<rect x="18" y="{h - 14}" width="{w - 36}" height="2" rx="1" fill="{lk["color"]}"/>')
        c.save()


def card_footer(D):
    c = Card("footer", W_FULL, 90)
    text = CFG["footer"]
    size = 20
    w = tw(text, "m4", size)
    x0 = (W_FULL - w) / 2
    c.chars["m4"].update(text)
    c.css.append(f"@keyframes typeit{{0%,6%{{transform:translateX(0)}}60%,92%{{transform:translateX({w + 12:.0f}px)}}100%{{transform:translateX(0)}}}}"
                 "@keyframes blink{50%{opacity:0}}")
    c.add(f'<text x="{x0:.1f}" y="52" font-family="Frag" font-size="{size}" fill="{TXT}">{esc(text)}</text>')
    if not STATIC:
        c.add(f'<rect x="{x0 - 2:.1f}" y="26" width="{w + 12:.0f}" height="36" fill="{BG}" style="animation:typeit 10s steps({len(text)}) infinite both"/>'
              f'<rect x="{x0:.1f}" y="30" width="12" height="28" fill="{TANG}" style="animation:typeit 10s steps({len(text)}) infinite both,blink .8s steps(1) infinite"/>')
    else:
        c.add(f'<rect x="{x0 + w + 4:.1f}" y="30" width="12" height="28" fill="{TANG}"/>')
    c.save()


if __name__ == "__main__":
    only = sys.argv[1:]
    D = fetch_data()
    for name, fn in [(k[5:], v) for k, v in list(globals().items()) if k.startswith("card_")]:
        if only and name not in only:
            continue
        fn(D)
    for note in sorted(FONT_NOTES):
        print("  note:", note)
