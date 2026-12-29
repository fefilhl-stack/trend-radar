import json, os, sys, tempfile
from pathlib import Path
sys.path[:0] = [str(Path(__file__).parent), str(Path(__file__).parent.parent)]
TMP = os.environ.get("RADAR_TEST_DIR") or tempfile.mkdtemp()
os.environ.update(RADAR_STATE=TMP + "/state", RADAR_SITE=TMP + "/site", RADAR_NOW="2026-12-29T09:00:00+00:00")
for k in ("ANTHROPIC_API_KEY", "KIE_API_KEY", "LLM_API_KEY", "TELEGRAM_BOT_TOKEN", "YOUTUBE_API_KEY"): os.environ.pop(k, None)
import fake_web
from radar import common, sources, wiki, run
common.get = sources.get = fake_web.get
common.get_json = sources.get_json = wiki.get_json = lambda u, **k: (lambda r: r and r.json())(fake_web.get(u, **k))
from radar.detect import anomaly
from radar.wiki import accept

def test_anomaly():
    flat = [1000 + (i % 7) * 40 for i in range(40)]
    assert anomaly(flat)["z"] < 2                                  # недельный ритм — не аномалия
    assert anomaly(flat + [9000])["z"] > 8 and anomaly(flat + [9000])["phase"] == "взлёт"
    assert anomaly(flat + [9000, 7000, 5200, 4000, 3000])["phase"] == "затухает"
    assert anomaly([5, 6, 4] * 13 + [90])["z"] <= 1.5              # крошечные ряды не шумят
    real = [1322,1386,799,704,679,1311,1402,1002,1116,1193,611,661,644,780,644,1234,2024,780,724,843,804,1101,803,910,644]
    assert anomaly(real)["phase"] == "норма"                       # настоящие просмотры Leopold Aschenbrenner, июль 2026

def test_accept():
    assert accept("nvidia stock", "Nvidia") and accept("sofia vergara", "Sofía Vergara") and accept("kimi k3", "Kimi (chatbot)")
    assert accept("павлодар марафон", "Павлодарский марафон")
    assert not accept("lions vs seahawks", "Detroit Lions") and not accept("snowfall", "Snow")

def test_aliases():
    from radar.topics import Aliases
    A = Aliases(); A.add("Cuba", "Q241", hot=True); A.add("Gold", "Q897"); A.add("Nvidia", "Q182477"); A.add("古巴", "Q241", hot=True)
    assert A.find("US strikes Cuba overnight") == {"Q241"} and A.find("美国袭击古巴") == {"Q241"}
    assert not A.find("cuba libre recipe") and not A.find("Team USA wins Gold medal") and A.find("NVIDIA shares jump") == {"Q182477"}

def test_stories():
    """Сюжет собирается по взаимным ссылкам и по имени, посторонняя тема с общими словами «United States» не прилипает."""
    from radar import topics as tp
    names = ["Cuba", "Raul Castro", "Havana", "Guantanamo Bay Naval Base", "Guantanamo Bay detention camp", "Cuba–United States border", "United States men's soccer team"]
    T = [dict(id=f"Q{i}", qid=f"Q{i}", label=n, hype=90 - i * 5, phase="взлёт", families={"wiki": 1}, anomaly={"ratio": 30}, mentions=[]) for i, n in enumerate(names)]
    E = {f"Q{i}": {"en": n, "links": {} if "border" in n else {"en": n}} for i, n in enumerate(names)}
    G = {"Cuba": set(names[1:4]), **{n: {"Cuba"} for n in names[1:4]}}; old = wiki.link_graph; wiki.link_graph = lambda t: G
    try: par = tp.stories(T, E, {})
    finally: wiki.link_graph = old
    assert {k for k, v in par.items() if v == "Q0"} == {"Q1", "Q2", "Q3", "Q4", "Q5"} and "Q6" not in par

def test_pipeline():
    run.main(); d = json.loads((Path(TMP) / "site/data.json").read_text()); T = {t["label"]: t for t in d["topics"]}
    ql = T["Quantum Loom"]
    assert ql["verdict"] == "global" and ql["niche"] == "ai" and d["topics"][0]["label"] == "Quantum Loom"
    assert set(ql["families"]) >= {"search", "wiki", "news", "social", "tech", "money"}, ql["families"]   # все источники сошлись в одну тему
    assert T["Pavlodar Marathon"]["verdict"] == "local" and T["Pavlodar Marathon"]["in_home"]
    assert T["Winter Feast"]["verdict"] == "calendar"              # ежегодный праздник не выдаём за хайп
    assert T["Helio Chips"]["verdict"] == "candidate" and T["Helio Chips"]["niche"] == "chips"
    assert any("Helio Founder" in r for r in T["Helio Chips"]["rel"]) and "Helio Founder" not in T     # один сюжет — одна строка
    assert T["Old News Corp"]["verdict"] == "fading"
    assert "Steady Bank" not in T                                  # нет всплеска — нет темы
    assert T["Rovers FC"]["niche"] == "sport"
    assert any("Harbour strike" in t["label"] and t["verdict"] == "news" for t in d["topics"])        # сюжет без статьи в Википедии тоже стал темой
    assert d["health"]["coingecko"]["ok"] is False and d["health"]["google_trends"]["ok"]   # падение одного источника не роняет запуск

def test_second_run_uses_cache():
    calls = []; g = fake_web.get
    common.get = sources.get = lambda u, **k: (calls.append(u), g(u, **k))[1]
    wiki.get_json = lambda u, **k: (lambda r: r and r.json())(common.get(u, **k))
    run.main(); assert sum("per-article" in u for u in calls) == 0, [u for u in calls if "per-article" in u][:3]

def test_llm_kie():
    """Ответ модели применяется, чужие id и ниши отбрасываются, инструкции из заголовков не попадают в структуру."""
    from radar import llm
    os.environ["KIE_API_KEY"] = "test"; seen = {}
    class P:
        def raise_for_status(s): pass
        def json(s): return {"choices": [{"message": {"content": '```json\n[{"id":"Q1","name":"Тест","niche":"нет такой","why":"Что-то","merge":"Q999","hype":15},{"id":"чужой","name":"x"}]\n```'}}]}
    old = llm.requests.post; llm.requests.post = lambda url, **k: (seen.update(url=url), P())[1]
    try:
        t = {"id": "Q1", "label": "T", "headlines": ["h"], "hype": 50, "geos": []}; c = {}
        assert llm.enrich([t], common.load_config(), c) == "включён"
    finally: llm.requests.post = old; del os.environ["KIE_API_KEY"]
    assert seen["url"] == "https://api.kie.ai/gemini-3-6-flash-openai/v1/chat/completions"
    assert t["ai"]["name"] == "Тест" and t["ai"]["niche"] == "" and t["ai"]["merge"] == "" and t["ai"]["hype"] == 10 and "чужой" not in c

if __name__ == "__main__":
    for k, f in list(globals().items()):
        if k.startswith("test_"): f(); print("✓", k)
