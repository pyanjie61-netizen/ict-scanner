#!/usr/bin/env python3
"""ICT Scanner: 4H FVG + 1H OB + 5m EMA20 cross -> Telegram alert.
Data: Binance public market data (data-api.binance.vision), no API key needed.
Env: TG_TOKEN, TG_CHAT_ID
"""
import json, os, urllib.request, urllib.parse

BASE = "https://data-api.binance.vision"
TOP_N = 50

def get(path, params=None):
    url = BASE + path + ("?" + urllib.parse.urlencode(params) if params else "")
    with urllib.request.urlopen(url, timeout=20) as r:
        return json.load(r)

def klines(symbol, interval, limit=100):
    raw = get("/api/v3/klines", {"symbol": symbol, "interval": interval, "limit": limit})
    # drop last (still forming) candle
    return [{"t": k[0], "o": float(k[1]), "h": float(k[2]), "l": float(k[3]), "c": float(k[4])} for k in raw[:-1]]

def ema(values, period=20):
    k = 2 / (period + 1)
    e = values[0]
    for v in values[1:]:
        e = v * k + e * (1 - k)
    return e

def recent_fvg(candles, bullish, lookback=6):
    """FVG formed within last `lookback` closed candles."""
    for i in range(len(candles) - 1, max(1, len(candles) - 1 - lookback), -1):
        if bullish and candles[i]["l"] > candles[i - 2]["h"]:
            return (candles[i - 2]["h"], candles[i]["l"])
        if not bullish and candles[i]["h"] < candles[i - 2]["l"]:
            return (candles[i]["h"], candles[i - 2]["l"])
    return None

def recent_ob(candles, bullish, lookback=48):
    """Order block: last opposite candle before an impulsive move through its extreme."""
    seg = candles[-lookback:]
    for i in range(len(seg) - 4, -1, -1):
        c = seg[i]
        if bullish and c["c"] < c["o"]:  # down candle, then price closes above its high
            if any(x["c"] > c["h"] for x in seg[i + 1:i + 4]):
                return (c["l"], c["h"])
        if not bullish and c["c"] > c["o"]:  # up candle, then price closes below its low
            if any(x["c"] < c["l"] for x in seg[i + 1:i + 4]):
                return (c["l"], c["h"])
    return None

def send_tg(text):
    token, chat = os.environ["TG_TOKEN"], os.environ["TG_CHAT_ID"]
    data = urllib.parse.urlencode({"chat_id": chat, "text": text}).encode()
    req = urllib.request.Request(f"https://api.telegram.org/bot{token}/sendMessage", data=data)
    with urllib.request.urlopen(req, timeout=20) as r:
        return json.load(r)

def main():
    tickers = get("/api/v3/ticker/24hr")
    pairs = [t for t in tickers if t["symbol"].endswith("USDT")
             and t["symbol"] not in ("USDCUSDT","USD1USDT","FDUSDUSDT","TUSDUSDT","DAIUSDT","USDPUSDT","EURUSDT","AEURUSDT")
             and not any(x in t["symbol"] for x in ("UPUSDT", "DOWNUSDT", "BULL", "BEAR"))]
    pairs.sort(key=lambda t: float(t["quoteVolume"]), reverse=True)
    symbols = [t["symbol"] for t in pairs[:TOP_N]]
    alerts = []
    for sym in symbols:
        try:
            c5 = klines(sym, "5m", 60)
            closes = [c["c"] for c in c5]
            e_now, e_prev = ema(closes), ema(closes[:-1])
            cross_up = closes[-2] <= e_prev and closes[-1] > e_now
            cross_down = closes[-2] >= e_prev and closes[-1] < e_now
            if not (cross_up or cross_down):
                continue
            bullish = cross_up
            fvg = recent_fvg(klines(sym, "4h", 30), bullish)
            if not fvg:
                continue
            ob = recent_ob(klines(sym, "1h", 60), bullish)
            if not ob:
                continue
            direction = "做多" if bullish else "做空"
            fvg_name = "上涨FVG" if bullish else "下跌FVG"
            ob_name = "看涨OB" if bullish else "看跌OB"
            ema_name = "站上EMA20" if bullish else "跌破EMA20"
            alerts.append(
                f"{sym} {direction}提醒\n"
                f"4H {fvg_name}: {fvg[0]:.6g} - {fvg[1]:.6g}\n"
                f"1H {ob_name}: {ob[0]:.6g} - {ob[1]:.6g}\n"
                f"5m {ema_name} (现价 {closes[-1]:.6g}, EMA20 {e_now:.6g})")
        except Exception as e:
            print(sym, "error", e)
    for a in alerts:
        print(a)
        send_tg(a)
    print(f"scanned {len(symbols)} symbols, {len(alerts)} alerts")

if __name__ == "__main__":
    main()
