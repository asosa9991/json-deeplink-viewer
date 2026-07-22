# Setup requirements — JSON Deeplink Viewer (local/headless stack)

This document lists every piece of software needed to reproduce this setup
on a new machine: a headless Android emulator running the `json-deeplink-viewer`
app, plus a local REST API that posts JSON to it and returns a screenshot.

**Validated on:** macOS (Apple Silicon / arm64), Homebrew installed. If the
target server is Linux or Intel Mac, see "Porting notes" at the end —
the Android SDK/emulator itself supports both, but the install commands
below (Homebrew, `/opt/homebrew` paths) are macOS-specific.

No cloud account, Docker, or root/sudo access is required for anything below.

---

## 1. Java (JDK 17)

```bash
brew install openjdk@17
```

Use the **formula**, not `brew install --cask temurin@17` — the cask runs a
`sudo` installer that requires an interactive terminal and fails under
automation. The formula installs keg-only (no system-wide symlink needed);
just set `JAVA_HOME` when building/running (see §4).

Installed/validated version: `17.0.19`.

---

## 2. Android SDK command-line tools

```bash
brew install --cask android-commandlinetools
```

Installs to `/opt/homebrew/share/android-commandlinetools` (this becomes
`$ANDROID_HOME`). Provides `sdkmanager`, `avdmanager`, and later `adb`,
`emulator` once their packages are installed (next step).

Accept licenses (required before installing any packages):

```bash
export ANDROID_HOME=/opt/homebrew/share/android-commandlinetools
yes | sdkmanager --sdk_root="$ANDROID_HOME" --licenses
```

## 3. Android SDK packages

```bash
sdkmanager --sdk_root="$ANDROID_HOME" \
  "platform-tools" \
  "platforms;android-34" \
  "build-tools;34.0.0" \
  "emulator" \
  "system-images;android-34;google_apis;arm64-v8a"
```

Notes:
- `arm64-v8a` is for Apple Silicon / arm64 hosts. On an Intel host use
  `x86_64` instead (adjust the AVD creation command in §5 to match).
- `google_apis` (not `google_apis_playstore`) — includes the Google APIs
  stack but is not Play-Store-certified. Sufficient for this app (no Play
  Services dependency); swap if the target app under test needs Play
  Services.
- Validated versions: `build-tools;34.0.0`, `emulator` 36.6.11,
  platform-tools bundled with the above.

## 4. Gradle — no separate install needed

The repo ships its own pinned wrapper (`gradlew`, `gradle/wrapper/`) targeting
**Gradle 8.7** — do not rely on a system-wide `gradle` (a too-new global
version can be incompatible with the Android Gradle Plugin pinned in
`build.gradle.kts`: AGP `8.5.2` / Kotlin `1.9.24`). `./gradlew` downloads
8.7 itself on first run (needs internet once).

```bash
export JAVA_HOME=/opt/homebrew/opt/openjdk@17
cd json-deeplink-viewer
./gradlew assembleDebug
# -> app/build/outputs/apk/debug/app-debug.apk
```

## 5. Create + boot the headless AVD

```bash
avdmanager create avd \
  --name headless-pixel-9 \
  --package "system-images;android-34;google_apis;arm64-v8a" \
  --device "pixel_9"
# (answer "no" if asked to create a custom hardware profile)

"$ANDROID_HOME/emulator/emulator" -avd headless-pixel-9 -no-window -no-audio -no-boot-anim &
```

`-no-window` means literally no window is ever created — this is headless
by construction, not a mode toggle. The device will appear in `adb devices`
as `emulator-5554` (or `-5556`, `-5558`, ... if more than one is running).

Wait for boot before continuing:

```bash
export PATH="$ANDROID_HOME/platform-tools:$PATH"
adb -s emulator-5554 wait-for-device
until [ "$(adb -s emulator-5554 shell getprop sys.boot_completed | tr -d '\r')" = "1" ]; do sleep 2; done
```

## 6. Install the app

```bash
adb -s emulator-5554 install -r app/build/outputs/apk/debug/app-debug.apk
```

## 7. Python 3 + Pillow (for the local REST API)

Python 3 stdlib alone is enough for single-screenshot mode
(`POST /api/json`). Full-page scrolling capture (`?full=1`) needs Pillow,
which — on Homebrew's Python — must go in a virtualenv (PEP 668 blocks
`pip install` into the system interpreter):

```bash
cd local-server
python3 -m venv .venv
.venv/bin/pip install -r requirements.txt   # installs Pillow
```

## 8. Run the API

```bash
export ANDROID_HOME=/opt/homebrew/share/android-commandlinetools
.venv/bin/python3 json_screenshot_api.py
# listens on 127.0.0.1:8500
```

**If this needs to be reachable from outside the machine** (likely, on a
"server" rather than a personal laptop): `json_screenshot_api.py` currently
binds `127.0.0.1` only, hardcoded near the bottom of the file
(`ThreadingHTTPServer(("127.0.0.1", PORT), Handler)`). Change to `"0.0.0.0"`
and put a firewall/reverse proxy in front of it — there is no
authentication on this API as shipped.

