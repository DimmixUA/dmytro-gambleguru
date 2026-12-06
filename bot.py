"""GambleGuru Telegram bot.

Google Sheet -> next operator -> Claude writes the post -> Python checks it -> image card
-> draft to the admin with Approve / Reject / Edit -> approved posts go out at the set time.

Run:  python3 bot.py
"""
import asyncio
import datetime as dt
import html
import json
import logging
import os
import re
import uuid
from zoneinfo import ZoneInfo

from telegram import InlineKeyboardButton, InlineKeyboardMarkup, KeyboardButton, ReplyKeyboardMarkup, Update
from telegram.constants import ParseMode
from telegram.error import BadRequest
from telegram.ext import (Application, CallbackQueryHandler, ChatMemberHandler, CommandHandler,
                          ContextTypes, MessageHandler, filters)

import card
import card_template
import data
import writer

HERE = os.path.dirname(os.path.abspath(__file__))
STATE_FILE = os.path.join(HERE, "state.json")
OUT = os.path.join(HERE, "out")
os.makedirs(OUT, exist_ok=True)
logging.basicConfig(format="%(asctime)s %(levelname)s %(message)s", level=logging.INFO)
logging.getLogger("httpx").setLevel(logging.WARNING)
log = logging.getLogger("gambleguru")

DAYS = ["mon", "tue", "wed", "thu", "fri", "sat", "sun"]

RG = {
    "UK": "#Ad | 18+ | Take Time To Think. Free help: National Gambling Helpline 0808 8020 133 | Self-exclude: gamstop.co.uk",
    "Ireland": "#Ad | 18+ | Gamble responsibly. Free help: gamblingcare.ie",
    "Global": "#Ad | 18+ | Gamble responsibly. Check your local laws. Free help: gamblingtherapy.org",
}
RG_SHORT = {
    "UK": "Take Time To Think · Help: 0808 8020 133",
    "Ireland": "Free help: gamblingcare.ie",
    "Global": "Free help: gamblingtherapy.org",
}
SITE = {"UK": "https://gambleguru.com/uk", "Ireland": "https://gambleguru.com/ie", "Global": "https://gambleguru.com"}


# ---------- config + state ----------

def load_cfg():
    cfg = {}
    path = os.path.join(HERE, "config.env")
    if os.path.exists(path):
        for line in open(path, encoding="utf-8"):
            line = line.strip()
            if line and not line.startswith("#") and "=" in line:
                k, v = line.split("=", 1)
                cfg[k.strip()] = v.strip()
    for k, v in os.environ.items():
        if k.startswith(("GG_",)):
            cfg[k[3:]] = v
    return cfg


CFG = load_cfg()


def load_state():
    if os.path.exists(STATE_FILE):
        return json.load(open(STATE_FILE, encoding="utf-8"))
    return {}


def save_state():
    tmp = STATE_FILE + ".tmp"
    json.dump(S, open(tmp, "w", encoding="utf-8"), ensure_ascii=False, indent=2)
    os.replace(tmp, STATE_FILE)


S = load_state()
S.setdefault("settings", {
    "market": CFG.get("MARKET", "UK"),
    "tz": CFG.get("TZ", "Europe/London"),
    "post_time": CFG.get("POST_TIME", "18:00"),
    "draft_time": CFG.get("DRAFT_TIME", "10:00"),
    "weekly_day": CFG.get("WEEKLY_DAY", "mon"),
})
S.setdefault("cursor", 0)
S.setdefault("scheduled", [])
S.setdefault("posted", [])
S.setdefault("draft", None)
S.setdefault("awaiting_edit", False)
if CFG.get("ADMIN_CHAT_ID"):
    S["admin"] = int(CFG["ADMIN_CHAT_ID"])
if CFG.get("CHANNEL_ID"):
    S["channel"] = CFG["CHANNEL_ID"]


def st(key):
    return S["settings"][key]


def tz():
    return ZoneInfo(st("tz"))


def market():
    return st("market")


def rg():
    return CFG.get("RG_LINE") or RG.get(market(), RG["Global"])


