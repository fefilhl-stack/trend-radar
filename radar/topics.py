"""Из потока упоминаний — темы: привязка к сущностям, склейка языков и стран, кластеризация заголовков."""
from __future__ import annotations
import math, re
from collections import Counter, defaultdict
from .common import Mention, norm, tokens, is_cjk, pmap, log
from . import wiki

SUFFIX = re.compile(r"\b(stock|stocks|share|shares|price|prices|ipo|news|today|earnings|live|score|aktie|kurs|precio|acciones|акции|цена|курс)\b", re.I)
# Слова, которые слишком часто встречаются в заголовках в бытовом смысле
COMMON = set("""gold silver oil copper gas apple meta target gap visa ring sun moon star fire water wave storm snow ice king queen prince love time life war peace
people world day night home house car game film music book black white red blue green light dark china india iran israel russia ukraine france germany japan
canada mexico brazil turkey spain italy poland cuba london paris new york texas florida trump united states president police school church bank tax rice bread
friends you it us up her saw heat inside out taken matter element inflation nature science health sport football cricket tennis chess christmas new year""".split())

def strip_suffix(q): 
    s = re.sub(r"\s+", " ", SUFFIX.sub(" ", q)).strip()
    return s if len(s) >= 3 else q

def link_queries(mentions, cache):
    """Короткие запросы (Google Trends, тикеры) → QID через поиск по Википедии нужного языка."""
    todo = {}
    for m in mentions:
        if m.kind == "entity" and not m.qid:
            k = f"{m.lang}|{norm(m.title)}"
            if k in cache: m.qid = cache[k] or ""
            else: todo.setdefault(k, (m.lang, m.title))
    def one(kv):
        k, (lang, t) = kv
        q = strip_suffix(t)
        hit = wiki.search_entity("en" if q.isascii() and lang not in ("en",) and len(q.split()) <= 3 else lang, q)
        if not hit and lang != "en" and q.isascii(): hit = wiki.search_entity(lang, q)
        return hit[1] if hit else ""
    bad = 0
    for (k, _), r in pmap(one, todo.items(), 5):
        if isinstance(r, Exception): bad += 1
        else: cache[k] = r
    if todo: log(f"привязка запросов: {len(todo)}, сбоев {bad}")
    for m in mentions:
        if m.kind == "entity" and not m.qid: m.qid = cache.get(f"{m.lang}|{norm(m.title)}") or ""

class Aliases:
    """Поиск известных сущностей внутри заголовков."""
    def __init__(self): self.idx, self.cjk, self.exact = defaultdict(list), [], []
    def add(self, alias, qid, hot=False):
        """hot — тема сейчас горит в нескольких языках: тогда разрешаем и короткие, и обиходные имена (Cuba, Kuba, 古巴),
        но только точным совпадением с учётом заглавной буквы."""
        raw = re.sub(r"\s*[(（].*?[)）]", "", alias).strip(); a = norm(raw)
        if is_cjk(a):
            if len(a) >= (2 if hot else 3): self.cjk.append((a, qid))
            return
        w = a.split()
        if hot and len(a) >= 4 and len(w) == 1 and raw[:1].isupper() and (a in COMMON or len(a) < 5): self.exact.append((re.compile(r"(?<!\w)" + re.escape(raw) + r"(?!\w)"), qid)); return
        if not w or len(a) < 4 or a in COMMON or all(x in COMMON for x in w) or a.isdigit(): return
        if len(w) == 1 and len(a) < 5 and not alias.isupper(): return
        self.idx[w[0]].append((w, qid))
    def find(self, text):
        n = norm(text); w = n.split(); hits = {}
        for i, t in enumerate(w):
            for a, q in self.idx.get(t, []):
                if w[i:i + len(a)] == a: hits[q] = max(hits.get(q, 0), len(a))
        if is_cjk(n):
            for a, q in self.cjk:
                if a in n: hits[q] = max(hits.get(q, 0), 2)
        for r, q in self.exact:
            if r.search(text): hits[q] = max(hits.get(q, 0), 1)
        return set(hits)

