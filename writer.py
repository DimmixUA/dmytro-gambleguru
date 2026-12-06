"""Writes post text. Claude writes, Python checks.

Backends (WRITER setting):
- claude   : your own Claude Code login on this computer (`claude -p`), no API key
- api      : Anthropic API with ANTHROPIC_API_KEY
- template : no AI, fills the format directly (fallback and offline mode)
- auto     : claude if installed, else api if a key is set, else template

Whatever Claude writes goes through guard(): every number in the post must exist in
the sheet, 18+ and the responsible gambling line must be there, and pressure /
winnings language is blocked. If the check fails twice, the bot falls back to the
template text and tells the admin.
"""
import html
import json
import os
import re
import shutil
import subprocess
import urllib.request

BANNED = [
    "guarantee", "guaranteed", "sure win", "easy money", "win big", "risk-free", "risk free",
    "hurry", "last chance", "don't miss", "dont miss", "act now", "only today", "limited time",
    "before it's gone", "jackpot awaits", "get rich",
]

NUM_RE = re.compile(r"\d+(?:\.\d+)?")


def _nums(text):
    return set(NUM_RE.findall(str(text).replace(",", "")))


def backend(cfg):
    w = cfg.get("WRITER", "auto").lower()
    if w != "auto":
        return w
    if shutil.which(cfg.get("CLAUDE_BIN", "claude")):
        return "claude"
    if os.environ.get("ANTHROPIC_API_KEY"):
        return "api"
    return "template"


def ask_claude(prompt, cfg):
    b = backend(cfg)
    if b == "claude":
        cmd = [cfg.get("CLAUDE_BIN", "claude"), "-p", "--output-format", "text"]
        if cfg.get("CLAUDE_MODEL"):
            cmd += ["--model", cfg["CLAUDE_MODEL"]]
        r = subprocess.run(cmd, input=prompt, capture_output=True, text=True, timeout=180)
        if r.returncode != 0:
            raise RuntimeError(f"claude -p failed: {r.stderr.strip()[:300]}")
        return r.stdout.strip()
    if b == "api":
        body = json.dumps({
            "model": cfg.get("API_MODEL", "claude-sonnet-5-5"),
            "max_tokens": 800,
            "messages": [{"role": "user", "content": prompt}],
        }).encode()
        req = urllib.request.Request(
            "https://api.anthropic.com/v1/messages", data=body,
            headers={"x-api-key": os.environ["ANTHROPIC_API_KEY"],
                     "anthropic-version": "2023-06-01", "content-type": "application/json"})
        with urllib.request.urlopen(req, timeout=120) as r:
            data = json.load(r)
        return "".join(p.get("text", "") for p in data["content"]).strip()
    raise RuntimeError("no AI backend")


# ---------- prompts ----------

RULES = """Hard rules:
- Use ONLY the facts given. Never add a number, amount, percentage, date or claim that is not in the facts.
- If a fact says "Not stated", write "Not stated". Do not guess it.
- Keep wagering, min deposit and expiry right next to the offer.
- End with this line exactly: {rg}
- No promises of winnings, no pressure or urgency ("hurry", "last chance", "don't miss"), no "guaranteed", no "risk-free".
- Neutral, helpful tone. We compare offers, we don't hype them.
- Output only the post text. Telegram HTML allowed: <b>, <i>, <u>, <a href="...">. No markdown. The only hashtag allowed is #Ad.
- The only link you may use is the "link" fact. Never invent URLs.
- Expiry means days after the bonus is credited, not days left in the promotion. No countdowns.
"""


def operator_prompt(facts, fmt, rg, edit_request=None, previous=None):
    p = ("You write Telegram posts for GambleGuru, an iGaming comparison channel that checks "
         "licences and reads bonus terms.\n\nPost format to follow:\n" + fmt + "\n\n"
         + RULES.format(rg=rg) + "\nFacts (JSON):\n" + json.dumps(facts, ensure_ascii=False, indent=2))
    if edit_request:
        p += ("\n\nCurrent post:\n" + previous + "\n\nThe editor asks for this change: " + edit_request
              + "\nApply the change but keep every hard rule. If the change would break a rule, keep the rule.")
    return p


def movers_prompt(moves, market, fmt, rg, edit_request=None, previous=None):
    p = ("You write the weekly ranking post for GambleGuru's Telegram channel.\n\nPost format to follow:\n"
         + fmt + "\n\n" + RULES.format(rg=rg)
         + f"\nMarket: {market}\nRank moves (lower number = better, last=null means new entry), JSON:\n"
         + json.dumps(moves, ensure_ascii=False, indent=2))
    if edit_request:
        p += ("\n\nCurrent post:\n" + previous + "\n\nThe editor asks for this change: " + edit_request
              + "\nApply the change but keep every hard rule.")
    return p


# ---------- template (no AI) ----------

FLAGS = {"UK": "🇬🇧", "Ireland": "🇮🇪"}


def _esc(v):
    return html.escape(str(v), quote=False)


