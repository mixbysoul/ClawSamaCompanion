"""Free, no-API-key tool integrations for the 냥냥 companion.

All functions use Python standard library only, respect timeoutSec, and never raise
unhandled exceptions.
"""

from __future__ import annotations

import datetime as dt
import html
import json
import re
import urllib.parse
import urllib.request
from typing import Any

USER_AGENT = "NyanyangCompanion/1.0 (+http://127.0.0.1:18765)"

WMO_KO = {
    0: "맑음",
    1: "대체로 맑음",
    2: "구름 조금",
    3: "흐림",
    45: "안개",
    48: "짙은 안개",
    51: "가벼운 이슬비",
    53: "이슬비",
    55: "강한 이슬비",
    61: "약한 비",
    63: "비",
    65: "강한 비",
    71: "약한 눈",
    73: "눈",
    75: "강한 눈",
    80: "약한 소나기",
    81: "소나기",
    82: "강한 소나기",
    95: "뇌우",
}

WEEKDAY_KO = ["월요일", "화요일", "수요일", "목요일", "금요일", "토요일", "일요일"]

DEFAULT_TOOLS_CFG: dict[str, Any] = {
    "weather": True,
    "wttr": True,
    "search": True,
    "wikipedia": True,
    "exchange": True,
    "datetime": True,
    "holidays": True,
    "sun": True,
    "locationName": "서울",
    "latitude": 37.5665,
    "longitude": 126.9780,
    "timeoutSec": 5,
}


def get_tools_config(settings: dict[str, Any]) -> dict[str, Any]:
    cfg = dict(DEFAULT_TOOLS_CFG)
    raw = settings.get("tools")
    if isinstance(raw, dict):
        cfg.update(raw)
    try:
        cfg["timeoutSec"] = max(1, min(15, float(cfg.get("timeoutSec", 5))))
    except (TypeError, ValueError):
        cfg["timeoutSec"] = 5.0
    try:
        cfg["latitude"] = float(cfg.get("latitude", 37.5665))
        cfg["longitude"] = float(cfg.get("longitude", 126.9780))
    except (TypeError, ValueError):
        cfg["latitude"] = 37.5665
        cfg["longitude"] = 126.9780
    cfg["locationName"] = str(cfg.get("locationName") or "서울").strip() or "서울"
    return cfg


def _http_get_text(url: str, timeout: float = 5.0) -> str:
    req = urllib.request.Request(url, headers={"User-Agent": USER_AGENT}, method="GET")
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        return resp.read().decode("utf-8", errors="replace")


def _http_get_json(url: str, timeout: float = 5.0) -> Any:
    return json.loads(_http_get_text(url, timeout=timeout))


def detect_tool_intent(user_text: str, cfg: dict[str, Any]) -> tuple[str | None, str]:
    t = user_text.strip()
    low = t.lower()

    # Priority order: sun -> holidays -> exchange -> datetime -> wttr -> weather -> search -> wikipedia
    if re.search(r"일출|일몰|해\s*뜨|해\s*지|sunrise|sunset", low):
        if cfg.get("sun", True):
            return "sun", t
    if re.search(r"공휴일|연휴|쉬는\s*날|휴일|holiday", low):
        if cfg.get("holidays", True):
            return "holidays", t
    if re.search(r"환율|달러|엔화|유로|\busd\b|\bjpy\b|\beur\b|몇\s*원", low):
        if cfg.get("exchange", True):
            return "exchange", t
    if re.search(r"몇\s*시|현재\s*시간|지금\s*시간|요일|오늘\s*날짜|d-?day|디데이", low):
        if cfg.get("datetime", True):
            return "datetime", t
    if re.search(r"wttr|한\s*줄\s*날씨|한줄\s*날씨", low):
        if cfg.get("wttr", True):
            return "wttr", t
    if re.search(r"날씨|기온|체감|강수|풍속|비\s*오|눈\s*오|weather", low):
        if cfg.get("weather", True):
            return "weather", t
    if re.search(r"검색해줘|검색해\s*줘|찾아줘|찾아\s*줘|^검색\s*[:：]", low):
        if cfg.get("search", True):
            q = re.sub(r"^(검색해줘|검색해\s*줘|찾아줘|찾아\s*줘|검색)\s*[:：]?\s*", "", t, flags=re.IGNORECASE).strip()
            return "search", (q or t)
    if re.search(r"(가|이|은|는)?\s*뭐야|누구야|위키에서|위키|wiki|무엇이야", low):
        if cfg.get("wikipedia", True):
            # Avoid hijacking self-referential chat like "냥냥아 너의 메인 두뇌는 누구야?"
            if re.search(r"냥냥|뮤즈|muse|너의|너는|네가|니가|나는|내가|내\s", low):
                return None, t
            q = re.sub(r"(가|이|은|는)?\s*(뭐야|누구야|무엇이야)\??$", "", t).strip()
            q = re.sub(r"^(위키에서|위키|wiki)\s*[:：]?\s*", "", q, flags=re.IGNORECASE).strip()
            if q:
                return "wikipedia", q
    return None, t


