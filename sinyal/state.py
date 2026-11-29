"""Gönderilen sinyallerin kaydı (state.json). Aynı coin/yön ~6 saat içinde tekrar gönderilmez."""
import json
import os
import time


def load(path):
    if os.path.exists(path):
        try:
            d = json.load(open(path, encoding="utf-8"))
            d.setdefault("sent", {})
            return d
        except Exception:
            pass
    return {"sent": {}}


def prune(state, keep_hours=48, now=None):
    now = now or time.time()
    state["sent"] = {k: v for k, v in state["sent"].items() if v.get("ts", 0) > now - keep_hours * 3600}
    return state


def key(s):
    return f"{s['symbol']}|{s['side']}"


def recently_sent(state, s, hours, now=None):
    now = now or time.time()
    v = state["sent"].get(key(s))
    return bool(v and v.get("ts", 0) > now - hours * 3600)


def mark(state, s, at_str, now=None):
    state["sent"][key(s)] = {"ts": int(now or time.time()), "at": at_str, "tf": s["tf"], "setup": s["setup"],
                             "entry": s["entry"], "sl": s["sl"], "tp1": s["tp1"], "tp2": s["tp2"]}


def save(state, path):
    with open(path, "w", encoding="utf-8") as f:
        json.dump(state, f, indent=1, ensure_ascii=False, sort_keys=True,
                  default=lambda o: o.item() if hasattr(o, "item") else str(o))
        f.write("\n")
