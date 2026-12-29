"""Поддельный интернет для сквозного теста: форматы ответов сняты с живых API 29.12.2026, числа синтетические."""
import json, math, random, re
from datetime import datetime, timedelta, timezone
from urllib.parse import unquote
NOW = datetime(2026, 12, 29, 9, 0, tzinfo=timezone.utc); END = NOW - timedelta(days=1)
LANGS = "en de fr es ja ru it pt zh ar pl tr nl ko uk id vi fa".split()
# id: (en, описание, языки со всплеском, сила, дней назад пик, страны в трендах, запрос)
W = {
 "Q1": ("Quantum Loom", "American artificial intelligence company", LANGS[:12], 30, 0, "US GB DE FR JP IN BR KR ES".split(), "quantum loom ai"),
 "Q2": ("Pavlodar Marathon", "annual city event in Kazakhstan", ["ru"], 14, 0, ["KZ"], "павлодар марафон"),
 "Q3": ("Winter Feast", "public holiday", LANGS, 12, 0, "US GB DE FR IT PL".split(), "winter feast"),
 "Q4": ("Helio Chips", "semiconductor manufacturer", LANGS[:5], 6, 0, ["US", "TW", "KR"], "helio chips stock"),
 "Q8": ("Helio Founder", "Taiwanese entrepreneur", LANGS[:4], 5, 0, [], ""),
 "Q5": ("Old News Corp", "software company", LANGS[:9], 25, 3, [], ""),
 "Q6": ("Steady Bank", "bank", [], 1, 0, [], ""),
 "Q7": ("Rovers FC", "association football club", LANGS[:6], 9, 0, "GB ES IT".split(), "rovers fc score"),
}
def views(q, lang, d):
    en, desc, sp, k, ago, _, _ = W[q]; rnd = random.Random(f"{q}{lang}{d:%Y%m%d}")
    base = (6000 if lang == "en" else 900) * (1 + .12 * math.sin(d.weekday())) * rnd.uniform(.85, 1.15)
    x = 0
    if lang in sp:
        t = (END - timedelta(days=ago) - d).days
        x = k * (.35 ** t if 0 <= t < 8 else .6 ** -t if t < 0 else 0)
        if q == "Q3": t2 = (END.replace(year=2025) - d).days; x = max(x, k * .35 ** t2 if 0 <= t2 < 8 else 0)
    return int(base * (1 + x))
TITLES = {}
for q, w in W.items():
    for l in LANGS: TITLES[(l, w[0] if l == "en" else "Павлодарский марафон" if (q, l) == ("Q2", "ru") else f"{w[0]} {l}")] = q
class R:
    status_code, headers = 200, {}
    def __init__(s, b): s.content = b if isinstance(b, bytes) else json.dumps(b).encode()
    def json(s): return json.loads(s.content)
