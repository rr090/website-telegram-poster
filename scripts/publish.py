import os
import io
import json
import random
import time
import hashlib
import urllib.request
import urllib.parse
import ftplib
from datetime import datetime, timedelta
from zoneinfo import ZoneInfo

TELEGRAM_BOT_TOKEN = os.environ["TELEGRAM_BOT_TOKEN"]
TELEGRAM_CHAT_ID = os.environ["TELEGRAM_CHAT_ID"]
TELEGRAM_CHAT_ID_2 = os.environ.get("TELEGRAM_CHAT_ID_2", "").strip()
FTP_HOST = os.environ["FTP_HOST"]
FTP_USER = os.environ["FTP_USER"]
FTP_PASSWORD = os.environ["FTP_PASSWORD"]
FTP_DIR = os.environ.get("FTP_DIR", "").strip()
SOURCE_QUOTES_URL = os.environ["SOURCE_QUOTES_URL"]
SOURCE_ANNOUNCEMENTS_URL = os.environ["SOURCE_ANNOUNCEMENTS_URL"]
SOURCE_WEEKLY_URL = os.environ["SOURCE_WEEKLY_URL"]
SCHEDULE_URL = os.environ["SCHEDULE_URL"]

STATE_FILE = "state.json"
MAX_PUBLISHED_KEYS = 300
MAX_QUOTE_DAYS = 7
DAY_NAMES = ["monday", "tuesday", "wednesday", "thursday", "friday", "saturday", "sunday"]


def log(msg):
    print(f"[publish] {msg}", flush=True)


def load_json_from_url(url):
    req = urllib.request.Request(url, headers={"User-Agent": "github-actions-publisher/1.0"})
    with urllib.request.urlopen(req, timeout=30) as resp:
        ctype = resp.headers.get("Content-Type", "")
        raw = resp.read().decode("utf-8", errors="replace")
    log(f"url={url} ctype={ctype} len={len(raw)} head={raw[:200]!r}")
    if "html" in ctype.lower() or raw.lstrip().startswith("<"):
        raise ValueError(f"Expected JSON but got HTML from {url}. Content-Type={ctype}")
    return json.loads(raw)


def load_state():
    if os.path.exists(STATE_FILE):
        try:
            with open(STATE_FILE, "r", encoding="utf-8") as f:
                data = json.load(f)
                if isinstance(data, dict):
                    data.setdefault("published_keys", [])
                    data.setdefault("daily_quotes", {})
                    data.setdefault("timezone", "Europe/Moscow")
                    data.setdefault("announcement_published_at", {})
                    return data
        except Exception as e:
            log(f"state load error: {e}")
    return {
        "published_keys": [],
        "daily_quotes": {},
        "timezone": "Europe/Moscow",
        "announcement_published_at": {},
    }


def save_state(state):
    if len(state["published_keys"]) > MAX_PUBLISHED_KEYS:
        state["published_keys"] = state["published_keys"][-MAX_PUBLISHED_KEYS:]
    dq = state.get("daily_quotes", {})
    if len(dq) > MAX_QUOTE_DAYS:
        sorted_dates = sorted(dq.keys())[-MAX_QUOTE_DAYS:]
        state["daily_quotes"] = {d: dq[d] for d in sorted_dates}
    with open(STATE_FILE, "w", encoding="utf-8") as f:
        json.dump(state, f, ensure_ascii=False, indent=2)


def send_telegram(text, chat_id):
    url = f"https://api.telegram.org/bot{TELEGRAM_BOT_TOKEN}/sendMessage"
    payload = urllib.parse.urlencode({
        "chat_id": chat_id,
        "text": text,
        "disable_web_page_preview": "true",
    }).encode("utf-8")
    req = urllib.request.Request(url, data=payload)
    with urllib.request.urlopen(req, timeout=30) as resp:
        body = resp.read().decode("utf-8", errors="replace")
    log(f"telegram response: {body[:300]}")


def send_telegram_both(text):
    try:
        send_telegram(text, TELEGRAM_CHAT_ID)
    except Exception as e:
        log(f"TG1 error: {e}")
    if TELEGRAM_CHAT_ID_2:
        try:
            send_telegram(text, TELEGRAM_CHAT_ID_2)
        except Exception as e:
            log(f"TG2 error: {e}")


