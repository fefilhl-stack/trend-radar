"""Проверка на истории.
  python -m radar.history backtest   — поймал бы радар темы со скриншота и насколько рано
  python -m radar.history year       — слепой поиск: какие темы радар сам назвал бы главными за год
"""
from __future__ import annotations
import json, random, sys
from collections import defaultdict
from .common import *
from . import wiki
from .detect import anomaly, is_spike, dense
from .score import classify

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

def episodes(hits, gap=10):
    ep = []
    for h in hits:
        if ep and (parse_day(h[0]) - parse_day(ep[-1][-1][0])).days <= gap: ep[-1].append(h)
        else: ep.append([h])
    return ep

def backtest(cfg):
    gold = yaml.safe_load((ROOT / "config/backtest_2026.yaml").read_text("utf-8")); langs = set(cfg["wiki_langs"])
    end = min("2026-12-26", wiki.last_wiki_day()); days = days_back(end, 395)
    L = wiki.link_titles("en", [g["wiki"] for g in gold if g["wiki"] != "none"])
    rnd = random.Random(7); pool = []
    for d in ("2026-02-11", "2026-05-20", "2026-08-12", "2026-10-07"): pool += rnd.sample(sorted(wiki.top("en", d)), 30)     # контроль: обычные популярные статьи
    C = wiki.link_titles("en", [p.replace("_", " ") for p in pool])
    ents = wiki.describe([v[1] for v in (*L.values(), *C.values())], cfg["wiki_langs"]); store = {}
    wiki.load_series({q: e for q, e in ents.items()}, store, end, 395, langs)
    rows = []
    for g in gold:
        pk = str(g["peak"]); r = {"topic": g["topic"], "peak": pk, "wiki": g["wiki"]}
        q = L.get(g["wiki"], (None, None))[1]
        if not q or not store.get(q): rows.append({**r, "status": "нет статьи"}); continue
        hits, tot = first_alerts(store[q], days, cfg)
        # +1 день: просмотры Википедии публикуются на следующие сутки
        win = [(day(parse_day(d) + timedelta(days=1)), ra, n) for d, ra, n in hits if -21 <= (parse_day(d) - parse_day(pk)).days <= 6]
        best = max(win, key=lambda h: h[1], default=None)
        w = [i for i, d in enumerate(days) if abs((parse_day(d) - parse_day(pk)).days) <= 6]
        r["max_ratio"] = round(max(anomaly(tot, i)["ratio"] for i in w), 1)
        if win: rows.append({**r, "status": "поймано", "alert": win[0][0], "lead": (parse_day(pk) - parse_day(win[0][0])).days, "langs": max(h[2] for h in win), "ratio": best[1]})
        else: rows.append({**r, "status": "пропущено", "langs": 0})
    goldq = {v[1] for v in L.values()}; ctl = [q for q in {v[1] for v in C.values()} - goldq if store.get(q)]
    eps = sum(len(episodes(first_alerts(store[q], days, cfg)[0])) for q in ctl); glob = sum(any(h[2] >= 4 for h in e) for q in ctl for e in episodes(first_alerts(store[q], days, cfg)[0]))
    have = [r for r in rows if r["status"] != "нет статьи"]; hit = [r for r in have if r["status"] == "поймано"]
    res = {"end": end, "rows": rows, "total": len(rows), "testable": len(have), "caught": len(hit), "median_lead": sorted(r["lead"] for r in hit)[len(hit) // 2] if hit else None,
           "global4": sum(r["langs"] >= 4 for r in hit), "control": {"articles": len(ctl), "episodes": eps, "global": glob}}
    SITE.mkdir(parents=True, exist_ok=True); save_state("backtest", res); (SITE / "backtest.json").write_text(json.dumps(res, ensure_ascii=False, indent=1), "utf-8")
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
        mine = sorted((x for x in ev if x[0] == l), key=lambda x: -ev[x][1])[:1500]
        for t, (_, q) in wiki.link_titles(l, [x[1] for x in mine]).items(): Q[q].append((l, *ev[(l, t)]))
    top = []
    for q, es in Q.items():
        i0 = max(es, key=lambda e: e[2])[1]; near = [e for e in es if abs(e[1] - i0) <= 3]
        if len(near) >= 3: top.append((sum(e[2] for e in near) * len(near) ** .5, q, i0, len(near)))
    top.sort(reverse=True); log("год: глобальных всплесков", len(top))
    E = wiki.describe([t[1] for t in top[:700]], cfg["wiki_langs"]); rows = []
    for w, q, i, n in top[:700]:
        e = E.get(q)
        if not e: continue
        ni = classify({"label": e["en"], "mentions": []}, e, cfg)
        rows.append({"qid": q, "label": e["en"], "ru": e["ru"], "desc": e["desc"], "niche": ni, "peak": days[i], "langs": n, "views": round(w), "died": e["died"][:4] == days[i][:4]})
    biz = [r for r in rows if cfg["niches"][r["niche"]]["business"] and not r["died"]][:keep]
    store = {}; wiki.load_series({r["qid"]: E[r["qid"]] for r in biz}, store, end, 365, set(langs))
    ds = days_back(end, 365)
    for r in biz: r["series"] = [sum(s.get(d, 0) for s in store[r["qid"]].values()) for d in ds]
    save_state("year", {"end": end, "found": len(top), "biz": biz, "all": [{k: v for k, v in r.items()} for r in rows[:120]]})
    for r in biz[:40]: log(r["peak"], r["label"], "|", r["niche"], "| языков", r["langs"])
    return biz

if __name__ == "__main__":
    c = load_config()
    if "backtest" in sys.argv[1:]: backtest(c)
    if "year" in sys.argv[1:]: year(c)
