"""Один проход радара: собрать → связать → посчитать → сохранить → показать → уведомить."""
from __future__ import annotations
import json
from dataclasses import asdict
from datetime import datetime, timedelta
from .common import *
from . import sources, wiki, topics as tp, score as sc, llm, alerts, render, history
from .detect import seasonal, anomaly, dense

def buffer_mentions(state, fresh, hours=60):
    """Лента трендов показывает только ~10 строк за раз, поэтому копим последние 60 часов."""
    buf = state.setdefault("mentions", {}); cut = (now() - timedelta(hours=hours)).isoformat()
    for m in fresh:
        k = f"{m.source}|{m.geo}|{norm(m.title)}"; o = buf.get(k)
        d = asdict(m); d["seen"] = now().isoformat()
        if o: d["value"] = max(d["value"], o["value"]); d["ts"] = min(d["ts"], o["ts"])
        buf[k] = d
    for k in [k for k, v in buf.items() if v["seen"] < cut]: del buf[k]
    return [Mention(**{k: v for k, v in d.items() if k != "seen"}) for d in buf.values()]

def baskets(cfg, state):
    """Статьи-индикаторы ниш и вотчлист → QID (один раз, дальше из кэша)."""
    b = state.setdefault("baskets", {}); need = list(dict.fromkeys([t for n in cfg["niches"].values() for t in n["basket"]] + cfg["watchlist"]))
    miss = [t for t in need if t not in b]
    if miss:
        r = wiki.link_titles("en", miss)
        for t in miss: b[t] = r.get(t, ("", ""))[1]
        lost = [t for t in miss if not b[t]]
        if lost: log(f"нет статей для {len(lost)} индикаторов:", ", ".join(lost[:12])); [b.pop(t) for t in lost]
    return b