def rg_short():
    return RG_SHORT.get(market(), RG_SHORT["Global"])


FORMAT_EXAMPLE = os.path.join(HERE, "post_format_example.html")


def post_format():
    p = os.path.join(HERE, "post_format.md")
    fmt = open(p, encoding="utf-8").read() if os.path.exists(p) else ""
    if os.path.exists(FORMAT_EXAMPLE):
        ex = open(FORMAT_EXAMPLE, encoding="utf-8").read()
        fmt = ("Example post from the editor in Telegram HTML. Copy its structure, emojis, line breaks and "
               "exactly where it uses <b>, <i>, <u> and links. Replace every fact with the facts given, "
               "never reuse numbers or names from the example:\n\n" + ex)
    return fmt


def rows():
    return data.load_rows(CFG.get("SHEET_URL", ""), CFG.get("DATA_FILE", os.path.join(HERE, "sample-bonuses.xlsx")))


def is_admin(update: Update):
    return update.effective_chat and S.get("admin") == update.effective_chat.id


# ---------- building drafts ----------

def allowed_numbers_for(row_or_moves, facts=None):
    blob = json.dumps(row_or_moves, ensure_ascii=False, default=str) + json.dumps(facts or {}, ensure_ascii=False)
    return writer._nums(blob) | {"18"}


def build_operator_draft(row, edit_request=None, previous=None):
    m = market()
    facts = data.facts_for(row, m)
    facts["link"] = row.get("link") or CFG.get("SITE_URL") or SITE.get(m, SITE["Global"])
    facts["rank_this_week"] = row.get("rank_this_week") or "Not stated"
    flags = data.row_flags(row, m)
    if not row.get("link"):
        flags.append(f"No link in the sheet, 'Register' links to {facts['link']}.")
    text, notes = writer.write("operator", facts, CFG, post_format(), rg(), allowed_numbers_for(row, facts),
                               edit_request, previous, fixed_template=not S.get("custom_format"))
    base = os.path.join(OUT, f"{re.sub(r'[^a-z0-9]+', '-', row['operator'].lower())}-{uuid.uuid4().hex[:6]}")
    if os.path.exists(card_template.BG):  # Boss's Figma template
        img = card_template.render(row, facts, base + ".jpg", rg_short())
    else:
        img = base + ".png"
        card.operator_card(facts, img, rg_short())
    return {"id": uuid.uuid4().hex[:8], "kind": "operator", "operator": row["operator"],
            "text": text, "image": img, "flags": flags, "notes": notes}


def build_movers_draft(edit_request=None, previous=None):
    moves, skipped = data.movers(rows(), market())
    payload = {"moves": moves, "market": market()}
    text, notes = writer.write("movers", payload, CFG, post_format(), rg(), allowed_numbers_for(moves),
                               edit_request, previous)
    img = os.path.join(OUT, f"weekly-{uuid.uuid4().hex[:6]}.png")
    card.movers_card(moves, market(), img, rg_short())
    flags = [f"{s['operator']} left out of the ranking: {s['reason']}." for s in skipped]
    flags += [f"{m['operator']} has no rank last week, shown as new entry." for m in moves if m["status"] == "new"]
    return {"id": uuid.uuid4().hex[:8], "kind": "movers", "operator": None,
            "text": text, "image": img, "flags": flags, "notes": notes}


def next_operator():
    postable, skipped = data.plan(rows(), market())
    if not postable:
        return None, skipped, False
    wrapped = S["cursor"] >= len(postable)
    if wrapped:
        S["cursor"] = 0
    row = postable[S["cursor"]]
    S["cursor"] += 1
    save_state()
    return row, skipped, wrapped


def find_row(name):
    for r in rows():
        if r.get("operator") == name:
            return r
    return None


# ---------- sending ----------

KB = InlineKeyboardMarkup([[
    InlineKeyboardButton("✅ Approve", callback_data="approve"),
    InlineKeyboardButton("❌ Reject", callback_data="reject"),
    InlineKeyboardButton("✏️ Edit", callback_data="edit"),
]])


