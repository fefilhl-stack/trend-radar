"""Проверка на истории.
  python -m radar.history backtest   — поймал бы радар темы со скриншота и насколько рано
  python -m radar.history year       — слепой поиск: какие темы радар сам назвал бы главными за год
"""
from __future__ import annotations
import json, random, re, sys
from collections import defaultdict
from .common import *
from . import wiki
from .detect import anomaly, is_spike, dense
from .score import classify

# исторические события всплывают в годовщины — к хайпу года не относятся
OLD = re.compile(r"\b(1[0-9]{3}|200\d|201\d)\b.*(attack|war|conflict|hijack|invasion|crash|military)|(attack|war|conflict|hijack|invasion|crash).*\b(1[0-9]{3}|200\d|201\d)\b", re.I)

def first_alerts(series, days, cfg):
    """Дни, когда сработало бы правило: общий всплеск + минимум 3 языка (или все, если их меньше)."""
    mv = cfg["detect"]["min_views"]; X = {l: dense(s, days) for l, s in series.items() if s}
    tot = [sum(v) for v in zip(*X.values())]; hits = []
    for i in range(35, len(days)):
        a = anomaly(tot, i, cfg["detect"]["window"], mv["default"])
        if not is_spike(a, cfg): continue
        n = sum(any(is_spike(anomaly(x, i - k, cfg["detect"]["window"], mv.get(l, mv["default"]) / 2), cfg) for k in range(3)) for l, x in X.items())
        hits.append((days[i], a["ratio"], n))
    return hits, tot

def episodes(hits, gap=4):
    ep = []
    for h in hits:
        if ep and (parse_day(h[0]) - parse_day(ep[-1][-1][0])).days <= gap: ep[-1].append(h)
        else: ep.append([h])
    return ep

