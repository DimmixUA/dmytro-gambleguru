"""Load the bonus sheet, clean it, check it, and build facts for posts.

Rules this file enforces (from the brief):
- missing data is never invented: empty cells become "Not stated"
- unlicensed operators are skipped and reported to the admin
- anything odd in a row becomes a flag the admin sees before approving
"""
import csv
import io
import re
import urllib.request

COLUMNS = ["operator", "market", "licence", "offer", "bonus_amount", "free_spins",
           "wagering", "min_deposit", "expiry_days", "rank_last_week", "rank_this_week", "link"]

NOT_STATED = "Not stated"

# Which regulator a market needs. Ireland and Global accept any real licence.
MARKET_REGULATOR = {"UK": "UKGC"}
CURRENCY = {"UK": "£", "Ireland": "€"}
# UKGC: wagering on bonuses capped at 10x from 19 January 2026.
UK_WAGERING_CAP = 10


# ---------- loading ----------

def sheet_csv_url(url: str) -> str:
    """Turn any Google Sheets link into its CSV export link."""
    m = re.search(r"/spreadsheets/d/([a-zA-Z0-9_-]+)", url)
    if not m:
        return url
    gid = re.search(r"[#&?]gid=(\d+)", url)
    return (f"https://docs.google.com/spreadsheets/d/{m.group(1)}/export?format=csv"
            + (f"&gid={gid.group(1)}" if gid else ""))


def _rows_from_table(table):
    """Find the header row (the one with 'operator') and return dict rows."""
    table = [list(r) for r in table]
    for i, row in enumerate(table):
        cells = [str(c).strip().lower() if c is not None else "" for c in row]
        if "operator" in cells:
            header = cells
            out = []
            for r in table[i + 1:]:
                d = {h: (r[j] if j < len(r) else None) for j, h in enumerate(header) if h}
                if any(v not in (None, "") for v in d.values()):
                    out.append(d)
            return out
    raise ValueError("No header row with an 'operator' column found")


def load_rows(sheet_url: str = "", data_file: str = ""):
    if sheet_url:
        req = urllib.request.Request(sheet_csv_url(sheet_url), headers={"User-Agent": "gambleguru-bot"})
        with urllib.request.urlopen(req, timeout=30) as r:
            text = r.read().decode("utf-8-sig")
        return [clean_row(d) for d in _rows_from_table(csv.reader(io.StringIO(text)))]
    if data_file.lower().endswith((".xlsx", ".xlsm")):
        import openpyxl
        ws = openpyxl.load_workbook(data_file, data_only=True).worksheets[0]
        return [clean_row(d) for d in _rows_from_table(ws.iter_rows(values_only=True))]
    with open(data_file, encoding="utf-8-sig") as f:
        return [clean_row(d) for d in _rows_from_table(csv.reader(f))]


# ---------- cleaning ----------

def _blank(v):
    return v is None or (isinstance(v, str) and v.strip() == "")


def _num(v):
    """Return int/float if the cell is a number (also '£10,00', '$1,000', '30'), else None."""
    if _blank(v):
        return None
    if isinstance(v, (int, float)):
        return int(v) if float(v).is_integer() else v
    s = str(v).strip()
    s = re.sub(r"^[£€$]\s*|\s*[£€$]$", "", s).replace(" ", "")
    if re.fullmatch(r"\d+,\d{1,2}", s):          # decimal comma: 10,00
        s = s.replace(",", ".")
    elif re.fullmatch(r"\d{1,3}(,\d{3})+(\.\d+)?", s):  # thousands: 1,000
        s = s.replace(",", "")
    elif re.fullmatch(r"\d{1,3}(\.\d{3})+,\d+", s):   # 1.000,00
        s = s.replace(".", "").replace(",", ".")
    try:
        f = float(s)
        return int(f) if f.is_integer() else f
    except ValueError:
        return None


def _symbol(v):
    m = re.search(r"[£€$]", str(v or ""))
    return m.group(0) if m else ""


def clean_row(d):
    row = {c: d.get(c) for c in COLUMNS}
    for k, v in row.items():
        if isinstance(v, str):
            v = v.strip()
        row[k] = None if _blank(v) else v
    return row


# ---------- checks ----------

def licences(row):
    lic = row.get("licence")
    if lic is None or str(lic).strip().lower() in ("none", "no", "n/a", "-"):
        return []
    return [x.strip() for x in re.split(r"[;,/]", str(lic)) if x.strip()]


def is_licensed_for(row, market):
    lics = licences(row)
    if not lics:
        return False, "no licence"
    need = MARKET_REGULATOR.get(market)
    if need and need not in [l.upper() for l in lics]:
        return False, f"no {need} licence for the {market} market"
    return True, ""


