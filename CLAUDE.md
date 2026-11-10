# ShimmyTours assistant — Telegram bot + monthly report sheet

Merged 2026-11-10: the former `tabelki_much_fucking_quicker_gr8` project (monthly transfer report in Google Sheets) now lives here as the `sheet/` package. Bot-side docs: `README.md`. This file holds the sheet rules.

- `main.py`, `transfers.py`, `whatsapp.py`, `sheets.py` — the Telegram bot (`sheets.py` = clients sheet, unrelated to the report).
- `sheet/autofill.py` (was `transferstable_autofill.py`), `sheet/entry.py` (was `telegram_entry.py`), `sheet/bookings_to_dispatch.py`, `sheet/receipts_to_sheet.py`, `sheet/patch_rates.py`.
- `data/` — booking exports, dispatch texts, receipts. Client data, gitignored, never commit.
- Older notes below mention the old file names / the 3-layer template; the mapping above applies.

You operate within a 3-layer architecture that separates concerns to maximize reliability. LLMs are probabilistic, whereas most business logic is deterministic and requires consistency. This system fixes that mismatch.

## The 3-Layer Architecture

**Layer 1: Directive (What to do)**
- Basically just SOPs written in Markdown, live in `directives/`
- Define the goals, inputs, tools/scripts to use, outputs, and edge cases
- Natural language instructions, like you'd give a mid-level employee

**Layer 2: Orchestration (Decision making)**
- This is you. Your job: intelligent routing.
- Read directives, call execution tools in the right order, handle errors, ask for clarification, update directives with learnings
- You're the glue between intent and execution. E.g you don't try scraping websites yourself—you read `directives/scrape_website.md` and come up with inputs/outputs and then run `execution/scrape_single_site.py`

**Layer 3: Execution (Doing the work)**
- Deterministic Python scripts in `execution/`
- Environment variables, api tokens, etc are stored in `.env`
- Handle API calls, data processing, file operations, database interactions
- Reliable, testable, fast. Use scripts instead of manual work. Commented well.

**Why this works:** if you do everything yourself, errors compound. 90% accuracy per step = 59% success over 5 steps. The solution is push complexity into deterministic code. That way you just focus on decision-making.

## Operating Principles

**1. Check for tools first**
Before writing a script, check `execution/` per your directive. Only create new scripts if none exist.

**2. Self-anneal when things break**
- Read error message and stack trace
- Fix the script and test it again (unless it uses paid tokens/credits/etc—in which case you check w user first)
- Update the directive with what you learned (API limits, timing, edge cases)
- Example: you hit an API rate limit → you then look into API → find a batch endpoint that would fix → rewrite script to accommodate → test → update directive.

**3. Update directives as you learn**
Directives are living documents. When you discover API constraints, better approaches, common errors, or timing expectations—update the directive. But don't create or overwrite directives without asking unless explicitly told to. Directives are your instruction set and must be preserved (and improved upon over time, not extemporaneously used and then discarded).

**4. Optimize tokens usage**
Use good practices for making the best progress with the least amount of tokens used. We want efficiency. We want results.

## Self-annealing loop

Errors are learning opportunities. When something breaks:
1. Fix it
2. Update the tool
3. Test tool, make sure it works
4. Update directive to include new flow
5. System is now stronger

## File Organization

**Deliverables vs Intermediates:**
- **Deliverables**: Google Sheets, Google Slides, or other cloud-based outputs that the user can access
- **Intermediates**: Temporary files needed during processing

**Directory structure:**
- `.tmp/` - All intermediate files (dossiers, scraped data, temp exports). Never commit, always regenerated.
- `execution/` - Python scripts (the deterministic tools)
- `directives/` - SOPs in Markdown (the instruction set)
- `.env` - Environment variables and API keys
- `credentials.json`, `token.json` - Google OAuth credentials (required files, in `.gitignore`)

**Key principle:** Local files are only for processing. Deliverables live in cloud services (Google Sheets, Slides, etc.) where the user can access them. Everything in `.tmp/` can be deleted and regenerated.

## Summary

You sit between human intent (directives) and deterministic execution (Python scripts). Read instructions, make decisions, call tools, handle errors, continuously improve the system.

Be pragmatic. Be reliable. Self-anneal.

## Setup (Linux)

```bash
sudo apt install python3.12-venv   # once, if missing
python3 -m venv venv
venv/bin/pip install -r requirements.txt
venv/bin/python -m sheet.autofill data/msg_temp.txt
```

