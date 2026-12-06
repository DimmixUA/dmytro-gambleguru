# GambleGuru Telegram draft bot

Growth Marketing Lead test task, Part 1. Market: UK.

Turns the bonus sheet into Telegram posts. Nothing goes to the channel without a person pressing Approve.

## Flow

1. Reads the Google Sheet (shared as "Anyone with the link: Viewer", read as CSV export, no login).
2. Every day at DRAFT_TIME it takes the next operator for the market and builds a draft:
   - post text from a fixed template, filled only with sheet data
   - image card: the Figma template (templates/bonus_bg.jpg) with offer, free spins, wagering, min deposit and expiry written on top
3. Sends the draft to the admin, then a second message with Approve / Reject / Edit and any data flags.
   - Approve: queued and published to the channel at POST_TIME
   - Reject: the next operator draft comes right away
   - Edit: admin writes what to change, Claude rewrites the post, the number check runs again
4. On WEEKLY_DAY the draft is the ranking post: who climbed, who dropped, who is new.

## Rules it enforces

- Unlicensed operators are skipped and reported to the admin (Velvet Reels). For UK the licence must be UKGC.
- Missing data is never invented: empty cells become "Not stated".
- Every post has wagering, min deposit and expiry next to the offer, plus #Ad, 18+ and the UK safer gambling line (Take Time To Think, National Gambling Helpline 0808 8020 133, GAMSTOP).
- Flags for the admin, never posted: wagering above the UKGC 10x cap in force since 19 Jan 2026 (Copper Crown 35x), no rank last week shown as new entry (Northgate Slots), offer text not matching number columns.
- Any AI-written text is checked: every number must exist in the sheet, pressure words (hurry, guaranteed, risk-free...) are blocked, otherwise it falls back to the template.
- Responsible gambling lines per market: rg_phrases.xlsx.

## Commands

Chat menu buttons: Daily, Weekly.

/daily (/next), /weekly, /queue, /skipped, /settings, /posttime HH:MM, /drafttime HH:MM, /weeklyday mon..sun, /market UK|Ireland|Global, /format (/format reset)

## Run

```
cp config.example.env config.env   # BOT_TOKEN, SHEET_URL, CHANNEL_ID
./run.sh                           # creates .venv, installs, starts
```

Edits use the local Claude Code login (`claude -p`), or ANTHROPIC_API_KEY if set.

## Files

bot.py (Telegram, schedule, approval) · data.py (sheet loading, licence and data checks, rank moves) · writer.py (templates, Claude, number check) · card_template.py (Figma card) · card.py (fallback card)
