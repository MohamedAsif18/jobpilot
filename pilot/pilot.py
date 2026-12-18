"""JobPilot approval pilot. Standard library only; no real submission adapter."""
import argparse
import json
import os
import re
import secrets
import sqlite3
import time
from contextlib import closing
from pathlib import Path
from urllib.parse import quote, urlencode, urlsplit
from urllib.request import Request, urlopen

DEMO_JOB = {
    "id": 100, "title": "Oracle Database Administrator",
    "location": {"name": "Bengaluru Hybrid"},
    "content": "Maintain Oracle RAC, RMAN backups, and Data Guard. GoldenGate preferred.",
    "absolute_url": "https://example.com/jobs/100",
}

def norm(text):
    return " ".join(str(text or "").casefold().split())

def has(text, word):
    return bool(re.search(r"(?<![\w/-])" + re.escape(norm(word)) + r"(?![\w/-])", norm(text)))

def match(job, company, cfg, demo=False):
    title = str(job.get("title") or "")
    location = str((job.get("location") or {}).get("name") or "")
    link = str(job.get("absolute_url") or "")
    parsed = urlsplit(link)
    if parsed.scheme != "https" or not parsed.hostname or parsed.username or parsed.password:
        return None
    if not any(has(title, s) for s in cfg["titles"]):
        return None
    if cfg.get("locations") and not any(has(location, s) for s in cfg["locations"]):
        return None
    content = re.sub(r"<[^>]+>", " ", str(job.get("content") or ""))
    from html import unescape
    content = re.sub(r"<[^>]+>", " ", unescape(content))
    skills = [s for s in cfg["skills"] if has(content, s)]
    if not skills:
        return None
    gaps = [s for s in cfg.get("watch_skills", []) if has(content, s) and not any(norm(s) == norm(x) for x in cfg["skills"])]
    return {"key": ("demo:" if demo else "greenhouse:") + company["board"] + ":" + str(job["id"]),
            "title": title, "company": company["name"], "location": location,
            "url": link, "matches": skills, "gaps": gaps, "demo": demo}

def get_json(url, data=None):
    body = None if data is None else json.dumps(data).encode()
    req = Request(url, data=body, headers={"Content-Type": "application/json", "User-Agent": "JobPilotPilot/1.0"})
    with urlopen(req, timeout=35) as response:
        return json.load(response)

def board_jobs(board):
    if not re.fullmatch(r"[A-Za-z0-9_-]{1,120}", board):
        raise ValueError("Invalid Greenhouse board name")
    url = "https://boards-api.greenhouse.io/v1/boards/" + quote(board) + "/jobs?" + urlencode({"content": "true"})
    return get_json(url)["jobs"]

class Telegram:
    def __init__(self, token):
        if not re.fullmatch(r"[0-9]+:[A-Za-z0-9_-]+", token):
            raise ValueError("Invalid bot token")
        self.base = "https://api.telegram.org/bot" + token + "/"

    def call(self, method, **args):
        # Do not print exception bodies, requests or token-bearing URLs.
        result = get_json(self.base + method, args)
        if not result.get("ok"):
            raise RuntimeError("Telegram request failed")
        return result["result"]

def open_state(path):
    db = sqlite3.connect(path)
    db.execute("""CREATE TABLE IF NOT EXISTS jobs (
        key TEXT PRIMARY KEY, token TEXT UNIQUE NOT NULL, payload TEXT NOT NULL,
        state TEXT NOT NULL, expires INTEGER NOT NULL)""")
    db.execute("CREATE TABLE IF NOT EXISTS settings (key TEXT PRIMARY KEY, value INTEGER)")
    return db

def queue(db, item, now):
    token = secrets.token_urlsafe(18)
    with db:
        added = db.execute("INSERT OR IGNORE INTO jobs VALUES(?,?,?,?,?)",
            (item["key"], token, json.dumps(item), "pending", now + 86400)).rowcount
    return token if added else None

def decide(db, token, action, now, demo=False):
    if action not in {"skip", "review", "approve"}:
        return "invalid", None
    row = db.execute("SELECT payload, state, expires FROM jobs WHERE token = ?", (token,)).fetchone()
    if not row:
        return "invalid", None
    item = json.loads(row[0])
    if item["demo"] != demo or action == "approve" and not demo:
        return "invalid", None
    if now >= row[2]:
        return "expired", item
    if row[1] != "pending":
        return "already_handled", item
    state = {"skip": "skipped", "review": "needs_you", "approve": "demo_receipt"}[action]
    with db:
        changed = db.execute("UPDATE jobs SET state=? WHERE token=? AND state='pending' AND expires>?",
                             (state, token, now)).rowcount
    return (state if changed else "already_handled"), item

def alert(item, token):
    hits = ", ".join(item["matches"])
    gaps = ", ".join(item["gaps"]) or "none flagged by this filter"
    msg = (("DEMO ONLY — no employer is contacted.\n" if item["demo"] else "") +
           f'{item["title"][:240]} · {item["company"][:120]}\n'
           f'Location: {item["location"][:200] or "not stated"}\n'
           f'Why it matched: role/location filters plus {hits[:450]}\n'
           f'Skills to check: {gaps[:450]}\n'
           'Salary and eligibility: check the original posting.\n'
           f'{item["url"][:1000]}')
    first = {"text": "Approve simulated application" if item["demo"] else "Review employer posting",
             "callback_data": ("approve:" if item["demo"] else "review:") + token}
    return msg, {"inline_keyboard": [[first, {"text": "Skip", "callback_data": "skip:" + token}]]}

