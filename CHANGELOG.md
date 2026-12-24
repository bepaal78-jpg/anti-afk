# Changelog

All notable changes to this project are documented here.
Format based on [Keep a Changelog](https://keepachangelog.com/en/1.1.0/), versioning follows [SemVer](https://semver.org/).

## [v1.0.0] - 2026-12-24

### Added
- Windows desktop GUI built with zero external dependencies (Python stdlib `tkinter` + `ctypes` + `winsound`).
- Hardware-scancode keyboard simulation (`SendInput` with `KEYEVENTF_SCANCODE`) for `W`, `A`, `S`, `D`, `Space`, and optional extra keys.
- OS-backed cryptographic randomness (`random.SystemRandom`) with non-uniform wait and hold distributions and optional natural 2-key combos (never opposite directions).
- Interactive mechanical keycap visualizer that highlights pressed keys live in emerald.
- Click-through, non-activating floating in-game HUD overlay (`WS_EX_LAYERED | WS_EX_TRANSPARENT | WS_EX_TOOLWINDOW | WS_EX_NOACTIVATE`) with configurable mode, corner, opacity, and preview.
- Global Start/Stop hotkey (`F6` default, configurable `F6`–`F12`) and `F9` emergency stop.
- Quick presets (`Dezent`, `Standard`, `Aktiv`), optional auto-stop timer (`15`–`120` min) with live remaining readout, serialized acoustic toggle feedback, dynamic taskbar/titlebar status icon, and Top-6 session distribution chart with capped 200-line activity log.
- Keyboard-accessible custom Canvas widgets with WCAG 2.1 AA contrast ratios.
- Automated `unittest` regression suite (`tests/test_anti_afk.py`) and SHA-pinned GitHub Actions CI & Release workflows.

### Security & Hardening
- Enforced `LOAD_LIBRARY_SEARCH_SYSTEM32` (`winmode=0x800`) on all Win32 `WinDLL` loads (including `dwmapi.dll`) to prevent DLL sideloading when run elevated.
- Safe non-Windows module imports (`input_sim.py` / `anti_afk.py`) for cross-platform CI testing.
- Strict JSON validation rejecting `NaN`/`Infinity`, wrong types, unhashable values, emojis, and control characters.
- Per-session stop events and generation-tagged UI event queue to eliminate dual-worker and stale emergency-stop races.
- Exact physical `(scancode, extended)` release tracking so keys never stick across keyboard-layout changes.
- Atomic config persistence via temp file + `os.replace()`.
