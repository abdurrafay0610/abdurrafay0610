#!/usr/bin/env python3
"""Draws mousey/mousey.svg: Mousey the tuxedo cat, who grows with your commits.

Growth is your average commits per day over the last 100 complete days (UTC, ending
yesterday). 0 a day is a tiny kitten; GROWN_AT a day (100 by default) is fully grown.
Awake, Mousey swishes his tail, bats a yarn ball, twitches an ear, tilts his head,
slow-blinks, and mews. If you made no contributions yesterday, he's asleep on your laptop.

Data comes from the GitHub GraphQL API. Standard library only, so it runs on a stock
GitHub Actions runner with no install step.

Usage:
  GITHUB_TOKEN=... python3 scripts/mousey.py <github-user> <output.svg> [options]
  python3 scripts/mousey.py --demo <avg-commits-per-day> <output.svg> [--nap] [options]

Options:
  --curve linear|sqrt|log    how the average maps to size (default linear)
  --grown-at N               average commits/day for a fully grown Mousey (default 100)
  --public-only              count only commits GitHub shows publicly (see fetch())
"""
import datetime as dt
import json
import math
import os
import sys
import urllib.error
import urllib.request

WINDOW_DAYS = 100
GROWN_AT = 100.0    # average commits per day for a fully grown Mousey
CURVE = "linear"    # "linear" (as specified), "sqrt", or "log": the latter two grow faster early on

W, H = 800, 300     # panel size
G = 238             # the floor line
CX = 400            # center of the scene
T = 12.0            # length of the awake animation loop, in seconds
OUTLINE_W = 3

# Mousey's colors, from his photos
FUR = "#2f2d35"          # black fur
WHITE = "#fbfaf6"        # white fur
OUTLINE = "#16151a"
INNER_EAR = "#d9a0a8"
NOSE = "#f6b4c1"
IRIS = "#d6bf4e"         # amber-green eyes
IRIS_RIM = "#9a8a2e"
SLEEPY = "#a9a5b6"       # closed-eye lines, light so they show on black fur
BLUSH, TONGUE = "#ff9fb2", "#d9576f"

ROOMS = {
    "day": {"wall_top": "#fff3e8", "wall_bot": "#fde1cc", "floor": "#e9bb90", "plank": "#dca77a",
            "board": "#f6cfae", "rug": "#f8c8d2", "rug_in": "#fbdbe2", "text": "#6b4634", "sub": "#a07a63",
            "sky_top": "#a9dcff", "sky_bot": "#dff3ff", "frame": "#ffffff", "bar_bg": "#f3d2b8", "bar": "#f28aa0"},
    "night": {"wall_top": "#2c2849", "wall_bot": "#3a345e", "floor": "#4a3f66", "plank": "#40365a",
              "board": "#433b63", "rug": "#6a5890", "rug_in": "#77669f", "text": "#ece6ff", "sub": "#b3a8d9",
              "sky_top": "#121633", "sky_bot": "#272c5a", "frame": "#cfc6f2", "bar_bg": "#5a4f7d", "bar": "#f28aa0"},
}
FONT = "font-family=\"ui-rounded,'SF Pro Rounded','Nunito','Varela Round',system-ui,sans-serif\""
MONO = "font-family=\"ui-monospace,SFMono-Regular,Menlo,Consolas,monospace\""

QUERY = """
query($login: String!, $from: DateTime!, $to: DateTime!) {
  user(login: $login) {
    contributionsCollection(from: $from, to: $to) {
      totalCommitContributions
      restrictedContributionsCount
      contributionCalendar { weeks { contributionDays { date contributionCount } } }
    }
  }
}
"""


# ---------------------------------------------------------------- data

def window(today):
    """The 100 complete UTC days ending yesterday, so a run just after midnight sees a whole day."""
    last = today - dt.timedelta(days=1)
    first = last - dt.timedelta(days=WINDOW_DAYS - 1)
    return first, last


def fetch(login, token, today=None, public_only=False, urlopen=urllib.request.urlopen):
    """Commits in the window, their daily average, and yesterday's contribution count.

    totalCommitContributions counts commits the token can see: with the workflow's built-in
    token, that means public repositories. Private work shows up only as
    restrictedContributionsCount, and only if "Private contributions" is turned on in your
    profile settings. GitHub doesn't break that number down by type, so it can include
    private issues and PRs too; it's added by default because for most people it's mostly
    commits. --public-only leaves it out.
    """
    today = today or dt.datetime.now(dt.timezone.utc).date()
    first, last = window(today)
    variables = {"login": login, "from": f"{first}T00:00:00Z", "to": f"{last}T23:59:59Z"}
    body = json.dumps({"query": QUERY, "variables": variables}).encode()
    req = urllib.request.Request("https://api.github.com/graphql", data=body, headers={
        "Authorization": f"bearer {token}", "Content-Type": "application/json", "User-Agent": "profile-mousey"})
    try:
        data = json.load(urlopen(req, timeout=60))
    except urllib.error.HTTPError as e:
        raise SystemExit(f"GitHub API returned HTTP {e.code}: {e.read().decode(errors='replace')[:300]}")
    if data.get("errors"):
        raise SystemExit(f"GitHub API error: {data['errors']}")
    user = (data.get("data") or {}).get("user")
    if user is None:
        raise SystemExit(f"GitHub has no account named {login}")
    cc = user["contributionsCollection"]
    commits = cc["totalCommitContributions"] + (0 if public_only else cc["restrictedContributionsCount"])
    days = {d["date"]: d["contributionCount"]
            for w in cc["contributionCalendar"]["weeks"] for d in w["contributionDays"]}
    return {"commits": commits, "avg": commits / WINDOW_DAYS, "yesterday": days.get(str(last), 0),
            "first": first, "last": last}