def backtest(cfg):
    gold = yaml.safe_load((ROOT / "config/backtest_2026.yaml").read_text("utf-8")); langs = set(cfg["series_langs"])
    end = min("2026-12-26", wiki.last_wiki_day()); days = days_back(end, 395)
    L = wiki.link_titles("en", [g["wiki"] for g in gold if g["wiki"] != "none"])
    rnd = random.Random(7); pool = []
    for d in ("2026-02-11", "2026-05-20", "2026-08-12", "2026-10-07"): pool += rnd.sample(sorted(wiki.top("en", d)), 30)     # контроль: обычные популярные статьи
    C = wiki.link_titles("en", [p.replace("_", " ") for p in pool])
    ents = wiki.describe([v[1] for v in (*L.values(), *C.values())], cfg["wiki_langs"]); store = {}
    wiki.load_series({q: e for q, e in ents.items()}, store, end, 395, langs)
    rows, W = [], {}
    def covers(eps, pk):
        """Эпизод, который накрывает неделю пика (±6 дней: на картинке точность — неделя)."""
        c = [e for e in eps if (parse_day(e[0][0]) - parse_day(pk)).days <= 6 and (parse_day(e[-1][0]) - parse_day(pk)).days >= -6]
        return max(c, key=lambda e: max(h[1] for h in e), default=None)
    for g in gold:
        pk = str(g["peak"]); r = {"topic": g["topic"], "peak": pk, "wiki": g["wiki"]}
        q = L.get(g["wiki"], (None, None))[1]
        if not q or not store.get(q): rows.append({**r, "status": "нет статьи"}); continue
        hits, tot = first_alerts(store[q], days, cfg); e = covers(episodes(hits), pk)
        w = [i for i, d in enumerate(days) if abs((parse_day(d) - parse_day(pk)).days) <= 6]
        r["max_ratio"] = round(max(anomaly(tot, i)["ratio"] for i in w), 1)
        if e:
            al = day(parse_day(e[0][0]) + timedelta(days=1))                 # просмотры публикуются на следующие сутки
            rows.append({**r, "status": "поймано", "alert": al, "lead": (parse_day(pk) - parse_day(al)).days, "langs": max(h[2] for h in e)})
        else: rows.append({**r, "status": "пропущено", "langs": 0})
    # плацебо: те же недели, но чужие статьи — сколько «попаданий» даёт простая случайность
    goldq = {v[1] for v in L.values()}; ctl = [q for q in {v[1] for v in C.values()} - goldq if store.get(q)]
    E = {q: episodes(first_alerts(store[q], days, cfg)[0]) for q in ctl}; pks = [r["peak"] for r in rows if r["status"] != "нет статьи"]
    n = max(1, len(ctl) * len(pks)); ch = [covers(E[q], p) for q in ctl for p in pks]
    have = [r for r in rows if r["status"] != "нет статьи"]; hit = [r for r in have if r["status"] == "поймано"]; ld = sorted(r["lead"] for r in hit)
    res = {"end": end, "rows": rows, "total": len(rows), "testable": len(have), "caught": len(hit), "early": sum(r["lead"] > 0 for r in hit), "median_lead": ld[len(ld) // 2] if ld else None,
           "global4": sum(r["langs"] >= 4 for r in hit), "control": {"articles": len(ctl), "chance": round(100 * sum(c is not None for c in ch) / n, 1),
           "chance4": round(100 * sum(c is not None and max(h[2] for h in c) >= 4 for c in ch) / n, 1), "per_year": round(sum(map(len, E.values())) / max(1, len(ctl)), 1)}}
    SITE.mkdir(parents=True, exist_ok=True); save_state("backtest_v2", res)
    for r in rows: log(r)
    log({k: v for k, v in res.items() if k != "rows"}); return res

def year(cfg, langs=("en", "de", "fr", "es", "ja", "ru", "it", "pt"), n_days=360, keep=60):
    """Слепой прогон: топ-1000 каждого дня в 8 языках → всплески → темы, загоревшиеся сразу в нескольких языках."""
    end = wiki.last_wiki_day(); days = days_back(end, n_days + 30); jobs = [(l, d) for l in langs for d in days]
    bad = sum(isinstance(r, Exception) for _, r in pmap(lambda j: wiki.top(*j), jobs, 10)); log(f"год: {len(jobs)} дней-языков, сбоев {bad}")
    ev = {}
    for l in langs:
        V, fl = defaultdict(dict), {}
        for i, d in enumerate(days):
            t = wiki._top_cache.get((l, d), {}); fl[i] = min(t.values()) if t else 0
            for a, v in t.items(): V[a][i] = v
        k = 0
        for a, s in V.items():
            i = max(s, key=s.get)
            if i < 30: continue
            b = sorted(s.get(j, fl[j]) for j in range(i - 30, i - 2))[14] or 1
            r = s[i] / b
            if r >= 4 and len(s) >= 2: ev[(l, a.replace("_", " "))] = (i, s[i], r); k += 1
        log("год", l, "всплесков:", k)
    Q = defaultdict(list)
    for l in langs:
        mine = sorted((x for x in ev if x[0] == l), key=lambda x: -ev[x][1])[:2500]
        for t, (_, q) in wiki.link_titles(l, [x[1] for x in mine]).items(): Q[q].append((l, *ev[(l, t)]))
    glob, solo = [], []
    for q, es in Q.items():
        i0 = max(es, key=lambda e: e[2])[1]; near = [e for e in es if abs(e[1] - i0) <= 3]; v = sum(e[2] for e in near)
        (glob if len(near) >= 3 else solo).append((v * len(near) ** .5, q, i0, len(near), max(e[3] for e in near)))
    glob.sort(reverse=True); solo = sorted((x for x in solo if x[4] >= 6), reverse=True)[:2200]; log("год: глобальных всплесков", len(glob), "| локальных кандидатов", len(solo))
    E = wiki.describe([t[1] for t in glob + solo], cfg["wiki_langs"]); rows = []
    for w, q, i, n, r in glob + solo:
        e = E.get(q)
        if not e or not e["en"]: continue
        ni = classify({"label": e["en"], "mentions": []}, e, cfg)
        rows.append({"qid": q, "label": e["en"], "ru": e["ru"], "desc": e["desc"], "niche": ni, "peak": days[i], "langs": n, "views": round(w), "ratio": round(r, 1), "died": e["died"][:4] == days[i][:4], "yearly": bool(re.search(r"day of the year|holiday|festival|annual|observance|astronomical|meteor shower", e["desc"], re.I))})
    rows.sort(key=lambda r: -r["views"]); top100 = [r for r in rows if r["langs"] >= 3][:100]
    # страны на чемпионате мира — не геополитика; нарицательные слова из одного языка — случайность; каждой нише своя квота
    country = re.compile(r"\b(country|sovereign state|island state|constituent country|republic) (in|comprising|of|on)\b|overseas|^(island )?(country|state)\b", re.I)
    old = OLD
    pool = [r for r in rows if cfg["niches"][r["niche"]]["business"] and not r["yearly"] and not country.search(r["desc"]) and not old.search(r["desc"])
            and not (r["langs"] == 1 and r["label"] == r["label"].lower()) and not (r["niche"] == "geopolitics" and r["langs"] < 3)]
    quota, biz = defaultdict(int), []
    for r in pool:
        quota[r["niche"]] += 1
        if quota[r["niche"]] <= (7 if r["niche"] in ("geopolitics", "science", "health") else 14): biz.append(r)
    biz = biz[:keep + 50]
    store = {}; wiki.load_series({r["qid"]: E[r["qid"]] for r in biz}, store, end, 365, set(langs))
    ds = days_back(end, 365); good = []
    for r in biz:
        r["series"] = [sum(s.get(d, 0) for s in store[r["qid"]].values()) for d in ds]
        m = sorted(r["series"])[182] or 1
        if max(r["series"]) >= 4 * m: good.append(r)
    good = good[:keep]
    # категории собственных аномалий: сколько тем ниши вспыхивало каждый месяц
    save_state("year_v3", {"end": end, "found": len(glob), "biz": good, "all": top100, "pool": pool[:400]})
    for r in good: log(r["peak"], r["label"], "|", r["niche"], "| языков", r["langs"], "| просмотров", r["views"])
    return good

def tidy_year(cfg):
    """Доводит годовой список до читаемого вида: русские описания, добор пропавших рядов, один сюжет — одна строка."""
    yr = load_state("year_v3", None)
    if not yr or yr.get("tidy") == 2: return
    E = wiki.describe([r["qid"] for r in yr["biz"]], cfg["wiki_langs"]); ds = days_back(yr["end"], 365); langs = {"en", "de", "fr", "es", "ja", "ru", "it", "pt"}
    for r in yr["biz"]:
        r.pop("rel", None); r["dup"] = bool(OLD.search(r["desc"])); e = E.get(r["qid"])
        if not e: continue
        r["ru"], r["dru"], r["en_title"] = e["ru"], e["dru"], e["links"].get("en", "")
        # пик ряда заметно меньше дневного топа — часть языков не скачалась или статью переименовали
        low = lambda: max(r["series"]) < .5 * r["views"] / r["langs"] ** .5
        if low():
            st = {}; wiki.load_series({r["qid"]: e}, st, yr["end"], 365, langs); r["series"] = [sum(s.get(d, 0) for s in st[r["qid"]].values()) for d in ds]
            r["part"] = low()
    G = wiki.link_graph([r["en_title"] for r in yr["biz"] if r.get("en_title")]); pk = lambda r: r["series"].index(max(r["series"]))
    lead = []
    for r in sorted((r for r in yr["biz"] if not r["dup"]), key=lambda r: -max(r["series"])):
        t = r.get("en_title")
        p = next((l for l in lead if t and abs(pk(l) - pk(r)) <= 4 and (l["en_title"] in G.get(t, ()) or t in G.get(l["en_title"], ()))), None)
        if p: r["dup"] = True; p.setdefault("rel", []).append(r["ru"] or r["label"])
        elif t: lead.append(r)
    yr["tidy"] = 2; save_state("year_v3", yr); log("год: сюжетов", len(lead), "из", len(yr["biz"]), "| неполных рядов", sum(bool(r.get("part")) for r in yr["biz"]))

if __name__ == "__main__":
    c = load_config()
    if "backtest" in sys.argv[1:]: backtest(c)
    if "year" in sys.argv[1:]: year(c)
