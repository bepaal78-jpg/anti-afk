<h1 align="center">Anti-AFK</h1>

<p align="center"><strong>Lightweight Windows utility that sends randomized WASD &amp; Space hardware scancodes with a click-through in-game HUD overlay — zero external dependencies.</strong></p>

<p align="center">
  <a href="https://github.com/bepaal78-jpg/anti-afk/actions/workflows/ci.yml"><img alt="CI" src="https://github.com/bepaal78-jpg/anti-afk/actions/workflows/ci.yml/badge.svg"></a>
  <a href="https://github.com/bepaal78-jpg/anti-afk/releases/latest"><img alt="Release" src="https://img.shields.io/github/v/release/bepaal78-jpg/anti-afk?display_name=tag"></a>
  <a href="LICENSE"><img alt="License: MIT" src="https://img.shields.io/badge/license-MIT-22c55e"></a>
  <img alt="Platform: Windows" src="https://img.shields.io/badge/platform-Windows%2010%2F11-2563eb">
  <img alt="Python 3.10+" src="https://img.shields.io/badge/python-3.10%2B-3776ab">
  <img alt="Dependencies: None" src="https://img.shields.io/badge/runtime%20deps-0%20(stdlib%20only)-16a34a">
</p>

<p align="center">
  <img src="docs/images/hero-active.webp" alt="Anti-AFK main window running with W and D keycaps glowing emerald" width="460">
</p>

Built exclusively with the Python standard library (`tkinter`, `ctypes`, `winsound`), **Anti-AFK** presses `W`, `A`, `S`, `D`, `Space`, and optional extra keys using OS cryptographic randomness (`random.SystemRandom`) and Win32 `SendInput` hardware scancodes so games using DirectInput / RawInput register input reliably. Toggle globally with **F6** and trigger an instant emergency release with **F9**. *(Note: the desktop UI labels are currently in German.)*

## Showcase

<table>
  <tr>
    <td width="50%" align="center"><img src="docs/images/overlay-hud.webp" alt="Click-through floating HUD overlay pill showing active key combination and progress bar"></td>
    <td width="50%" align="center"><img src="docs/images/control-idle.webp" alt="Anti-AFK main window in idle state with clickable WASD and Space keycaps"></td>
  </tr>
  <tr>
    <td><strong>Click-through HUD overlay</strong> — floats above windowed or borderless fullscreen games without stealing focus or blocking mouse clicks.</td>
    <td><strong>Interactive keycap cluster</strong> — click or press Space on <code>W A S D</code> / <code>LEERTASTE</code> to toggle keys; active presses glow emerald in real time.</td>
  </tr>
  <tr>
    <td width="50%" align="center"><img src="docs/images/settings.webp" alt="Settings tab with timing ranges, overlay options, hotkey selector, auto-stop timer, and sound toggle"></td>
    <td width="50%" align="center"><img src="docs/images/history.webp" alt="History tab showing Top-6 key distribution chart and dark-themed activity log"></td>
  </tr>
  <tr>
    <td><strong>Full customization</strong> — adjust random pauses, hold durations, combos, hotkey (<code>F6</code>–<code>F12</code>), overlay corner/opacity, sound, and auto-stop timer.</td>
    <td><strong>Live session analytics</strong> — Top-6 bar chart sorted by press count plus a capped 200-line activity log with one-click reset.</td>
  </tr>
</table>

## Features

- **Hardware-scancode input**: sends Win32 `SendInput` with `KEYEVENTF_SCANCODE` and tracks exact physical `(scancode, extended)` pairs so keys release cleanly even if the keyboard layout changes mid-hold.
- **Unpredictable timing**: uses `random.SystemRandom()` with mixed uniform/triangular distributions for waits (`0.2 s`–`86400 s`) and holds (`30 ms`–`60000 ms`; Space uses shorter jump taps within bounds).
- **Natural 2-key combos**: optionally presses two staggered keys (e.g., `W + D` or `W + Space`), never opposite directions (`W + S` or `A + D`).
- **Always-visible status feedback**: emerald pulsing header banner, dynamic taskbar/titlebar status icon, serialized acoustic ON/OFF/emergency chimes, and click-through floating overlay (`WS_EX_LAYERED | WS_EX_TRANSPARENT | WS_EX_TOOLWINDOW | WS_EX_NOACTIVATE`).
- **UIPI / blocked-input detection**: checks `SendInput` return values and surfaces an amber warning with the Win32 error code if an elevated window blocks input.
- **Quick presets & auto-stop**: one-click *Dezent* (`8–28 s`), *Standard* (`2–15 s`), and *Aktiv* (`1–6 s`) profiles plus optional `15 / 30 / 60 / 120 min` auto-stop timer with live remaining time.
- **Supply-chain & Win32 hardening**: zero runtime dependencies, `LOAD_LIBRARY_SEARCH_SYSTEM32` (`winmode=0x800`) on all `WinDLL` loads, strict JSON config validation (rejecting `NaN`/`Infinity`, wrong types, emojis, and control chars), atomic config writes, and per-session stop events preventing dual-worker or stale-UI races.
- **Accessible dark UI**: per-monitor DPI aware, native Windows 10/11 dark title bar, keyboard-focusable Canvas controls, and WCAG 2.1 AA contrast ratios.

