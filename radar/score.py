"""Сигналы хайпа → индекс хайпа (горячо сейчас) и потенциал глобальности (способно стать мировым)."""
from __future__ import annotations
import math, re
from datetime import datetime, timedelta
from .common import norm, now, parse_day
from .detect import multi, is_spike

REGION = {**dict.fromkeys("US CA".split(), "Сев. Америка"), **dict.fromkeys("MX BR AR CO".split(), "Лат. Америка"),
    **dict.fromkeys("GB DE FR ES IT NL PL SE UA".split(), "Европа"), **dict.fromkeys("IN SG ID VN TH PH AU".split(), "Южная Азия и Океания"),
    **dict.fromkeys("JP KR TW".split(), "Восточная Азия"), **dict.fromkeys("TR IL SA EG NG ZA".split(), "Ближний Восток и Африка"), "KZ": "Центральная Азия"}
FAMILY = {"search": "Поиск", "wiki": "Википедия", "news": "Новости", "social": "Соцсети", "tech": "Техсообщество", "money": "Инвесторы и ставки"}
ROUTINE = {"sport", "weather", "people", "culture", "politics"}
clip = lambda v, a=0.0, b=1.0: max(a, min(b, v))

def families(t, a, cfg):
    ms = t["mentions"]; by = {}
    for m in ms: by.setdefault(m.family, []).append(m)
    f = {}
    if s := by.get("search"):
        g = len({m.geo for m in s}); tr = sum(m.value for m in s)
        f["search"] = .5 * clip(g / 6) + .5 * clip(math.log10(tr + 1) / 5.5)
    if a and a["langs"] and a["ratio"] < cfg["detect"]["ratio"] and len(a["langs"]) < 3: f["wiki"] = .2 + .1 * clip(math.log2(a["best"]) / 4)   # всплеск в 1–2 языках
    elif a and (is_spike(a, cfg) or len(a["langs"]) >= 3): f["wiki"] = clip(.25 + (a["z"] - 2) / 10 + math.log2(max(1, a["ratio"])) / 10)
    if s := by.get("news"): f["news"] = .7 * clip(len({m.geo for m in s}) / 5) + .3 * clip(len(s) / 10)
    if s := by.get("social"): f["social"] = clip(math.log10(sum(m.value for m in s) + 1) / 4.5)
    if s := by.get("tech"): f["tech"] = clip(math.log10(sum(m.value for m in s) + 1) / 3.6)
    if s := by.get("money"):
        f["money"] = max(clip(math.log10(m.value + 1) / 6.7) if m.source == "polymarket" else clip(m.value / 12) for m in s)
    return {k: round(v, 3) for k, v in f.items()}

def classify(t, e, cfg):
    """Ниша по описанию Wikidata, названию и заголовкам (если включён ИИ — он уточняет)."""
    desc, name = norm((e or {}).get("desc", "")), norm(t["label"] + " " + (e or {}).get("en", ""))
    heads = " | ".join(norm(c) for m in t["mentions"][:40] for c in m.context[:2])
    best, bs, pos = "other", 0, {}
    S = {}
    for k, n in cfg["niches"].items():
        s = 0
        for w in n["words"]:
            r = re.compile(r"\b" + re.escape(norm(w)) + r"(s|es)?\b")
            if m := r.search(desc): pos[k] = min(pos.get(k, 999), m.start())
            s += 3 * bool(r.search(desc)) + 2 * bool(r.search(name)) + min(2, .5 * len(r.findall(heads)))
        S[k] = s
    if pos: S[min(pos, key=pos.get)] += 1.5           # «актриса и предприниматель» — это прежде всего актриса
    for k, s in S.items():
        if s > bs: best, bs = k, s
    return best if bs >= 1 else "other"