---

## Smoke test

```bash
curl -s http://127.0.0.1:8500/api/health
# {"ok": true, "device": "emulator-5554"}

curl -s -X POST -H "Content-Type: application/json" \
  -d '{"hello":"world"}' \
  http://127.0.0.1:8500/api/json -o /tmp/test.png
file /tmp/test.png
# /tmp/test.png: PNG image data, 1080 x 2400, ...
```

---

## Repo / source

```bash
git clone https://github.com/asosa9991/json-deeplink-viewer.git
```

Everything above (app source, `editor.html`, `local-server/`, this file)
lives in that repo — nothing needs to be recreated from scratch, only
built and installed per the steps above.

---

## Ubuntu Linux (server) setup

Not yet run end-to-end on Ubuntu — this section adapts the validated macOS
steps above to `apt` + manually-installed SDK tools. Flag any deviation
back rather than silently working around it.

Target: Ubuntu 22.04 or 24.04 LTS. Match the system-image ABI to the
server's CPU: `x86_64` on a standard cloud VM, `arm64-v8a` on Graviton/ARM
instances.

### 1. Packages

```bash
sudo apt-get update
sudo apt-get install -y openjdk-17-jdk unzip curl python3 python3-venv python3-pip cpu-checker
```

### 2. KVM (hardware acceleration — without this the emulator still runs, just much slower)

```bash
sudo apt-get install -y qemu-kvm
sudo usermod -aG kvm "$USER"
# log out and back in for the group change to take effect, then:
kvm-ok    # must report "KVM acceleration can be used"
```

If this is a cloud VM, confirm nested virtualization is enabled at the
hypervisor level first (e.g. GCE needs `--enable-nested-virtualization` at
instance creation) — `kvm-ok` will fail regardless of the `usermod` above if
the host doesn't expose `/dev/kvm` at all.

### 3. Android SDK command-line tools

There's no Homebrew equivalent here — download the "Command line tools
only" zip for Linux from the official SDK page
(https://developer.android.com/studio#command-tools) and extract it into
the specific nested layout `sdkmanager` expects:

```bash
mkdir -p ~/android-sdk/cmdline-tools
cd ~/android-sdk/cmdline-tools
unzip ~/Downloads/commandlinetools-linux-*.zip
mv cmdline-tools latest   # sdkmanager only finds it at .../cmdline-tools/latest/

export ANDROID_HOME=$HOME/android-sdk
export PATH="$ANDROID_HOME/cmdline-tools/latest/bin:$ANDROID_HOME/platform-tools:$ANDROID_HOME/emulator:$PATH"
```

Persist those three `export` lines in `~/.bashrc` (or equivalent) — every
step below assumes them.

### 4. Accept licenses + install packages

Same commands as macOS §2–3, just with `x86_64` (or `arm64-v8a` on ARM
hosts) in place of the Mac's `arm64-v8a`:

```bash
yes | sdkmanager --sdk_root="$ANDROID_HOME" --licenses
sdkmanager --sdk_root="$ANDROID_HOME" \
  "platform-tools" "platforms;android-34" "build-tools;34.0.0" "emulator" \
  "system-images;android-34;google_apis;x86_64"
```

### 5. Gradle, AVD, install — identical to macOS §4–6

Same commands, with `system-images;android-34;google_apis;x86_64` and
`headless-pixel-9`/`pixel_9` as above. One addition for a headless Linux
server with no X server at all: the emulator's UI toolkit (Qt) still
initializes even with `-no-window`, and can fail without a display unless
told to run offscreen:

```bash
export QT_QPA_PLATFORM=offscreen
emulator -avd headless-pixel-9 -no-window -no-audio -no-boot-anim -gpu swiftshader_indirect &
```

`-gpu swiftshader_indirect` forces software rendering — the right choice
for a server with no real GPU. If `QT_QPA_PLATFORM=offscreen` alone isn't
enough on a given distro/image, fall back to running the whole emulator
under `xvfb-run` (`sudo apt-get install -y xvfb`,
`xvfb-run -a emulator -avd ...`).

### 6. Python + Pillow, run the API — identical to macOS §7–8

`python3-venv` was already installed in step 1, so `python3 -m venv .venv`
works without the extra package Ubuntu sometimes requires
(`python3.<X>-venv` if the base `python3-venv` doesn't cover the installed
minor version — check `python3 --version` and install the matching
`python3.<minor>-venv` package if `venv` creation fails).

### 7. Exposing the API remotely

This is the main thing that differs in intent from the Mac setup: on a
server you likely *want* `:8500` reachable from outside. Do both of:

- Edit `json_screenshot_api.py`'s last line to bind `"0.0.0.0"` instead of
  `"127.0.0.1"`.
- Open the port deliberately (`sudo ufw allow 8500/tcp`, or the cloud
  provider's firewall/security-group equivalent) — and note there is **no
  authentication** on this API as shipped, so scope the firewall rule to
  known IPs rather than `0.0.0.0/0` unless that's acceptable for this use case.
