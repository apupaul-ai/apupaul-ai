#!/usr/bin/env python3
"""
Generate a GitHub profile summary dashboard as a single SVG:
  - profile info + commits per quarter (area chart)
  - donuts: repos per language, stars per language, commits per language

Standard library only. Usage (inside GitHub Actions):
    python generate_summary.py --user apupaul-ai --out dist/summary.svg
Local preview with sample data:
    python generate_summary.py --demo --out summary.svg

Notes
  - "Commits per language" attributes each commit to the primary language of its repo.
  - Only public, non-fork repositories owned by the user are counted.
"""
import argparse
import base64
import datetime as dt
import json
import math
import os
import urllib.error
import urllib.request
from collections import Counter
from xml.sax.saxutils import escape

PALETTE = ["#14B8A6", "#0EA5E9", "#F59E0B", "#A78BFA", "#F472B6", "#4ADE80"]
OTHER = "#64748B"
BG, BORDER = "#0B1B2B", "#1E3A4A"
TEXT, MUTED, ACCENT = "#E6F1F5", "#8AA4B4", "#14B8A6"
FONT = "'Segoe UI', Ubuntu, 'Helvetica Neue', Arial, sans-serif"


# ----------------------------------------------------------------- data ----
def api(path, token=None):
    req = urllib.request.Request(
        "https://api.github.com" + path,
        headers={"Accept": "application/vnd.github+json", "User-Agent": "profile-summary"},
    )
    if token:
        req.add_header("Authorization", f"Bearer {token}")
    with urllib.request.urlopen(req, timeout=30) as r:
        return json.load(r)


def paged(path, token, max_pages=10):
    out, sep = [], "&" if "?" in path else "?"
    for page in range(1, max_pages + 1):
        chunk = api(f"{path}{sep}per_page=100&page={page}", token)
        out += chunk
        if len(chunk) < 100:
            break
    return out


