"""Telegram: новый глобальный тренд, новый кандидат, утренний дайджест."""
from __future__ import annotations
import html, os
from datetime import timedelta
import requests
from .common import log, now, day

V = {"global": "🌍 Глобальный хайп", "candidate": "🚀 Кандидат в глобальные"}
def send(text):
    tok, chat = os.environ.get("TELEGRAM_BOT_TOKEN"), os.environ.get("TELEGRAM_CHAT_ID")
    if not (tok and chat): return False
    r = requests.post(f"https://api.telegram.org/bot{tok}/sendMessage", json={"chat_id": chat, "text": text[:4000], "parse_mode": "HTML", "disable_web_page_preview": True}, timeout=30)
    if not r.ok: log("telegram: HTTP", r.status_code)
    return r.ok

def line(t, niches):
    h = html.escape; a = t.get("anomaly") or {}
    s = f"{V[t['verdict']]}: <b>{h(t['name'])}</b> · {h(niches[t['niche']]['name'])}\nХайп {t['hype']:.0f}, глобальность {t['glob']:.0f}. "
    s += f"Стран: {len(t['geos'])}, источников: {len(t['families'])}" + (f", внимание ×{a['ratio']:.0f} к норме" if a.get("ratio", 0) >= 2 else "") + "."
    if t.get("why"): s += "\n" + h(t["why"])
    elif t["headlines"]: s += "\n" + h(t["headlines"][0][:160])
    return s + ("\n🇰🇿 Уже в трендах Казахстана" if t["in_home"] else "\nВ Казахстане пока не в трендах")

def pick(topics, sent, cfg):
    cut = day(now() - timedelta(days=cfg["alerts"]["cooldown_days"])); out = []
    for t in topics:
        if t["verdict"] not in V or (cfg["alerts"]["only_business"] and not cfg["niches"][t["niche"]]["business"]): continue
        p = sent.get(t["id"])
        if p and p["day"] >= cut and not (p["v"] == "candidate" and t["verdict"] == "global"): continue
        out.append(t)
    return out

def run(topics, niches, state, cfg):
    sent, fresh = state.setdefault("alerted", {}), pick(topics, state.get("alerted", {}), cfg)
    if not (os.environ.get("TELEGRAM_BOT_TOKEN") and os.environ.get("TELEGRAM_CHAT_ID")): return f"{len(fresh)} готово, Telegram не подключён"
    done = 0
    for t in fresh[:6]:
        if send(line(t, cfg["niches"])): sent[t["id"]] = {"day": day(now()), "v": t["verdict"]}; done += 1
    if now().hour >= cfg["alerts"]["digest_hour_utc"] and state.get("digest") != day(now()):
        top = [t for t in topics if cfg["niches"][t["niche"]]["business"] and t["verdict"] in ("global", "candidate", "local", "niche")][:8]
        txt = "☀️ <b>Радар хайпа: утро</b>\n" + "\n".join(f"{i}. {html.escape(t['name'])} — хайп {t['hype']:.0f}, глобальность {t['glob']:.0f}" for i, t in enumerate(top, 1))
        txt += "\n\nГорячие ниши: " + ", ".join(f"{n['name']} {n['heat']:.0f}" for n in niches[:4])
        if send(txt): state["digest"] = day(now())
    return f"отправлено {done}"