async def send_photo_post(bot, chat_id, image, text):
    with open(image, "rb") as ph:
        try:
            return await bot.send_photo(chat_id, ph, caption=text, parse_mode=ParseMode.HTML)
        except BadRequest as e:
            log.warning("HTML caption failed (%s), sending plain", e)
    with open(image, "rb") as ph:
        return await bot.send_photo(chat_id, ph, caption=re.sub(r"<[^>]+>", "", text))


async def send_draft(bot, d, intro=None):
    S["draft"] = d
    S["awaiting_edit"] = False
    save_state()
    chat = S["admin"]
    if intro:
        await bot.send_message(chat, intro)
    await send_photo_post(bot, chat, d["image"], d["text"])
    lines = [f"<b>Draft {'weekly ranking' if d['kind'] == 'movers' else d['operator']}</b>"]
    if d["flags"]:
        lines.append("\n⚠️ <b>Check before approving:</b>")
        lines += [f"• {html.escape(f)}" for f in d["flags"]]
    else:
        lines.append("\n✅ No data issues found.")
    lines.append("\n<i>" + html.escape(" ".join(d["notes"])) + "</i>")
    lines.append(f"\nApprove = goes to the channel at {st('post_time')} ({st('tz')}).")
    await bot.send_message(chat, "\n".join(lines), parse_mode=ParseMode.HTML, reply_markup=KB)


async def make_next_draft(bot, intro=None):
    loop = asyncio.get_running_loop()
    row, skipped, wrapped = await loop.run_in_executor(None, next_operator)
    if row is None:
        await bot.send_message(S["admin"], "No licensed operators for this market in the sheet.")
        return
    pre = []
    if wrapped:
        pre.append("All operators in the sheet are covered, starting the list again.")
    if S["cursor"] == 1 and skipped:
        pre.append("Skipped, not posting:\n" + "\n".join(f"• {s['operator']}: {s['reason']}" for s in skipped))
    if intro:
        pre.insert(0, intro)
    await bot.send_message(S["admin"], "✍️ Writing the next post...")
    d = await loop.run_in_executor(None, build_operator_draft, row)
    await send_draft(bot, d, "\n\n".join(pre) or None)


async def make_movers_draft(bot):
    loop = asyncio.get_running_loop()
    await bot.send_message(S["admin"], "✍️ Writing the weekly ranking post...")
    d = await loop.run_in_executor(None, build_movers_draft)
    await send_draft(bot, d)


# ---------- scheduling ----------

def next_post_time():
    h, m = map(int, st("post_time").split(":"))
    now = dt.datetime.now(tz())
    t = now.replace(hour=h, minute=m, second=0, microsecond=0)
    taken = {x["post_at"] for x in S["scheduled"]}
    while t <= now or t.isoformat() in taken:
        t += dt.timedelta(days=1)
    return t


def queue_job(app, item):
    when = dt.datetime.fromisoformat(item["post_at"])
    app.job_queue.run_once(publish_job, when, data=item["id"], name=f"post-{item['id']}")


async def publish_job(ctx: ContextTypes.DEFAULT_TYPE):
    item = next((x for x in S["scheduled"] if x["id"] == ctx.job.data), None)
    if not item:
        return
    if not S.get("channel"):
        await ctx.bot.send_message(S["admin"], "Can't publish: no channel yet. Post anything in the channel or set CHANNEL_ID.")
        return
    await send_photo_post(ctx.bot, S["channel"], item["image"], item["text"])
    S["scheduled"].remove(item)
    S["posted"].append({**item, "posted_at": dt.datetime.now(tz()).isoformat()})
    save_state()
    await ctx.bot.send_message(S["admin"], f"📣 Published: {item['label']}")


async def daily_job(ctx: ContextTypes.DEFAULT_TYPE):
    if not S.get("admin"):
        return
    if S.get("draft"):
        await ctx.bot.send_message(S["admin"], "Reminder: yesterday's draft is still waiting for Approve / Reject / Edit.")
        return
    if DAYS[dt.datetime.now(tz()).weekday()] == st("weekly_day"):
        await make_movers_draft(ctx.bot)
    else:
        await make_next_draft(ctx.bot)


