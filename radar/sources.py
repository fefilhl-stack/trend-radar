"""Коллекторы. Каждый возвращает список Mention; падение одного не роняет остальные."""
from __future__ import annotations
import os, re, html
from datetime import datetime, timedelta, timezone
from email.utils import parsedate_to_datetime
from xml.etree import ElementTree as ET
from .common import Mention, get, get_json, now, pmap, log

HT = "{https://trends.google.com/trending/rss}"
GEO_LANG = dict(US="en", GB="en", CA="en", AU="en", IN="en", SG="en", PH="en", NG="en", ZA="en", DE="de", FR="fr", ES="es", MX="es",
    AR="es", CO="es", IT="it", NL="nl", PL="pl", SE="sv", BR="pt", JP="ja", KR="ko", TW="zh", ID="id", VN="vi", TH="th", TR="tr",
    IL="he", SA="ar", EG="ar", UA="uk", KZ="ru")

def _traffic(s): 
    m = re.match(r"([\d.,]+)\s*([KkMm]?)", s or ""); 
    return float(m[1].replace(",", "")) * {"k": 1e3, "m": 1e6}.get(m[2].lower(), 1) if m else 0.0

def google_trends(cfg):
    def one(geo):
        r = get("https://trends.google.com/trending/rss", params={"geo": geo}, per_host=3)
        if r is None: raise RuntimeError("404")
        return parse_trends(r.content, geo)
    return _gather("google_trends", one, cfg["geos"])

def parse_trends(xml: bytes, geo: str):
    out = []
    for it in ET.fromstring(xml).iter("item"):
        news = [n.findtext(HT + "news_item_title") or "" for n in it.findall(HT + "news_item")]
        urls = [n.findtext(HT + "news_item_url") or "" for n in it.findall(HT + "news_item")]
        ts = parsedate_to_datetime(it.findtext("pubDate")).astimezone(timezone.utc)
        out.append(Mention("google_trends", "search", it.findtext("title").strip(), ts.isoformat(), GEO_LANG.get(geo, "en"), geo,
                           _traffic(it.findtext(HT + "approx_traffic")), urls[0] if urls else "", [html.unescape(x) for x in news if x]))
    return out

def google_news(cfg):
    def one(kv):
        geo, hl = kv; lang = hl.split("-")[0]
        r = get("https://news.google.com/rss", params={"hl": hl, "gl": geo, "ceid": f"{geo}:{hl if geo in ('BR','MX') else lang}"}, per_host=3)
        return parse_news(r.content, geo, lang)
    return _gather("google_news", one, cfg["news_geos"].items())

def parse_news(xml: bytes, geo, lang):
    out = []
    for i, it in enumerate(ET.fromstring(xml).iter("item")):
        t = it.findtext("title") or ""; src = it.findtext("source") or ""
        if src and t.endswith(" - " + src): t = t[: -len(src) - 3]
        ts = parsedate_to_datetime(it.findtext("pubDate")).astimezone(timezone.utc)
        out.append(Mention("google_news", "news", t, ts.isoformat(), lang, geo, float(max(1, 40 - i)), it.findtext("link") or "", [t], "headline"))
    return out

def hacker_news(cfg):
    since = int((now() - timedelta(hours=48)).timestamp())
    d = get_json("https://hn.algolia.com/api/v1/search", params={"tags": "story", "numericFilters": f"created_at_i>{since},points>60",
        "hitsPerPage": 100, "attributesToHighlight": "none", "attributesToRetrieve": "title,points,num_comments,created_at_i,url"})
    return [Mention("hacker_news", "tech", h["title"], datetime.fromtimestamp(h["created_at_i"], timezone.utc).isoformat(), "en", "",
                    h["points"] + h.get("num_comments", 0), f"https://news.ycombinator.com/item?id={h['objectID']}", [h["title"]], "headline") for h in d["hits"]]

def bluesky(cfg):
    d = get_json("https://public.api.bsky.app/xrpc/app.bsky.unspecced.getTrends", params={"limit": 25})
    return [Mention("bluesky", "social", t["displayName"], t["startedAt"], "en", "", t.get("postCount", 0), "https://bsky.app" + t["link"],
                    [x for x in (t["displayName"], t.get("description")) if x], "headline") for t in d["trends"]]

def mastodon(cfg):
    out = []
    for t in get_json("https://mastodon.social/api/v1/trends/tags", params={"limit": 20}):
        h = [int(x["accounts"]) for x in t["history"]]
        base = sum(h[2:]) / max(1, len(h) - 2)
        if max(h[:2]) < 60 or max(h[:2]) < 3 * base: continue
        name = re.sub(r"(?<=[a-z])(?=[A-Z])", " ", t["name"])
        out.append(Mention("mastodon", "social", name, now().isoformat(), "en", "", max(h[:2]), t["url"], [name], "headline"))
    return out

def stocktwits(cfg):
    d = get_json("https://api.stocktwits.com/api/2/trending/symbols.json")
    out = []
    for s in d["symbols"][:30]:
        out.append(Mention("stocktwits", "money", _company(s["title"]), now().isoformat(), "en", "", s.get("trending_score") or 1,
                           f"https://stocktwits.com/symbol/{s['symbol']}", [f"{s['symbol']} stock: {s['title']}"]))
    return out