def item(t, tr, heads): return f"<item><title>{t}</title><ht:approx_traffic>{tr}+</ht:approx_traffic><pubDate>Tue, 29 Dec 2026 00:30:00 -0800</pubDate>" + "".join(f"<ht:news_item><ht:news_item_title>{h}</ht:news_item_title><ht:news_item_url>https://ex.com/{i}</ht:news_item_url></ht:news_item>" for i, h in enumerate(heads)) + "</item>"
def get(url, params=None, headers=None, **kw):
    p = params or {}; host = url.split("/")[2]
    if "trends.google" in host:
        g = p["geo"]; its = "".join(item(w[6], 20000 if q == "Q1" else 500, [f"{w[0]} is everywhere today", f"What is {w[0]}"]) for q, w in W.items() if g in w[5])
        return R(f'<rss xmlns:ht="https://trends.google.com/trending/rss"><channel>{its}</channel></rss>'.encode())
    if "news.google" in host:
        hs = ["Quantum Loom unveils model that shocks investors", "Harbour strike halts container ships across Rotterdam port"]
        return R(("<rss><channel>" + "".join(f"<item><title>{h} - Paper {p['gl']}</title><link>https://n/{i}</link><pubDate>Tue, 29 Dec 2026 06:00:00 GMT</pubDate><source url='x'>Paper {p['gl']}</source></item>" for i, h in enumerate(hs)) + "</channel></rss>").encode())
    if "hn.algolia" in host: return R({"hits": [{"created_at_i": 1798490167, "num_comments": 379, "objectID": "1", "points": 1675, "title": "Quantum Loom: a new kind of model", "url": "x"}]})
    if "bsky" in host: return R({"trends": [{"displayName": "Quantum Loom launch", "description": "Users react.", "link": "/p", "startedAt": "2026-12-28T21:14:36.700638+00:00", "postCount": 9800, "status": "hot", "category": "tech"}]})
    if "mastodon" in host: return R([{"name": "QuantumLoom", "url": "https://m/t", "history": [{"day": "1", "accounts": str(a), "uses": "9"} for a in (300, 80, 0, 0, 0, 0, 0)]}])
    if "stocktwits" in host: return R({"symbols": [{"symbol": "HLIO", "title": "Helio Chips Inc", "trending_score": 11}]})
    if "apewisdom" in host: return R({"results": [{"ticker": "HLIO", "name": "Helio Chips", "mentions": 190, "mentions_24h_ago": 20}]})
    if "polymarket" in host: return R([{"title": "Rovers FC vs. City", "slug": "epl-a", "volume24hr": 9e6}, {"title": "Quantum Loom IPO by June?", "slug": "ql", "volume24hr": 1.2e6}])
    if "coingecko" in host or "github" in host: raise RuntimeError("HTTP 500 тест отказа источника")
    if "wikidata" in host:
        return R({"entities": {q: {"labels": {"en": {"value": W[q][0]}}, "descriptions": {"en": {"value": W[q][1]}}, "sitelinks": {l + "wiki": {"title": t} for (l, t), qq in TITLES.items() if qq == q}, "claims": {}} for q in p["ids"].split("|") if q in W}})
    if host == "wikimedia.org":
        s = url.split("/pageviews/")[1].split("/")
        if s[0] == "top":
            l, d = s[1].split(".")[0], datetime(int(s[3]), int(s[4]), int(s[5]), tzinfo=timezone.utc)
            if d > END: return None
            a = [{"article": t.replace(" ", "_"), "views": views(q, l, d)} for (ll, t), q in TITLES.items() if ll == l] + [{"article": f"Filler_{i}", "views": 500 - i} for i in range(200)]
            return R({"items": [{"articles": sorted(a, key=lambda x: -x["views"])}]})
        l, t = s[1].split(".")[0], unquote(s[4]).replace("_", " "); a, b = [datetime.strptime(x[:8], "%Y%m%d").replace(tzinfo=timezone.utc) for x in s[6:8]]
        q = TITLES[(l, t)]; return R({"items": [{"timestamp": f"{a + timedelta(days=i):%Y%m%d}00", "views": views(q, l, a + timedelta(days=i))} for i in range((b - a).days + 1)]})
    if host.endswith("wikipedia.org"):
        l = host.split(".")[0]
        if p.get("prop") == "links":            # Helio Chips ↔ Helio Founder взаимно ссылаются
            pair = {"Helio Chips": "Helio Founder", "Helio Founder": "Helio Chips"}
            return R({"query": {"pages": [{"title": t, "links": [{"title": pair[t]}] if t in pair and pair[t] in p["pltitles"].split("|") else []} for t in p["titles"].split("|")]}})
        if "titles" in p: return R({"query": {"pages": [{"title": t, "pageprops": {"wikibase_item": TITLES[(l, t)]}} if (l, t) in TITLES else {"title": t, "missing": True} for t in p["titles"].split("|")]}})
        ql = p["gsrsearch"].lower(); hit = [(t, q) for (ll, t), q in TITLES.items() if ll == l and (W[q][0].lower() in ql or t[:7].lower() in ql)]
        return R({"query": {"pages": [{"index": 1, "title": t, "pageprops": {"wikibase_item": q}} for t, q in hit]}} if hit else {})
    raise RuntimeError("нет в тесте: " + url)