Always run from the shimmy-assistant folder with `-m` (so `config`, `google_auth` resolve). One venv, one `.env`, one `token.json` for the bot and the sheet tools.

## Current Challenge: Getting Messages Out of WhatsApp

**The problem.** The dispatcher's messages ("2026-07-26 10:00 // TR // …") currently get from WhatsApp into `msg_temp.txt` by the user pasting them one at a time into a Claude Code chat, which parses them by eye and writes each one in. That doesn't scale to a full shift's worth of chat.

**Why the obvious fixes don't work:**
- WhatsApp chat export is disabled (Advanced Chat Privacy is on).
- Claude for Chrome reading the chat live burns tokens on every render before producing anything useful.
- Screenshots cost ~3x the tokens of text and risk misreading digits (phone numbers, zł amounts) — acceptable as a rare fallback, not as the normal path.

**Current direction: copy-paste, not read-aloud.** WhatsApp still allows multi-select copy (long-press on mobile, drag-select on WhatsApp Web) even with export disabled. That copies a whole shift as plain text in one paste — no per-message manual work — but it comes with different line formatting than the hand-typed format the parser expects:

```
[10:15, 26.07.2026] Logistyka: 2026-07-26 10:00 // TR // ...
```

`transferstable_autofill.py`'s `parse_message()` currently only matches lines starting directly with `YYYY-MM-DD`, so a WhatsApp-copied block would silently parse to zero entries. **Needed before this path is usable:**
1. Strip the `[HH:MM, DD.MM.YYYY] Sender: ` prefix (format depends on phone locale/date settings — confirm exact format from a real sample before hardcoding the regex).
2. Handle multi-line messages (WhatsApp Web copy can wrap a single logical message across lines).
3. Instead of silently dropping unparseable lines, collect and print them as a "needs manual review" list, since the logistics chat also contains cancellations, PAX changes, ad-hoc notes etc. that aren't in the `// TYPE //` format and never will be.

Waiting on a real (anonymized if needed) copy-pasted sample from the user to nail down the exact prefix format.

## Next Step: Full Automation of Sheet-Filling

Longer-term goal raised by the user (2026-09-26): get messages from WhatsApp into the sheet **without a human pasting anything**, i.e. no manual copy step at all.

**Why it's hard:** the logistics chat is described by the user as "very NOT deterministic" — many random events per shift, inconsistency is inherent to this business (last-minute cancellations, PAX count changes, client delays, ad-hoc instructions mixed in with dispatch lines). A brittle scraper will miss or mis-file these.

**Options to evaluate, roughly cheapest/safest to most involved:**
1. **Keep the human-copy step, automate everything after it.** User still copies chat text (see challenge above), but a watched-folder or hotkey script picks up `msg_temp.txt` changes and runs the parser automatically. Doesn't solve "no manual step" but removes the "run the script manually" step.
2. **WhatsApp Business API / Cloud API webhook**, if the logistics number could be moved to a Business account — messages would arrive at a webhook in real time, fully structured, no scraping. Requires the business (not the user) to control that number, so may not be viable if the number belongs to the dispatcher.
3. **Self-hosted WhatsApp Web client (whatsapp-web.js, Baileys, etc.)** linked as a secondary device — captures every message as it arrives programmatically. Against WhatsApp ToS, risk of number ban, needs a small always-on server. Flagged previously as a last resort, not a first move.
4. **Browser automation (Playwright/Selenium) against WhatsApp Web**, polling the DOM instead of using Claude for Chrome to read it — avoids the per-render token cost, but WhatsApp's DOM is obfuscated/changes often, so it's fragile and still same ToS-gray-area as option 3.

No decision made yet — next session should start by getting a real WhatsApp-copied chat sample from the user (needed regardless of which automation option is chosen, since the parser needs to handle the real message format first either way), then revisit which of the above is worth building.

## Known Gotchas

**The report tab for the CLI tools is `config.REPORT_TAB` — update it each month.**
Currently `'Październik 26'`. Used by `sheet/autofill.py` and `sheet/receipts_to_sheet.py`. The report spreadsheet is `config.REPORT_SPREADSHEET_ID` — NOT `config.SPREADSHEET_ID`, which is the bot's clients sheet. (`sheet/patch_rates.py` is a finished one-off for `Czerwiec 26` and keeps its own ID/name on purpose.) Telegram entries derive the tab from the date.