def main():
    cfg, st = load_config(), load_state("state", {}); ser, ents = load_state("series", {}), load_state("entities", {})
    qcache = st.setdefault("queries", {})
    fresh, health = sources.collect(cfg)
    ms = buffer_mentions(st, fresh)
    # Википедия: суточные данные, обновляются раз в день
    end = st.get("wiki_day", ""); cand = st.get("cand", [])
    try:
        e = wiki.last_wiki_day()
        if e != end or not cand:
            raw = wiki.candidates(cfg, e); cand = []
            for l in cfg["wiki_langs"]:
                L = {t: q for t, (_, q) in wiki.link_titles(l, [r[1] for r in raw if r[0] == l]).items()}
                cand += [[*r, L[r[1]]] for r in raw if r[0] == l and r[1] in L]
            end = st["wiki_day"] = e; st["cand"] = cand
        health["wikipedia"] = {"ok": True, "n": len(cand), "note": f"данные за {end}"}
    except Exception as ex: health["wikipedia"] = {"ok": False, "n": len(cand), "note": str(ex)[:120]}
    log("wikipedia", health["wikipedia"])
    if not end: end = day(now() - timedelta(days=1))
    tp.link_queries(ms, qcache)
    base = baskets(cfg, st); keep = set(base.values())
    qids = {c[4] for c in cand} | {m.qid for m in ms if m.qid} | keep
    stale = [q for q in qids if q and (q not in ents or ents[q].get("v") != 3 or ents[q].get("t", "") < day(now() - timedelta(days=21)))]
    for q, v in wiki.describe(stale, cfg["wiki_langs"]).items(): ents[q] = {**v, "v": 3, "t": day(now()), "keep": q in keep}
    T = tp.build(ms, cand, ents)
    # кому тянем годовую историю
    pri = sorted((t for t in T.values() if t["qid"] in ents), key=lambda t: -(len({m.geo or m.source for m in t["mentions"]}) * 2 + t["wiki_langs"] * 1.5 + min(6, t["wiki_ratio"])))
    want = {t["qid"] for t in pri[: cfg["detect"]["max_topics"]]} | (keep & set(ents))
    want |= {t["qid"] for t in T.values() if t["qid"] in ents and len({m.geo for m in t["mentions"] if m.geo}) >= 2}       # тему ищут в двух странах — история нужна
    want |= {q for q, h in st.get("topics", {}).items() if q in ents and h.get("last", "") >= day(now() - timedelta(days=10))}
    wiki.load_series({q: ents[q] for q in want}, ser, end, cfg["detect"]["history_days"], set(cfg["series_langs"]))
    for q in [q for q in ser if q not in want]: del ser[q]
    # оценка
    out = []
    for t in T.values():
        e = ents.get(t["qid"])
        if not t["label"] or e: t["label"] = (e or {}).get("en") or t["label"] or (e or {}).get("ru") or t["id"]
        if norm(t["label"]) in {norm(x) for x in cfg["mute"]}: continue
        t["ru"] = (e or {}).get("ru", ""); t["desc"] = (e or {}).get("desc", ""); t["dru"] = (e or {}).get("dru", "")
        t["died"] = bool(e and e["died"] > day(now() - timedelta(days=20)))
        t["niche"] = sc.classify(t, e, cfg)
        if not t["mentions"] and t["qid"] not in ser: continue
        out.append(sc.score(t, ser.get(t["qid"]), end, cfg))
    out.sort(key=lambda t: -t["hype"])
    # сезонность: был ли такой же всплеск год назад
    chk = [t for t in out[:80] if t["qid"] in ser and (t["anomaly"] or {}).get("ratio", 0) >= 1.8]
    def ly(t):
        k = f"{t['qid']}|{end}"
        if k in st.get("season", {}): return st["season"][k]
        links = ents[t["qid"]]["links"]; l = "en" if "en" in links else max(ser[t["qid"]], key=lambda l: sum(ser[t["qid"]][l].values()), default=None)
        if not l or l not in links: return False
        a, b = [f"{int(d[:4]) - 1}{d[4:]}" for d in (days_back(end, 40)[0], end)]
        return seasonal(ser[t["qid"]].get(l, {}), end, wiki.pageviews(l, links[l], a, b))
    season = {}
    for t, r in pmap(ly, chk, 8):
        if isinstance(r, Exception): continue
        season[f"{t['qid']}|{end}"] = r
        if r: t["seasonal"] = True; sc.score(t, ser[t["qid"]], end, cfg)
    st["season"] = season
    # один сюжет — одна тема
    par = tp.stories(out, ents, tp.relate([t for t in out if t["mentions"]])); idx = {t["id"]: t for t in out}
    for t in out: t["headlines"] = heads(t)
    out.sort(key=lambda t: -t["hype"])
    ai = llm.enrich([t for t in out if t["id"] not in par and t["verdict"] != "quiet"], cfg, st.setdefault("ai", {}))
    for t in out:
        if (a := t.get("ai")) and a["merge"] in idx and a["merge"] not in par and par.get(a["merge"]) != t["id"] and not any(p == t["id"] for p in par.values()): par[t["id"]] = a["merge"]
    for c in list(par):                                   # лидер лидера: сводим к корню
        r, seen = par[c], {c}
        while r in par and r not in seen: seen.add(r); r = par[r]
        par[c] = r
    vote = {}
    for c, p in par.items():
        a, b = idx[p], idx[c]; v = vote.setdefault(p, {a["niche"]: 2 * a["hype"]}); v[b["niche"]] = v.get(b["niche"], 0) + b["hype"] 
        a.setdefault("related", []).append((b["hype"], b["ru"] or b["label"]))
        known = {id(m) for m in a["mentions"]}; a["mentions"] += [m for m in b["mentions"] if id(m) not in known]
    for p in set(par.values()) - set(par):
        t = idx[p]; t["niche"] = max((k for k in vote[p] if k != "other"), key=vote[p].get, default="other")
        me = norm(t["ru"] or t["label"]); t["related"] = [n for n in dict.fromkeys(n for _, n in sorted(t["related"], reverse=True)) if norm(n) != me]; sc.score(t, ser.get(t["qid"]), end, cfg); t["headlines"] = heads(t)
    out = [t for t in out if t["id"] not in par and t["verdict"] != "quiet"]
    for t in out:
        a = t.get("ai") or {}
        t["name"] = a.get("name") or t["ru"] or t["label"]; t["name"] = t["name"][:1].upper() + t["name"][1:]; t["why"] = a.get("why", "")
        if a.get("niche"): t["niche"] = a["niche"]
        if a: t["hype"] = round(t["hype"] * (.75 + .05 * a["hype"]), 1)       # ИИ двигает индекс в пределах −25…+25 %
    out.sort(key=lambda t: -t["hype"])
    nic = niche_index(out, ser, ents, base, end, st, cfg)
    remember(out, st, end)
    st["alerts"] = alerts.run(out, nic, st, cfg)
    log("темы:", len(out), "| ИИ:", ai, "| алерты:", st["alerts"])
    for t in out[:15]: log(f"  {t['hype']:5.1f} {t['glob']:5.1f} {t['verdict']:9s} {t['niche']:10s} {t['label'][:44]:44s} стран {len(t['geos'])} языков {len(t['langs'])} {sorted(t['families'])}")
    history.tidy_year(cfg)
    render.write(out, nic, ser, ents, health, st, end, ai, cfg)
    qk = {f"{m.lang}|{norm(m.title)}" for m in ms}
    st["queries"] = {k: v for k, v in qcache.items() if k in qk}
    used = {q for q in qids} | want; save_state("entities", {q: v for q, v in ents.items() if q in used})
    save_state("series", ser); save_state("state", st)

