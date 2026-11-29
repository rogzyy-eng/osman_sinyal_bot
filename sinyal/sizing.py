"""Pozisyon büyüklüğü ve ücret dahil kâr/zarar.

size   = risk / (|e - sl| + (e + sl) * fee)
TP net = size * (|e - tp| - (e + tp) * fee)
fee = 0.0004 (Breakout kripto ücreti, işlem başına %0,04; giriş+çıkış ikisi de hesaba katılır).
"""
import math


def position_size(entry, sl, risk_usd=5.0, fee=0.0004):
    per_unit = abs(entry - sl) + (entry + sl) * fee
    if per_unit <= 0:
        raise ValueError("geçersiz giriş/stop")
    return risk_usd / per_unit


def loss_at_stop(size, entry, sl, fee=0.0004):
    return size * (abs(entry - sl) + (entry + sl) * fee)


def tp_net(size, entry, tp, fee=0.0004):
    return size * (abs(entry - tp) - (entry + tp) * fee)


def net_rr(entry, sl, tp, fee=0.0004):
    """Ücretler sonrası R:R (boyuttan bağımsız)."""
    return (abs(entry - tp) - (entry + tp) * fee) / (abs(entry - sl) + (entry + sl) * fee)


def floor_to(x, step):
    if not step or step <= 0:
        return x
    return math.floor(x / step + 1e-9) * step


def display_qty(size_exchange, mult=1):
    """Breakout'ta miktar coin adedi olarak girilir. 1000'li kontratlar (1000PEPE) gerçek coine çevrilir.
    Riskin 5$'ı aşmaması için her zaman AŞAĞI yuvarlanır."""
    q = size_exchange * mult
    if q >= 1000:
        step = 10 ** max(0, int(math.log10(q)) - 3)  # 4 anlamlı basamak: 170.432 -> 170.400
    elif q >= 100:
        step = 1
    elif q >= 10:
        step = 0.1
    elif q >= 1:
        step = 0.01
    elif q > 0:
        step = 10 ** (int(math.floor(math.log10(q))) - 2)  # 3 anlamlı basamak: 0,01468 -> 0,0146
    else:
        return 0.0
    dec = max(0, -int(math.floor(math.log10(step) + 1e-9)))
    return round(floor_to(q, step), dec)


def round_price(x, tick, mode="nearest"):
    if not tick:
        # tick bilinmiyorsa 5 anlamlı basamak
        if x == 0:
            return x
        tick = 10 ** (math.floor(math.log10(abs(x))) - 4)
    f = {"nearest": round, "down": math.floor, "up": math.ceil}[mode]
    dec = max(0, -int(math.floor(math.log10(tick) + 1e-9)))
    return round(f(x / tick + (0 if mode == "nearest" else (1e-9 if mode == "down" else -1e-9))) * tick, dec)