**Re-run guard (changed 2026-11-10).** Before writing each day, `sheet/autofill.py` checks that day's own current rows (via `find_already_written_for_day`, scoped to its real merge boundary) for entries with the same time + zlecenie (`SM HP` counts as `SM`, `AB HP` as `AB`). Those are **skipped and listed** (`!!! SKIPPED`), the rest of the day is written — no y/N prompt any more. This lets the month-end export run on top of entries sent daily via Telegram. Cost: two real transfers with the same time and type on one day collapse into one; add the second by hand.

**Historical (fixed 2026-11-10 by removing the prompt): the old y/N confirmation prompt was unreliable when run non-interactively.** `confirm_rerun` reads the y/n answer via `open('/dev/tty').readline()`. The *detection* half (finding duplicates) is solid — verified against live data, it correctly reads the day's real current rows every time. But the *prompt* was observed to give different outcomes (abort vs. proceed-and-write) across back-to-back runs with identical input and identical sheet state, when run through an orchestrated/non-interactive invocation (e.g. an agent running the script via a shell tool) rather than a human typing at a real terminal. `/dev/tty` bypasses stdin entirely, so in that context what it reads isn't guaranteed to reflect an actual human answer. Likely fix when revisited: drop the interactive prompt and require an explicit `--force` CLI flag to proceed past a detected duplicate, which is deterministic in every execution context. Not fixed yet — deprioritized, revisit later.

**Entries are sorted chronologically per day before writing** (2026-10-03), since the dispatcher doesn't always paste a day's messages in time order (e.g. a round trip tacked onto the end).

**Known deferred edge case — Salt Mine rate mismatch (2026-10-03).** The parser (`parse_message`) still writes Wieliczka/Salt Mine `TR` trips as `zlecenie='miejski'`, `prowizja=115`. In practice the user has been manually re-labeling these in the sheet to `'SM transfer'` at `35` instead. The user confirmed (2026-10-03) this is a rare edge case and explicitly asked **not** to update the code for it right now — leave `parse_message`'s Salt Mine handling as-is until told otherwise.

**To fix later (2026-10-03) — "SM REG" regular Salt Mine tour needs its own zlecenie, not "miejski".** Recognize it by `SM REG` and `// Pick upy` appearing in the line, e.g.:
```
2026-09-24 11:00 // TR // SM REG wejście na 12:30 //  // 8 PAX // x // Kraków -> Salt Mine Wieliczka // nie kasuj // Pick upy:
```
Column D should be written as `"SM regular"` for these, not `"miejski"` (current behavior). Rate/prowizja for this category wasn't specified yet — confirm with the user when implementing.

Related, same message type: the "Pick upy:" line is followed by several sub-lines, one per pickup stop, each starting with a bare `HH:MM` (no date), e.g. `11:10 Hotel X // Client Name // +44 … // 2pax, kasuj 560zł`. These never match `parse_message`'s date-anchored regex, so they're silently dropped entirely — including any `kasuj` cash amounts embedded in them (e.g. 560 zł, 2×350 zł in the 2026-09-24 example). That money currently has to be entered by hand. Not addressed yet; worth deciding where it should land (likely summed into the main SM-regular entry's karta/pobranie) when this is picked up.

**Malformed-date auto-repair — implemented 2026-10-03.** The dispatcher occasionally drops the day digits and the following space, gluing the day straight into the time: `2026-09-09:50` instead of `2026-09-20 09:50` (seen twice on 2026-09-20). Since one message is always for a single day, `parse_message` now derives the message's "dominant date" from its correctly-formatted lines first, then repairs any line matching `YYYY-MM-H:MM...` (day+space missing) with that date — printing `[fixed malformed date] '...' -> '...'` so it's visible, not silent. Any other line that starts with something date-like (`\d{4}-\d{2}`) and contains `//` but still can't be parsed gets printed as `[SKIPPED — looks like an entry but date didn't parse]` instead of silently vanishing. Verified: repair works, unrecoverable garbled lines are flagged not dropped, normal messages parse unaffected.

**DYSPO (standby/on-call) — implemented 2026-10-03.** A `TR` line is DYSPO when it contains the word "dyspo" (case-insensitive), e.g. `2026-09-20 06:00 // TR // DYSPO BACH // ...`. `parse_message` writes `zlecenie='dyspozycja'`, `prowizja=None` (left blank — not guessed). **Rate: 35 zł/hour.** Duration isn't in the dispatch message text, so the hour count and the resulting prowizja are entered manually; the user counts hours themselves (confirmed 2026-10-03, not worth auto-parsing).

