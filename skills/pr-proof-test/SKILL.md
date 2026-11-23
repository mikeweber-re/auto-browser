---
name: pr-proof-test
description: Browser-test a PR against local dev and record a pass/fail result per acceptance criterion into a run manifest. Takes the criteria from a spec file the user points at, ticket text they paste, or the PR diff, maps the diff to the areas it changes (with UNCHANGED checks for what main already did right), confirms them with the user, then drives agent-browser through the flow with each criterion pinned to the commit it ran on. Use when the user asks to test a PR in the browser, verify acceptance criteria, check whether a feature actually works, re-test after new commits, or invokes /pr-proof-test. Records results only; the writeup and publishing are pr-proof and pr-proof-publish.
---

# pr-proof-test

Runs the feature and records what actually happened. This is the stage that
decides `PASS` or `FAIL`; nothing downstream re-judges it.

**Read `${CLAUDE_PLUGIN_ROOT}/skills/pr-proof/contract.md` first**: locations,
the manifest schema, the hard rules, shot hygiene, and the shared preamble.

`RUN=${CLAUDE_PLUGIN_ROOT}/skills/pr-proof-test/run.py` below. It needs only
Python 3 and git.

## What this stage owns

Deriving the criteria, driving the browser, and writing `result` and `observed`
for each one. It captures the screenshot that proves each criterion, because
the proof has to be taken at the moment the state is on screen. A later stage
cannot go back and get it.

`pr-proof-shots` exists for extra or replacement screenshots, not for the
per-criterion proof shots.

## 1. Map the diff, then derive the criteria

Sources for what correct looks like, in priority order:

1. **A spec file the user points at**: acceptance criteria in a design doc,
   a spec in the repo, a checklist file.
2. **Ticket text the user pastes**: the acceptance criteria from their
   tracker. If they mention a ticket but paste nothing, ask for the text.
   If a tracker connector or CLI is available, you may offer to fetch it,
   read-only.
3. **The PR diff**, the fallback when both are thin. A diff says what moved,
   not what correct looks like. Say so, and write conservative criteria.

Record the source in the manifest's `criteria_source`.

Vague source material ("settings page works") means asking what specifically
should be visible, not inventing a definition of done.

### Areas

Read the PR's own diff against its base (`git diff --stat <base>...HEAD`; the
base is the repo's default branch unless the user names another, and a
stacked PR owns only its own commits). Write one `areas` entry per behavior
the diff changes:

```json
{ "id": "A1", "files": ["src/components/settings/CalendarSync*.tsx"],
  "what_changed": "the synced account's email shows in settings",
  "ticket_line": "Show which account the calendar syncs with",
  "visible": true }
```

- `files` are paths or globs from the repo root. `run.py affected` uses them to
  find what a later commit touches, so list every file the behavior lives in.
- Only what the diff really changes, not the rest of the screen it sits on.
- `visible`: false when nothing on screen shows it (a save that trims input).
- `ticket_line`: the line of the spec or ticket text it answers. Every such
  line maps to an area. A line with no area is a gap: list it in the report.
- Logic-only changes (types, logging, refactors) get no criterion. List them
  under `not_covered` with why ("type changes: covered by typecheck").

### Criteria

Each criterion needs an id, a slug, ordered steps, the expected observation,
`proves` (the area ids it covers) and a `chip`, `NEW` or `UNCHANGED`:

- **NEW**: each changed behavior gets one.
- **UNCHANGED**: where main already did something right on that path, a check
  that it still holds. Most changes need at least one.

A shot of main's behavior for comparison is not a criterion: it runs on main's
code, so `run.py start` refuses it on the PR checkout. Take it with
`pr-proof-shots` from a main checkout as a context shot, labeled `BEFORE`.

Cover edge cases the code suggests: empty, limits, owner vs member, other
accounts, more than one of something.

**Print the area table and the criteria, and get a yes before opening a
browser.** A wrong flow tested thoroughly is worse than no proof. Include the
gaps and `not_covered` in the same message.

Create the run (`auto-browser proof-dir <key> --new`) and write the manifest
with every `result: "PENDING"` before the first browser command, so an
interrupted run leaves a record of intent. Set `ref` only for a pre-push run
(the local branch name); otherwise `run.py` uses `origin/<branch>`, fetching
origin on every `start` and `mark`.

## 2. Bring up the stack

```bash
auto-browser health
```

Exit `0`: the app is ready, move on. Non-zero: the reason is on stderr.

- **The config has `scripts.up`**: offer to run `auto-browser up`, then
  re-check health. Starting containers and servers is not something to do
  silently, so ask first.
- **No `scripts.up`**: stop and report what's down. Check the config's
  `notes` for how this project comes up. Don't invent a start command.

Never skip the health check. A run against a dead port produces screenshots of
an error page, which is worse than no run.

## 3. Log in

```bash
agent-browser skills get core     # load first; don't run commands from memory
```

Use a dedicated session (`--session proof-<key>`) with a throwaway profile.
Never the user's personal browser profile.

**The config has `scripts.login`:**

```bash
auto-browser login [email]
```

It prints a JSON array of `{name, value}` session cookies. Set each with
`agent-browser --session proof-<key> cookies set <name> <value> --url <baseUrl>`,
then open the app.

The user comes from `login.defaultUser`, or from `login.roles` when a
criterion says "as an admin". Ask if the criteria imply a role that isn't
listed.

**No `scripts.login`:** either the app has no login, or its login only works
through the UI. The config's `notes` say which and how to drive the form.
A saved `agent-browser auth` profile or `--state` file works too, if the user
has one. Never type a real password you weren't given for this purpose.