def score(t, series, end, cfg):
    W, V = cfg["weights"], cfg["verdict"]
    a = multi(series, end, cfg) if series else None
    if a and a["tracked"] == 0: a = None
    f = families(t, a, cfg)
    geos = sorted({m.geo for m in t["mentions"] if m.geo}); sgeos = {m.geo for m in t["mentions"] if m.family == "search"}
    regions = {REGION.get(g, g) for g in geos}
    langs = sorted(set(a["langs"]) if a else {m.lang for m in t["mentions"] if m.family in ("search", "news")})
    geo = .6 * clip(len(geos) / 10) + .4 * clip((len(regions) - 1) / 3)
    lang = clip((len(langs) - 1) / 6) * (1 if a else .6)
    n = len(f); cross = .5 * clip((n - 1) / 3) + .5 * clip(sum(f.values()) / 3)
    fresh = [m for m in t["mentions"] if datetime.fromisoformat(m.ts) > now() - timedelta(hours=30)]
    up = lambda r: 1 - math.exp(-math.log2(max(1, r)) / 2)
    # всплеск редкой статьи с 200 до 5 000 просмотров не равен всплеску до миллиона: учитываем массу внимания
    mass = clip((math.log10(max(1, a["level"])) - 3.5) / 2.5) if a else 0
    spike = max(up(a["ratio"]), .7 * up(a["best"])) * (.3 + .7 * mass) if a else 0
    direct = max(f.get("search", 0), .8 * f.get("social", 0), .8 * f.get("tech", 0))
    spike = max(spike, .85 * direct)
    accel = clip(a["accel"] / 2) if a else (.5 if fresh and len(fresh) >= .7 * len(t["mentions"]) else .15)
    if a and a["phase"] == "взлёт": accel = max(accel, .4)
    days = a["days"] if a else 1
    early = 1.0 if ({"tech", "money", "social"} & set(f)) and len(sgeos) < 4 else 0.0
    S = dict(spike=spike, cross=cross, breadth=.6 * max(geo, lang) + .4 * min(geo, lang), accel=accel, persist=clip(days / 5), geo=geo, lang=lang, early=early)
    H = 100 * sum(W["hype"][k] * S[k] for k in W["hype"]); G = 100 * sum(W["global"][k] * S[k] for k in W["global"])
    if n == 1 and len(langs) <= 2 and len(geos) <= 2: H *= .6
    if t.get("seasonal"): G *= V["seasonal_penalty"]; H *= .6
    elif t["niche"] in ROUTINE or t.get("died"): G *= V["routine_penalty"]
    phase = a["phase"] if a else "новый сигнал" if accel >= .5 else "держится"
    if phase == "норма" and "search" in f: phase = "новый сигнал" if fresh else "держится"       # поиск опережает Википедию на сутки
    t.update(hype=round(H, 1), glob=round(G, 1), signals={k: round(v, 3) for k, v in S.items()}, families=f, geos=geos, regions=sorted(regions), langs=langs,
             anomaly=a and {k: a[k] for k in ("z", "ratio", "accel", "days", "phase", "level", "base", "tracked")}, phase=phase, days=days,
             in_home=cfg["home_geo"] in sgeos)
    t["verdict"] = verdict(t, V, a, cfg)
    return t

def verdict(t, V, a, cfg):
    f, g, l = set(t["families"]), len(t["geos"]), len(t["langs"])
    if t.get("seasonal"): return "calendar"
    if not f: return "quiet"
    if t["phase"] == "затухает" and "search" not in f: return "fading"
    if f == {"news"}: return "news"                # пишут, но люди не ищут: это ещё не хайп
    gl, ca = V["global"], V["candidate"]
    if t["glob"] >= gl["score"] and len(f) >= gl["families"] and (g >= gl["geos"] or l >= gl["langs"]): return "global"
    if t["glob"] >= ca["score"] and (len(f) >= ca["families"] or l >= gl["langs"]) and (g >= ca["geos"] or l >= ca["langs"]) and t["phase"] != "затухает": return "candidate"
    if f <= {"tech", "money"}: return "niche"

    return "local"
