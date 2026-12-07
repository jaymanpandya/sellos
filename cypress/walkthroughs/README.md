# SellOS visual walkthroughs

Story based films of the product, made in a real browser by Cypress, on the **demo companies only**.
A walkthrough is not a test of the gate: it lives in `cypress/walkthroughs/`, has its own config, and
the gate's config (`cypress.config.js`) and specs (`cypress/integration/`) never see it. It does, though,
assert the screen on every beat, so a story that no longer matches the product fails and says where.

## Run one

```bash
cypress/walkthroughs/walk.sh story02 slow          # the film, at reading pace
cypress/walkthroughs/walk.sh story02 fast          # no delays, to check the story still works
cypress/walkthroughs/walk.sh story02 slow phone    # a 390 px wide screen
cypress/walkthroughs/walk.sh all fast              # every story
```

* `WALK_SPEED=slow` (the film) or `fast` (no waits, no typing delay); `WALK_VIEWPORT=phone` for 390 px.
  The script takes them as the second and third words, or from the environment.
* Needs the demo server on port 8006 (`scripts/demo.sh status`, docs/DEMO.md).
* Output goes to `~/iespl-baseline/walkthroughs/`: `<story>-<speed>[-phone].mp4`, the caption transcript
  `<story>-<speed>[-phone].txt` (and `.json`), `coverage.txt` and `index.html`. A story that fails leaves
  `...-FAILED.mp4`, never a video that looks finished.

## Rules the code holds

* Only `http://sellos_tenant_demo<id>.localhost:8006` is ever opened. `cypress.config.js`, `walk.sh`,
  `support/guard.js` (every visit and request) and the server helpers each refuse anything else.
* A story makes its own records with realistic names (`support/people.js`), different on every run.
  It never edits what the demo seed made, apart from the one setup step it says out loud.
* Phone numbers come from `sellos.tests.phones` through `server/walkthrough_fixtures.py`, never a literal.

## The helpers (`support/walk.js`)

| Helper | What it does |
| --- | --- |
| `begin(story, vars)` | loads the story's data file and starts the clock |
| `act(role, name?)` | title card "Act 2 of 5: Asha, Agent", the old person signs out, the new one signs in typing their address |
| `say(key, target)` | caption bar at the bottom, gold ring on the target before the action, held long enough to read |
| `click(target)` | ring, cursor dot, click, then a pause |
| `slowType(target, text)` | one key at a time, with the cursor dot in the box |
| `choose(target, label)` | opens the app's list and picks one |
| `mustNotSee(key, check, target)` | red "Must not see" caption, and `check()` proves it on screen |
| `typeAddress(path)` | the address chip typed key by key, then the page opens (the address bar is not in the film) |
| `bench(fn, kwargs)` | a helper from `server/walkthrough_fixtures.py` on the demo site |
| `end()` | fails if a caption in the data file was never used, writes the transcript |

A target is a CSS selector, or `@name` for `data-testid="sellos-name"`.

## Pace (`SLOW` in `support/walk.js`; a story's data file may override under `"pace"`)

* A caption stays on screen for the longer of 3 seconds and 0.06 seconds per character.
* 1.2 seconds after every click. 90 ms a key when typing. The cursor dot arrives 0.5 seconds before a click.
* An act's title card stays 3 seconds.
* Fast mode: all of these are 0.

## Captions

Every caption is in the story's data file, `stories/<story>.json`, under `"captions"`, and a spec only
names the key. Edit the words there. Rules: no hyphen or dash in a caption (the run fails if there is
one), `{name}` placeholders are filled from the story's own names, and a caption left unused fails the run.
The same file holds the acts (who plays each role), `"covers"` (the flow IDs of docs/regression/flows.md
the story walks) and the story's company (`"site"`).

## Coverage report

`node cypress/walkthroughs/tools/coverage-report.js` lists the FLOW IDs in docs/regression/flows.md that
no story lists under `"covers"` (the whole expected result asserted, with the story's own records) or
`"partial"` (part of it). It is a report, not a guard, and always exits 0.
`walk.sh` refreshes it with the index page (`tools/build-index.js`).

## Known limits

* The film is the whole browser window with the Cypress runner hidden (`support/clean_screen.js`). Its
  size is 1400 by about 812 on a laptop screen and 390 wide in phone mode.
* The demo sends no email, so a story that invites a person sets their password on the server and
  says so in a caption.