Record the user actually used in the manifest's `user`.

## 4. Work the criteria

agent-browser drives everything. If chrome-devtools-mcp is set up, use it for
performance, network and console checks, never to drive the page.

**Check for a saved replay first** (`browser-replay` skill). If one covers the
flow, run it to drive the steps, then take this stage's own proof shots and
write the manifest as normal. If none does, record the flow per that skill
while you work the criteria.

Before the first shot, set up the page as the contract's shot hygiene says:
page zoom at 100%, and any dev overlay hidden. For a Next.js app:

```bash
agent-browser eval "document.head.insertAdjacentHTML('beforeend','<style>nextjs-portal,#__next-build-watcher{display:none!important}</style>')"
```

Per criterion, in order:

1. **Pin the commit:** `python3 $RUN start "$RUN_JSON" <id>`. It records the
   checkout's commit as `started_sha` and refuses unless it is the head of the
   run's ref with no uncommitted changes. Fix what it names; don't work around
   it.
2. **Do the steps** and observe.
3. **Shoot.** Press Escape for stray tooltips and park the cursor in the
   bottom-right corner (`agent-browser mouse move 1439 899` at 1440x900). Open
   a tooltip with `agent-browser focus <sel>`, not a hover. Screenshot the
   state that proves it into the run's `shots/<id>-<slug>.png`. Viewport shots
   only, never `--full`.
4. **UI check** the changed card or dialog with the snippet below.
5. **Record:** `python3 $RUN mark "$RUN_JSON" <id> PASS|FAIL|BLOCKED "<observed>" --shot <id>-<slug>.png`.
   `observed` is one line on what was actually on screen. It refuses `PASS` or
   `FAIL` if the checkout moved since `start` (the code changed during the
   test: run it again), and `PASS` with no shot.

Record regardless of how the UI looked:

- console errors and warnings (`agent-browser errors`)
- failed network requests
- anything visibly broken that isn't in the criteria

Those go to `findings`. Off-criteria breakage is a finding, not a silent
omission.

**On the first `FAIL`:** keep going through criteria that are independent of it
(a reviewer wants the whole picture), and mark the dependent ones `BLOCKED`
with a reason. Do not stop the run at the first red.

### UI check after each shot

Run this with `agent-browser eval` on the changed card or dialog's selector.
It lists text cut off without an ellipsis, text overlapping other text, text
past the window edge, and a page wider than the window:

```js
((sel) => {
  const root = document.querySelector(sel) || document.body;
  const shown = (e) => e.getClientRects().length > 0 && getComputedStyle(e).visibility !== "hidden";
  const leaves = [...root.querySelectorAll("*")].filter((e) => shown(e) && e.childElementCount === 0 && e.textContent.trim());
  const clipped = leaves
    .filter((e) => {
      const s = getComputedStyle(e);
      return s.display !== "inline" && e.scrollWidth > e.clientWidth + 1 && s.textOverflow !== "ellipsis" && !/auto|scroll/.test(s.overflowX);
    })
    .map((e) => e.textContent.trim().slice(0, 40));
  const boxes = leaves.map((e) => [e, e.getBoundingClientRect()]);
  const overlaps = [];
  for (let i = 0; i < boxes.length; i++)
    for (let j = i + 1; j < boxes.length; j++) {
      const [a, ra] = boxes[i], [b, rb] = boxes[j];
      const x = Math.min(ra.right, rb.right) - Math.max(ra.left, rb.left);
      const y = Math.min(ra.bottom, rb.bottom) - Math.max(ra.top, rb.top);
      if (x > 2 && y > 2) overlaps.push([a.textContent.trim().slice(0, 25), b.textContent.trim().slice(0, 25)]);
    }
  const offscreen = leaves.filter((e) => { const r = e.getBoundingClientRect(); return r.right > innerWidth + 1 || r.left < -1; }).map((e) => e.textContent.trim().slice(0, 25));
  return JSON.stringify({ pageWiderThanWindow: document.documentElement.scrollWidth > innerWidth, clipped: clipped.slice(0, 10), overlaps: overlaps.slice(0, 10), offscreen: offscreen.slice(0, 10) });
})("SELECTOR");
```

Also look at the shot at full size: edges that don't line up, odd spacing, a
wrong color or state, leftover loading states.

Only flag what this PR's change causes or touches.

- A real problem (overlap, cut-off text, broken layout) fails the criterion.
- A small one goes to `findings` as kind `visual`, with the measurement.
- Something already wrong on main gets one `findings` line marked
  "not this PR".

## 5. Close the run

`run.py mark` keeps `verdict` current: `PENDING` while any criterion is, then
`PASS` only if every criterion is `PASS`, otherwise `FAIL`. Close the browser
session.

Report to the user: the verdict, one line per criterion, the findings, the
gaps and `not_covered`, and the manifest path. Then stop.

This skill does not write the doc and does not post anything. If the user
wants the full proof, that's `pr-proof`.

## Re-test after new commits

A re-test is a new run (`auto-browser proof-dir <key> --new`; the contract
never overwrites a run). Find what the new commits touch:

```bash
python3 $RUN affected "$OLD_RUN_JSON" <new sha>        # add --json for a list to copy from
```

It lists, for each criterion, the area files that changed since the commit it
ran on (counting only the PR's own changes, not main merged in), criteria to
re-run because their commit is gone (a force-push) or they map to no area, and
changed files no area covers (new behavior: add an area and a criterion).

Ask before re-running. On a yes, bring the checkout to the new head and restart
its dev server, then start the new run with only the affected criteria (plus new
ones for uncovered files), and set `retest_of` to the old run's directory name
so the rest of the proof points back there.