def _wager_step(w):
    t = str(w or "").strip()
    if not t or t == "Not stated":
        return "Wagering: Not stated"
    if t.lower() in ("none", "no", "0", "0x", "no wagering"):
        return "No wagering, winnings are yours to withdraw"
    m = re.fullmatch(r"(\d+(?:\.\d+)?)\s*x\s*(.*)", t, re.I)
    if m:
        return f"Wager the {_esc(m.group(2) or 'bonus')} {m.group(1)}x before you can withdraw"
    return f"Wagering: {_esc(t)}"


def template_operator(f, rg):
    """Editor's operator post. Bold: headline, rank, 'Here's how', step numbers. Facts from the sheet only."""
    name = _esc(f["operator"])
    flag = FLAGS.get(f.get("market"), "🌍")
    lines = [f"{flag} <b>{_esc(f['offer'])} at {name}</b>", ""]
    rank, last = f.get("rank"), f.get("rank_last_week")
    if rank and last:
        lines.append(f"{name} ranks <b>#{rank}</b> on our leaderboard this week.")
    elif rank:
        lines.append(f"{name} is new on our leaderboard this week at <b>#{rank}</b>.")
    else:
        lines.append(f"{name} is new on our leaderboard this week.")
    link = f.get("link")
    reg = f'Register on <a href="{html.escape(str(link))}">{name}</a>' if link else f"Register on {name}"
    dep = f.get("min_deposit") or "Not stated"
    if dep == "No deposit needed":
        dep_step = "Claim your bonus, no deposit needed"
    elif dep == "Not stated":
        dep_step = "Deposit and claim your bonus (min deposit: Not stated)"
    else:
        dep_step = f"Deposit {_esc(dep)}+ and claim your bonus"
    lines += ["", "<b>Here's how to grab the bonus:</b>", "",
              f"<b>1)</b> {reg}", f"<b>2)</b> {dep_step}", f"<b>3)</b> {_wager_step(f.get('wagering'))}", ""]
    if f.get("expiry_days"):
        lines.append(f"📅 You have {f['expiry_days']} days to use the bonus after you claim it")
    else:
        lines.append("📅 Bonus expiry: Not stated")
    lines += ["", rg]
    return "\n".join(lines)


def template_movers(moves, market, rg):
    lines = [f"<b>{market} ranking: who moved this week</b>", ""]
    for m in moves:
        if m["status"] == "new":
            lines.append(f"🆕 {m['operator']}: new entry at #{m['now']}")
        elif m["status"] == "up":
            lines.append(f"🔼 {m['operator']}: #{m['last']} → #{m['now']}")
        elif m["status"] == "down":
            lines.append(f"🔽 {m['operator']}: #{m['last']} → #{m['now']}")
        else:
            lines.append(f"⏺ {m['operator']}: stays #{m['now']}")
    lines += ["", "Only licensed operators are ranked.", "", rg]
    return "\n".join(lines)


# ---------- guard ----------

def guard(text, allowed_numbers, rg):
    problems = []
    extra = sorted(_nums(text) - allowed_numbers - _nums(rg))
    if extra:
        problems.append("numbers not in the sheet: " + ", ".join(extra))
    if "18+" not in text:
        problems.append("missing 18+")
    if rg not in text:
        problems.append("missing responsible gambling line")
    low = text.lower()
    hits = [b for b in BANNED if b in low]
    if hits:
        problems.append("pressure/winnings words: " + ", ".join(hits))
    if len(text) > 1000:
        problems.append("too long for a photo caption")
    return problems


def write(kind, payload, cfg, fmt, rg, allowed_numbers, edit_request=None, previous=None, fixed_template=True):
    """Returns (text, notes). notes go to the admin, never to the channel."""
    notes = []
    tpl = (template_operator(payload, rg) if kind == "operator"
           else template_movers(payload["moves"], payload["market"], rg))
    if kind == "operator" and not edit_request and fixed_template:
        return tpl, notes + ["Built from the post template with sheet data."]
    if backend(cfg) == "template":
        if edit_request:
            notes.append("No AI backend here, edit request can't be applied. Showing template text.")
        return tpl, notes + ["Written by template (no AI)."]
    prompt = (operator_prompt(payload, fmt, rg, edit_request, previous) if kind == "operator"
              else movers_prompt(payload["moves"], payload["market"], fmt, rg, edit_request, previous))
    for attempt in range(2):
        try:
            text = ask_claude(prompt, cfg)
        except Exception as e:  # noqa
            notes.append(f"Claude error: {e}")
            break
        problems = guard(text, allowed_numbers, rg)
        if not problems:
            return text, notes + [f"Written by Claude ({backend(cfg)}), passed checks."]
        notes.append(f"Attempt {attempt + 1} blocked: " + "; ".join(problems))
        prompt += "\n\nYour last draft broke these rules: " + "; ".join(problems) + ". Fix them."
    return tpl, notes + ["Fell back to template text."]
