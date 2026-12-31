#!/usr/bin/env python3
"""ICT Scanner (all markets): 4H unfilled FVG (last 3) + 1H OB + 5m signal candle.
Categories: 外汇/期货 (biquote.io). London/NY session only.
Env: TG_TOKEN, TG_CHAT_ID (omit TG_TOKEN for dry run)
"""
import json, os, urllib.request, urllib.parse, datetime

def get_json(url):
    req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0"})
    with urllib.request.urlopen(req, timeout=20) as r:
        return json.load(r)

# ---------- data ----------
def fx_candles(sym, interval):
    d = get_json(f"https://biquote.io/api/{sym}/ohlc?interval={interval}")
    bars = [b for b in (d.get("bars") or []) if not b.get("isOpen")]
    bars.reverse()
    return [{"t": b["openTime"], "o": b["open"], "h": b["high"], "l": b["low"], "c": b["close"]} for b in bars]


def crypto_candles(sym, interval, limit=100):
    raw = get_json(f"https://data-api.binance.vision/api/v3/klines?symbol={sym}&interval={interval}&limit={limit}")
    return [{"t": k[0], "o": float(k[1]), "h": float(k[2]), "l": float(k[3]), "c": float(k[4])} for k in raw[:-1]]

FX_SYMBOLS = ["EURUSD","GBPUSD","USDJPY","AUDUSD","USDCAD","USDCHF","NZDUSD","EURGBP","GBPJPY","EURJPY"]
FUT_SYMBOLS = ["XAUUSD","XAGUSD","US500","US30","JP225","USOIL","UKOIL"]

# ---------- ICT logic ----------
def recent_fvg(cs, bullish, lookback=3):
    for i in range(len(cs) - 1, max(1, len(cs) - 1 - lookback), -1):
        if bullish and cs[i]["l"] > cs[i - 2]["h"]:
            gap = (cs[i - 2]["h"], cs[i]["l"])
            if any(c["l"] <= gap[0] for c in cs[i + 1:]):
                continue
            return gap
        if not bullish and cs[i]["h"] < cs[i - 2]["l"]:
            gap = (cs[i]["h"], cs[i - 2]["l"])
            if any(c["h"] >= gap[1] for c in cs[i + 1:]):
                continue
            return gap
    return None

def recent_ob(cs, bullish, lookback=48):
    seg = cs[-lookback:]
    for i in range(len(seg) - 4, -1, -1):
        c = seg[i]
        if bullish and c["c"] < c["o"] and any(x["c"] > c["h"] for x in seg[i+1:i+4]):
            return (c["l"], c["h"])
        if not bullish and c["c"] > c["o"] and any(x["c"] < c["l"] for x in seg[i+1:i+4]):
            return (c["l"], c["h"])
    return None

def signal_candle(cs):
    if len(cs) < 2:
        return None
    c, prev = cs[-1], cs[-2]
    rng = c["h"] - c["l"]
    if rng <= 0 or abs(c["c"] - c["o"]) < 0.6 * rng:
        return None
    if c["c"] > c["o"] and (c["c"] > prev["h"] or (c["o"] <= prev["c"] and c["c"] >= prev["o"])):
        return True
    if c["c"] < c["o"] and (c["c"] < prev["l"] or (c["o"] >= prev["c"] and c["c"] <= prev["o"])):
        return False
    return None

def is_stale(c5):
    try:
        last_t = datetime.datetime.fromisoformat(str(c5[-1]["t"]).replace("Z", "+00:00"))
        return (datetime.datetime.now(datetime.timezone.utc) - last_t).total_seconds() / 60 > 20
    except Exception:
        return False

def check(name, category, c5, get_4h, get_1h):
    if len(c5) < 3 or is_stale(c5):
        return None
    sig = signal_candle(c5)
    if sig is None:
        return None
    fvg = recent_fvg(get_4h(), sig)
    if not fvg:
        return None
    ob = recent_ob(get_1h(), sig)
    if not ob:
        return None
    return (f"【{category}】{name} {'做多' if sig else '做空'}提醒\n"
            f"4H {'上涨FVG' if sig else '下跌FVG'}: {fvg[0]:.6g} - {fvg[1]:.6g}\n"
            f"1H {'看涨OB' if sig else '看跌OB'}: {ob[0]:.6g} - {ob[1]:.6g}\n"
            f"5m {'看涨信号K' if sig else '看跌信号K'} (现价 {c5[-1]['c']:.6g})")

def send_tg(text):
    token, chat = os.environ.get("TG_TOKEN"), os.environ.get("TG_CHAT_ID")
    if not token:
        print("[dry-run]", text); return
    data = urllib.parse.urlencode({"chat_id": chat, "text": text}).encode()
    req = urllib.request.Request(f"https://api.telegram.org/bot{token}/sendMessage", data=data)
    urllib.request.urlopen(req, timeout=20).read()


def in_london_ny_session():
    from zoneinfo import ZoneInfo
    now = datetime.datetime.now(datetime.timezone.utc)
    lon = now.astimezone(ZoneInfo("Europe/London"))
    ny = now.astimezone(ZoneInfo("America/New_York"))
    if lon.weekday() < 5 and 8 <= lon.hour < 17:
        return True
    if ny.weekday() < 5 and (ny.hour, ny.minute) >= (9, 30) and ny.hour < 16:
        return True
    return False

def main():
    alerts, scanned = [], 0
    if not in_london_ny_session():
        # Asia session: crypto only
        try:
            tickers = get_json("https://data-api.binance.vision/api/v3/ticker/24hr")
            pairs = [t for t in tickers if t["symbol"].endswith("USDT")
                     and t["symbol"] not in ("USDCUSDT","UUSDT","USD1USDT","BFUSDUSDT","RLUSDUSDT","FDUSDUSDT","TUSDUSDT","DAIUSDT","USDPUSDT","EURUSDT","AEURUSDT")
                     and not any(x in t["symbol"] for x in ("UPUSDT","DOWNUSDT","BULL","BEAR"))]
            pairs.sort(key=lambda t: float(t["quoteVolume"]), reverse=True)
            for t in pairs[:50]:
                sym = t["symbol"]; scanned += 1
                try:
                    a = check(sym, "加密货币", crypto_candles(sym, "5m", 60),
                              lambda s=sym: crypto_candles(s, "4h", 30),
                              lambda s=sym: crypto_candles(s, "1h", 60))
                    if a: alerts.append(a)
                except Exception as e:
                    print(sym, "error", e)
        except Exception as e:
            print("crypto list error", e)
        for a in alerts:
            print(a); send_tg(a)
        print(f"asia session: scanned {scanned} crypto, {len(alerts)} alerts")
        return
    # forex + futures
    for category, symbols in (("外汇", FX_SYMBOLS), ("期货", FUT_SYMBOLS)):
        for sym in symbols:
            scanned += 1
            try:
                a = check(sym, category, fx_candles(sym, "5m")[-60:],
                          lambda s=sym: fx_candles(s, "4h"),
                          lambda s=sym: fx_candles(s, "1h"))
                if a: alerts.append(a)
            except Exception as e:
                print(sym, "error", e)
    for a in alerts:
        print(a); send_tg(a)
    print(f"scanned {scanned} symbols, {len(alerts)} alerts")

if __name__ == "__main__":
    main()
