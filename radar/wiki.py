"""Wikipedia/Wikidata: история внимания, языковая широта и привязка запросов к сущностям (QID)."""
from __future__ import annotations
import os, re
from collections import defaultdict
from datetime import timedelta
from urllib.parse import quote
from .common import get_json, pmap, tokens, norm, is_cjk, day, parse_day, now, log

PV = "https://wikimedia.org/api/rest_v1/metrics/pageviews"
SKIP = re.compile(r"^(Special|Wikipedia|File|Portal|Help|Category|Template|Talk|User|Spezial|Datei|Hilfe|Spécial|Fichier|Portail|Aide|Especial|Anexo|"
    r"Archivo|Ayuda|Wikipédia|Ficheiro|Служебная|Википедия|Файл|Портал|Категория|Speciale|Aiuto|Portale|特別|特殊|Wikipédia|ファイル|Specjalna|Özel|Vikipedi|"
    r"Speciaal|특수기능|위키백과|Спеціальна|Вікіпедія|Istimewa|Đặc_biệt|Wikipedie|خاص|ويكيبيديا|ویژه|ویکی‌پدیا|Khusus|Berkas|Bestand|Plik|Dosya|Tập_tin)[:：]", re.I)
MAIN = {"Main_Page", "Wikipedia:Hauptseite", "Hauptseite", "メインページ", "Заглавная_страница", "Pagina_principale", "首页", "الصفحة_الرئيسية", "Strona_główna",
        "Ana_Sayfa", "Hoofdpagina", "Головна_сторінка", "Halaman_Utama", "Trang_Chính", "صفحهٔ_اصلی", "대문", "-", "Undefined", "Cookie_(informatique)", "Search"}

def ok_title(t): return t not in MAIN and not SKIP.match(t) and not t.endswith((".php", ".html", ".xml")) and "/" != t[:1]

def last_wiki_day():
    """Последний день, за который Wikimedia уже посчитала просмотры."""
    for back in (1, 2, 3):
        d = now() - timedelta(days=back)
        try:
            if top("en", day(d)): return day(d)
        except RuntimeError: pass
    raise RuntimeError("Wikimedia не отдаёт просмотры")

_top_cache = {}
def top(lang, d):
    if (lang, d) in _top_cache: return _top_cache[(lang, d)]
    y, m, dd = d.split("-")
    j = get_json(f"{PV}/top/{lang}.wikipedia/all-access/{y}/{m}/{dd}")
    res = {a["article"]: a["views"] for a in j["items"][0]["articles"] if ok_title(a["article"])} if j else {}
    if res: _top_cache[(lang, d)] = res
    return res