def growth_fraction(avg):
    """0 for a kitten, 1 for a fully grown Mousey."""
    x = max(avg, 0.0) / GROWN_AT
    if CURVE == "sqrt":
        x = math.sqrt(x)
    elif CURVE == "log":
        x = math.log1p(max(avg, 0.0)) / math.log1p(GROWN_AT)
    return min(x, 1.0)


def stage_name(p):
    return "kitten" if p < .2 else "young cat" if p < .45 else "cat" if p < .8 else "grown cat"


# ---------------------------------------------------------------- svg helpers

def lerp(a, b, t):
    return a + (b - a) * t


def f(*xs):
    """Format numbers compactly for path data."""
    return " ".join(f"{x:.1f}".rstrip("0").rstrip(".") if isinstance(x, float) else str(x) for x in xs)


def timeline(frames, dur=T):
    """SMIL timing for keyframes [(seconds, value), ...] that start at 0 and end at dur, eased."""
    times = ";".join("0" if t == 0 else "1" if t == dur else f"{t / dur:.4f}" for t, _ in frames)
    values = ";".join(str(v) for _, v in frames)
    splines = ";".join([".42 0 .58 1"] * (len(frames) - 1))
    return (f'values="{values}" keyTimes="{times}" calcMode="spline" keySplines="{splines}" '
            f'dur="{dur}s" repeatCount="indefinite"')


def rotate(frames, cx, cy, dur=T):
    return (f'<animateTransform attributeName="transform" type="rotate" '
            f'{timeline([(t, f"{a} {cx:.1f} {cy:.1f}") for t, a in frames], dur)}/>')


def translate(frames, dur=T):
    return f'<animateTransform attributeName="transform" type="translate" {timeline(frames, dur)}/>'


def fade(frames, dur=T):
    return f'<animate attributeName="opacity" {timeline(frames, dur)}/>'


def outlined_stroke(d, width, color, anim=""):
    """A thick round stroke with a dark outline, for tails and legs."""
    return "".join(f'<path d="{d}" fill="none" stroke="{c}" stroke-width="{w:.1f}" stroke-linecap="round">{anim}</path>'
                   for c, w in ((OUTLINE, width + 2 * OUTLINE_W), (color, width)))


def whiskers(paths):
    """White whiskers with a faint dark edge so they show on white fur and pale walls alike."""
    d = " ".join(paths)
    return (f'<path d="{d}" fill="none" stroke="{OUTLINE}" stroke-width="2.6" stroke-linecap="round" opacity=".22"/>'
            f'<path d="{d}" fill="none" stroke="#ffffff" stroke-width="1.3" stroke-linecap="round"/>')


HEART = "M0 2.5C0-1-5-1.5-5 2C-5 5-1.5 6.5 0 8.5C1.5 6.5 5 5 5 2C5-1.5 0-1 0 2.5Z"


# ---------------------------------------------------------------- Mousey

