#!/bin/bash
# First run creates a virtual env and installs everything, then starts the bot.
cd "$(dirname "$0")"
if [ ! -d .venv ]; then
  python3 -m venv .venv && .venv/bin/pip install -q -r requirements.txt
fi
[ -f config.env ] || { cp config.example.env config.env; echo "Fill in config.env, then run ./run.sh again"; exit 1; }
exec .venv/bin/python bot.py
