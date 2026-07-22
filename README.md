# JSON Deeplink Viewer

A minimal Android app that receives a JSON string via deeplink and displays
it in an interactive tree editor — view, edit, add/delete fields, format,
minify, and copy. Built to test long-payload deeplinks against the
[Cuttlefish](https://github.com/asosa9991/cuttlefish-service) emulator.

## How the deeplink works

The app registers an intent-filter for `jsonviewer://open`. The JSON payload
itself travels as an **intent extra** (`--es json '...'`), not a URI query
parameter — a query param would need URL-encoding and hits practical URI
length limits well before a "long" JSON string does. The deeplink URI still
exists so the same intent-filter is reachable from links/other apps; if the
URI itself has `?json=<url-encoded>`, that's honored as a fallback.

```bash
adb shell am start -a android.intent.action.VIEW \
  -d 'jsonviewer://open' \
  --es json '{"hello":"world"}' \
  com.cuttlefish.jsonviewer/.MainActivity
```

**Quoting long/complex JSON through `adb shell`:** `adb shell` concatenates
all its arguments into one string and re-parses it through a shell *on the
device*, so a JSON payload containing double quotes gets torn apart by that
second parse if you don't account for it. Build the whole remote command as
a single locally-quoted string with the JSON wrapped in POSIX single quotes
(escaping any embedded `'` as `'\''`), then pass that as **one** argument to
`adb shell`:

```bash
JSON_ESCAPED=$(sed "s/'/'\\\\''/g" payload.json)
adb shell "am start -a android.intent.action.VIEW -d 'jsonviewer://open' --es json '${JSON_ESCAPED}' com.cuttlefish.jsonviewer/.MainActivity"
```

Tested with a 26KB payload (400-item array, deep nesting, unicode) — renders
correctly.

## The editor

A single self-contained `assets/editor.html` (vanilla JS/CSS, no CDN, no
network access — works fully offline in the WebView):

- Collapsible tree, syntax-colored by type, lazy-rendered (nodes at depth ≥2
  don't build their DOM until expanded — keeps large payloads responsive)
- Click any value or key to edit inline; Enter commits, Escape cancels
- `+` adds a field/item to an object/array, `×` deletes a node
- Toolbar: Expand/Collapse all, Raw ↔ Tree toggle (with Format/Minify/Apply
  in raw mode), Copy (via a hidden-textarea `execCommand` fallback, since
  `navigator.clipboard` isn't available on a `file://` WebView origin)
- Empty state shows the exact `adb` command when no JSON has arrived yet

The app already running (`singleTask` launch mode) re-invokes the same
deeplink command to load new JSON without restarting.

## Build

Requires JDK 17, Android SDK (platform 34, build-tools 34.0.0), Gradle —
all installable via Homebrew with no `sudo`:

```bash
brew install openjdk@17 gradle
brew install --cask android-commandlinetools
export ANDROID_HOME=/opt/homebrew/share/android-commandlinetools
yes | sdkmanager --sdk_root="$ANDROID_HOME" --licenses
sdkmanager --sdk_root="$ANDROID_HOME" "platform-tools" "platforms;android-34" "build-tools;34.0.0"
```

```bash
export JAVA_HOME=/opt/homebrew/opt/openjdk@17
./gradlew assembleDebug
# → app/build/outputs/apk/debug/app-debug.apk
```

## Deploy to Cuttlefish

```bash
export ANDROID_HOME=/opt/homebrew/share/android-commandlinetools
export PATH="$ANDROID_HOME/platform-tools:$PATH"

adb connect <CUTTLEFISH_IP>:6520
adb -s <CUTTLEFISH_IP>:6520 install -r app/build/outputs/apk/debug/app-debug.apk
```

Then invoke the deeplink as shown above against `-s <CUTTLEFISH_IP>:6520`.
