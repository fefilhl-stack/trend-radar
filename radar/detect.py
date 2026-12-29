"""Детектор аномалий. Работает «как на тот день»: будущее не подсматривает."""
from __future__ import annotations
import math
from statistics import median
from .common import days_back

def dense(s: dict, days: list[str]) -> list[float]: return [float(s.get(d, 0)) for d in days]

def anomaly(x: list[float], i: int | None = None, window=28, min_level=400):
    """Насколько день i выбивается из собственной нормы ряда.

    Норма — медиана log(1+x) за `window` дней до вчерашнего дня включительно минус 2 (чтобы сам всплеск не портил базу).
    z — отклонение в робастных сигмах (MAD) с полом шума 0.18, ratio — во сколько раз выше нормы,
    accel — рост среднего за 2 дня к предыдущим 2 дням (в log2), days — сколько дней подряд ряд выше нормы вдвое.
    """
    i = len(x) - 1 if i is None else i
    base = [math.log1p(v) for v in x[max(0, i - window - 2): max(0, i - 2)]]
    if len(base) < 10: return dict(z=0.0, ratio=1.0, accel=0.0, days=0, phase="мало истории", level=x[i] if x else 0, base=0)
    m = median(base); mad = median(abs(b - m) for b in base) * 1.4826
    sigma = max(mad, 0.18)
    z = (math.log1p(x[i]) - m) / sigma
    b = max(math.expm1(m), 1.0); ratio = x[i] / b
    if x[i] < min_level: z = min(z, 1.5)
    a, p = (x[i] + x[i - 1]) / 2, (x[i - 2] + x[i - 3]) / 2
    accel = math.log2((a + b * .2) / (p + b * .2))
    n = 0
    while n < 60 and i - n >= 0 and x[i - n] >= 2 * b: n += 1
    pk = max(x[max(0, i - 13): i + 1])
    if ratio < 1.6: phase = "норма"
    elif accel > .35 and x[i] >= .8 * pk: phase = "взлёт"
    elif x[i] >= .7 * pk: phase = "пик"
    else: phase = "затухает"
    return dict(z=round(z, 2), ratio=round(ratio, 2), accel=round(accel, 2), days=n, phase=phase, level=x[i], base=round(b, 1))

def is_spike(a, cfg): return a["z"] >= cfg["detect"]["z"] and a["ratio"] >= cfg["detect"]["ratio"]

def multi(series_by_lang: dict, end: str, cfg, history=None):
    """Общий ряд темы + в скольких языках одновременно идёт всплеск."""
    n = history or cfg["detect"]["window"] + 20
    ds = days_back(end, n); mv = cfg["detect"]["min_views"]
    tot = [0.0] * n; spiking, tracked, best = [], 0, 1.0
    for l, s in series_by_lang.items():
        x = dense(s, ds)
        if max(x, default=0) == 0: continue
        tracked += 1; tot = [a + b for a, b in zip(tot, x)]
        # язык считается «загоревшимся», если всплеск был сегодня или в последние 2 дня
        r = [anomaly(x, len(x) - 1 - k, cfg["detect"]["window"], mv.get(l, mv["default"]) / 2) for k in range(3)]
        if any(is_spike(q, cfg) for q in r): spiking.append(l); best = max(best, r[0]["ratio"])
    a = anomaly(tot, None, cfg["detect"]["window"], mv["default"])
    return {**a, "langs": spiking, "tracked": tracked, "best": best}

def seasonal(series: dict, end: str, last_year: dict) -> bool:
    """Повторяет ли всплеск прошлогодний в те же дни (Рождество, Супербоул, выборы раз в год)."""
    if not last_year: return False
    ds = days_back(end, 40); shift = {d: f"{int(d[:4]) - 1}{d[4:]}" for d in ds}
    cur = dense(series, ds); old = [float(last_year.get(shift[d], 0)) for d in ds]
    if sum(old) == 0: return False
    a, b = anomaly(cur), max((anomaly(old, len(old) - 1 - k) for k in range(4)), key=lambda r: r["ratio"])
    return a["ratio"] >= 1.8 and b["ratio"] >= 1.8 and b["ratio"] >= .4 * a["ratio"]