def run_tool_weather(cfg: dict[str, Any]) -> dict[str, Any]:
    lat = cfg["latitude"]
    lon = cfg["longitude"]
    loc = cfg["locationName"]
    timeout = cfg["timeoutSec"]
    url = (
        f"https://api.open-meteo.com/v1/forecast?latitude={lat}&longitude={lon}"
        "&current=temperature_2m,apparent_temperature,weather_code,wind_speed_10m"
        "&daily=temperature_2m_max,temperature_2m_min,precipitation_probability_max"
        "&timezone=Asia%2FSeoul&forecast_days=1"
    )
    try:
        data = _http_get_json(url, timeout=timeout)
        cur = data["current"]
        daily = data["daily"]
        temp = cur["temperature_2m"]
        feels = cur["apparent_temperature"]
        code = int(cur["weather_code"])
        desc = WMO_KO.get(code, f"코드 {code}")
        wind = cur["wind_speed_10m"]
        tmax = daily["temperature_2m_max"][0]
        tmin = daily["temperature_2m_min"][0]
        pop = daily["precipitation_probability_max"][0]
        summary = (
            f"SoUL 대표님, 지금 {loc} 날씨는 {desc}이고 현재 {temp}°C(체감 {feels}°C), "
            f"풍속 {wind}km/h예요. 오늘 최저 {tmin}°C, 최고 {tmax}°C, 강수확률 {pop}%입니다."
        )
        return {
            "ok": True,
            "tool": "weather",
            "source": "open-meteo",
            "raw": {
                "location": loc,
                "temp_c": temp,
                "feels_c": feels,
                "condition": desc,
                "wind_kmh": wind,
                "min_c": tmin,
                "max_c": tmax,
                "precip_prob_pct": pop,
            },
            "summary": summary,
            "required_tokens": [str(temp), str(tmax), str(tmin)],
        }
    except Exception as exc:
        if cfg.get("wttr", True):
            fb = run_tool_wttr(cfg)
            if fb["ok"]:
                fb["fallback_from"] = f"open-meteo:{exc}"
                return fb
        return {
            "ok": False,
            "tool": "weather",
            "source": "open-meteo",
            "raw": {"error": str(exc)},
            "summary": f"SoUL 대표님, {loc} 날씨 정보를 가져오지 못했어요.",
            "required_tokens": [],
        }


def run_tool_wttr(cfg: dict[str, Any]) -> dict[str, Any]:
    loc = cfg["locationName"]
    loc_q = "Seoul" if loc == "서울" else urllib.parse.quote(loc)
    timeout = cfg["timeoutSec"]
    url = f"https://wttr.in/{loc_q}?format=3&lang=ko"
    try:
        line = _http_get_text(url, timeout=timeout).strip()
        if not line:
            raise RuntimeError("empty wttr response")
        # Extract temperature token if present
        m = re.search(r"([+-]?\d+(?:\.\d+)?)\s*°?C", line)
        tokens = [m.group(1)] if m else []
        return {
            "ok": True,
            "tool": "wttr",
            "source": "wttr.in",
            "raw": {"line": line},
            "summary": f"SoUL 대표님, wttr.in 한 줄 날씨는 {line} 이에요.",
            "required_tokens": tokens,
        }
    except Exception as exc:
        return {
            "ok": False,
            "tool": "wttr",
            "source": "wttr.in",
            "raw": {"error": str(exc)},
            "summary": "SoUL 대표님, wttr.in 날씨 정보를 가져오지 못했어요.",
            "required_tokens": [],
        }