def new_topic(tid, label=""): return {"id": tid, "qid": tid if re.match(r"Q\d+$", tid) else "", "label": label, "mentions": [], "wiki_ratio": 0, "wiki_langs": 0}

def build(mentions, cand, ents):
    """→ {id: topic}. id = QID, либо нормализованный запрос, либо кластер заголовков."""
    T = {}
    def topic(tid, label=""): return T.setdefault(tid, new_topic(tid, label))
    for lang, title, v, ratio, qid in cand:
        t = topic(qid); t["wiki_ratio"] = max(t["wiki_ratio"], ratio); t["wiki_langs"] += 1
    loose = []
    for m in mentions:
        if m.kind != "entity": continue
        (topic(m.qid)["mentions"].append(m) if m.qid else loose.append(m))
    # непривязанные запросы: склеиваем по совпадению слов или общим новостям
    groups = []
    for m in sorted(loose, key=lambda m: -m.value):
        tk = set(tokens(m.title)) or {norm(m.title)}; nk = {norm(c) for c in m.context}
        for g in groups:
            if len(tk & g["tk"]) / len(tk | g["tk"]) >= .6 or (nk & g["nk"]): g["ms"].append(m); g["nk"] |= nk; break
        else: groups.append({"tk": tk, "nk": nk, "ms": [m]})
    by_news = {}                       # тот же сюжет уже есть у привязанной темы?
    for tid, t in T.items():
        for m in t["mentions"]:
            for c in m.context: by_news.setdefault(norm(c), tid)
    # заголовки → известные сущности
    A = Aliases()
    for q in T:
        if e := ents.get(q):
            hot = T[q]["wiki_langs"] >= 3
            generic = e["en"] and e["en"] == e["en"].lower()              # «bank», «impeachment»: нарицательные ловим только пока горят
            if generic and not hot: continue
            for a in {e["en"], e["ru"], *e["links"].values()} - {""}: A.add(a, q, hot)
        for m in T[q]["mentions"]:
            if q.startswith("Q") and len(tokens(m.title)) >= 2: A.add(strip_suffix(m.title), q)
    for q, e in ents.items():
        if q not in T and e.get("keep"): A.add(e["en"], q)
    for g in groups:
        tid = next((by_news[n] for n in g["nk"] if n in by_news), None)
        if not tid:                                       # о ком говорят новости этого запроса?
            c = Counter(q for m in g["ms"] for x in {*m.context, m.title} for q in A.find(x)); n = len({norm(x) for m in g["ms"] for x in m.context})
            if c and n >= 2 and c.most_common(1)[0][1] >= .6 * n: tid = c.most_common(1)[0][0]
        topic(tid or "t:" + norm(g["ms"][0].title), g["ms"][0].title)["mentions"] += g["ms"]
    rest = []
    for m in mentions:
        if m.kind == "entity": continue
        hits = A.find(m.title)
        for q in hits: topic(q)["mentions"].append(m)
        if not hits: rest.append(m)
    for c in cluster_headlines(rest):
        t = topic("h:" + norm(c[0].title)[:60], c[0].title); t["mentions"] += c
    return T

def cluster_headlines(ms, thr=.34, min_size=3):
    """Простая TF-IDF-кластеризация заголовков: сюжет без статьи в Википедии тоже должен стать темой."""
    docs = [set(tokens(m.title)) for m in ms]; df = defaultdict(int)
    for d in docs:
        for w in d: df[w] += 1
    n = len(docs) or 1
    w = {k: math.log(1 + n / v) for k, v in df.items()}
    nrm = [math.sqrt(sum(w[t] ** 2 for t in d)) or 1 for d in docs]
    inv, cl = defaultdict(list), []
    of = {}
    for i in sorted(range(len(ms)), key=lambda i: -ms[i].value):
        sc = defaultdict(float)
        for t in docs[i]:
            if df[t] <= max(40, n * .08):
                for j in inv[t]: sc[j] += w[t] ** 2
        best = max(((s / (nrm[i] * nrm[j]), j) for j, s in sc.items()), default=(0, None))
        if best[0] >= thr: of[i] = of[best[1]]; cl[of[i]].append(i)
        else: of[i] = len(cl); cl.append([i])
        for t in docs[i]: inv[t].append(i)
    return [[ms[i] for i in c] for c in cl if len(c) >= min_size and len({(ms[i].source, ms[i].geo) for i in c}) >= 2]