## Download

Download the portable Windows archive from [**Releases**](https://github.com/bepaal78-jpg/anti-afk/releases/latest):

1. Extract `AntiAFK-vX.Y.Z-windows-portable.zip`.
2. Verify the checksum (optional):
   ```powershell
   Get-FileHash .\AntiAFK-v1.0.0-windows-portable.zip -Algorithm SHA256
   ```
   Compare against `SHA256SUMS.txt` attached to the release.
3. Double-click `Start_AntiAFK.bat` (requires Python 3.10+ with `tkinter`).

> **Note**: If a target game runs with Administrator privileges, Windows UIPI blocks non-elevated `SendInput`. Right-click `Start_AntiAFK.bat` → *Run as administrator*. Exclusive fullscreen games may hide desktop overlays; use windowed / borderless fullscreen or rely on the acoustic toggle chimes.

## Run from Source

```bash
git clone https://github.com/bepaal78-jpg/anti-afk.git
cd anti-afk
python anti_afk.py
```

Or check the version / CLI help:

```bash
python anti_afk.py --version
python anti_afk.py --help
```

## Usage & Controls

| Shortcut / Control | Action |
| :--- | :--- |
| `F6` (default) | Global Start / Stop toggle (configurable to `F6`, `F7`, `F8`, `F10`, `F11`, `F12`) |
| `F9` | Global Emergency Stop — cancels session and releases all held keys immediately |
| Click / `Space` / `Enter` on keycap | Enable or disable `W`, `A`, `S`, `D`, or `LEERTASTE` |
| Extra-Tasten field | Optional comma/semicolon-separated keys (up to 24 tokens / 256 chars, e.g., `R, E`, digits, arrow names, `SHIFT`, `CTRL`, `TAB`) |

### Configuration (`config.json`)

Settings are saved atomically to `config.json` next to the script (git-ignored). See [`config.example.json`](config.example.json) for defaults:

| Key | Default | Description |
| :--- | :--- | :--- |
| `use_w` / `use_a` / `use_s` / `use_d` / `use_space` | `true` | Toggle core movement and jump keys |
| `extra_keys` | `""` | Additional keys (e.g., `"R, E"`) |
| `min_wait_sec` / `max_wait_sec` | `2.0` / `15.0` | Random pause range between actions (`0.2`–`86400` s) |
| `min_hold_ms` / `max_hold_ms` | `120` / `850` | Random key hold duration (`30`–`60000` ms) |
| `allow_combos` | `true` | Allow occasional staggered 2-key combos (never opposite pairs) |
| `start_countdown` | `true` | 3-second countdown before first input |
| `toggle_hotkey` | `"F6"` | Global toggle hotkey (`F6`, `F7`, `F8`, `F10`, `F11`, `F12`) |
| `overlay_mode` | `"active_only"` | HUD visibility: `active_only`, `always`, or `off` |
| `overlay_position` | `"top_right"` | Screen corner: `top_right`, `top_left`, `bottom_right`, `bottom_left` |
| `overlay_opacity` | `0.9` | HUD opacity (`0.45`–`1.0`) |
| `sound_enabled` | `true` | Acoustic ON / OFF / emergency chimes |
| `always_on_top` | `false` | Keep main window above other windows |
| `auto_stop_minutes` | `0` | Optional auto-stop timer (`0`, `15`, `30`, `60`, `120`) |

## Development

```bash
python -m compileall -q anti_afk.py input_sim.py overlay.py ui_widgets.py tests
python -m unittest discover -s tests -v
```

| File | Responsibility |
| :--- | :--- |
| [`anti_afk.py`](anti_afk.py) | Main Tkinter GUI, CLI flags, settings validation/persistence, randomizer, worker loop, and hotkey listener |
| [`input_sim.py`](input_sim.py) | Win32 `SendInput` scancode simulator, DPI/DWM/overlay helpers, non-Windows CI-safe guard |
| [`overlay.py`](overlay.py) | Click-through, non-activating floating HUD pill overlay with dynamic text fitting |
| [`ui_widgets.py`](ui_widgets.py) | Custom Canvas widgets (`RoundedButton`, `ToggleSwitch`, `KeycapWidget`, `StatusDot`, `SmoothProgressBar`) & icon generator |
| [`Start_AntiAFK.bat`](Start_AntiAFK.bat) | Windows launcher preferring `pyw`/`pythonw` with clear error fallback |
| [`tests/test_anti_afk.py`](tests/test_anti_afk.py) | Cross-platform unit and regression test suite (`unittest`, zero external deps) |

## Privacy

Anti-AFK runs **100% locally** on your machine. It collects no telemetry, sends no network requests, creates no accounts, and stores only your settings locally in `config.json`.

## Contributing

Contributions are welcome — see [`CONTRIBUTING.md`](CONTRIBUTING.md), [`CODE_OF_CONDUCT.md`](CODE_OF_CONDUCT.md), and [`SECURITY.md`](SECURITY.md).

## License

Released under the [MIT License](LICENSE).