def heads(t, n=6):
    seen, res = set(), []
    order = {"news": 0, "search": 1, "money": 2, "tech": 3, "social": 4}
    for m in sorted(t["mentions"], key=lambda m: (m.lang not in ("en", "ru"), order.get(m.family, 5), -m.value)):
        for c in m.context[:1]:
            k = norm(c)[:60]
            if k and k not in seen: seen.add(k); res.append(c)
    return res[:n]

def niche_index(out, ser, ents, base, end, st, cfg):
    """Жар ниши = аномалия её статей-индикаторов + сумма хайпа тем внутри."""
    res, H = [], st.setdefault("niches", {}); ds = days_back(end, cfg["detect"]["history_days"])
    for k, n in cfg["niches"].items():
        if not n["business"]: continue
        tot, lead = [0.0] * len(ds), None
        for t in n["basket"]:
            s = ser.get(base.get(t, ""), {}); x = [sum(l.get(d, 0) for l in s.values()) for d in ds]
            if not any(x): continue
            # складываем реальные просмотры: всплеск крошечной статьи в одном языке не должен «поджигать» всю нишу
            tot = [a + b for a, b in zip(tot, x)]; r = anomaly(x, None, cfg["detect"]["window"], 0); up = x[-1] - r["base"]
            if up > (lead[2] if lead else 0): lead = [ents.get(base.get(t, ""), {}).get("ru") or t, r["ratio"], up]
        a = anomaly(tot, None, cfg["detect"]["window"], 0) if any(tot) else {"ratio": 1, "z": 0, "phase": "нет данных", "accel": 0}
        mine = [t for t in out if t["niche"] == k and t["verdict"] in ("global", "candidate", "local", "niche")]
        mass = sum(max(0, t["hype"] - 15) for t in mine[:12])
        heat = 100 * (.45 * sc.clip(math_log2(a["ratio"]) / 1.5) + .55 * sc.clip(mass / 250))
        h = H.setdefault(k, {}); h[day(now())] = round(heat, 1)
        for d in sorted(h)[:-120]: del h[d]
        prev = [v for d, v in sorted(h.items())[-8:-1]]
        res.append({"id": k, "name": n["name"], "heat": round(heat, 1), "delta": round(heat - sum(prev) / len(prev), 1) if len(prev) >= 3 else None, "ratio": a["ratio"],
                    "phase": a["phase"], "top": lead, "topics": [t["name"] for t in mine[:4] if t["hype"] >= 20], "n": len(mine), "series": [round(v, 2) for v in tot]})
    return sorted(res, key=lambda r: -r["heat"])

def math_log2(v):
    import math; return math.log2(max(1, v))

def remember(out, st, end):
    H = st.setdefault("topics", {}); d = day(now())
    for t in out:
        if t["hype"] < 20: continue
        h = H.setdefault(t["id"], {"first": d, "hist": {}})
        h["label"], h["last"], h["v"] = t["label"], d, t["verdict"]; h["hist"][d] = [t["hype"], t["glob"], len(t["geos"]), len(t["families"])]
        t["first"] = h["first"]
    cut = day(now() - timedelta(days=120))
    for k in [k for k, h in H.items() if h["last"] < cut]: del H[k]

if __name__ == "__main__": main()