**Podwózka always miejski — fixed 2026-10-03.** `is_sm` used to match the bare word "SM" anywhere in a TR line, so `PODWÓZKA NA SM do żółtego autobusu` (a drop-off errand FOR a group going on the SM tour, not the SM tour itself) wrongly priced at 115 instead of 26. Fixed: `parse_message` now checks for "podwózka"/"podwozka" (either spelling, case-insensitive) *before* the Salt Mine check and forces `zlecenie='miejski'`, `prowizja=26` whenever it matches, regardless of "SM" appearing elsewhere in the line. User confirmed 2026-10-03: "podwózka == miejski, always." Verified: real Salt Mine trips (no "podwózka" in the line) still correctly get 115.

**Zakopane / Bielsko long-distance TR trips — implemented 2026-10-04.** A `TR` to or from Zakopane or Bielsko (any spelling: "Bielsko", "Bielsko Biała", "Bielsko-Biała") gets its own zlecenie — just the city name, `"Zakopane"` or `"Bielsko"`, never `"miejski"` — at a fixed rate of **120** (was 115 until 2026-11-05, user confirmed 120). `parse_message` detects `\bzako` (covers "Zakopane" and the dispatcher's "ZAKO" abbreviation) and `bielsko`, checked after the SM/AB-regular checks, regardless of which arrow direction or variant is used (`->`, `-->`, `<--`) since only the keyword's presence is checked, not the arrow. Two real entries from 2026-09-04 (`BALICE --> BIELSKO BIAŁA`, `BALICE --> ZAKO`) predate this fix and were corrected by hand in the sheet; no further sheet action needed, code now handles it going forward.

**"AB HP" (chartered/private Auschwitz) — implemented 2026-10-04.** Distinct from "AB REG" (the scheduled/shared tour) — a private or charter Auschwitz trip, e.g. `TR // AB HP BACH tura na 16:00`. `parse_message` detects `\bAB\s*HP\b` and writes `zlecenie='AB HP'`, `prowizja=250`. The one real 2026-09-02 occurrence (row 19) was patched on the live sheet to match (D19→"AB HP", I19→250).

## Day-section mechanics (fixed 2026-10-03, worth understanding before touching this code again)

Each day's box in the sheet is defined by a **B-column merge** (the date label, e.g. "27-wrz") and a matching **J-column merge** (the day's prowizja total, `=SUM(I<first>:I<last>)`), both spanning the label row through the day's last data row. Three real bugs were found and fixed the same day a "nice and neat, no mid-day gap" request surfaced them:

1. **Section boundary must come from the B-merge, not from scanning column B for "the next non-blank cell."** The old `find_date_section` did the latter, which can skip past unrelated rows below the actual box (e.g. a monthly running-total row, a "Sprzedaż" summary section) and silently treat that gap as free space inside the wrong section. Fixed: `find_date_section(svc, col_b, date_label)` now looks up the real B-merge for the label row and derives the boundary from `merge['endRowIndex'] + 1`. (Signature changed — now takes `svc`.)
2. **Free-space calculation must account for rows already occupied, not just the section's raw size.** A day written to only once (the normal case) starts fully empty, so this didn't matter before. But patching a day a *second* time (e.g. adding one missed entry later) means some rows are already filled — if the shortfall calc ignores that, it can conclude there's "enough room" when the real free slot is one already-filled row short, or none at all, and then silently overwrite the real previous entry it mistook for empty. Fixed: `write_entries` now reads the whole section, counts rows with actual C–I content, and computes `free = total_rows - occupied` before deciding whether to insert. Verified against a mocked "day already 9/9 full, patch 1 more" scenario.
3. **`insertDimension` doesn't carry per-cell borders or auto-expand formula ranges reliably at a section's exact edge.** When `insert_rows_in_section` grows a section, it now explicitly (a) moves the thick end-of-day bottom border (cols C–J) from the old last row to the new one, and (b) rewrites the day-total `SUM()` formula to cover through the new last row — both were previously left to Sheets' own auto-adjustment, which turned out to only work for 2 of 3 real cases tested that day.

If `insert_rows_in_section` or `find_date_section` need touching again, re-read this section first — the mechanics are easy to get subtly wrong (we overwrote a real entry once before catching it, same day, see git history / conversation log around 2026-10-03).