def head(cx, hy, rx, ry, p, awake):
    """Mousey's face, centered on (cx, hy): black cap and mask over both eyes, a white blaze
    up the nose, white muzzle and chin, pink nose, long white whiskers and eyebrow whiskers."""
    o = []
    ear_h = lerp(28, 34, p)
    key = "a" if awake else "s"

    def at(deg):
        a = math.radians(deg)
        return cx + rx * math.cos(a), hy + ry * math.sin(a)

    for side in (-1, 1):
        a, b = (at(-168), at(-112)) if side < 0 else (at(-12), at(-68))
        tip = (cx + side * rx * .86, hy - ry - ear_h * .74)
        gx, gy = (a[0] + b[0] + tip[0]) / 3, (a[1] + b[1] + tip[1]) / 3 + 3
        inner = [(gx + (x - gx) * .55, gy + (y - gy) * .55) for x, y in (a, tip, b)]
        twitch = ""
        if awake and side < 0:
            mx, my = (a[0] + b[0]) / 2, (a[1] + b[1]) / 2
            twitch = rotate([(0, 0), (5.0, 0), (5.07, -16), (5.14, 0), (5.22, -11), (5.3, 0), (T, 0)], mx, my)
        o.append(f'<g><path d="M{f(*a)} L{f(*tip)} L{f(*b)} Z" fill="{FUR}" stroke="{OUTLINE}" '
                 f'stroke-width="{OUTLINE_W}" stroke-linejoin="round"/>'
                 f'<path d="M{f(*inner[0])} L{f(*inner[1])} L{f(*inner[2])} Z" fill="{INNER_EAR}" '
                 f'stroke="{INNER_EAR}" stroke-width="2" stroke-linejoin="round"/>{twitch}</g>')

    erx, ery = lerp(7.8, 6.6, p), lerp(9.6, 7.8, p)
    ex, ey = rx * .42, hy + ry * lerp(.12, .02, p)
    ny = hy + ry * .27

    # white face, then the black cap and mask, leaving the blaze, muzzle and chin white
    o.append(f'<clipPath id="face-{key}"><ellipse cx="{cx:.1f}" cy="{hy:.1f}" rx="{rx:.1f}" ry="{ry:.1f}"/></clipPath>')
    o.append(f'<ellipse cx="{cx:.1f}" cy="{hy:.1f}" rx="{rx:.1f}" ry="{ry:.1f}" fill="{WHITE}"/>')
    mask = (f"M{f(cx - rx * 1.1, hy + ry * .5)} Q{f(cx - ex, ey + ery * 2.5)} {f(cx - rx * .19, ny - 2)} "
            f"Q{f(cx - rx * .1, ey)} {f(cx - rx * .015, hy - ry * .4)} L{f(cx + rx * .015, hy - ry * .4)} "
            f"Q{f(cx + rx * .1, ey)} {f(cx + rx * .19, ny - 2)} Q{f(cx + ex, ey + ery * 2.5)} {f(cx + rx * 1.1, hy + ry * .5)} "
            f"L{f(cx + rx * 1.1, hy - ry * 1.2)} L{f(cx - rx * 1.1, hy - ry * 1.2)} Z")
    o.append(f'<path d="{mask}" fill="{FUR}" clip-path="url(#face-{key})"/>')
    # the little dark speck beside his nose
    o.append(f'<ellipse cx="{cx - rx * .1:.1f}" cy="{ny - 5:.1f}" rx="1.5" ry="2" fill="{FUR}" opacity=".7"/>')
    o.append(f'<ellipse cx="{cx:.1f}" cy="{hy:.1f}" rx="{rx:.1f}" ry="{ry:.1f}" fill="none" '
             f'stroke="{OUTLINE}" stroke-width="{OUTLINE_W}"/>')

    for s in (-1, 1):
        x = cx + s * ex
        if awake:
            blink = (f'<animateTransform attributeName="transform" type="scale" ' + timeline([
                (0, "1 1"), (1.8, "1 1"), (1.9, "1 .1"), (2.0, "1 1"),
                (4.55, "1 1"), (4.65, "1 .1"), (4.75, "1 1"), (4.85, "1 .1"), (4.95, "1 1"),
                (9.0, "1 1"), (9.35, "1 .12"), (9.9, "1 .12"), (10.3, "1 1"), (T, "1 1")]) + "/>")
            o.append(f'<g transform="translate({x:.1f} {ey:.1f})"><g>{blink}'
                     f'<ellipse rx="{erx:.1f}" ry="{ery:.1f}" fill="{IRIS}" stroke="{IRIS_RIM}" stroke-width="1.2"/>'
                     f'<ellipse rx="{erx * .62:.1f}" ry="{ery * .8:.1f}" fill="{OUTLINE}"/>'
                     f'<circle cx="{-erx * .3:.1f}" cy="{-ery * .35:.1f}" r="{erx * .4:.1f}" fill="#fff"/>'
                     f'<circle cx="{erx * .32:.1f}" cy="{ery * .32:.1f}" r="{erx * .17:.1f}" fill="#fff"/></g></g>')
        else:  # asleep
            o.append(f'<path d="M{f(x - erx, ey)} Q{f(x, ey + ery * .9)} {f(x + erx, ey)}" fill="none" '
                     f'stroke="{SLEEPY}" stroke-width="2.6" stroke-linecap="round"/>')
        o.append(f'<ellipse cx="{cx + s * rx * .3:.1f}" cy="{ny + 6:.1f}" rx="4.5" ry="2.6" fill="{BLUSH}" opacity=".45"/>')

    o.append(f'<path d="M{f(cx - 4, ny)} Q{f(cx, ny - 1.5)} {f(cx + 4, ny)} Q{f(cx + 1.5, ny + 4)} {f(cx, ny + 4.5)} '
             f'Q{f(cx - 1.5, ny + 4)} {f(cx - 4, ny)} Z" fill="{NOSE}" stroke="#b9818c" stroke-width="1.2" '
             f'stroke-linejoin="round"/>')
    o.append(f'<path d="M{f(cx, ny + 4.5)} V{ny + 7:.1f} M{f(cx - 6, ny + 7)} Q{f(cx - 3, ny + 10)} {f(cx, ny + 7)} '
             f'Q{f(cx + 3, ny + 10)} {f(cx + 6, ny + 7)}" fill="none" stroke="{OUTLINE}" stroke-width="1.8" '
             f'stroke-linecap="round" stroke-linejoin="round"/>')
    if awake:  # a little "mew" mouth
        o.append(f'<ellipse cx="{cx:.1f}" cy="{ny + 9.5:.1f}" rx="3.4" ry="4" fill="{TONGUE}" stroke="{OUTLINE}" '
                 f'stroke-width="1.6" opacity="0">{fade([(0, 0), (10.95, 0), (11.05, 1), (11.75, 1), (11.85, 0), (T, 0)])}</ellipse>')

    wl = lerp(30, 40, p)
    lines = []
    for s in (-1, 1):
        x0 = cx + s * rx * .3
        lines += [f"M{f(x0, ny + 3)} Q{f(x0 + s * wl * .5, ny - 3)} {f(x0 + s * wl, ny - 2)}",
                  f"M{f(x0, ny + 6)} Q{f(x0 + s * wl * .5, ny + 4)} {f(x0 + s * wl * 1.05, ny + 7)}",
                  f"M{f(x0, ny + 9)} Q{f(x0 + s * wl * .5, ny + 11)} {f(x0 + s * wl * .95, ny + 15)}"]
        # his long eyebrow whiskers, curling up over the black cap
        bx, by = cx + s * ex * .85, ey - ery * 1.3
        lines += [f"M{f(bx, by)} Q{f(bx + s * ex * .15, by - ery * 2.6)} {f(bx + s * ex * 1.05, by - ery * 3.1)}",
                  f"M{f(bx + s * ex * .3, by + 1)} Q{f(bx + s * ex * .55, by - ery * 1.9)} {f(bx + s * ex * 1.35, by - ery * 2.1)}"]
    o.append(whiskers(lines))
    return "".join(o)


