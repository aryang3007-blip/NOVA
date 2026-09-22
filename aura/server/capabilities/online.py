"""Online capabilities — all keyless, all degrade honestly offline.

weather/forecast: Open-Meteo (+ its free geocoder)
news: BBC RSS world feed (keyless; NewsAPI needs a key — not used)
stocks: Stooq daily CSV (no key)
crypto: CoinGecko free API
forex: Frankfurter (ECB rates)
sports: football-data.org free tier only if FOOTBALL_DATA_KEY is set,
        otherwise the keyless fallback explains honestly
translate: MyMemory free tier (anonymous, rate-limited)
"""

import csv
import io
import time
import urllib.parse
import xml.etree.ElementTree as ET

from .net import NetError, jget

FAIL = lambda code, message: {"ok": False, "code": code, "message": message}  # noqa: E731

_GEO_CACHE = {}  # name -> (ts, {name, country, lat, lon})


def _q(s):
    return urllib.parse.quote(str(s), safe="")


def geocode(place):
    key = place.strip().lower()
    hit = _GEO_CACHE.get(key)
    if hit and time.time() - hit[0] < 86400:
        return hit[1]
    _s, d = jget("https://geocoding-api.open-meteo.com/v1/search?name=%s&count=1" % _q(place), 10)
    res = (d.get("results") or [None])[0]
    if not res:
        return None
    g = {"name": res.get("name"), "country": res.get("country", ""),
         "lat": res["latitude"], "lon": res["longitude"]}
    _GEO_CACHE[key] = (time.time(), g)
    return g


WMO = {0: "Clear sky", 1: "Mostly clear", 2: "Partly cloudy", 3: "Overcast",
       45: "Foggy", 48: "Icy fog", 51: "Light drizzle", 53: "Drizzle",
       55: "Heavy drizzle", 61: "Light rain", 63: "Rain", 65: "Heavy rain",
       71: "Light snow", 73: "Snow", 75: "Heavy snow", 77: "Snow grains",
       80: "Light showers", 81: "Showers", 82: "Violent showers",
       85: "Snow showers", 86: "Heavy snow showers", 95: "Thunderstorm",
       96: "Storm + hail", 99: "Storm + heavy hail"}


def weather(params):
    place = " ".join(str(params.get("place", "")).split())
    if not place:
        return FAIL("need_place", "Weather where? “Weather in Pune”.")
    try:
        g = geocode(place)
        if not g:
            return FAIL("no_place", "Couldn't find “%s”. Try a bigger nearby city." % place)
        _s, d = jget("https://api.open-meteo.com/v1/forecast?latitude=%s&longitude=%s&current=temperature_2m,apparent_temperature,relative_humidity_2m,weather_code,wind_speed_10m" % (
            g["lat"], g["lon"]), 12)
        c = d.get("current") or {}
    except NetError:
        return FAIL("offline", "Can't reach the weather service — you're offline or it's down. Try again later.")
    desc = WMO.get(c.get("weather_code"), "—")
    md = ("🌤️ **%s%s**: %s, **%s°C** (feels %s°C), humidity %s%%, wind %s km/h." % (
        g["name"], ", " + g["country"] if g["country"] else "", desc,
        c.get("temperature_2m", "—"), c.get("apparent_temperature", "—"),
        c.get("relative_humidity_2m", "—"), c.get("wind_speed_10m", "—")))
    return {"ok": True, "data": {"place": g, "current": c}, "markdown": md}


def forecast(params):
    place = " ".join(str(params.get("place", "")).split())
    if not place:
        return FAIL("need_place", "Forecast where? “Forecast for Delhi”.")
    try:
        n = max(1, min(7, int(params.get("days", 3))))
    except (TypeError, ValueError):
        n = 3
    try:
        g = geocode(place)
        if not g:
            return FAIL("no_place", "Couldn't find “%s”. Try a bigger nearby city." % place)
        _s, d = jget("https://api.open-meteo.com/v1/forecast?latitude=%s&longitude=%s&daily=weather_code,temperature_2m_max,temperature_2m_min,precipitation_probability_max&timezone=auto&forecast_days=%d" % (
            g["lat"], g["lon"], n), 12)
        dd = d.get("daily") or {}
    except NetError:
        return FAIL("offline", "Can't reach the forecast service — you're offline or it's down.")
    days = dd.get("time") or []
    if not days:
        return FAIL("offline", "The forecast service answered but with no data.")
    lines = ["📅 **%s** — %d-day forecast:" % (g["name"], len(days))]
    for i, day in enumerate(days):
        code = (dd.get("weather_code") or [None])[i]
        mx = (dd.get("temperature_2m_max") or ["—"])[i]
        mn = (dd.get("temperature_2m_min") or ["—"])[i]
        pp = (dd.get("precipitation_probability_max") or [None])[i]
        rain = " · 💧%s%%" % pp if pp else ""
        lines.append("• %s: %s, %s–%s°C%s" % (day, WMO.get(code, "—"), mn, mx, rain))
    return {"ok": True, "data": {"place": g, "daily": dd}, "markdown": "\n".join(lines)}