def relate(topics):
    """Темы одного сюжета: объединяем, если у них почти одни и те же заголовки. Возвращает {id: главный id}."""
    H = {t["id"]: {norm(c) for m in t["mentions"] for c in m.context} for t in topics}
    parent = {}
    order = sorted(topics, key=lambda t: -t["hype"])
    for i, t in enumerate(order):
        a = H[t["id"]]
        for p in order[:i]:
            if p["id"] in parent: continue
            b = H[p["id"]]; k = len(a & b)
            if k >= 3 and k / max(1, min(len(a), len(b))) >= .6: parent[t["id"]] = p["id"]; break
    return parent

def stories(topics, ents, par):
    """Сюжеты: темы, которые вспыхнули одновременно и взаимно ссылаются друг на друга в Википедии."""
    hot = [t for t in topics if t["id"] not in par and (t.get("anomaly") or {}).get("ratio", 0) >= 2 and t["phase"] != "норма" and not t.get("seasonal") and ents.get(t["qid"], {}).get("links", {}).get("en")][:200]
    if len(hot) < 2: return par
    en = {t["id"]: ents[t["qid"]]["links"]["en"] for t in hot}; G = wiki.link_graph(en.values()); by = {t["id"]: t for t in hot}
    nb = {a: {b for b in en if b != a and en[b] in G.get(en[a], ()) and en[a] in G.get(en[b], ())} for a in en}
    order = sorted(hot, key=lambda t: -t["hype"] * (1 + .12 * min(12, len(nb[t["id"]]))))
    lead = set()
    for t in order:
        if t["id"] in par: continue
        lead.add(t["id"])
        for b in nb[t["id"]]:                             # «звезда», без цепочек: участник обязан ссылаться именно на лидера
            m = by[b]
            if b in par or b in lead: continue
            if m["anomaly"]["ratio"] < 4 and len(m["families"]) >= 3: continue            # самостоятельная большая тема (например, политик, о котором пишут всегда)
            if {t["phase"], m["phase"]} == {"взлёт", "затухает"} and len(nb[b]) < 3: continue
            par[b] = t["id"]
    # второй круг: остались темы без взаимных ссылок, но с тем же именем — «Cuba–United States border» при горящей «Cuba»,
    # «Guantanamo Bay detention camp» при участнике «Guantanamo Bay Naval Base»
    dull = set("united states kingdom national war list world cup league season election party president republic city state film series".split())
    tk = {t["id"]: {w for w in tokens(re.sub(r"[–—-]", " ", (ents.get(t["qid"]) or {}).get("en") or t["label"])) if not w.isdigit()} for t in topics}
    teams = {}
    for c, p in par.items(): teams.setdefault(p, {p}).add(c)
    for t in topics:
        i = t["id"]
        if i in par or i in teams or t.get("seasonal") or (t.get("anomaly") or {}).get("ratio", 0) < 2: continue
        for p, ms in teams.items():
            if len(ms) < 3 or by.get(p, {"hype": 0})["hype"] <= t["hype"]: continue
            if (tk[p] - dull and tk[p] < tk[i]) or any(len((tk.get(m, set()) & tk[i]) - dull) >= 2 for m in ms): par[i] = p; break
    # третий круг: тема не ссылается на лидера, но связана минимум с тремя участниками сюжета
    for t in order:
        if t["id"] in par or any(p == t["id"] for p in par.values()): continue
        c = Counter(par.get(b, b) for b in nb[t["id"]]); c.pop(t["id"], None)
        if c and (k := c.most_common(1)[0])[1] >= 3 and k[1] >= .5 * sum(c.values()) and not (t["anomaly"]["ratio"] < 4 and len(t["families"]) >= 3): par[t["id"]] = k[0]
    return par