## Transfer Rates (prowizja)

Updated 2026-07-09:

| zlecenie | prowizja |
|----------|----------|
| wylot    | 26       |
| przylot  | 30       |
| przylot (23:00+) | 40 |
| miejski  | 26       |
| Pyrzowice / Katowice Airport (TR) | 100 |
| Zakopane / Bielsko (TR, either direction) | 120 |
| dyspozycja (TR, "DYSPO") | 35/hour, entered manually |
| SM regular (TR, "SM REG") | 115 |
| AB regular (TR, "AB REG") | 220 |
| AB HP (TR, "AB HP") | 250 |

Previous rates (before 2026-07-09): wylot=25, przylot=28 (night 23:00–06:00 was 38), miejski=25.

Note: Salt Mine `TR` trips are a known deferred exception to the `miejski` rate above — see "Known deferred edge case" under Known Gotchas.

**Pyrzowice/Katowice Airport rate — implemented 2026-10-03.** A `TR` trip to Katowice Airport (dispatcher writes "PYRZO", "PYRZOWICE", or "Katowice ... Airport") is 100 zł, confirmed by the user 2026-10-03 after being flagged unanswered across two earlier messages. `parse_message` now detects this (`pyrzo|katowice`, checked before the default miejski/26) and writes `prowizja=100` automatically. Two already-written entries predating this fix were corrected: 27-wrz row 162 (patched 26→100) and 19-wrz row 94 (already manually fixed by the user before this).

## Booking-platform export → sheet (added 2026-11-05)

Besides WhatsApp dispatch messages, monthly data can come as a booking-platform export (`BookingDetails*.xlsx`, one row per booking, column T = pickup, U = destination). `python -m sheet.bookings_to_dispatch data/<file.xlsx>` categorizes every row once and writes:
- `<name>_categorized.xlsx` — date-sorted, colored by group, one tab per group, "Do sprawdzenia" tab for rows no rule recognized (review this first);
- `<name>_dispatch.txt` — input for `python -m sheet.autofill`, every line using type code `X` (`date time // X // <zlecenie> // <prowizja> // ...`), which the parser copies as-is with no keyword logic.

Rules (first match wins, user-confirmed 2026-11-05): skip "Mercedes Vito" customer rows (02:00 Kraków→Kraków, not transfers); "dyspo" in customer → dyspozycja 220; Zakopane area (Zakopane, Białka, Chramcówki, Krupówki, Bukowina, Poronin, Kościelisko) in T or U → Zakopane 120; Bielsko in T or U → Bielsko 120; Kocierz/Targanice → 50; Energylandia/Zator → 50; Kielce → airport 150; Salt Mine → airport ("SM -> Balice") 30; U in Oświęcim but not the Memorial (a hotel) → "Oświęcim (transfer)" 80; U Auschwitz/Memorial/"Oświęcim, Poland" → AB 220, or AB HP 250 if customer says "AB HP"; U Wieliczka Salt Mine → SM 115; U airport + T Kraków address → wylot 26; everything else → przylot 30 (40 at 23:00+). No-show and Canceled bookings count like normal transfers. Karta/pobranie are not filled from the export (not decided yet).

**Daily minimum (added 2026-11-05).** After a month is filled, run `venv/bin/python -m sheet.autofill --minimum` (default 190). Every worked day whose total (J) is above 0 but below 190 gets one extra entry under its existing ones: zlecenie `"wyrównanie do minimalnej"`, prowizja = the difference. Days with no entries are left alone. Safe to re-run: a topped-up day is already at 190 and gets skipped.

**Telegram entry (added 2026-11-10).** `python -m sheet.entry --date YYYY-MM-DD --time HH:MM --type {wylot,przylot,AB,AB HP,SM,SM HP} [--cost N] [--dry-run]` writes ONE transfer and prints one JSON line (`status`: written / duplicate / dry_run / error). The bot calls `sheet.entry.write_transfer()` directly (in a thread, under one lock — see `README.md` §9–10). Tab is derived from the date (`Listopad 26`), not `config.py`. Rates: wylot 26, przylot 30 (40 from 23:00), AB 220, AB HP 250, SM 115, SM HP 115 (same as SM). Duplicates (same time + zlecenie that day) are not written. `write_entries` now also writes `entry['koszty']` into F and returns the rows it wrote.