# BBC world RSS via a JSON-capable fetch: parse XML from raw bytes.
# net.jget parses JSON only, so use urllib directly here.

def news(params):
    import urllib.request
    from . import net as _net
    topic = " ".join(str(params.get("topic", "")).split()).lower()
    try:
        n = max(1, min(10, int(params.get("count", 5))))
    except (TypeError, ValueError):
        n = 5
    try:
        if _net.JSON_GET is not None:  # tests inject a stub feed
            _s, d = _net.JSON_GET("rss:bbc-world", 10)
            items = d.get("items", [])
        else:
            req = urllib.request.Request(
                "https://feeds.bbci.co.uk/news/world/rss.xml", headers=dict(_net.UA))
            with urllib.request.urlopen(req, timeout=12) as r:
                root = ET.fromstring(_net._read_capped(r))
            items = [{"title": (it.findtext("title") or "").strip(),
                      "link": (it.findtext("link") or "").strip()}
                     for it in root.iter("item")]
    except Exception:
        return FAIL("offline", "Can't reach the news feed — you're offline or it's down.")
    if topic:
        items = [i for i in items if topic in i["title"].lower()]
    items = items[:n]
    if not items:
        return {"ok": True, "data": {"items": []},
                "markdown": "📰 Nothing on “%s” in the latest world headlines." % topic}
    lines = ["📰 Latest headlines:"] + [
        "• %s%s" % (i["title"], " — <%s>" % i["link"] if i.get("link") else "") for i in items]
    return {"ok": True, "data": {"items": items}, "markdown": "\n".join(lines)}


def stocks(params):
    import urllib.request
    from . import net as _net
    sym = "".join(str(params.get("symbol", "")).split()).lower()
    if not sym:
        return FAIL("need_symbol", "Which stock? “Stock price of AAPL” (US) or “RELIANCE.BO” (NSE via .BO).")
    url = "https://stooq.com/q/l/?s=%s&f=sd2t2ohlcv&h&e=csv" % _q(sym)
    try:
        if _net.JSON_GET is not None:
            _s, rows = _net.JSON_GET("csv:" + url, 10)
        else:
            req = urllib.request.Request(url, headers=dict(_net.UA))
            with urllib.request.urlopen(req, timeout=12) as r:
                rows = list(csv.DictReader(io.StringIO(_net._read_capped(r).decode("utf-8", "replace"))))
    except Exception:
        return FAIL("offline", "Can't reach the quote service — you're offline or it's down.")
    row = rows[0] if rows else {}
    close = (row.get("Close") or "").strip()
    if not close or close.upper() == "N/D":
        return FAIL("no_symbol", "No quote for “%s”. US tickers like AAPL work; NSE needs a .BO suffix (RELIANCE.BO)." % sym.upper())
    chg = ""
    try:
        o, c = float(row.get("Open") or 0), float(close)
        if o:
            chg = " (%+.1f%% on the day)" % ((c - o) / o * 100)
    except ValueError:
        pass
    return {"ok": True, "data": {"symbol": sym.upper(), "close": close},
            "markdown": "📈 **%s**: %s%s _(end-of-day, Stooq)_" % (sym.upper(), close, chg)}


def crypto(params):
    coin = "".join(str(params.get("coin", "bitcoin")).split()).lower()
    cur = "".join(str(params.get("currency", "usd")).split()).lower() or "usd"
    try:
        _s, d = jget("https://api.coingecko.com/api/v3/simple/price?ids=%s&vs_currencies=%s&include_24hr_change=true" % (
            _q(coin), _q(cur)), 12)
    except NetError:
        return FAIL("offline", "Can't reach CoinGecko — you're offline or it's down.")
    row = d.get(coin)
    if not row or row.get(cur) is None:
        return FAIL("no_coin", "No price for “%s”. Try bitcoin, ethereum, dogecoin…" % coin)
    chg = row.get("%s_24h_change" % cur)
    tail = " (%+.1f%% / 24h)" % chg if isinstance(chg, (int, float)) else ""
    return {"ok": True, "data": {"coin": coin, "price": row[cur], "currency": cur},
            "markdown": "🪙 **%s**: %s %s%s" % (coin.title(), row[cur], cur.upper(), tail)}


