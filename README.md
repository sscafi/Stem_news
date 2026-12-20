# Personal radar

A one-stop shop that updates because the **sources** update. You grow it by adding feeds, backtrack nodes, and keep-cards — not by collecting courses.

This is not a curriculum. It is a filter plus a bench.

## What you already have

CS degree, years of software, some hardware-team work, PyTorch/TensorFlow training, CTFs/HTB, Ghidra, Wireshark, calculus + Fourier/Laplace + information theory + probability, Python/C++/some assembly. Kits on the shelf. SC-900-level cloud vocabulary. Goal: stay current, then backtrack.

**Defaults in `config.toml`:** AWS as the cloud home (Azure/GCP stay on the watch list). First hardware target is **MCU kits you already own**.

## Weekly loop (the product)

1. `python radar.py fetch` — new items land in `inbox/`.
2. Scan ~30 minutes. Tag ignore / watch / deep.
3. Deep ~45 minutes on **one** paper or advisory. Five lines in `log/` (`python radar.py week`).
4. Hands: `bench/README.md` or a cloud misconfig you own. Fifteen minutes or a weekend.
5. If a term does not fit in one sentence: `python radar.py backtrack TERM`.
6. If it still matters: `python radar.py keep ...`

If you skip step 4, this becomes news.

## GUI

Double-click `Radar.bat`, or `py -3 radar.py gui`.

It is a briefing, not a control panel. Pick a topic, read the stories, click a title to open the paper. **Scholar** and **Related papers** are for digging further. **Refresh briefing** pulls a new issue (about a minute). Doctor, OPML, keep, and backtrack stay on the CLI if you need them.

## Commands

Python 3.11+. No extra packages. On Windows: `py -3 radar.py ...`

```text
py -3 radar.py fetch              # inbox for today (skips URLs you already saw)
py -3 radar.py fetch --track security
py -3 radar.py week               # this week's log from templates/week.md
py -3 radar.py opml               # regenerate feeds.opml after you edit config.toml
py -3 radar.py doctor             # which feeds still answer
py -3 radar.py venues             # conferences this month
py -3 radar.py backtrack jtag
py -3 radar.py keep --field hardware-re --claim "..." --why "..." --gap "swd" --lab "..."
```

Import `feeds.opml` into any reader (Inoreader, Miniflux, Thunderbird, Feedly). The reader is the firehose; `fetch` is the ranked weekly cut.

arXiv RSS is empty on weekends. `fetch` uses the arXiv API, which is not.

## How to grow it

| Want | Do |
| --- | --- |
| New journal or blog | Add `[[tracks.feeds]]` under the right track in `config.toml`, then `python radar.py opml` |
| New arXiv category | Add it to that track's `arxiv = []` list |
| Too much junk | Add a phrase to `[filters].ignore` |
| Missing a paper you care about | Add a phrase to `[filters].boost` or the track `keywords` |
| Hit an unknown term | Add a `[[node]]` in `backtrack.toml` |
| Conference with no RSS | Add it to `venues.toml` |
| Something survived a week | Keep-card. That file **is** the shop compounding |

Noisy vendor feeds (AWS What's New, Azure updates, Advanced Materials) are **OPML-only** so they do not flood `inbox/`.

Nature journals and some vendor XML feeds block simple HTTP clients. They stay in `feeds.opml` for a real reader. Local `fetch` uses arXiv, IEEE TOCs, JMLR, Project Zero, ZDI, cloud security blogs, and CISA’s KEV JSON instead.

## Tracks

| id | What “current” means here |
| --- | --- |
| `scientific-ai` | Foundations + frontier science + 2026 machinery (transformers, diffusion, RL, scaling as *concepts*). Skip leaderboard drops. |
| `security` | New attacker models and primitives. Project Zero, S&P/USENIX/CCS/NDSS, CISA KEV, ICS. |
| `cloud` | IAM, isolation, confidential compute, vendor security blogs. Not SC-900 slides. |
| `networking` | RFCs + `cs.NI`. CCNA is the map. |
| `hardware-re` | Board-level: UART, SWD/JTAG, SPI dump, Ghidra. CHES, hardwear.io, Recon. |
| `ee-semiconductors` | ISSCC / IEDM / JSSC / Nature Electronics. Devices and circuits. |
| `control-robotics` | CDC, TAC, ICRA/RSS. Controllers and estimation. |
| `photonics` | Nature Photonics, Optics Express, CLEO/OFC. |
| `materials-mechanical` | Alert-level until it hits packaging, robotics, photonics, or semiconductors. |

Civil and nuclear are out, as requested.

## Layout

```text
config.toml        feeds, tracks, filters  (source of truth)
venues.toml        conferences by month
backtrack.toml     missing-object map
feeds.opml         import this (generated)
radar.py           the tool
gui.py             desktop GUI
Radar.bat          double-click to open the GUI
inbox/             dated fetches
log/               weekly five-line notes
keep/              surviving knowledge
bench/             the wire-on-the-board loop
templates/week.md  weekly log skeleton
```

## AI filter

Treat transformers, diffusion, RL, and scaling as **settled machinery**. Keep a paper if it changes an assumption (data, compute, generalization, causality, interpretability, world models, scientific ML, hardware-for-learning). Drop “we beat the leaderboard.”