def run_tool_search(query: str, cfg: dict[str, Any]) -> dict[str, Any]:
    timeout = cfg["timeoutSec"]
    q_enc = urllib.parse.quote(query)
    # 1. Instant Answer API
    try:
        api_url = f"https://api.duckduckgo.com/?q={q_enc}&format=json&no_html=1&skip_disambig=1"
        data = _http_get_json(api_url, timeout=timeout)
        abstract = str(data.get("AbstractText") or "").strip()
        heading = str(data.get("Heading") or query).strip()
        if abstract:
            snippet = abstract[:220]
            return {
                "ok": True,
                "tool": "search",
                "source": "duckduckgo-api",
                "raw": {"query": query, "title": heading, "snippet": snippet},
                "summary": f"SoUL 대표님, {query} 검색 결과는 {heading}: {snippet} 입니다.",
                "required_tokens": [],
            }
    except Exception:
        pass

    # 2. HTML fallback
    try:
        html_url = f"https://html.duckduckgo.com/html/?q={q_enc}"
        page = _http_get_text(html_url, timeout=timeout)
        titles = re.findall(r'class="result__a"[^>]*>(.*?)</a>', page, flags=re.DOTALL)
        snippets = re.findall(
            r'class="[^"]*result__snippet[^"]*"[^>]*>(.*?)</(?:a|div|span)>',
            page,
            flags=re.DOTALL | re.IGNORECASE,
        )
        clean_title = html.unescape(re.sub(r"<[^>]+>", "", titles[0])).strip() if titles else query
        clean_snip = ""
        for sn in snippets:
            cand = html.unescape(re.sub(r"<[^>]+>", "", sn)).strip()
            cand = re.sub(r"\s+", " ", cand)
            if cand:
                clean_snip = cand
                break
        if clean_title or clean_snip:
            snip_short = clean_snip[:180]
            summary = (
                f"SoUL 대표님, {query} 검색 상위 결과는 '{clean_title}' — {snip_short} 입니다."
                if snip_short
                else f"SoUL 대표님, {query} 검색 상위 결과는 '{clean_title}' 입니다."
            )
            tokens: list[str] = []
            if clean_snip:
                words = [w for w in re.findall(r"[A-Za-z0-9가-힣]{3,}", clean_snip) if w.lower() not in query.lower()]
                if words:
                    tokens.append(words[0])
            return {
                "ok": True,
                "tool": "search",
                "source": "duckduckgo-html",
                "raw": {"query": query, "title": clean_title, "snippet": snip_short},
                "summary": summary,
                "required_tokens": tokens,
            }
        raise RuntimeError("no results found")
    except Exception as exc:
        return {
            "ok": False,
            "tool": "search",
            "source": "duckduckgo",
            "raw": {"query": query, "error": str(exc)},
            "summary": f"SoUL 대표님, {query} 검색 결과를 가져오지 못했어요.",
            "required_tokens": [],
        }


def _fetch_wiki_lang(query: str, lang: str, timeout: float) -> dict[str, Any] | None:
    q_enc = urllib.parse.quote(query)
    s_url = f"https://{lang}.wikipedia.org/w/api.php?action=query&list=search&srsearch={q_enc}&utf8=1&srlimit=1&format=json"
    s_data = _http_get_json(s_url, timeout=timeout)
    hits = s_data.get("query", {}).get("search", [])
    if not hits:
        return None
    title = str(hits[0]["title"])
    t_enc = urllib.parse.quote(title.replace(" ", "_"))
    sum_url = f"https://{lang}.wikipedia.org/api/rest_v1/page/summary/{t_enc}"
    sum_data = _http_get_json(sum_url, timeout=timeout)
    extract = str(sum_data.get("extract") or "").strip()
    if not extract:
        return None
    return {"lang": lang, "title": title, "extract": extract[:240]}