def schedule_daily(app):
    for j in app.job_queue.get_jobs_by_name("daily"):
        j.schedule_removal()
    h, m = map(int, st("draft_time").split(":"))
    app.job_queue.run_daily(daily_job, dt.time(h, m, tzinfo=tz()), name="daily")


# ---------- handlers ----------

HELP = """GambleGuru bot

Every day at the draft time I take the next operator from the sheet, write a post with Claude, make the card and send it here. On the weekly day you get the "who climbed, who dropped" post instead.

✅ Approve: goes to the channel at the post time
❌ Reject: I write the next operator
✏️ Edit: tell me what to change, Claude rewrites it

Commands
/next or /daily (Daily button): next operator draft now
/weekly (Weekly button): weekly ranking draft now
/queue: approved posts waiting to go out
/skipped: operators I won't post and why
/format: send a post that becomes the template (/format reset: back to the built-in one)
/settings: current settings
/posttime HH:MM: when approved posts go out
/drafttime HH:MM: when the daily draft comes
/weeklyday mon..sun: day for the ranking post
/market UK|Ireland|Global"""


MENU = ReplyKeyboardMarkup([[KeyboardButton("Daily"), KeyboardButton("Weekly")]],
                           resize_keyboard=True, is_persistent=True)


async def cmd_start(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    if not S.get("admin"):
        S["admin"] = update.effective_chat.id
        save_state()
    if not is_admin(update):
        await update.message.reply_text("This bot is private.")
        return
    ch = S.get("channel")
    await update.message.reply_text(HELP + f"\n\nChannel: {ch or 'not set yet, post anything in the channel'}\nWriter: {writer.backend(CFG)}",
                                    reply_markup=MENU)


async def cmd_next(update: Update, ctx):
    if is_admin(update):
        await make_next_draft(ctx.bot)


async def cmd_weekly(update: Update, ctx):
    if is_admin(update):
        await make_movers_draft(ctx.bot)


async def cmd_queue(update: Update, ctx):
    if not is_admin(update):
        return
    if not S["scheduled"]:
        await update.message.reply_text("Queue is empty.")
        return
    lines = [f"• {dt.datetime.fromisoformat(x['post_at']).strftime('%a %d %b %H:%M')}: {x['label']}" for x in S["scheduled"]]
    await update.message.reply_text("Scheduled:\n" + "\n".join(lines))


async def cmd_skipped(update: Update, ctx):
    if not is_admin(update):
        return
    _, skipped = data.plan(rows(), market())
    flags = []
    for r in data.plan(rows(), market())[0]:
        for f in data.row_flags(r, market()):
            flags.append(f"• {r['operator']}: {f}")
    msg = "Not posting:\n" + ("\n".join(f"• {s['operator']}: {s['reason']}" for s in skipped) or "nothing")
    msg += "\n\nFlags on postable operators:\n" + ("\n".join(flags) or "none")
    await update.message.reply_text(msg)


async def cmd_format(update: Update, ctx):
    if not is_admin(update):
        return
    if ctx.args and ctx.args[0].lower() == "reset":
        S["custom_format"] = False
        S["awaiting_format"] = False
        save_state()
        await update.message.reply_text("✅ Back to the built-in post template.")
        return
    S["awaiting_format"] = True
    save_state()
    await update.message.reply_text("Send me one post exactly as it should look (bold, italic, links, emojis). "
                                    "I'll use it as the template for every operator post.")


async def cmd_settings(update: Update, ctx):
    if is_admin(update):
        s = S["settings"]
        await update.message.reply_text(
            f"Market: {s['market']}\nTime zone: {s['tz']}\nDraft time: {s['draft_time']}\n"
            f"Post time: {s['post_time']}\nWeekly ranking day: {s['weekly_day']}\n"
            f"Writer: {writer.backend(CFG)}\nChannel: {S.get('channel')}")


def _time_arg(ctx):
    a = (ctx.args or [""])[0]
    return a if re.fullmatch(r"([01]?\d|2[0-3]):[0-5]\d", a) else None


async def cmd_posttime(update: Update, ctx):
    if not is_admin(update):
        return
    t = _time_arg(ctx)
    if not t:
        await update.message.reply_text("Use /posttime 18:00")
        return
    S["settings"]["post_time"] = t
    save_state()
    await update.message.reply_text(f"Approved posts now go out at {t} ({st('tz')}).")


async def cmd_drafttime(update: Update, ctx):
    if not is_admin(update):
        return
    t = _time_arg(ctx)
    if not t:
        await update.message.reply_text("Use /drafttime 10:00")
        return
    S["settings"]["draft_time"] = t
    save_state()
    schedule_daily(ctx.application)
    await update.message.reply_text(f"Daily draft now comes at {t} ({st('tz')}).")


async def cmd_weeklyday(update: Update, ctx):
    if not is_admin(update):
        return
    d = (ctx.args or [""])[0].lower()[:3]
    if d not in DAYS:
        await update.message.reply_text("Use /weeklyday mon")
        return
    S["settings"]["weekly_day"] = d
    save_state()
    await update.message.reply_text(f"Weekly ranking post comes on {d}.")


async def cmd_market(update: Update, ctx):
    if not is_admin(update):
        return
    m = (ctx.args or [""])[0]
    if m not in ("UK", "Ireland", "Global"):
        await update.message.reply_text("Use /market UK, /market Ireland or /market Global")
        return
    S["settings"]["market"] = m
    S["cursor"] = 0
    save_state()
    await update.message.reply_text(f"Market set to {m}. Starting the list from the top.")


async def on_button(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    q = update.callback_query
    if S.get("admin") != q.message.chat.id:
        await q.answer("Not allowed")
        return
    d = S.get("draft")
    if not d:
        await q.answer("This draft is already handled.")
        await q.edit_message_reply_markup(None)
        return
    await q.answer()
    await q.edit_message_reply_markup(None)
    label = "Weekly ranking" if d["kind"] == "movers" else d["operator"]

    if q.data == "approve":
        when = next_post_time()
        item = {"id": d["id"], "post_at": when.isoformat(), "text": d["text"], "image": d["image"],
                "kind": d["kind"], "label": label}
        S["scheduled"].append(item)
        S["draft"] = None
        save_state()
        queue_job(ctx.application, item)
        await ctx.bot.send_message(S["admin"], f"✅ Approved. {label} goes to the channel on {when.strftime('%a %d %b at %H:%M')} ({st('tz')}).")
    elif q.data == "reject":
        S["draft"] = None
        save_state()
        await ctx.bot.send_message(S["admin"], f"❌ Rejected {label}.")
        if d["kind"] == "operator":
            await make_next_draft(ctx.bot)
    elif q.data == "edit":
        S["awaiting_edit"] = True
        save_state()
        await ctx.bot.send_message(S["admin"], "✏️ What should I change? Write it in one message.")


async def on_text(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    if not is_admin(update):
        return
    btn = (update.message.text or "").strip().lower()
    if btn in ("daily", "weekly"):  # chat menu buttons
        S["awaiting_edit"] = False
        S["awaiting_format"] = False
        save_state()
        await update.message.reply_text("⏳ Building the daily post..." if btn == "daily" else "⏳ Building the weekly post...",
                                        reply_markup=MENU)
        await (make_next_draft(ctx.bot) if btn == "daily" else make_movers_draft(ctx.bot))
        return
    if S.get("awaiting_format"):
        S["awaiting_format"] = False
        S["custom_format"] = True
        save_state()
        html_text = update.message.text_html
        open(FORMAT_EXAMPLE, "w", encoding="utf-8").write(html_text)
        log.info("FORMAT_SAVED:\n%s", html_text)
        await update.message.reply_text("✅ Template saved. Claude now writes drafts after it. Send /next to test, "
                                        "/format reset to go back.\n\nSaved as:\n" + html_text)
        return
    d = S.get("draft")
    if not (S.get("awaiting_edit") and d):
        # Keep a copy of what the admin sent, with its formatting, as Telegram HTML.
        inbox = os.path.join(OUT, "inbox")
        os.makedirs(inbox, exist_ok=True)
        stamp = dt.datetime.now().strftime("%Y%m%dT%H%M%S")
        with open(os.path.join(inbox, f"{stamp}.html"), "w", encoding="utf-8") as f:
            f.write(update.message.text_html)
        await update.message.reply_text("Saved. Use /next for a new draft, or /start for help.")
        return
    req = update.message.text
    await update.message.reply_text("✍️ Rewriting...")
    loop = asyncio.get_running_loop()
    if d["kind"] == "operator":
        row = find_row(d["operator"])
        new = await loop.run_in_executor(None, build_operator_draft, row, req, d["text"])
    else:
        new = await loop.run_in_executor(None, build_movers_draft, req, d["text"])
    await send_draft(ctx.bot, new, "Edited version:")


async def on_channel(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    """Learn the channel id when the bot is added as admin or sees a channel post."""
    chat = update.effective_chat
    if chat and chat.type == "channel" and S.get("channel") != chat.id and not CFG.get("CHANNEL_ID"):
        S["channel"] = chat.id
        save_state()
        log.info("Channel set: %s (%s)", chat.title, chat.id)
        if S.get("admin"):
            await ctx.bot.send_message(S["admin"], f"📡 Channel connected: {chat.title}")


async def post_init(app: Application):
    schedule_daily(app)
    now = dt.datetime.now(tz())
    for item in list(S["scheduled"]):
        if dt.datetime.fromisoformat(item["post_at"]) < now:
            item["post_at"] = (now + dt.timedelta(seconds=10)).isoformat()  # missed while offline: post now
        queue_job(app, item)
    save_state()
    try:
        await app.bot.set_my_commands([("daily", "Generate daily post"), ("weekly", "Generate weekly ranking")])
    except Exception as e:  # noqa
        log.warning("Could not set commands: %s", e)
    if S.get("admin"):
        try:
            await app.bot.send_message(S["admin"], "Menu: Daily | Weekly", reply_markup=MENU)
        except Exception as e:  # noqa
            log.warning("Could not send menu: %s", e)
    log.info("Bot up. Market %s, writer %s, channel %s", market(), writer.backend(CFG), S.get("channel"))


def main():
    token = CFG.get("BOT_TOKEN") or os.environ.get("BOT_TOKEN")
    if not token:
        raise SystemExit("Set BOT_TOKEN in config.env")
    app = Application.builder().token(token).post_init(post_init).build()
    app.add_handler(CommandHandler("start", cmd_start))
    app.add_handler(CommandHandler("help", cmd_start))
    app.add_handler(CommandHandler("next", cmd_next))
    app.add_handler(CommandHandler("daily", cmd_next))
    app.add_handler(CommandHandler("weekly", cmd_weekly))
    app.add_handler(CommandHandler("queue", cmd_queue))
    app.add_handler(CommandHandler("skipped", cmd_skipped))
    app.add_handler(CommandHandler("settings", cmd_settings))
    app.add_handler(CommandHandler("format", cmd_format))
    app.add_handler(CommandHandler("posttime", cmd_posttime))
    app.add_handler(CommandHandler("drafttime", cmd_drafttime))
    app.add_handler(CommandHandler("weeklyday", cmd_weeklyday))
    app.add_handler(CommandHandler("market", cmd_market))
    app.add_handler(CallbackQueryHandler(on_button))
    app.add_handler(ChatMemberHandler(on_channel, ChatMemberHandler.MY_CHAT_MEMBER))
    app.add_handler(MessageHandler(filters.ChatType.CHANNEL, on_channel))
    app.add_handler(MessageHandler(filters.TEXT & ~filters.COMMAND & filters.ChatType.PRIVATE, on_text))
    app.run_polling(allowed_updates=Update.ALL_TYPES)


if __name__ == "__main__":
    main()