def ftp_connect():
    ftp = ftplib.FTP(FTP_HOST, timeout=30)
    ftp.login(FTP_USER, FTP_PASSWORD)
    if FTP_DIR:
        try:
            ftp.cwd(FTP_DIR)
        except ftplib.error_perm:
            log(f"warning: cannot cwd to {FTP_DIR}")
    return ftp


def download_site_data():
    default = {"quote": "", "announcements": [], "weekly": ""}
    try:
        ftp = ftp_connect()
        buf = io.BytesIO()
        try:
            ftp.retrbinary("RETR site-data.json", buf.write)
            raw = buf.getvalue().decode("utf-8", errors="replace")
            log(f"ftp downloaded site-data.json len={len(raw)}")
            data = json.loads(raw)
        except ftplib.error_perm:
            log("site-data.json not found on FTP, using default")
            data = default
        except (json.JSONDecodeError, UnicodeDecodeError):
            log("site-data.json invalid JSON, using default")
            data = default
        try:
            ftp.quit()
        except Exception:
            pass
        if not isinstance(data, dict):
            data = default
        data.setdefault("quote", "")
        data.setdefault("announcements", [])
        data.setdefault("weekly", "")
        if not isinstance(data["announcements"], list):
            data["announcements"] = []
        if not isinstance(data["quote"], str):
            data["quote"] = ""
        if not isinstance(data["weekly"], str):
            data["weekly"] = ""
        return data
    except Exception as e:
        log(f"FTP download error: {e}")
        return default


def upload_site_data(data, retries=3):
    payload = json.dumps(data, ensure_ascii=False, indent=2).encode("utf-8")
    for attempt in range(1, retries + 1):
        try:
            ftp = ftp_connect()
            ftp.storbinary("STOR site-data.json", io.BytesIO(payload))
            try:
                ftp.quit()
            except Exception:
                pass
            log("site-data.json uploaded")
            return True
        except Exception as e:
            log(f"FTP upload attempt {attempt} failed: {e}")
            if attempt < retries:
                time.sleep(5)
    return False


def same_day_target(scheduled_hhmm, now_local):
    try:
        h, m = map(int, scheduled_hhmm.split(":"))
    except Exception:
        return None
    target = now_local.replace(hour=h, minute=m, second=0, microsecond=0)
    if now_local < target:
        return None
    return target


def get_times(cfg):
    if not isinstance(cfg, dict):
        return []
    if isinstance(cfg.get("times"), list):
        return [t for t in cfg["times"] if isinstance(t, str) and t]
    if isinstance(cfg.get("time"), str) and cfg["time"]:
        return [cfg["time"]]
    return []


def handle_quotes(schedule, state, now_local, site_data):
    cfg = schedule.get("quotes") or {}
    if not cfg.get("enabled"):
        return
    times = get_times(cfg)
    if not times:
        return

    for time_str in times:
        target = same_day_target(time_str, now_local)
        if target is None:
            continue
        key = f"quotes:{target.strftime('%Y-%m-%d')}:{time_str}"
        if key in state["published_keys"]:
            continue
        date_key = target.strftime("%Y-%m-%d")
        quote = state["daily_quotes"].get(date_key)
        if not quote:
            try:
                data = load_json_from_url(SOURCE_QUOTES_URL)
            except Exception as e:
                log(f"quotes fetch error: {e}")
                continue
            if isinstance(data, dict):
                quotes = data.get("quotes") or []
            elif isinstance(data, list):
                quotes = data
            else:
                quotes = []
            quotes = [q for q in quotes if isinstance(q, str) and q.strip()]
            if not quotes:
                log("no quotes available")
                continue
            quote = random.choice(quotes)
            state["daily_quotes"][date_key] = quote

        send_telegram_both(quote)
        site_data["quote"] = quote
        state["published_keys"].append(key)
        log(f"published quote for {date_key} {time_str}")


def normalize_announcements(data):
    if isinstance(data, dict):
        items = data.get("announcements") or []
    elif isinstance(data, list):
        items = data
    else:
        items = []
    result = []
    for item in items:
        if isinstance(item, str):
            text = item.strip()
            if text:
                result.append({"id": None, "text": text, "ttlHours": None})
        elif isinstance(item, dict):
            text = str(item.get("text", "")).strip()
            if text:
                result.append({
                    "id": item.get("id"),
                    "text": text,
                    "ttlHours": item.get("ttlHours"),
                })
    return result