def handle(db, bot, update, cfg, demo, now):
    q = update.get("callback_query")
    if not q:
        return
    chat = q.get("message", {}).get("chat", {})
    if (chat.get("type") != "private" or chat.get("id") != cfg["chat_id"] or
            q.get("from", {}).get("id") != cfg["owner_id"]):
        bot.call("answerCallbackQuery", callback_query_id=q["id"], text="Not authorized")
        return
    action, _, token = str(q.get("data") or "").partition(":")
    state, item = decide(db, token, action, now, demo)
    status = {
        "demo_receipt": "Simulated submission recorded. Nothing was sent.",
        "needs_you": "Ready for manual review. Nothing was sent.",
        "skipped": "Skipped.", "expired": "This alert expired.",
        "already_handled": "Already handled.", "invalid": "Invalid action.",
    }[state]
    bot.call("answerCallbackQuery", callback_query_id=q["id"], text=status)
    if state in {"demo_receipt", "needs_you"}:
        text = status + "\n" + (item["url"] if state == "needs_you" else item["title"])
        bot.call("sendMessage", chat_id=cfg["chat_id"], text=text,
                 link_preview_options={"is_disabled": True})

def scan(db, cfg, bot=None, demo=False):
    sources = [{"board": "fictional", "name": "Fictional Database Co."}] if demo else cfg["boards"]
    count = 0
    for company in sources:
        try:
            jobs = [DEMO_JOB] if demo else board_jobs(company["board"])
        except (OSError, ValueError, KeyError):
            print("A configured board could not be read; it will be retried.")
            continue
        for job in jobs:
            item = match(job, company, cfg, demo)
            if item is None:
                continue
            token = queue(db, item, int(time.time()))
            if token is None:
                continue
            msg, buttons = alert(item, token)
            if bot is None:
                print(msg)
            else:
                try:
                    bot.call("sendMessage", chat_id=cfg["chat_id"], text=msg, reply_markup=buttons,
                             link_preview_options={"is_disabled": True})
                except (OSError, RuntimeError, ValueError):
                    # Telegram may have received it; don't resend blindly.
                    with db:
                        db.execute("UPDATE jobs SET state='delivery_unknown' WHERE token=?", (token,))
                    print("Alert delivery uncertain; inspect Telegram before retrying.")
            count += 1
    return count

def run(args):
    token = os.environ.get("JOBPILOT_TELEGRAM_TOKEN")
    bot = Telegram(token) if token else None
    if args.identify:
        if not bot:
            raise ValueError("Missing bot token")
        for update in bot.call("getUpdates", timeout=1, allowed_updates=["message", "callback_query"]):
            message = update.get("message") or {}
            if message.get("chat", {}).get("type") == "private":
                print("chat_id:", message["chat"]["id"], "owner_id:", message["from"]["id"])
        return
    cfg = json.loads(Path(args.config).read_text(encoding="utf-8"))
    if not args.demo and (not bot or not cfg["boards"]):
        raise ValueError("Live mode needs a Telegram token and at least one configured board")
    if bot and not all(type(cfg.get(k)) is int and cfg[k] > 0 for k in ("chat_id", "owner_id")):
        raise ValueError("Configure your private chat_id and owner_id first")
    with closing(open_state(args.state)) as db:
        if args.once or not bot:
            print(f"Queued {scan(db, cfg, bot, args.demo)} new match(es).")
            return
        next_scan = 0
        offset_key = "telegram_offset"
        while True:
            now = int(time.time())
            if now >= next_scan:
                scan(db, cfg, bot, args.demo)
                next_scan = now + max(300, int(cfg.get("scan_seconds", 3600)))
            row = db.execute("SELECT value FROM settings WHERE key=?", (offset_key,)).fetchone()
            try:
                updates = bot.call("getUpdates", offset=row[0] if row else 0,
                                   timeout=20, allowed_updates=["callback_query"])
                for update in updates:
                    try:
                        handle(db, bot, update, cfg, args.demo, int(time.time()))
                    finally:
                        with db:
                            db.execute("INSERT OR REPLACE INTO settings VALUES(?,?)",
                                       (offset_key, update["update_id"] + 1))
            except (OSError, RuntimeError, ValueError):
                print("Telegram unavailable; retrying in 10 seconds.")
                time.sleep(10)

if __name__ == "__main__":
    cli = argparse.ArgumentParser()
    cli.add_argument("--config", default="config.local.json")
    cli.add_argument("--state", default="jobpilot.local.sqlite")
    cli.add_argument("--demo", action="store_true")
    cli.add_argument("--identify", action="store_true")
    cli.add_argument("--once", action="store_true")
    try:
        run(cli.parse_args())
    except (OSError, ValueError, KeyError, sqlite3.Error):
        cli.exit(2, "JobPilot could not start. Check your configuration and state path.\n")