def yarn(bx, r, roll=True):
    """A yarn ball resting on the floor at x=bx. When roll is set it gets batted and rolls back."""
    lines = (f'<path d="M{f(-r * .85, -r * .25)} Q{f(0, -r * 1.05)} {f(r * .85, -r * .35)} '
             f'M{f(-r * .95, r * .2)} Q{f(0, -r * .35)} {f(r * .95, r * .15)} '
             f'M{f(-r * .6, r * .75)} Q{f(r * .1, r * .1)} {f(r * .7, r * .7)}" '
             f'stroke="#c4e3fa" stroke-width="2" fill="none" stroke-linecap="round"/>')
    ball = (f'<circle r="{r}" fill="#8ec5f0"/>{lines}'
            f'<circle r="{r}" fill="none" stroke="#3d5f7a" stroke-width="{OUTLINE_W}"/>')
    shadow = f'<ellipse cy="{r}" rx="{r * .9:.1f}" ry="3.5" fill="#000" opacity=".1"/>'
    if not roll:
        return f'<g transform="translate({bx:.1f} {G - r})">{shadow}{ball}</g>'
    d, deg = 34, round(34 / r * 180 / math.pi)
    move = translate([(0, "0 0"), (3.15, "0 0"), (4.3, f"{d} 0"), (5.2, f"{d} 0"), (6.6, "0 0"), (T, "0 0")])
    spin = rotate([(0, 0), (3.15, 0), (4.3, deg), (5.2, deg), (6.6, 0), (T, 0)], 0, 0)
    return f'<g transform="translate({bx:.1f} {G - r})"><g>{move}{shadow}<g>{spin}{ball}</g></g></g>'