def run_tool_wikipedia(query: str, cfg: dict[str, Any]) -> dict[str, Any]:
    timeout = cfg["timeoutSec"]
    last_err = ""
    for lang in ("ko", "en"):
        try:
            res = _fetch_wiki_lang(query, lang, timeout)
            if res:
                return {
                    "ok": True,
                    "tool": "wikipedia",
                    "source": f"{lang}.wikipedia.org",
                    "raw": res,
                    "summary": f"SoUL 대표님, 위키백과 {res['title']} 요약이에요: {res['extract']}",
                    "required_tokens": [],
                }
        except Exception as exc:
            last_err = str(exc)
    return {
        "ok": False,
        "tool": "wikipedia",
        "source": "wikipedia",
        "raw": {"query": query, "error": last_err or "not found"},
        "summary": f"SoUL 대표님, 위키백과에서 {query} 정보를 찾지 못했어요.",
        "required_tokens": [],
    }


def run_tool_exchange(user_text: str, cfg: dict[str, Any]) -> dict[str, Any]:
    timeout = cfg["timeoutSec"]
    low = user_text.lower()
    base = "USD"
    label = "달러"
    if re.search(r"엔화|\b엔\b|\bjpy\b", low):
        base = "JPY"
        label = "엔"
    elif re.search(r"유로|\beur\b", low):
        base = "EUR"
        label = "유로"

    urls = [
        f"https://api.frankfurter.dev/v1/latest?base={base}&symbols=KRW",
        f"https://api.frankfurter.app/latest?from={base}&to=KRW",
    ]
    last_err = ""
    for url in urls:
        try:
            data = _http_get_json(url, timeout=timeout)
            rate = float(data["rates"]["KRW"])
            date_str = str(data.get("date", ""))
            if base == "JPY":
                per100 = round(rate * 100.0, 2)
                summary = f"SoUL 대표님, 현재 {base} 환율은 1엔당 {rate:.2f}원, 100엔당 {per100:,.2f}원({date_str} 기준)이에요."
                tokens = [f"{per100:.0f}"]
                raw = {"base": base, "target": "KRW", "rate_1": rate, "rate_100": per100, "date": date_str}
            else:
                rate_r = round(rate, 2)
                summary = f"SoUL 대표님, 현재 {label}({base}) 환율은 1{base}당 {rate_r:,.2f}원({date_str} 기준)이에요."
                tokens = [str(int(round(rate_r)))]
                raw = {"base": base, "target": "KRW", "rate": rate_r, "date": date_str}
            return {
                "ok": True,
                "tool": "exchange",
                "source": "frankfurter",
                "raw": raw,
                "summary": summary,
                "required_tokens": tokens,
            }
        except Exception as exc:
            last_err = str(exc)
    return {
        "ok": False,
        "tool": "exchange",
        "source": "frankfurter",
        "raw": {"base": base, "error": last_err},
        "summary": f"SoUL 대표님, {label} 환율 정보를 가져오지 못했어요.",
        "required_tokens": [],
    }


def run_tool_datetime(user_text: str, cfg: dict[str, Any]) -> dict[str, Any]:
    now = dt.datetime.now()
    date_str = now.strftime("%Y년 %m월 %d일")
    time_str = now.strftime("%H시 %M분")
    wd = WEEKDAY_KO[now.weekday()]
    dday_info = ""
    tokens = [str(now.hour), str(now.minute), wd]

    m = re.search(r"(\d{4})[-/.년\s]+(\d{1,2})[-/.월\s]+(\d{1,2})", user_text)
    if m:
        try:
            target = dt.date(int(m.group(1)), int(m.group(2)), int(m.group(3)))
            diff = (target - now.date()).days
            label = f"D-{diff}" if diff > 0 else ("D-Day" if diff == 0 else f"D+{abs(diff)}")
            dday_info = f" 목표일 {target.isoformat()}까지 {label}입니다."
            tokens.append(label)
        except ValueError:
            pass

    summary = f"SoUL 대표님, 지금은 {date_str} {wd} {time_str}이에요.{dday_info}"
    return {
        "ok": True,
        "tool": "datetime",
        "source": "local-system",
        "raw": {"date": now.date().isoformat(), "time": now.strftime("%H:%M"), "weekday": wd, "dday": dday_info.strip()},
        "summary": summary,
        "required_tokens": tokens,
    }


