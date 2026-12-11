<div align="center">

# trip-card

**A Claude skill that plans a trip with you, from "I have these days off" to the day you leave.**

Every discussion becomes a decision record, and plans, bookings, money and deadlines<br>
live on one shareable trip board, with a one-page daily sheet for the road.

[![Claude skill](https://img.shields.io/badge/Claude-skill-d97757)](#install)
[![Python](https://img.shields.io/badge/python-3-3776ab?logo=python&logoColor=white)](#requirements)
[![License](https://img.shields.io/badge/license-MIT%20%2F%20Apache--2.0-blue)](#license)

English · [简体中文](README.zh-CN.md)

[Quick start](#quick-start) · [Usage](#usage) · [What you get](#what-you-get) · [What it runs](#what-it-runs)

</div>

<br>

```text
you    /trip-card  I'm off from the 2nd to the 10th of next month. Where should I go?
agent  Your profile, for a quick check: home airport, passport and residence, hotel rules, travel style.
       Anything different this time?
you    Same as usual.
agent  4 candidates, each with suggested days, round-trip airfare from the airline site (checked today),
       two budget levels per person, season, visa and trade-offs. Recommended: B, because ...
       Decide: which destination (or ask for an atlas with photos first).
       Board updated: issue "Pick a destination", 4 options compared. <trip board link>
```

<sub>Illustrative exchange written from the skill instructions, not a recording; replies are shortened. No real demo yet.</sub>

## Contents

- [Why trip-card](#why-trip-card)
- [Quick start](#quick-start)
- [Install](#install)
- [Usage](#usage)
- [What you get](#what-you-get)
- [Your data](#your-data)
- [What it runs](#what-it-runs)
- [Contributing](#contributing)
- [License](#license)

## Why trip-card

Planning a trip somewhere you don't know with an AI chat works for a while. Then the conversation grows long, gets compressed, and details are lost: the agent forgets your hotel loyalty tier, prices from different sites don't match, a free-cancellation deadline slips by, and the people travelling with you can't follow any of it. trip-card keeps the plan outside the chat:

| Problem | What trip-card does |
| --- | --- |
| Long chats lose decisions and get answers wrong | Every turn that changes something is written back to one data file (`trip.json`) and an issue log; a new session picks up from it, one session per stage or city |
| Too many decisions at once | Planning goes window → entry requirements → route → skeleton → city by city; each round asks you for 2 to 3 decisions, each with a recommendation, its cost and what would change it |
| Prices that don't match what you see | Every price records currency, per person or per room, tax, which market, when it was checked and how reliable it is (official, platform, listing). Platform prices older than 48 hours are marked for re-check; unknown ones stay "to check" instead of a guessed number |
| Missed cancellation and booking deadlines | Every bookable item is booked, or planned to book on site with a backup. Deadlines carry time and time zone, and the nearest one interrupts whatever you are planning |
| Travel companions can't follow along | One board link shows progress, money, deadlines and every decision with the options compared. Comments left on it are read back into the matching issue; only you change conclusions |

Boundary: trip-card never pays, never types ID numbers, card details or passwords, and cancels or changes a booking only when you ask in that message. It does not support trips that cross the 180° meridian (the maps break), and it does not run in Codex.

## Quick start

```bash
git clone https://github.com/xiatiandeairen/trip-card.git
ln -s "$PWD/trip-card/skill" ~/.claude/skills/trip-card
```

Then type `/trip-card` in a Claude session and say where you want to go, or just which days you have off. On first use it asks for your travel profile (home airport, passport, hotel rules, style) and saves it, so later trips only ask what differs.

The skill instructions and the generated pages are written in Chinese.

## Install

### Requirements

- Claude with the Artifact tool: the board and atlas are published as claude.ai links. This is why Codex is not supported.
- Python 3 for the scripts in `skill/scripts/`.
- [Pillow](https://pypi.org/project/pillow/): redacting booking screenshots, trimming daily sheets, photo contact sheets.
- Google Chrome installed at the default macOS location: rendering daily sheets and social images to PNG.
- Optional: `agent-reach` for reading reviews on Xiaohongshu, Bilibili, Reddit and YouTube; without it the skill falls back to web search.

### Link the skill

The skill is the `skill/` directory. Link it into your skills folder as shown in [Quick start](#quick-start); it is invoked by name only, never started on its own.

## Usage

What you say, and what happens:

| You say | What happens |
| --- | --- |
| "I have these days off, where should I go?" | 3 to 4 candidates with days, real airfare, budget, season, visa and trade-offs |
| "I don't know these places, show me what they look like" | A separate atlas link: 2 to 5 recommended sights per candidate, each with a photo of the sight itself (author and license shown) and a video that plays |
| "Continue" (new session) | Picks up the current trip: progress, nearest deadlines with time zones, where you left off, what to decide next |
| "I'm lost, walk me through the trip" | First line says how many things are left for you to decide, then a day-by-day summary pointing at the board |
| "Why doesn't your price match what I see?" | Checks currency, per person or room, tax, market and check time item by item; re-checks and keeps the old price in the history |
| "Book the bus on the 30th for me" | In your browser: fills every field it can, then lists the steps only you can do (terms, captcha, ID, payment) and where they are; after you say "done", checks the order page and records it |
| "Can this hotel be refunded?" | Only reads the cancellation terms. If you then say "cancel it", it first repeats the booking number, what comes back and what is lost |
| "Check the comments" | Reads comments on the board, files each under its issue as an opinion; those that would change a conclusion are listed for you to decide |
| "Make each day a picture for the road" | Generates the daily sheets with `build.py --sheets` and sends them to you |

After each published update, the reply starts with the conclusion and says which issue changed, where the board changed and what still waits for you.

### Scripts

The skill runs these from `skill/scripts/`; you can run them too.

```bash
python3 skill/scripts/build.py [trip-dir] --stage DIR   # validate trip.json, compute money, deadlines and completeness, render the board
python3 skill/scripts/build.py --no-maps                # skip map downloads when only text changed
python3 skill/scripts/build.py --atlas                  # destination atlas
python3 skill/scripts/build.py --sheets [1,3]           # daily sheets: all days, or the listed days
python3 skill/scripts/build.py --social                 # one social image per city (3:4, 1080x1440)
python3 skill/scripts/note.py turn <issue> --who ... --text ...   # append a discussion turn to an issue
python3 skill/scripts/note.py opinion <issue> --who ... --text ... [--needs-user] [--thread ID]   # record a comment
python3 skill/scripts/media.py photos|videos <query>    # candidate photos (Wikimedia Commons) and videos (YouTube)
```

`build.py` exits 1 and writes nothing when validation fails, printing the path of each bad field. `media.py` exits 1 when nothing is found or a download fails.

## What you get

All outputs read the same `trip.json`, each with its own template in the skill:

| Output | What it is for |
| --- | --- |
| Trip board | One link, desktop first and usable on a phone. Top: counts, money split into paid, to be charged, pay at venue and not booked, and a countdown to the nearest deadline. Left: days, discussions and carry pages. Each discussion shows conclusion, cost, reasons and an options table, then every turn as it happened |
| Destination atlas | Optional, while choosing where to go: a photo-led page per candidate with sights, best months, visa and flight search links |
| Daily sheets | A tall phone image per day, 1080 wide: hard times, a numbered route map, one card per stop (time, ticket, what to see, what to eat, pitfalls), tonight's stay, what to bring, what to cut if tired, today's spend |
| Carry pages | On the board: a price check (normal, pricey, rip-off), scams and how to spot them, apps and bookings with redacted screenshots, emergencies, a before-you-go list |
| Social images | On request: one per city, no prices or bookings, marked draft while the city has open items |

Board links start private. Others can open one only after you share it from the page's Share menu, and the shared page shows booking details.

## Your data

Paths follow the XDG base directories (defaults in brackets):

| What | Where |
| --- | --- |
| Your profile: home airport, passport and residence, loyalty tiers, hotel rules, default style, contact phone | `$XDG_DATA_HOME/trip-card/profile.json` (`~/.local/share`) |
| Each trip: `trip.json` (the single source), `issues/<issue>.jsonl` (discussion as it happened), `docs/` (original receipts, never published) | `$XDG_DATA_HOME/trip-card/trips/<destination-date>/` |
| Current trip, build log | `$XDG_STATE_HOME/trip-card/` (`~/.local/state`) |
| Map data, photos, every generated file | `$XDG_CACHE_HOME/trip-card/` (`~/.cache`) |

The data format is defined by [`skill/assets/example.json`](skill/assets/example.json) and [`skill/assets/profile.example.json`](skill/assets/profile.example.json).

## What it runs

- Network, from the scripts: OpenStreetMap (Overpass, falling back to public mirrors, and map tiles), Natural Earth river data on GitHub, Wikipedia and Wikimedia Commons for photos, YouTube oEmbed to check that videos play. Map results are cached by area.
- Research and booking, by the agent: airline, hotel and map sites, through the browsers it has. When a site shows a captcha, it asks you to pass it in your own Chrome.
- Locally: Chrome headless to render PNGs; Pillow to black out PINs and card numbers in booking screenshots before they reach any output.
- Never written into outputs: passport numbers, PINs, full card numbers. Your ID folder is read only with your consent in that message.

## Contributing

`evals/check.py` runs the scripts against the fixture trip in `evals/fixtures`, offline (`--no-maps`) and without touching real trips. Two cases need Chrome. Output, case names in Chinese:

```console
$ python3 evals/check.py
...
通过    样本里没有真实个人信息
通过    不给行程目录时用当前行程
通过    目的地图册：每个景点一张卡，照片是页面自带的文件
通过    图册数据：视频不是 YouTube、照片缺许可证，都报出字段路径
15/15 通过
```

Behavior scenarios for the skill itself are in `evals/scenarios.json`, each with the past failure it came from.

## License

Licensed under either of [Apache License, Version 2.0](LICENSE-APACHE) or [MIT license](LICENSE-MIT) at your option.