def awake_mousey(p):
    o = []
    body_h, bw, nw = lerp(46, 108, p), lerp(28, 50, p), lerp(15, 23, p)
    rx, ry = lerp(37, 44, p), lerp(33, 37, p)
    hy = G - body_h - ry * .55
    leg_len, pw = lerp(10, 38, p), lerp(14, 19, p)
    lx = bw * .36
    tail_len, tail_w = lerp(40, 120, p), lerp(8, 12, p)
    yb = G - leg_len - pw * .3   # bottom edge of the white chest, where the front legs start
    stroke = f'stroke="{OUTLINE}" stroke-width="{OUTLINE_W}"'

    o.append(f'<ellipse cx="{CX}" cy="{G + 1}" rx="{bw * 1.45:.1f}" ry="6" fill="#000" opacity=".1"/>')

    # black tail, swishing on its own 4 second beat
    x0, y0, L = CX - bw * .6, G - 5, tail_len
    shapes = [((x0 - L * .45, y0 + 3), (x0 - L * .78, y0 - L * .02), (x0 - L * .7, y0 - L * .5)),
              ((x0 - L * .42, y0 + 3), (x0 - L * .62, y0 - L * .12), (x0 - L * .5, y0 - L * .6)),
              ((x0 - L * .48, y0 + 2), (x0 - L * .92, y0 + L * .02), (x0 - L * .9, y0 - L * .36))]
    paths = [f"M{f(x0, y0)} C{f(*a)} {f(*b)} {f(*e)}" for a, b, e in shapes]
    swish = (f'<animate attributeName="d" ' + timeline(
        [(0, paths[0]), (1, paths[1]), (2, paths[0]), (3, paths[2]), (4, paths[0])], 4) + "/>")
    o.append(outlined_stroke(paths[0], tail_w, FUR, swish))

    # black haunches, white hind feet
    hry = max(body_h * .2, 11)
    for s in (-1, 1):
        o.append(f'<ellipse cx="{CX + s * bw * .8:.1f}" cy="{G - hry:.1f}" rx="{bw * .42:.1f}" ry="{hry:.1f}" '
                 f'fill="{FUR}" {stroke}/>')
        o.append(f'<ellipse cx="{CX + s * bw * 1.02:.1f}" cy="{G - 4.5:.1f}" rx="{pw * .55:.1f}" ry="5" '
                 f'fill="{WHITE}" {stroke}/>')

    top = G - body_h
    body = (f"M{f(CX - nw, top)} C{f(CX - nw - bw * .25, top + body_h * .35)} {f(CX - bw * 1.08, G - body_h * .45)} "
            f"{f(CX - bw, G - body_h * .15)} Q{f(CX - bw * .98, G)} {f(CX - bw * .7, G)} L{f(CX + bw * .7, G)} "
            f"Q{f(CX + bw * .98, G)} {f(CX + bw, G - body_h * .15)} C{f(CX + bw * 1.08, G - body_h * .45)} "
            f"{f(CX + nw + bw * .25, top + body_h * .35)} {f(CX + nw, top)} Z")
    o.append(f'<clipPath id="body"><path d="{body}"/></clipPath>')
    o.append(f'<path d="{body}" fill="{FUR}" {stroke} stroke-linejoin="round"/>')
    o.append(f'<ellipse cx="{CX}" cy="{G - body_h * .42:.1f}" rx="{bw * .5:.1f}" ry="{body_h * .4:.1f}" '
             f'fill="{WHITE}" clip-path="url(#body)"/>')

    # white front legs; the right one bats at the yarn
    def leg(x):
        w = pw * .9
        return (f'<path d="M{f(x - w / 2, yb - 6)} L{f(x - w / 2, G - pw * .35)} L{f(x + w / 2, G - pw * .35)} '
                f'L{f(x + w / 2, yb - 6)}" fill="{WHITE}" {stroke} stroke-linejoin="round"/>'
                f'<ellipse cx="{x:.1f}" cy="{G - pw * .36:.1f}" rx="{pw * .58:.1f}" ry="{pw * .38:.1f}" '
                f'fill="{WHITE}" {stroke}/>'
                f'<path d="M{f(x - pw * .18, G - pw * .16)} v{-pw * .2:.1f} M{f(x + pw * .18, G - pw * .16)} '
                f'v{-pw * .2:.1f}" stroke="{OUTLINE}" stroke-width="1.5" stroke-linecap="round" opacity=".7"/>')
    o.append(leg(CX - lx))
    bat = rotate([(0, 0), (2.7, 0), (2.95, -40), (3.15, -80), (3.35, -30), (3.55, -76), (3.8, -20), (4.1, 0), (T, 0)],
                 CX + lx, yb - 2)
    o.append(f'<g>{bat}{leg(CX + lx)}</g>')

    # white chest, covering where the legs join the body
    bbw = lx + pw * .62
    seg = 2 * bbw / 3
    span = yb - top
    scallops = "".join(f" Q{f(CX - bbw + seg * (i + .5), yb + 5)} {f(CX - bbw + seg * (i + 1), yb - 3)}" for i in range(3))
    o.append(f'<path d="M{f(CX - nw * .8, top - 2)} C{f(CX - bbw * 1.05, top + span * .3)} {f(CX - bbw * 1.08, yb - span * .3)} '
             f'{f(CX - bbw, yb - 3)}{scallops} C{f(CX + bbw * 1.08, yb - span * .3)} {f(CX + bbw * 1.05, top + span * .3)} '
             f'{f(CX + nw * .8, top - 2)} Z" fill="{WHITE}" clip-path="url(#body)"/>')
    o.append(f'<path d="M{f(CX - bbw, yb - 3)}{scallops}" fill="none" stroke="{OUTLINE}" stroke-width="1.5" '
             f'opacity=".25" stroke-linecap="round" clip-path="url(#body)"/>')

    # head: bobs gently, and tilts curiously once a loop
    bob = translate([(0, "0 0"), (1.5, "0 1.6"), (3, "0 0")], 3)
    tilt = rotate([(0, 0), (6.9, 0), (7.4, 11), (8.3, 11), (8.8, 0), (T, 0)], CX, top)
    o.append(f'<g>{bob}<g>{tilt}{head(CX, hy, rx, ry, p, awake=True)}</g></g>')

    r = 15
    o.append(yarn(CX + bw * 1.25 + r + 6, r))

    # hearts during the slow blink (a cat's "I love you"), then a mew
    for i in range(3):
        t0 = 9.2 + i * .35
        hx, hyy = CX + rx * .95 + i * 9, hy - ry * .45 - i * 4
        drift = f"{(-1) ** i * 6} -30"
        o.append(f'<g transform="translate({hx:.1f} {hyy:.1f})"><g opacity="0">'
                 f'{translate([(0, "0 0"), (t0, "0 0"), (t0 + 1.2, drift), (t0 + 1.3, "0 0"), (T, "0 0")])}'
                 f'{fade([(0, 0), (t0, 0), (t0 + .25, 1), (t0 + 1.2, 0), (T, 0)])}'
                 f'<path d="{HEART}" fill="#ff6b8a" transform="scale({1.1 + i * .15:.2f})"/></g></g>')
    o.append(f'<text x="{CX - rx - 14:.1f}" y="{hy - ry * .5:.1f}" {FONT} font-size="15" font-weight="700" '
             f'fill="{OUTLINE}" text-anchor="end" opacity="0">mew!'
             f'{fade([(0, 0), (10.95, 0), (11.05, 1), (11.75, 1), (11.85, 0), (T, 0)])}</text>')
    return "".join(o)


# ---------------------------------------------------------------- the laptop nap

LAPTOP_BACK = G - 40     # where the lid meets the keyboard
LAPTOP_FRONT = G - 3     # the front edge of the palm rest
LID_TOP = 58