def normalize_weekly_day(raw):
    entries = []
    if isinstance(raw, dict):
        for time_str, text in raw.items():
            if isinstance(time_str, str) and isinstance(text, str) and text.strip():
                entries.append({"time": time_str, "text": text})
    elif isinstance(raw, list):
        for item in raw:
            if isinstance(item, dict):
                time_str = item.get("time")
                text = item.get("text")
                if isinstance(time_str, str) and isinstance(text, str) and text.strip():
                    entries.append({"time": time_str, "text": text})
    return entries


def handle_announcements(schedule, state, now_local, site_data):
    cfg = schedule.get("announcements") or {}
    if not cfg.get("enabled"):
        return

    try:
        data = load_json_from_url(SOURCE_ANNOUNCEMENTS_URL)
    except Exception as e:
        log(f"announcements fetch error: {e}")
        return

    items = normalize_announcements(data)
    publish_times = state.setdefault("announcement_published_at", {})

    active = []
    for item in items:
        key = item["id"] or "h_" + hashlib.md5(item["text"].encode("utf-8")).hexdigest()[:8]
        published_at_str = publish_times.get(key)
        if published_at_str:
            try:
                published_at = datetime.fromisoformat(published_at_str)
                if published_at.tzinfo is None:
                    published_at = published_at.replace(tzinfo=now_local.tzinfo)
                ttl = item["ttlHours"]
                if ttl is not None:
                    age_hours = (now_local - published_at).total_seconds() / 3600.0
                    if age_hours >= ttl:
                        log(f"announcement {key} expired ({age_hours:.1f}h >= {ttl}h)")
                        continue
            except Exception as e:
                log(f"ttl parse error for {key}: {e}")
        active.append({**item, "_key": key})

    site_data["announcements"] = [item["text"] for item in active]

    if not active:
        return

    text = "\n\n".join([item["text"] for item in active])
    times = get_times(cfg)
    if not times:
        return

    for time_str in times:
        target = same_day_target(time_str, now_local)
        if target is None:
            continue
        key = f"announcements:{target.strftime('%Y-%m-%d')}:{time_str}"
        if key in state["published_keys"]:
            continue
        send_telegram_both(text)
        state["published_keys"].append(key)
        for item in active:
            if item["_key"] not in publish_times:
                publish_times[item["_key"]] = now_local.isoformat()
        log(f"published announcements for {target.strftime('%Y-%m-%d')} {time_str}")


def handle_weekly(schedule, state, now_local, site_data):
    cfg = schedule.get("weekly") or {}
    if not cfg.get("enabled"):
        return

    try:
        data = load_json_from_url(SOURCE_WEEKLY_URL)
    except Exception as e:
        log(f"weekly fetch error: {e}")
        return

    if not isinstance(data, dict):
        return

    published_text = None
    today_day = DAY_NAMES[now_local.weekday()]

    raw = data.get(today_day)
    if raw is None:
        log(f"no weekly data for {today_day}")
        return

    entries = normalize_weekly_day(raw)

    for entry in entries:
        time_str = entry["time"]
        text = entry["text"]
        target = same_day_target(time_str, now_local)
        if target is None:
            continue
        key = f"weekly:{target.strftime('%Y-%m-%d')}:{time_str}"
        if key in state["published_keys"]:
            continue
        send_telegram_both(text)
        state["published_keys"].append(key)
        published_text = text
        log(f"published weekly {today_day} {time_str}")

    if published_text is not None:
        site_data["weekly"] = published_text


def main():
    log("start")
    schedule = load_json_from_url(SCHEDULE_URL)
    state = load_state()
    tz_name = schedule.get("timezone") or "Europe/Moscow"
    try:
        tz = ZoneInfo(tz_name)
    except Exception:
        tz = ZoneInfo("Europe/Moscow")
        tz_name = "Europe/Moscow"
    state["timezone"] = tz_name
    now_local = datetime.now(tz)
    log(f"now {now_local.isoformat()} ({tz_name})")

    site_data = download_site_data()
    original = json.dumps(site_data, sort_keys=True, ensure_ascii=False)

    handle_quotes(schedule, state, now_local, site_data)
    handle_announcements(schedule, state, now_local, site_data)
    handle_weekly(schedule, state, now_local, site_data)

    current = json.dumps(site_data, sort_keys=True, ensure_ascii=False)
    if current != original:
        upload_site_data(site_data)

    save_state(state)
    log("done")


if __name__ == "__main__":
    main()