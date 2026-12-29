"""Собирает статический дашборд: site/index.html (всё внутри одного файла) и site/data.json."""
from __future__ import annotations
import json
from .common import *
from .score import FAMILY, classify

ORDER = {"news": 0, "search": 1, "social": 2, "tech": 3, "money": 4}

def wp(e):
    """Статья, по которой человек может сам проверить просмотры: английская, иначе русская, иначе любая."""
    L = (e or {}).get("links") or {}; l = "en" if "en" in L else "ru" if "ru" in L else next(iter(L), None)
    return [l, L[l]] if l else None

def series_of(ser, qid, end, n):
    s = ser.get(qid)
    if not s: return None
    ds = days_back(end, n); return [sum(l.get(d, 0) for l in s.values()) for d in ds]

def write(out, nic, ser, ents, health, st, end, ai, cfg):
    H = st.get("topics", {}); rows = []
    watch = {st["baskets"].get(w) for w in cfg["watchlist"]} - {None}
    biz = [t for t in out if cfg["niches"][t["niche"]]["business"]][:45]; ids = {id(t) for t in biz}
    for t in sorted(biz + [t for t in out if id(t) not in ids][:55], key=lambda t: -t["hype"]):
        links, seen = [], set()
        for m in sorted(t["mentions"], key=lambda m: (m.lang not in ("en", "ru"), ORDER.get(m.family, 9), -m.value)):
            if m.url and m.context and norm(m.context[0]) not in seen and len(links) < 7 and sum(l[2] == m.source for l in links) < 3:
                seen.add(norm(m.context[0])); links.append([m.context[0][:150], m.url, m.source, m.geo])
        rows.append({k: t[k] for k in ("id", "name", "label", "niche", "hype", "glob", "verdict", "phase", "signals", "families", "geos", "langs", "in_home", "why")} | {
            "desc": t["desc"], "dru": t.get("dru", ""), "wp": wp(ents.get(t["qid"])), "a": t["anomaly"], "links": links, "rel": t.get("related", [])[:6], "first": t.get("first", day(now())), "seasonal": bool(t.get("seasonal")),
            "hist": [[d, *v[:2]] for d, v in sorted(H.get(t["id"], {}).get("hist", {}).items())[-30:]], "s": series_of(ser, t["qid"], end, 120)})
    yr = load_state("year_v3", None)
    if yr:                                             # ниши пересчитываем по текущему словарю: правки config видны без годового скана
        for r in yr["biz"]: r["niche"] = classify({"label": r["label"], "mentions": []}, {"desc": r["desc"], "en": r["label"]}, cfg)
        yr["biz"] = [r for r in yr["biz"] if cfg["niches"][r["niche"]]["business"]]
    bt = load_state("backtest_v2", None)
    watchrows = [{"name": ents[q]["ru"] or ents[q]["en"], "s": series_of(ser, q, end, 365)} for q in watch if q in ents and ser.get(q)]
    data = {"generated": now().isoformat(), "end": end, "topics": rows, "niches": nic, "health": health, "ai": ai, "families": FAMILY, "watch": watchrows,
            "nicheNames": {k: [v["name"], v["business"]] for k, v in cfg["niches"].items()}, "geoTotal": len(cfg["geos"]), "langTotal": len(cfg["wiki_langs"]),
            "year": yr and {"end": yr["end"], "found": yr["found"], "rows": [{k: r.get(k) for k in ("label", "ru", "dru", "desc", "niche", "langs", "series", "rel", "part")} for r in yr["biz"] if not r.get("dup")]}, "backtest": bt, "baskets": {k: v["basket"] for k, v in cfg["niches"].items() if v["business"]}}
    SITE.mkdir(parents=True, exist_ok=True); js = json.dumps(data, ensure_ascii=False, separators=(",", ":"))
    (SITE / "data.json").write_text(js, "utf-8")
    (SITE / "index.html").write_text((ROOT / "web/template.html").read_text("utf-8").replace("/*DATA*/null", js.replace("</", "<\\/")), "utf-8")
    log("сайт:", SITE / "index.html", f"{(SITE / 'index.html').stat().st_size // 1024} КБ")