def laptop():
    """An open laptop on the rug, its screen showing yesterday's empty git log."""
    by, yf, x0 = LAPTOP_BACK, LAPTOP_FRONT, CX - 140
    o = [f'<defs><radialGradient id="screenglow"><stop offset="0" stop-color="#c98bff" stop-opacity=".35"/>'
         f'<stop offset="1" stop-color="#c98bff" stop-opacity="0"/></radialGradient>'
         f'<linearGradient id="display" x1="0" y1="0" x2="1" y2="1"><stop offset="0" stop-color="#5b2a6e"/>'
         f'<stop offset=".6" stop-color="#9c3f8f"/><stop offset="1" stop-color="#d0609e"/></linearGradient></defs>',
         f'<ellipse cx="{CX}" cy="{(LID_TOP + by) / 2}" rx="230" ry="120" fill="url(#screenglow)"/>',
         f'<ellipse cx="{CX}" cy="{yf + 6}" rx="172" ry="7" fill="#000" opacity=".2"/>',
         f'<rect x="{x0}" y="{LID_TOP}" width="280" height="{by - LID_TOP}" rx="9" fill="#1c1b21" stroke="#0e0d12" stroke-width="2"/>',
         f'<rect x="{x0 + 8}" y="{LID_TOP + 8}" width="264" height="{by - LID_TOP - 14}" rx="3" fill="url(#display)"/>',
         f'<circle cx="{CX}" cy="{LID_TOP + 4}" r="1.6" fill="#3a3940"/>',
         f'<text x="{x0 + 20}" y="{LID_TOP + 30}" {MONO} font-size="12" fill="#f6ecff">'
         f'<tspan fill="#b9f6ca">~</tspan> $ git log --since=yesterday</text>',
         f'<text x="{x0 + 20}" y="{LID_TOP + 48}" {MONO} font-size="12" fill="#e2c6f2" opacity=".8">(nothing here)</text>',
         f'<text x="{x0 + 20}" y="{LID_TOP + 66}" {MONO} font-size="12" fill="#f6ecff">'
         f'<tspan fill="#b9f6ca">~</tspan> $ <tspan>▍<animate attributeName="fill-opacity" values="1;0" '
         f'keyTimes="0;.5" calcMode="discrete" dur="1.1s" repeatCount="indefinite"/></tspan></text>']
    # keyboard deck in gentle perspective
    o.append(f'<path d="M{x0} {by} H{x0 + 280} L{CX + 158} {yf} H{CX - 158} Z" fill="#d4d6dc" stroke="#8d909a" '
             f'stroke-width="2" stroke-linejoin="round"/>')
    o.append(f'<path d="M{CX - 124} {by + 3} H{CX + 124} L{CX + 134} {by + 22} H{CX - 134} Z" fill="#b9bcc4"/>')
    keys = []
    for row in range(4):
        y = by + 4.2 + row * 4.5
        t = (y - by - 3) / 19
        half = 124 + 10 * t - 3
        kw = 2 * half / 14
        keys += [f'<rect x="{CX - half + i * kw + .6:.1f}" y="{y:.1f}" width="{kw - 1.2:.1f}" height="3.4" rx=".8"/>'
                 for i in range(14)]
    o.append(f'<g fill="#2b2a31">{"".join(keys)}</g>')
    o.append(f'<path d="M{CX - 44} {by + 25} H{CX + 44} L{CX + 47} {yf - 3} H{CX - 47} Z" fill="#c7cad1" stroke="#a3a6ae"/>')
    o.append(f'<rect x="{CX - 158}" y="{yf}" width="316" height="5" rx="2.5" fill="#a8abb3"/>')
    return "".join(o)


def napping_mousey(p):
    """Mousey asleep across the keyboard, paws over the front edge, tail hanging off the side."""
    o = []
    brx, bry = lerp(46, 104, p), lerp(22, 36, p)
    rx, ry = lerp(33, 40, p), lerp(29, 33, p)
    yb = LAPTOP_BACK + 18            # where his belly rests on the keyboard
    bcx = CX - brx * .15
    hx, hy = bcx + brx * .8, yb - ry * .62
    tail_len, tail_w = lerp(40, 120, p), lerp(9, 13, p)
    pw, leg_len = lerp(11, 16, p), lerp(12, 32, p)
    stroke = f'stroke="{OUTLINE}" stroke-width="{OUTLINE_W}"'

    breathe = (f'<animateTransform attributeName="transform" type="scale" '
               + timeline([(0, "1 1"), (1.6, "1.012 1.045"), (3.2, "1 1")], 3.2) + "/>")
    o.append(f'<g transform="translate({bcx:.1f} {yb})"><g>{breathe}<g transform="translate({-bcx:.1f} {-yb})">')

    # black tail draped off the left side of the laptop; the tip twitches now and then
    sx, sy, L = bcx - brx * .92, yb - bry * .55, tail_len
    rest = f"M{f(sx, sy)} C{f(sx - L * .45, sy + 2)} {f(sx - L * .72, sy + L * .3)} {f(sx - L * .6, sy + L * .5)}"
    flick = f"M{f(sx, sy)} C{f(sx - L * .45, sy + 2)} {f(sx - L * .76, sy + L * .28)} {f(sx - L * .74, sy + L * .44)}"
    o.append(outlined_stroke(rest, tail_w, FUR, f'<animate attributeName="d" ' + timeline(
        [(0, rest), (4.6, rest), (5.0, flick), (5.4, rest), (6, rest)], 6) + "/>"))

    # body: black, white belly, the white splash on his back, lit purple by the screen
    o.append(f'<clipPath id="curl"><ellipse cx="{bcx:.1f}" cy="{yb - bry:.1f}" rx="{brx:.1f}" ry="{bry:.1f}"/></clipPath>')
    o.append(f'<ellipse cx="{bcx:.1f}" cy="{yb - bry:.1f}" rx="{brx:.1f}" ry="{bry:.1f}" fill="{FUR}"/>')
    o.append(f'<ellipse cx="{bcx + brx * .25:.1f}" cy="{yb - bry * .15:.1f}" rx="{brx * .6:.1f}" ry="{bry * .38:.1f}" '
             f'fill="{WHITE}" clip-path="url(#curl)"/>')
    o.append(f'<ellipse cx="{bcx + brx * .2:.1f}" cy="{yb - bry * 1.82:.1f}" rx="{brx * .2:.1f}" ry="{bry * .3:.1f}" '
             f'fill="{WHITE}" transform="rotate(-12 {bcx + brx * .2:.1f} {yb - bry * 1.82:.1f})" clip-path="url(#curl)"/>')
    o.append(f'<ellipse cx="{CX}" cy="{LAPTOP_BACK - 20}" rx="150" ry="46" fill="url(#screenglow)" opacity=".55" '
             f'clip-path="url(#curl)"/>')
    o.append(f'<path d="M{f(bcx - brx * .82, yb - bry * 1.05)} Q{f(bcx - brx * .4, yb - bry * 1.75)} {f(bcx - brx * .22, yb - 4)}" '
             f'fill="none" stroke="{OUTLINE}" stroke-width="2" opacity=".45" clip-path="url(#curl)"/>')
    o.append(f'<ellipse cx="{bcx:.1f}" cy="{yb - bry:.1f}" rx="{brx:.1f}" ry="{bry:.1f}" fill="none" {stroke}/>')
    # white hind foot tucked under
    o.append(f'<ellipse cx="{bcx - brx * .55:.1f}" cy="{yb - 4:.1f}" rx="{lerp(9, 16, p):.1f}" ry="{lerp(5.5, 8, p):.1f}" '
             f'fill="{WHITE}" {stroke}/>')
    # white front legs hanging over the palm rest, like his photo on your laptop
    for dx, dy in ((-.5, 0), (.08, 3)):
        x1, y1 = hx + rx * dx, yb - 6
        d = f"M{f(x1, y1)} L{f(x1 - 3, y1 + leg_len + dy)}"
        o.append(outlined_stroke(d, pw, WHITE))
        o.append(f'<ellipse cx="{x1 - 3:.1f}" cy="{y1 + leg_len + dy + pw * .2:.1f}" rx="{pw * .62:.1f}" ry="{pw * .45:.1f}" '
                 f'fill="{WHITE}" {stroke}/>')
    o.append(f'<g transform="rotate(-8 {hx:.1f} {hy:.1f})">{head(hx, hy, rx, ry, p, awake=False)}</g>')
    o.append('</g></g></g>')

    for i in range(3):
        zx, zy = hx + rx * 1.1 + i * 2, hy - ry * .8
        begin = i * 1.2
        o.append(f'<text x="{zx:.1f}" y="{zy:.1f}" {FONT} font-size="{14 + i * 4}" font-weight="700" '
                 f'fill="#d9d0ff" text-anchor="middle" opacity="0">z'
                 f'<animate attributeName="opacity" values="0;1;0" keyTimes="0;.3;1" dur="3.6s" begin="{begin}s" repeatCount="indefinite"/>'
                 f'<animateTransform attributeName="transform" type="translate" values="0 0;{14 + i * 3} -34" '
                 f'dur="3.6s" begin="{begin}s" repeatCount="indefinite"/></text>')
    return "".join(o)