def apewisdom(cfg):
    """Акции, о которых заговорили на Reddit: упоминания за сутки против предыдущих суток."""
    d = get_json("https://apewisdom.io/api/v1.0/filter/all-stocks/page/1"); out = []
    for s in d["results"][:60]:
        n, p = int(s["mentions"] or 0), int(s.get("mentions_24h_ago") or 0)
        if n < 25 or n < 1.8 * max(p, 5): continue
        out.append(Mention("apewisdom", "money", _company(html.unescape(s["name"])), now().isoformat(), "en", "", min(12, 3 + n / max(p, 5)),
                           f"https://apewisdom.io/stocks/{s['ticker']}/", [f"{s['ticker']} ({html.unescape(s['name'])}): {n} упоминаний на Reddit за сутки, было {p}"]))
    return out

def _company(s):
    s = re.sub(r"\b(Inc|Corp|Corporation|Ltd|Co|Company|Holdings?|Group|PLC|N\.?V|ADR|Ordinary Shares.*|Class [A-C]|L\.?P)\b\.?|,", " ", s)
    return re.sub(r"[\s&-]+$", "", re.sub(r"\s+", " ", s)).strip()

SPORT_SLUG = re.compile(r"\b(vs\.?|@)\b|^(nfl|nba|nhl|mlb|cfb|cbb|epl|ufc|atp|wta|cs2|lol|dota)", re.I)
def polymarket(cfg):
    d = get_json("https://gamma-api.polymarket.com/events", params={"limit": 60, "order": "volume24hr", "ascending": "false", "closed": "false"}, timeout=60)
    out = []
    for e in d:
        if SPORT_SLUG.search(e["title"]) or SPORT_SLUG.search(e.get("slug", "")): continue
        out.append(Mention("polymarket", "money", e["title"], now().isoformat(), "en", "", float(e.get("volume24hr") or 0),
                           f"https://polymarket.com/event/{e['slug']}", [e["title"]], "headline"))
    return out

def coingecko(cfg):
    d = get_json("https://api.coingecko.com/api/v3/search/trending")
    return [Mention("coingecko", "money", c["item"]["name"], now().isoformat(), "en", "", 15 - i, f"https://www.coingecko.com/en/coins/{c['item']['id']}",
                    [f"{c['item']['name']} ({c['item']['symbol']}) cryptocurrency"]) for i, c in enumerate(d.get("coins", []))]

def github_repos(cfg):
    since = (now() - timedelta(days=10)).strftime("%Y-%m-%d")
    h = {"Authorization": f"Bearer {os.environ['GITHUB_TOKEN']}"} if os.environ.get("GITHUB_TOKEN") else None
    d = get_json("https://api.github.com/search/repositories", params={"q": f"created:>{since} stars:>400", "sort": "stars", "per_page": 30}, headers=h)
    return [Mention("github", "tech", r["name"].replace("-", " "), r["created_at"].replace("Z", "+00:00"), "en", "", r["stargazers_count"], r["html_url"],
                    [f"{r['name']}: {(r['description'] or '')[:160]}"], "headline") for r in d["items"]]

def youtube(cfg):
    key = os.environ.get("YOUTUBE_API_KEY")
    if not key: raise Skip("нет ключа YOUTUBE_API_KEY")
    def one(geo):
        d = get_json("https://www.googleapis.com/youtube/v3/videos", params={"part": "snippet,statistics", "chart": "mostPopular", "regionCode": geo, "maxResults": 30, "key": key})
        return [Mention("youtube", "social", v["snippet"]["title"], v["snippet"]["publishedAt"].replace("Z", "+00:00"), GEO_LANG.get(geo, "en"), geo,
                        float(v["statistics"].get("viewCount", 0)), f"https://youtu.be/{v['id']}", [v["snippet"]["title"]], "headline") for v in d["items"]]
    return _gather("youtube", one, cfg["geos"])

class Skip(Exception): pass

def _gather(name, fn, items):
    out, bad = [], []
    for x, r in pmap(fn, items, 4):
        if isinstance(r, Exception): bad.append(f"{x if isinstance(x, str) else x[0]}: {r}")
        else: out += r
    if bad: log(name, "сбои:", "; ".join(bad[:6]), "…" if len(bad) > 6 else "")
    if not out: raise RuntimeError(bad[0] if bad else "пустой ответ")
    return out

ALL = dict(google_trends=google_trends, google_news=google_news, hacker_news=hacker_news, bluesky=bluesky, mastodon=mastodon,
           apewisdom=apewisdom, stocktwits=stocktwits, polymarket=polymarket, coingecko=coingecko, github=github_repos, youtube=youtube)

def collect(cfg):
    mentions, health = [], {}
    for (name, fn), r in pmap(lambda kv: kv[1](cfg), ALL.items(), 5):
        if isinstance(r, Skip): health[name] = {"ok": None, "n": 0, "note": str(r)}
        elif isinstance(r, Exception): health[name] = {"ok": False, "n": 0, "note": str(r)[:120]}
        else: health[name] = {"ok": True, "n": len(r), "note": ""}; mentions += r
        log(name, health[name])
    return mentions, health