def wagering_multiplier(text):
    if _blank(text):
        return None
    m = re.search(r"(\d+(?:\.\d+)?)\s*x", str(text).lower())
    return float(m.group(1)) if m else None


def row_flags(row, market):
    """Things a human should look at before approving. Never shown in the channel."""
    flags = []
    w = row.get("wagering")
    if w is None:
        flags.append("Wagering is empty in the sheet, post says 'Not stated'.")
    elif str(w).strip().lower() == "none":
        flags.append("Wagering says 'none'. Could mean no wagering or no data, check the operator page.")
    mult = wagering_multiplier(w)
    if market == "UK" and mult and mult > UK_WAGERING_CAP:
        flags.append(f"Wagering {w} is above the UKGC {UK_WAGERING_CAP}x cap (in force since 19 Jan 2026). "
                     "Offer may be outdated or wrong, check before posting.")
    if row.get("min_deposit") is None:
        flags.append("Min deposit is empty, post says 'Not stated'.")
    if row.get("expiry_days") is None:
        flags.append("Expiry is empty, post says 'Not stated'.")
    # offer text vs number columns
    offer = str(row.get("offer") or "")
    offer_nums = set(re.findall(r"\d[\d,]*(?:\.\d+)?", offer.replace(",", "")))
    fs = _num(row.get("free_spins"))
    if fs and str(fs) not in offer_nums:
        flags.append(f"free_spins column says {fs} but the offer text doesn't mention it.")
    if row.get("free_spins") is None and "free spin" in offer.lower():
        flags.append("Offer mentions free spins but the free_spins column is empty.")
    ba = _num(row.get("bonus_amount"))
    if ba and str(ba) not in offer_nums:
        flags.append(f"bonus_amount column says {ba} but the offer text doesn't match.")
    if row.get("rank_last_week") is None:
        flags.append("No rank last week, treated as a new entry.")
    if row.get("market") and row.get("market") != market:
        flags.append(f"Row market is {row.get('market')}, not {market}.")
    return flags


# ---------- formatting facts ----------

def money(v, market):
    if v is None:
        return NOT_STATED
    n = _num(v)
    if n is None:
        return str(v)  # already has its own unit, e.g. "$20" or "0.0005 BTC"
    if n == 0:
        return "No deposit needed"
    return f"{_symbol(v) or CURRENCY.get(market, '')}{n}"


def facts_for(row, market):
    """Exact strings the post is allowed to use. Nothing outside this dict goes in."""
    lics = licences(row)
    exp = _num(row.get("expiry_days"))
    return {
        "operator": row["operator"],
        "market": market,
        "licence": ", ".join(lics) if lics else NOT_STATED,
        "offer": row.get("offer") or NOT_STATED,
        "wagering": row.get("wagering") or NOT_STATED,
        "min_deposit": money(row.get("min_deposit"), market),
        "expiry": (f"{exp} days" if exp is not None else (str(row["expiry_days"]) if row.get("expiry_days") else NOT_STATED)),
        "expiry_days": exp,
        "bonus_amount": money(row.get("bonus_amount"), market) if row.get("bonus_amount") is not None else None,
        "free_spins": _num(row.get("free_spins")),
        "rank": _num(row.get("rank_this_week")),
        "rank_last_week": _num(row.get("rank_last_week")),
        "link": row.get("link"),
    }


# ---------- planning ----------

def plan(rows, market):
    """Split rows into postable operators and skipped ones (with reason)."""
    postable, skipped = [], []
    for r in rows:
        if market != "ALL" and (r.get("market") or "") != market:
            continue
        ok, why = is_licensed_for(r, market)
        if not ok:
            skipped.append({"operator": r.get("operator"), "reason": why})
            continue
        if not r.get("offer"):
            skipped.append({"operator": r.get("operator"), "reason": "no offer in the sheet"})
            continue
        postable.append(r)
    return postable, skipped


def movers(rows, market):
    """Rank changes for the weekly post. Lower rank number = better."""
    postable, skipped = plan(rows, market)
    out = []
    for r in postable:
        last, now = _num(r.get("rank_last_week")), _num(r.get("rank_this_week"))
        if now is None:
            continue
        if last is None:
            out.append({"operator": r["operator"], "last": None, "now": now, "change": None, "status": "new"})
        else:
            ch = last - now
            out.append({"operator": r["operator"], "last": last, "now": now, "change": ch,
                        "status": "up" if ch > 0 else "down" if ch < 0 else "same"})
    out.sort(key=lambda x: x["now"])
    return out, skipped