# ---------------------------------------------------------------- the room

def room(night):
    r = ROOMS["night" if night else "day"]
    o = [f'<defs><linearGradient id="wall" x1="0" y1="0" x2="0" y2="1"><stop offset="0" stop-color="{r["wall_top"]}"/>'
         f'<stop offset="1" stop-color="{r["wall_bot"]}"/></linearGradient>'
         f'<linearGradient id="sky" x1="0" y1="0" x2="0" y2="1"><stop offset="0" stop-color="{r["sky_top"]}"/>'
         f'<stop offset="1" stop-color="{r["sky_bot"]}"/></linearGradient>'
         f'<clipPath id="panel"><rect width="{W}" height="{H}" rx="18"/></clipPath></defs>',
         f'<g clip-path="url(#panel)"><rect width="{W}" height="{H}" fill="url(#wall)"/>']
    wx, wy, ww, wh = 64, 58, 112, 92
    o.append(f'<rect x="{wx}" y="{wy}" width="{ww}" height="{wh}" rx="10" fill="url(#sky)" stroke="{r["frame"]}" stroke-width="6"/>')
    if night:
        o.append(f'<mask id="crescent"><rect x="{wx}" y="{wy}" width="{ww}" height="{wh}" fill="#fff"/>'
                 f'<circle cx="{wx + 84}" cy="{wy + 23}" r="12" fill="#000"/></mask>'
                 f'<circle cx="{wx + 78}" cy="{wy + 28}" r="14" fill="#fff4c2" mask="url(#crescent)"/>')
        for i, (sx, sy) in enumerate(((wx + 22, wy + 20), (wx + 40, wy + 62), (wx + 90, wy + 70), (wx + 58, wy + 36))):
            o.append(f'<circle cx="{sx}" cy="{sy}" r="1.8" fill="#fff"><animate attributeName="opacity" '
                     f'values="1;.2;1" dur="{2.4 + i * .7:.1f}s" repeatCount="indefinite"/></circle>')
    else:
        o.append(f'<circle cx="{wx + 82}" cy="{wy + 26}" r="12" fill="#ffd66b"/>')
        o.append(f'<g fill="#fff" opacity=".95"><animateTransform attributeName="transform" type="translate" '
                 f'values="0 0;10 0;0 0" dur="14s" repeatCount="indefinite"/>'
                 f'<ellipse cx="{wx + 34}" cy="{wy + 58}" rx="16" ry="7"/><ellipse cx="{wx + 46}" cy="{wy + 53}" rx="11" ry="8"/></g>')
    o.append(f'<path d="M{wx + ww / 2} {wy} V{wy + wh} M{wx} {wy + wh / 2} H{wx + ww}" stroke="{r["frame"]}" stroke-width="4"/>')
    o.append(f'<rect x="{wx - 8}" y="{wy + wh}" width="{ww + 16}" height="7" rx="3" fill="{r["frame"]}"/>')
    fy = 204
    o.append(f'<rect y="{fy - 7}" width="{W}" height="7" fill="{r["board"]}"/>')
    o.append(f'<rect y="{fy}" width="{W}" height="{H - fy}" fill="{r["floor"]}"/>')
    o.append(f'<path d="{" ".join(f"M0 {y} H{W}" for y in (fy + 22, fy + 52, fy + 82))}" stroke="{r["plank"]}" stroke-width="2"/>')
    o.append(f'<ellipse cx="{CX}" cy="{G + 2}" rx="175" ry="19" fill="{r["rug"]}"/>'
             f'<ellipse cx="{CX}" cy="{G + 2}" rx="150" ry="13" fill="none" stroke="{r["rug_in"]}" stroke-width="3" stroke-dasharray="2 7" stroke-linecap="round"/>')
    px = 712
    sway = rotate([(0, 0), (2.5, 4), (5, 0)], px, G - 40, 5)
    leaves = "".join(f'<ellipse cx="{px}" cy="{G - 40 - h / 2}" rx="7" ry="{h / 2}" fill="{col}" '
                     f'transform="rotate({ang} {px} {G - 40})"/>'
                     for h, ang, col in ((44, -28, "#6fbf83"), (52, 0, "#5aa86f"), (44, 28, "#6fbf83"),
                                         (34, -55, "#84cf95"), (34, 55, "#84cf95")))
    o.append(f'<g>{sway}{leaves}</g>')
    o.append(f'<path d="M{px - 20} {G - 42} H{px + 20} L{px + 15} {G} H{px - 15} Z" fill="#e58e6b" stroke="#a5583d" stroke-width="2.5" stroke-linejoin="round"/>')
    o.append(f'<rect x="{px - 23}" y="{G - 46}" width="46" height="8" rx="3" fill="#ee9f7e" stroke="#a5583d" stroke-width="2.5"/>')
    return "".join(o), r


