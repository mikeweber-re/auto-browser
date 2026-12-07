# Changelog

## Unreleased

- browser-replay: unattended runs go headless without asking. An agent with no
  form tool takes headed or headless from its task, and stops to ask for it
  when the task doesn't say.
- browser-replay: `lib.sh` exports `BASE_URL`, so helper scripts and
  child processes a replay starts see the same app URL. Shorter skill
  description.
- browser-replay: opt-in capture. `AB_SHOTS=1` saves a screenshot after every
  step (Playwright: screenshots and a trace for every run). `AB_RECORD=1`
  saves a video of the run, `AB_RECORD=mp4` an mp4 for PR attachments (needs
  agent-browser 0.41 or later). Both are off by default.
- browser-replay and browser-semi-auto: every stop that needs the user (a
  step prompt, a manual step, bug or drift, save or skip) is an
  AskUserQuestion form, so the session shows as waiting for input instead of
  idle.
- browser-replay: `AB_NO_NETWORKIDLE=1` turns every `wait --load networkidle`
  into `wait --load load` plus a settle (`AB_SETTLE_MS`, default 1500 ms), for
  apps that never go network-idle (a realtime client, polling, a websocket).
- pr-proof-test: new `run.py` (Python 3 and git only, with tests) pins each
  criterion to the commit it ran on. `start` refuses a checkout that isn't the
  head of the run's ref or has uncommitted changes, and clears old shots;
  `mark` refuses a result if the code moved mid-test and a `PASS` with no
  shot; `affected` lists the criteria a later commit touches, for re-tests.
- pr-proof-test: maps the diff to `areas` before writing criteria, gives each
  criterion a `NEW` or `UNCHANGED` chip, lists gaps and `not_covered`, and runs
  a UI check (clipped, overlapping or off-screen text) after each shot. A
  `BEFORE` shot of main is a `pr-proof-shots` context shot, not a criterion.
- pr-proof contract: shot hygiene rules (100% zoom, viewport only, dev overlay
  hidden, cursor parked, tooltips by focus, no resizing), new optional manifest
  fields, and a hard rule that a result belongs to one commit. The writeup
  covers `not_covered` and re-tests.

## 0.1.0

First release.

- Skills: `browser-replay`, `browser-semi-auto`, `pr-proof`, `pr-proof-test`,
  `pr-proof-shots`, `pr-proof-publish`.
- `auto-browser` helper CLI: storage root, project config, health, login,
  replay scaffold and runner, pr-proof run directories.
- Replays in two kinds: agent-browser shell scripts and Playwright specs.
- Project config in `auto-browser.json`; storage root set by
  `AUTO_BROWSER_HOME`.
- pr-proof prints the proof by default; posting to a tracker is optional and
  needs explicit approval per run.
- Optional chrome-devtools-mcp setup documented, not bundled.
- Browser profiles live in the user's cache, never in the replay store;
  `last-run/` output is git-ignored at the store root.
- MIT license. `npm run pack` builds a shareable zip.