def quarter_key(d):
    return (d.year, (d.month - 1) // 3 + 1)


def last_quarters(n=12, today=None):
    today = today or dt.date.today()
    y, q = quarter_key(today)
    keys = []
    for _ in range(n):
        keys.append((y, q))
        q -= 1
        if q == 0:
            y, q = y - 1, 4
    return list(reversed(keys))


def collect(user, token):
    profile = api(f"/users/{user}", token)
    repos = [r for r in paged(f"/users/{user}/repos?type=owner", token) if not r["fork"]]

    repos_by_lang, stars_by_lang, commits_by_lang, per_quarter = Counter(), Counter(), Counter(), Counter()
    for r in repos:
        lang = r["language"] or "Unknown"
        repos_by_lang[lang] += 1
        stars_by_lang[lang] += r["stargazers_count"]
        try:
            commits = paged(f"/repos/{user}/{r['name']}/commits?author={user}", token, max_pages=10)
        except urllib.error.HTTPError:  # empty repo (409) or no access
            continue
        for c in commits:
            commits_by_lang[lang] += 1
            d = dt.datetime.strptime(c["commit"]["author"]["date"][:10], "%Y-%m-%d").date()
            per_quarter[quarter_key(d)] += 1

    avatar = None
    try:
        with urllib.request.urlopen(profile["avatar_url"] + "&s=240", timeout=30) as resp:
            avatar = "data:image/jpeg;base64," + base64.b64encode(resp.read()).decode()
    except Exception:
        pass

    joined = dt.datetime.strptime(profile["created_at"][:10], "%Y-%m-%d").year
    return {
        "name": profile.get("name") or user,
        "login": user,
        "repos": profile["public_repos"],
        "followers": profile["followers"],
        "joined": joined,
        "avatar": avatar,
        "repos_by_lang": repos_by_lang,
        "stars_by_lang": stars_by_lang,
        "commits_by_lang": commits_by_lang,
        "per_quarter": per_quarter,
    }


def demo_data():
    keys = last_quarters(12)
    vals = [0, 0, 3, 0, 1, 4, 2, 0, 6, 9, 21, 33]
    return {
        "name": "Sample Name", "login": "sample-user", "repos": 9, "followers": 4, "joined": 2025,
        "avatar": None,
        "repos_by_lang": Counter({"Python": 3, "JavaScript": 2, "Java": 2, "HTML": 1, "PHP": 1}),
        "stars_by_lang": Counter({"Python": 5, "Java": 2, "JavaScript": 1}),
        "commits_by_lang": Counter({"Python": 48, "Java": 22, "JavaScript": 17, "HTML": 6, "PHP": 5}),
        "per_quarter": Counter(dict(zip(keys, vals))),
    }


# ------------------------------------------------------------- drawing ----
def nice_step(vmax, ticks=4):
    vmax = max(vmax, ticks)
    raw = vmax / ticks
    mag = 10 ** math.floor(math.log10(raw))
    for m in (1, 2, 2.5, 5, 10):
        if m * mag >= raw:
            return m * mag
    return 10 * mag


def donut(cx, cy, counter, centre_label, delay):
    """Stroke-based donut with legend data. Returns (svg, legend_rows)."""
    total = sum(counter.values())
    items = counter.most_common()
    top, rest = items[:6], items[6:]
    if rest:
        top.append(("Other", sum(v for _, v in rest)))
    r_out, thick = 70, 24
    r = r_out - thick / 2
    circ = 2 * math.pi * r
    parts = []
    if total == 0:
        parts.append(f'<circle cx="{cx}" cy="{cy}" r="{r}" fill="none" stroke="{BORDER}" stroke-width="{thick}"/>')
        legend = [("No data yet", MUTED, "")]
    else:
        offset, legend = 0.0, []
        for i, (name, v) in enumerate(top):
            color = OTHER if name == "Other" else PALETTE[i % len(PALETTE)]
            length = circ * v / total
            gap = 2.0 if len(top) > 1 else 0
            parts.append(
                f'<circle cx="{cx}" cy="{cy}" r="{r}" fill="none" stroke="{color}" stroke-width="{thick}" '
                f'stroke-dasharray="{max(length - gap, 0.1):.2f} {circ:.2f}" stroke-dashoffset="{-offset:.2f}" '
                f'transform="rotate(-90 {cx} {cy})"/>'
            )
            legend.append((name, color, f"{round(100 * v / total)}%"))
            offset += length
    svg = (
        f'<g class="fade" style="animation-delay:{delay}s">{"".join(parts)}'
        f'<text x="{cx}" y="{cy + 2}" text-anchor="middle" font-size="26" font-weight="700" fill="{TEXT}">{total}</text>'
        f'<text x="{cx}" y="{cy + 20}" text-anchor="middle" font-size="11" fill="{MUTED}">{escape(centre_label)}</text></g>'
    )
    return svg, legend


def build_svg(d):
    W, H = 1000, 480
    out = [
        f'<svg xmlns="http://www.w3.org/2000/svg" width="{W}" height="{H}" viewBox="0 0 {W} {H}" '
        f'font-family="{FONT}" role="img" aria-label="GitHub profile summary for {escape(d["login"])}">',
        "<style>"
        ".fade{opacity:0;animation:fade .8s ease forwards}"
        "@keyframes fade{to{opacity:1}}"
        ".draw{stroke-dasharray:1;stroke-dashoffset:1;animation:draw 1.8s ease .3s forwards}"
        "@keyframes draw{to{stroke-dashoffset:0}}"
        "</style>",
        f'<rect x="0.5" y="0.5" width="{W - 1}" height="{H - 1}" rx="16" fill="{BG}" stroke="{BORDER}"/>',
    ]

    # --- profile block ---
    out.append('<g class="fade">')
    if d["avatar"]:
        out.append(
            '<defs><clipPath id="av"><rect x="40" y="40" width="120" height="120" rx="14"/></clipPath></defs>'
            f'<image href="{d["avatar"]}" x="40" y="40" width="120" height="120" clip-path="url(#av)" preserveAspectRatio="xMidYMid slice"/>'
        )
    else:
        out.append(f'<rect x="40" y="40" width="120" height="120" rx="14" fill="{BORDER}"/>')
        out.append(f'<text x="100" y="116" text-anchor="middle" font-size="48" font-weight="700" fill="{ACCENT}">{escape(d["name"][:1].upper())}</text>')
    out.append(f'<text x="182" y="62" font-size="22" font-weight="700" fill="{TEXT}">{escape(d["name"])}</text>')
    out.append(f'<text x="182" y="84" font-size="13" fill="{MUTED}">@{escape(d["login"])}</text>')
    for i, line in enumerate([f'{d["repos"]} public repos', f'{d["followers"]} followers', f'Joined GitHub {d["joined"]}']):
        y = 112 + i * 24
        out.append(f'<circle cx="188" cy="{y - 4}" r="3.5" fill="{ACCENT}"/><text x="200" y="{y}" font-size="14" fill="{TEXT}">{escape(line)}</text>')
    out.append("</g>")

    # --- commits per quarter ---
    keys = last_quarters(12)
    vals = [d["per_quarter"].get(k, 0) for k in keys]
    step = nice_step(max(vals))
    ymax = step * 4
    x0, x1, y0, y1 = 470, 955, 160, 55  # chart box (y0 is bottom)
    out.append(f'<text x="{x0}" y="38" font-size="13" font-weight="600" fill="{MUTED}">Commits per quarter</text>')
    for t in range(5):
        v = t * step
        y = y0 - (y0 - y1) * v / ymax
        out.append(f'<line x1="{x0}" y1="{y:.1f}" x2="{x1}" y2="{y:.1f}" stroke="{BORDER}" stroke-width="1"/>')
        out.append(f'<text x="{x0 - 8}" y="{y + 4:.1f}" text-anchor="end" font-size="10" fill="{MUTED}">{v:g}</text>')
    pts = []
    for i, v in enumerate(vals):
        x = x0 + (x1 - x0) * i / (len(vals) - 1)
        y = y0 - (y0 - y1) * v / ymax
        pts.append((x, y))
        if i % 2 == 1 or i == len(vals) - 1:
            yy, qq = keys[i]
            out.append(f'<text x="{x:.1f}" y="{y0 + 16}" text-anchor="middle" font-size="10" fill="{MUTED}">Q{qq} \'{str(yy)[2:]}</text>')
    line = " ".join(f"{x:.1f},{y:.1f}" for x, y in pts)
    area = f"{x0},{y0} {line} {x1},{y0}"
    out.append(f'<polygon class="fade" style="animation-delay:1.2s" points="{area}" fill="{ACCENT}" fill-opacity="0.16"/>')
    out.append(f'<polyline class="draw" pathLength="1" points="{line}" fill="none" stroke="{ACCENT}" stroke-width="2.5" stroke-linejoin="round" stroke-linecap="round"/>')
    for x, y in pts:
        out.append(f'<circle class="fade" style="animation-delay:1.4s" cx="{x:.1f}" cy="{y:.1f}" r="3" fill="{BG}" stroke="{ACCENT}" stroke-width="2"/>')

    out.append(f'<line x1="40" y1="215" x2="{W - 40}" y2="215" stroke="{BORDER}"/>')

    # --- donuts ---
    columns = [
        (40, "Repos per language", d["repos_by_lang"], "repos"),
        (360, "Stars per language", d["stars_by_lang"], "stars"),
        (680, "Commits per language", d["commits_by_lang"], "commits"),
    ]
    for n, (cx0, title, counter, label) in enumerate(columns):
        out.append(f'<text x="{cx0}" y="255" font-size="17" font-weight="600" fill="{TEXT}">{title}</text>')
        svg, legend = donut(cx0 + 215, 365, counter, label, 0.4 + n * 0.25)
        out.append(svg)
        for i, (name, color, pct) in enumerate(legend):
            y = 300 + i * 24
            out.append(
                f'<g class="fade" style="animation-delay:{0.4 + n * 0.25}s">'
                f'<rect x="{cx0}" y="{y - 9}" width="10" height="10" rx="2" fill="{color}"/>'
                f'<text x="{cx0 + 18}" y="{y}" font-size="12.5" fill="{TEXT}">{escape(name[:13])}</text>'
                f'<text x="{cx0 + 125}" y="{y}" text-anchor="end" font-size="12" fill="{MUTED}">{pct}</text></g>'
            )

    out.append(f'<text x="{W - 40}" y="{H - 14}" text-anchor="end" font-size="10" fill="{MUTED}">Updated {dt.date.today().isoformat()}</text>')
    out.append("</svg>")
    return "\n".join(out)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--user")
    ap.add_argument("--out", default="summary.svg")
    ap.add_argument("--demo", action="store_true")
    a = ap.parse_args()
    if a.demo:
        data = demo_data()
    else:
        if not a.user:
            ap.error("--user is required unless --demo is used")
        data = collect(a.user, os.environ.get("GITHUB_TOKEN"))
    os.makedirs(os.path.dirname(os.path.abspath(a.out)), exist_ok=True)
    with open(a.out, "w", encoding="utf-8") as f:
        f.write(build_svg(data))
    print("wrote", a.out)


if __name__ == "__main__":
    main()