def render(avg, nap=False):
    p = growth_fraction(avg)
    scene, r = room(night=nap)
    if nap:
        cat = laptop() + yarn(CX + 192, 14, roll=False) + napping_mousey(p)
    else:
        cat = awake_mousey(p)
    stage = stage_name(p)
    pct = round(p * 100)
    tagline = ("no commits yesterday, so Mousey's asleep on the laptop" if nap
               else "Mousey grows with your commits · naps on days off")
    bar_w, bx = 120, W - 28 - 120
    o = [f'<svg xmlns="http://www.w3.org/2000/svg" width="{W}" height="{H}" viewBox="0 0 {W} {H}" role="img" '
         f'aria-label="Mousey the tuxedo cat as a {stage}, {"asleep on a laptop" if nap else "playing with yarn"}, '
         f'sized by {avg:.1f} commits a day over the last {WINDOW_DAYS} days.">',
         scene, cat,
         f'<text x="28" y="40" {FONT} font-size="16" font-weight="700" fill="{r["text"]}">~/mousey</text>',
         f'<text x="{W - 28}" y="40" {FONT} font-size="13" fill="{r["sub"]}" text-anchor="end">{tagline}</text>',
         f'<text x="28" y="283" {FONT} font-size="14" font-weight="600" fill="{r["text"]}">Mousey, {stage} · '
         f'{avg:.1f} commits/day over the last {WINDOW_DAYS} days</text>',
         f'<text x="{bx - 10}" y="283" {FONT} font-size="13" fill="{r["text"]}" text-anchor="end">{pct}% grown</text>',
         f'<rect x="{bx}" y="273" width="{bar_w}" height="11" rx="5.5" fill="{r["bar_bg"]}"/>',
         f'<rect x="{bx}" y="273" width="{max(bar_w * p, 11):.1f}" height="11" rx="5.5" fill="{r["bar"]}"/>',
         f'</g><rect x=".75" y=".75" width="{W - 1.5}" height="{H - 1.5}" rx="18" fill="none" stroke="#000" '
         f'stroke-opacity=".08" stroke-width="1.5"/></svg>']
    return "".join(o)


# ---------------------------------------------------------------- command line

def main(argv):
    global CURVE, GROWN_AT
    args = list(argv)

    def option(name, default=None):
        if name in args:
            i = args.index(name)
            value = args[i + 1]
            del args[i:i + 2]
            return value
        return default

    def flag(name):
        if name in args:
            args.remove(name)
            return True
        return False

    CURVE = option("--curve", CURVE)
    GROWN_AT = float(option("--grown-at", GROWN_AT))
    public_only, nap, demo = flag("--public-only"), flag("--nap"), flag("--demo")
    if CURVE not in ("linear", "sqrt", "log") or len(args) != 2:
        raise SystemExit(__doc__)

    if demo:
        avg, out = float(args[0]), args[1]
    else:
        login, out = args
        token = os.environ.get("GITHUB_TOKEN")
        if not token:
            raise SystemExit("Set GITHUB_TOKEN")
        stats = fetch(login, token, public_only=public_only)
        avg, nap = stats["avg"], stats["yesterday"] == 0
        print(f"{stats['commits']} commits from {stats['first']} to {stats['last']}: "
              f"{avg:.2f}/day, {stats['yesterday']} contributions yesterday")
    os.makedirs(os.path.dirname(out) or ".", exist_ok=True)
    with open(out, "w") as fh:
        fh.write(render(avg, nap=nap))
    print(f"wrote {out} (Mousey, {stage_name(growth_fraction(avg))}, {'asleep on the laptop' if nap else 'awake'})")


if __name__ == "__main__":
    main(sys.argv[1:])