def candidates(cfg, end):
    """Статьи, которые резко выросли в топ-1000 своего языка: список (lang, title, views, ratio)."""
    refs = [day(parse_day(end) - timedelta(days=k)) for k in (7, 14, 21, 28)]
    jobs = [(l, d) for l in cfg["wiki_langs"] for d in [end, *refs]]
    pmap(lambda x: top(*x), jobs, 8)
    out = []
    for l in cfg["wiki_langs"]:
        cur = _top_cache.get((l, end))
        if not cur: log("wiki top: нет данных", l); continue
        past = [_top_cache[(l, d)] for d in refs if (l, d) in _top_cache]
        if not past: continue
        mv = cfg["detect"]["min_views"]; floor = mv.get(l, mv["default"])
        rows = []
        for t, v in cur.items():
            if v < floor: break
            base = sorted(p.get(t, min(p.values())) for p in past)[len(past) // 2]
            if v / base >= cfg["detect"]["ratio"]: rows.append((l, t.replace("_", " "), v, v / base))
        rows.sort(key=lambda r: -(r[3] ** .5) * r[2] ** .5)
        out += rows[: cfg["detect"]["wiki_candidates_per_lang"]]
    return out

def api(lang, **p): return get_json(f"https://{lang}.wikipedia.org/w/api.php", params={"format": "json", "formatversion": 2, "action": "query", **p})

def link_titles(lang, titles):
    """Точные названия статей → {title: (каноническое название, QID)}."""
    out = {}
    def one(chunk):
        q = api(lang, titles="|".join(chunk), prop="pageprops", ppprop="wikibase_item|disambiguation", redirects=1)["query"]
        alias = {}
        for k in ("normalized", "redirects"):
            for r in q.get(k, []): alias[r["from"]] = r["to"]
        pages = {p["title"]: p for p in q["pages"] if "missing" not in p}
        for t in chunk:
            c = t
            for _ in range(3): c = alias.get(c, c)
            pp = pages.get(c, {}).get("pageprops", {})
            if "wikibase_item" in pp and "disambiguation" not in pp: out[t] = (c, pp["wikibase_item"])
    ts = list(dict.fromkeys(titles))
    for _, r in pmap(one, [ts[i:i + 50] for i in range(0, len(ts), 50)], 4):
        if isinstance(r, Exception): log("wiki link", lang, r)
    return out

def accept(query, title):
    """Похожа ли найденная статья на запрос: защищает от случайных привязок."""
    base = re.sub(r"\s*[(（].*?[)）]", "", title)
    a, b = norm(query), norm(base)
    if not a or not b: return False
    if a.replace(" ", "") == b.replace(" ", ""): return True
    if a == norm(base.split(":")[0]): return True
    if is_cjk(query) or is_cjk(title): return len(b) >= 2 and (b in a or (a in b and len(a) / len(b) >= .5))
    q, t = set(tokens(query)), set(tokens(base))
    if not q or not t: return False
    # «павлодар марафон» ↔ «Павлодарский марафон»: словоформы сравниваем по общему началу от 5 букв
    def same(a, b): return a == b or (len(a) >= 5 and len(b) >= 5 and len(os.path.commonprefix([a, b])) >= max(5, .7 * min(len(a), len(b))))
    common = {x for x in t if any(same(x, y) for y in q)}; q = {next((x for x in t if same(x, y)), y) for y in q}
    if t <= q: return len(t) >= 2 or len(q) <= 2 and len(next(iter(t))) >= 4
    return len(common) >= 2 and len(common) / len(q) >= .6 or (q <= t and len(q) == 1 and len(t) <= 2 and len(a) >= 5)

def search_entity(lang, query):
    q = api(lang, generator="search", gsrsearch=query, gsrlimit=3, prop="pageprops", ppprop="wikibase_item|disambiguation")
    pages = sorted((q.get("query") or {}).get("pages", []), key=lambda p: p.get("index", 9))
    for p in pages:
        pp = p.get("pageprops", {})
        if "wikibase_item" in pp and "disambiguation" not in pp and accept(query, p["title"]): return p["title"], pp["wikibase_item"]
    return None

def describe(qids, langs):
    """QID → названия, описание, статьи по языкам, типы."""
    out = {}
    def one(chunk):
        j = get_json("https://www.wikidata.org/w/api.php", params={"action": "wbgetentities", "format": "json", "ids": "|".join(chunk),
            "props": "labels|descriptions|sitelinks|claims", "languages": "en|ru|mul", "sitefilter": "|".join(l + "wiki" for l in {*langs, "en"})}, timeout=60)
        for q, e in (j.get("entities") or {}).items():
            cl = e.get("claims", {})
            def ids(p): return [c["mainsnak"]["datavalue"]["value"]["id"] for c in cl.get(p, []) if c["mainsnak"].get("datavalue")]
            died = [c["mainsnak"]["datavalue"]["value"]["time"][1:11] for c in cl.get("P570", []) if c["mainsnak"].get("datavalue")]
            lb = {k: v["value"] for k, v in e.get("labels", {}).items()}; sl = {k[:-4]: v["title"] for k, v in e.get("sitelinks", {}).items() if k.endswith("wiki")}
            clean = lambda s: re.sub(r"\s*[(（].*?[)）]$", "", s)      # у многих персон имя лежит только в «mul» (общее для всех языков)
            out[q] = {"en": lb.get("en") or lb.get("mul") or clean(sl.get("en") or next(iter(sl.values()), "")), "ru": lb.get("ru") or clean(sl.get("ru", "")),
                      "desc": e.get("descriptions", {}).get("en", {}).get("value", ""), "dru": e.get("descriptions", {}).get("ru", {}).get("value", ""), "types": ids("P31"), "died": died[0] if died else "",
                      "links": sl}
    qs = list(dict.fromkeys(qids))
    for _, r in pmap(one, [qs[i:i + 25] for i in range(0, len(qs), 25)], 3):
        if isinstance(r, Exception): log("wikidata", r)
    return out

def link_graph(titles):
    """Кто на кого ссылается среди кандидатов (en-вики). Взаимная ссылка + одновременный всплеск = один сюжет."""
    ts = list(dict.fromkeys(titles)); parts = [ts[i:i + 50] for i in range(0, len(ts), 50)]; out = defaultdict(set)
    def one(ab):
        cont = {}
        for _ in range(6):
            j = api("en", titles="|".join(ab[0]), prop="links", pltitles="|".join(ab[1]), pllimit="max", plnamespace=0, **cont)
            for p in j.get("query", {}).get("pages", []): out[p["title"]] |= {x["title"] for x in p.get("links", [])}
            if "continue" not in j: break
            cont = j["continue"]
    for _, r in pmap(one, [(a, b) for a in parts for b in parts], 3):
        if isinstance(r, Exception): log("граф ссылок", r)
    return out

def pageviews(lang, title, start, end):
    t = quote(title.replace(" ", "_"), safe="")
    j = get_json(f"{PV}/per-article/{lang}.wikipedia/all-access/user/{t}/daily/{start.replace('-', '')}00/{end.replace('-', '')}00", per_host=8)
    return {f"{i['timestamp'][:4]}-{i['timestamp'][4:6]}-{i['timestamp'][6:8]}": i["views"] for i in (j or {}).get("items", [])}

def load_series(ents, store, end, history_days, langs):
    """Дотягивает дневные просмотры для QID во всех языках. store[qid][lang] = {day: views} (инкрементально)."""
    jobs, first = [], day(parse_day(end) - timedelta(days=history_days - 1))
    for q, e in ents.items():
        for l in [l for l in store.get(q, {}) if l not in langs]: del store[q][l]
        for l, t in e["links"].items():
            if l not in langs: continue
            have = store.setdefault(q, {}).setdefault(l, {})
            for d in [d for d in have if d < first]: del have[d]
            last = max(have) if have else ""
            if last >= end: continue
            start = day(parse_day(last) - timedelta(days=1)) if last else first     # пересчитываем последний день: данные доезжают
            jobs.append((q, l, t, start))
    log(f"wiki series: {len(jobs)} запросов")
    fails = 0
    for (q, l, t, s), r in pmap(lambda j: pageviews(j[1], j[2], j[3], end), jobs, 10):
        if isinstance(r, Exception): fails += 1
        else: store[q][l].update(r)
    if fails: log("wiki series: сбоев", fails)
    return store