def forex(params):
    cur = "".join(str(params.get("currency", "")).split()).upper()
    if not cur:
        return FAIL("need_currency", "Which currency? “USD rate” / “EUR to INR”.")
    base = "".join(str(params.get("base", "USD")).split()).upper() or "USD"
    try:
        _s, d = jget("https://api.frankfurter.app/latest?from=%s&to=%s" % (_q(base), _q(cur)), 10)
    except NetError:
        return FAIL("offline", "Can't reach the ECB rate feed — you're offline or it's down.")
    rate = (d.get("rates") or {}).get(cur)
    if rate is None:
        return FAIL("no_currency", "No %s→%s rate. Check the 3-letter codes." % (base, cur))
    return {"ok": True, "data": {"base": base, "currency": cur, "rate": rate, "date": d.get("date")},
            "markdown": "💱 1 %s = **%s %s** _(ECB reference, %s)_" % (base, rate, cur, d.get("date", "latest"))}


# football-data.org needs a free key; without it explain honestly.

def sports(params):
    import os
    key = os.environ.get("FOOTBALL_DATA_KEY", "")
    comp = "".join(str(params.get("competition", "PL")).split()).upper()
    if comp in ("CRICKET", "IPL", "BBL", "T20"):
        return {"ok": True, "data": {"degraded": True}, "markdown":
                "🏏 I don't have a live cricket feed wired up yet — no keyless scores API I trust. "
                "Ask me about football tables instead (Premier League, La Liga…), or ask me anything about cricket from knowledge."}
    if not key:
        return {"ok": True, "data": {"degraded": True}, "markdown":
                "⚽ Live scores need a free football-data.org key (set FOOTBALL_DATA_KEY), which isn't configured — so I can't pull live tables right now.\n\n"
                "The big competitions I'd cover with a key: **PL** (Premier League), **PD** (La Liga), **BL1** (Bundesliga), **SA** (Serie A), **FL1** (Ligue 1)."}
    import urllib.request
    from . import net as _net
    try:
        if _net.JSON_GET is not None:
            _s, d = _net.JSON_GET("fd:standings:" + comp, 10)
        else:
            req = urllib.request.Request(
                "https://api.football-data.org/v4/competitions/%s/standings" % _q(comp),
                headers=dict(_net.UA, **{"X-Auth-Token": key}))
            with urllib.request.urlopen(req, timeout=12) as r:
                import json
                d = json.loads(_net._read_capped(r))
    except Exception:
        return FAIL("offline", "Can't reach football-data.org — offline or the key is bad.")
    try:
        table = d["standings"][0]["table"][:5]
    except (KeyError, IndexError, TypeError):
        return FAIL("no_comp", "No table for “%s”. Try PL, PD, BL1, SA, FL1." % comp)
    lines = ["⚽ **%s** — top 5:" % comp] + [
        "%d. %s — %s pts (%sW %sD %sL)" % (
            t.get("position"), t.get("team", {}).get("shortName", "?"),
            t.get("points"), t.get("won"), t.get("draw"), t.get("lost")) for t in table]
    return {"ok": True, "data": {"competition": comp}, "markdown": "\n".join(lines)}


def translate(params):
    text = " ".join(str(params.get("text", "")).split())
    if not text:
        return FAIL("need_text", "What should I translate? “Translate hello to Hindi”.")
    target = "".join(str(params.get("target", "")).split()).lower()
    if not target:
        return FAIL("need_lang", "Translate to which language? “Translate hello to Hindi”.")
    langs = {"hindi": "hi", "english": "en", "spanish": "es", "french": "fr",
             "german": "de", "tamil": "ta", "telugu": "te", "marathi": "mr",
             "bengali": "bn", "gujarati": "gu", "kannada": "kn",
             "malayalam": "ml", "punjabi": "pa", "urdu": "ur",
             "japanese": "ja", "chinese": "zh", "russian": "ru",
             "portuguese": "pt", "italian": "it", "arabic": "ar",
             "korean": "ko", "dutch": "nl"}
    code = langs.get(target, target if len(target) == 2 else None)
    if code is None:
        return FAIL("need_lang", "I don't know “%s”. Try Hindi, Spanish, French…" % target)
    src = "".join(str(params.get("source", "auto")).split()).lower()
    src = langs.get(src, src)
    try:
        _s, d = jget("https://api.mymemory.translated.net/get?q=%s&langpair=%s|%s" % (
            _q(text[:400]), _q(src), _q(code)), 12)
    except NetError:
        return FAIL("offline", "Can't reach the translation service — you're offline or it's down.")
    out = (d.get("responseData") or {}).get("translatedText")
    if not out:
        return FAIL("offline", "Translation came back empty — the free quota may be exhausted. Try a shorter text.")
    return {"ok": True, "data": {"text": text, "translated": out},
            "markdown": "🌐 “%s” → **%s**" % (text, out)}