def run_tool_holidays(cfg: dict[str, Any]) -> dict[str, Any]:
    timeout = cfg["timeoutSec"]
    today = dt.date.today()
    for year in (today.year, today.year + 1):
        try:
            url = f"https://date.nager.at/api/v3/PublicHolidays/{year}/KR"
            items = _http_get_json(url, timeout=timeout)
            upcoming = [h for h in items if dt.date.fromisoformat(h["date"]) >= today]
            if upcoming:
                nxt = upcoming[0]
                d = dt.date.fromisoformat(nxt["date"])
                diff = (d - today).days
                name = str(nxt.get("localName") or nxt.get("name"))
                wd = WEEKDAY_KO[d.weekday()]
                summary = f"SoUL 대표님, 다음 한국 공휴일은 {d.isoformat()}({wd}) {name}이며 {diff}일 남았어요."
                return {
                    "ok": True,
                    "tool": "holidays",
                    "source": "date.nager.at",
                    "raw": {"date": d.isoformat(), "weekday": wd, "name": name, "days_left": diff},
                    "summary": summary,
                    "required_tokens": [d.isoformat(), name],
                }
        except Exception as exc:
            last_err = str(exc)
    return {
        "ok": False,
        "tool": "holidays",
        "source": "date.nager.at",
        "raw": {"error": locals().get("last_err", "no upcoming holidays")},
        "summary": "SoUL 대표님, 다음 공휴일 정보를 가져오지 못했어요.",
        "required_tokens": [],
    }


def run_tool_sun(cfg: dict[str, Any]) -> dict[str, Any]:
    lat = cfg["latitude"]
    lon = cfg["longitude"]
    loc = cfg["locationName"]
    timeout = cfg["timeoutSec"]
    url = (
        f"https://api.open-meteo.com/v1/forecast?latitude={lat}&longitude={lon}"
        "&daily=sunrise,sunset&timezone=Asia%2FSeoul&forecast_days=1"
    )
    try:
        data = _http_get_json(url, timeout=timeout)
        sr_raw = str(data["daily"]["sunrise"][0])
        ss_raw = str(data["daily"]["sunset"][0])
        sr = sr_raw.split("T", 1)[1][:5] if "T" in sr_raw else sr_raw
        ss = ss_raw.split("T", 1)[1][:5] if "T" in ss_raw else ss_raw
        summary = f"SoUL 대표님, 오늘 {loc} 일출은 {sr}, 일몰은 {ss}이에요."
        return {
            "ok": True,
            "tool": "sun",
            "source": "open-meteo",
            "raw": {"location": loc, "sunrise": sr, "sunset": ss},
            "summary": summary,
            "required_tokens": [sr, ss],
        }
    except Exception as exc:
        return {
            "ok": False,
            "tool": "sun",
            "source": "open-meteo",
            "raw": {"error": str(exc)},
            "summary": f"SoUL 대표님, {loc} 일출/일몰 정보를 가져오지 못했어요.",
            "required_tokens": [],
        }


def execute_tool_if_needed(user_text: str, settings: dict[str, Any]) -> dict[str, Any] | None:
    cfg = get_tools_config(settings)
    tool, query = detect_tool_intent(user_text, cfg)
    if tool is None:
        return None
    if tool == "weather":
        return run_tool_weather(cfg)
    if tool == "wttr":
        return run_tool_wttr(cfg)
    if tool == "search":
        return run_tool_search(query, cfg)
    if tool == "wikipedia":
        return run_tool_wikipedia(query, cfg)
    if tool == "exchange":
        return run_tool_exchange(user_text, cfg)
    if tool == "datetime":
        return run_tool_datetime(user_text, cfg)
    if tool == "holidays":
        return run_tool_holidays(cfg)
    if tool == "sun":
        return run_tool_sun(cfg)
    return None
