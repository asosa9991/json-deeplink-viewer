# Local JSON → screenshot API

Runs against a **local** Android emulator (the headless AVD, not
Cuttlefish). POST a JSON body; the response is a PNG screenshot of it
rendered in the json-deeplink-viewer app.

## Run

Requires the [headless AVD](../../README.md) running and the app already
installed on it (`adb -s emulator-5554 install -r ../app/build/outputs/apk/debug/app-debug.apk`).

```bash
export ANDROID_HOME=/opt/homebrew/share/android-commandlinetools
python3 json_screenshot_api.py   # listens on 127.0.0.1:8500
```

## Use

```bash
curl -X POST -H "Content-Type: application/json" \
  -d '{"hello":"world"}' \
  http://127.0.0.1:8500/api/json \
  -o screenshot.png
```

Response is `image/png` on success (header `X-Json-Bytes` reports the
normalized payload size). Errors come back as JSON: `400` invalid/empty
body, `413` over `MAX_JSON_BYTES` (default 8MB), `500` if `adb`/`am start`
or the screenshot itself fails.

`GET /api/health` reports adb device state.

### Full-page screenshots (scrolling content)

A single `screencap` only captures the visible viewport — if the JSON tree
is taller than one screen, everything below the fold is missing. Add
`?full=1` to capture the whole scrollable page instead:

```bash
curl -X POST -H "Content-Type: application/json" \
  -d @big-payload.json \
  "http://127.0.0.1:8500/api/json?full=1" \
  -o full-screenshot.png
```

This needs Pillow (not in stdlib) — run the server with the bundled venv:

```bash
python3 -m venv .venv && .venv/bin/pip install -r requirements.txt
.venv/bin/python3 json_screenshot_api.py
```

Without Pillow available, `?full=1` returns `501` (plain `/api/json`
single-shot mode still works with stdlib alone).

**How it works:** screenshots, scrolls, and stitches in a loop —

1. Scrolls to the top first (defensive: the app already resets scroll on
   every fresh payload, but this guards against any other stale state).
2. Repeatedly: `input swipe` to scroll down one screen, `screencap`, then
   find how many new rows of content appeared by comparing a thin band
   against the previous shot at every candidate offset and picking the
   best pixel match.
3. Stops when a swipe changes nothing (reached the bottom) or after
   `MAX_SCROLLS` (default 25).
4. Stitches the unique bands into one tall image.

**The one non-obvious bug this hit:** the alignment search must never
compare against the status bar or the system gesture-nav pill — both are
pixel-identical across every screenshot, so a naive search "matches" them
almost anywhere in a mostly-dark UI (near-zero diff score) and picks the
wrong offset, producing a stitched image with the nav pill duplicated
several times. Fixed by confining both the comparison strips and the
appended bands to the window between `TOP_MARGIN_FRAC`/`BOTTOM_MARGIN_FRAC`
(12%/6% of screen height by default), which comfortably excludes both.

## How it works

1. Validates the POST body as JSON, then re-serializes it (`json.dumps`,
   `ensure_ascii=True`) for safe transport.
2. Invokes `adb -s emulator-5554 shell am start -W -a android.intent.action.VIEW
   -d 'jsonviewer://open' --es json '<payload>' com.cuttlefish.jsonviewer/.MainActivity`,
   wrapping the JSON in POSIX single quotes (`adb shell` re-parses its
   argument through a shell *on the device* — see the app README for why
   this matters for anything containing double quotes).
3. Sleeps `RENDER_WAIT_SEC` (default 0.9s) so the WebView finishes
   building the tree after the activity reports idle.
4. `adb exec-out screencap -p` and streams the PNG straight back as the
   HTTP response body — no intermediate file on the device or host.

## Config (env vars)

| Var | Default |
|---|---|
| `ADB_DEVICE` | `emulator-5554` |
| `ANDROID_HOME` / `ADB` | `/opt/homebrew/share/android-commandlinetools` (+ `platform-tools/adb`) |
| `JSON_VIEWER_COMPONENT` | `com.cuttlefish.jsonviewer/.MainActivity` |
| `JSON_VIEWER_DEEPLINK` | `jsonviewer://open` |
| `PORT` | `8500` |
| `MAX_JSON_BYTES` | `8388608` (8MB) |
| `RENDER_WAIT_SEC` | `0.9` |
| `SCROLL_SETTLE_SEC` (full-page only) | `0.35` |
| `MAX_SCROLLS` (full-page only) | `25` |
