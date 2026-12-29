from __future__ import annotations
import os, re, threading, time, unicodedata, json, gzip
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field, asdict
from datetime import datetime, timedelta, timezone
from pathlib import Path
import requests, yaml

ROOT = Path(__file__).resolve().parent.parent
STATE = Path(os.environ.get("RADAR_STATE", ROOT / "state"))
SITE = Path(os.environ.get("RADAR_SITE", ROOT / "site"))

def load_config():
    cfg = yaml.safe_load((ROOT / "config/config.yaml").read_text("utf-8"))
    cfg["niches"] = yaml.safe_load((ROOT / "config/niches.yaml").read_text("utf-8"))
    return cfg

def now() -> datetime:
    fixed = os.environ.get("RADAR_NOW")
    return datetime.fromisoformat(fixed) if fixed else datetime.now(timezone.utc)

def day(d) -> str: return d.strftime("%Y-%m-%d")
def parse_day(s: str) -> datetime: return datetime.strptime(s, "%Y-%m-%d").replace(tzinfo=timezone.utc)
def days_back(end: str, n: int) -> list[str]:
    e = parse_day(end); return [day(e - timedelta(days=i)) for i in range(n - 1, -1, -1)]

def log(*a): print(f"[{datetime.now(timezone.utc):%H:%M:%S}]", *a, flush=True)

# ── HTTP: вежливо, с повторами и лимитом параллельности на хост ─────────────
_repo = os.environ.get("GITHUB_REPOSITORY", "trend-radar")
UA = f"trend-radar/1.0 (https://github.com/{_repo}) python-requests"
_local = threading.local()
_limits: dict[str, threading.Semaphore] = {}
_lock = threading.Lock()

def _session():
    if not hasattr(_local, "s"):
        _local.s = requests.Session(); _local.s.headers["User-Agent"] = UA
    return _local.s

def get(url, params=None, headers=None, timeout=25, tries=3, per_host=6):
    host = url.split("/")[2]
    with _lock: sem = _limits.setdefault(host, threading.Semaphore(per_host))
    err = None
    for i in range(tries):
        try:
            with sem: r = _session().get(url, params=params, headers=headers, timeout=timeout)
            if r.status_code == 404: return None
            if r.status_code == 429 or r.status_code >= 500:
                err = f"HTTP {r.status_code}"
                time.sleep(min(30, float(r.headers.get("Retry-After") or 0) or 2 ** i * 1.5)); continue
            if r.status_code >= 400: raise RuntimeError(f"HTTP {r.status_code} {host}")
            return r
        except (requests.Timeout, requests.ConnectionError) as e:
            err = type(e).__name__; time.sleep(2 ** i)
    raise RuntimeError(f"{err} {host}")

def get_json(url, **kw):
    r = get(url, **kw); return None if r is None else r.json()

def pmap(fn, items, workers=8):
    items = list(items)
    def safe(x):
        try: return fn(x)
        except Exception as e: return e
    with ThreadPoolExecutor(workers) as ex: return list(zip(items, ex.map(safe, items)))

# ── Текст ───────────────────────────────────────────────────────────────────
STOP = set("""a an the of in on at to for and or vs v is are was were be by with from after before as it its his her their new news today live
how what who why when where will can does did this that over into out up down about more most says said say update updates latest video watch
el la los las de del y en por para con un una le les des du et der die das und den im von mit zu dem ist il lo gli di da per che o os do dos
и в на с по для от за из что как это не о об у""".split())
def deaccent(s: str) -> str:
    """Софи́я → София, Sofía → Sofia; кириллицу (й, ё) и иероглифы не трогаем."""
    return "".join(unicodedata.normalize("NFD", c)[0] if "\u00c0" <= c <= "\u024f" else c for c in s)
def norm(s: str) -> str:
    s = deaccent(unicodedata.normalize("NFKC", s)).lower().replace("_", " ").replace("’", "'")
    s = re.sub(r"'s\b", "", s)
    return re.sub(r"\s+", " ", re.sub(r"[^\w\s&+.-]", " ", s)).strip(" .-")
def tokens(s: str) -> list[str]:
    return [t.strip(".-") for t in norm(s).split() if t.strip(".-") and t.strip(".-") not in STOP]
def is_cjk(s: str) -> bool: return bool(re.search(r"[\u3040-\u30ff\u3400-\u9fff\uac00-\ud7af\u0e00-\u0e7f]", s))

@dataclass
class Mention:
    """Одно появление темы в одном источнике."""
    source: str           # google_trends, wikipedia, news, bluesky…
    family: str           # search | wiki | news | social | tech | money
    title: str
    ts: str
    lang: str = "en"
    geo: str = ""
    value: float = 0.0
    url: str = ""
    context: list = field(default_factory=list)   # заголовки вокруг темы
    kind: str = "entity"  # entity — короткий запрос/название, headline — фраза
    qid: str = ""

# ── Состояние между запусками ───────────────────────────────────────────────
def load_state(name, default):
    p = STATE / f"{name}.json.gz"
    if not p.exists(): return default
    with gzip.open(p, "rt", encoding="utf-8") as f: return json.load(f)
def save_state(name, obj):
    STATE.mkdir(parents=True, exist_ok=True)
    with gzip.open(STATE / f"{name}.json.gz", "wt", encoding="utf-8") as f: json.dump(obj, f, ensure_ascii=False, separators=(",", ":"))
