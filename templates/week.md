# Week {{week}} — {{start}} to {{end}}

**Loop:** scan 30 min → deep 45 min → hands 15 min (or a weekend lab).
**Rule:** if you cannot define a term in one sentence, run `python radar.py backtrack TERM`.

## Scan

Inbox: `inbox/` (latest fetch). Tag each interesting item: ignore / watch / deep.

| Tag | Item | Track | Why it might matter |
| --- | --- | --- | --- |
|     |      |       |                     |

## Deep (one paper or advisory)

- **Title / URL:**
- **Claim:**
- **Method:**
- **What it breaks or changes:**
- **What you would need to reproduce:**
- **Missing object (backtrack term):**

## Hands

Physical, binary, cloud, or math — not another tab.

- **Action:**
- **Result:**
- **Next probe:**

## Keep

If it survives, file it:

```
python radar.py keep --field TRACK --claim "..." --why "chip/firmware/cloud/control: ..." --gap "TERM" --lab "..."
```

## Venue this month

Run `python radar.py venues` and open anything in the current month.
