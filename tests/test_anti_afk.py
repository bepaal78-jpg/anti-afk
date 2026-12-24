"""Comprehensive unit and regression tests for Anti-AFK.

Runs cleanly on Windows, Linux, and macOS (pure logic tests never fire real OS
keystrokes; Tkinter UI tests run automatically when a display/Tk is available).
"""

from __future__ import annotations

import importlib
import json
import math
import os
import sys
import tempfile
import threading
import time
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import anti_afk
import input_sim

try:
    import tkinter as tk
    from ui_widgets import THEME, KeycapWidget, RoundedButton, ToggleSwitch, make_status_icon
    from overlay import OVERLAY_POSITIONS, StatusOverlay

    HAS_TK = True
except ImportError:
    HAS_TK = False


def _can_create_tk() -> bool:
    if not HAS_TK:
        return False
    try:
        r = tk.Tk()
        r.withdraw()
        r.destroy()
        return True
    except tk.TclError:
        return False


TK_AVAILABLE = _can_create_tk()


def _wcag_contrast(hex1: str, hex2: str) -> float:
    def lum(h: str) -> float:
        h = h.lstrip("#")
        rgb = [int(h[i : i + 2], 16) / 255.0 for i in (0, 2, 4)]
        lin = [c / 12.92 if c <= 0.03928 else ((c + 0.055) / 1.055) ** 2.4 for c in rgb]
        return 0.2126 * lin[0] + 0.7152 * lin[1] + 0.0722 * lin[2]

    l1, l2 = lum(hex1), lum(hex2)
    hi, lo = max(l1, l2), min(l1, l2)
    return (hi + 0.05) / (lo + 0.05)


class InputSimTests(unittest.TestCase):
    def test_normalize_key_name(self) -> None:
        self.assertEqual(input_sim.normalize_key_name(" "), "SPACE")
        self.assertEqual(input_sim.normalize_key_name("Leertaste"), "SPACE")
        self.assertEqual(input_sim.normalize_key_name("spacebar"), "SPACE")
        self.assertEqual(input_sim.normalize_key_name("strg"), "CTRL")
        self.assertEqual(input_sim.normalize_key_name("lctrl"), "CTRL")
        self.assertEqual(input_sim.normalize_key_name("lshift"), "SHIFT")
        self.assertEqual(input_sim.normalize_key_name("ß"), "ß")
        self.assertEqual(input_sim.normalize_key_name("  w "), "W")

    def test_resolve_scancode_rejects_emoji_and_control_chars(self) -> None:
        self.assertIsNone(input_sim.resolve_scancode("\U0001f600"))
        self.assertIsNone(input_sim.resolve_scancode("\x00"))
        self.assertIsNone(input_sim.resolve_scancode("\n"))
        self.assertIsNone(input_sim.resolve_scancode("\t"))
        self.assertIsNone(input_sim.resolve_scancode("\x7f"))

    def test_resolve_scancode_core_keys(self) -> None:
        self.assertEqual(input_sim.resolve_scancode("W"), (0x11, False))
        self.assertEqual(input_sim.resolve_scancode("A"), (0x1E, False))
        self.assertEqual(input_sim.resolve_scancode("S"), (0x1F, False))
        self.assertEqual(input_sim.resolve_scancode("D"), (0x20, False))
        self.assertEqual(input_sim.resolve_scancode("SPACE"), (0x39, False))
        self.assertEqual(input_sim.resolve_scancode("UP"), (0x48, True))

    def test_resolve_scancode_rejects_shifted_vkkeyscan(self) -> None:
        if not input_sim.IS_WINDOWS:
            self.skipTest("Windows-only VkKeyScanW test")
        # '!' requires Shift modifier (high byte != 0)
        with mock.patch.object(input_sim.user32, "VkKeyScanW", return_value=0x0131):
            self.assertIsNone(input_sim.resolve_scancode("!"))

    def test_resolve_scancode_german_eszett(self) -> None:
        if not input_sim.IS_WINDOWS:
            self.skipTest("Windows-only VkKeyScanW test")
        with mock.patch.object(input_sim.user32, "VkKeyScanW", return_value=0x00DB):
            with mock.patch.object(input_sim.user32, "MapVirtualKeyW", return_value=0x0C):
                self.assertEqual(input_sim.resolve_scancode("ß"), (0x0C, False))

    def test_key_sender_alias_and_layout_change_release(self) -> None:
        sender = input_sim.KeySender(dry_run=True)
        sent: list[tuple[int, bool, bool]] = []

        def fake_send(sc: int, ext: bool, key_up: bool) -> bool:
            sent.append((sc, ext, key_up))
            return True

        sender._send_scancode = fake_send  # type: ignore[method-assign]

        # CTRL and LCTRL normalize identically — single hold, single release
        self.assertTrue(sender.press("CTRL"))
        self.assertTrue(sender.press("LCTRL"))
        self.assertEqual(sender.held_keys, {"CTRL"})
        self.assertTrue(sender.release("CTRL"))
        self.assertEqual(sender.held_keys, set())
        self.assertEqual(sent, [(0x1D, False, False), (0x1D, False, True)])

        # Simulate layout change while holding a dynamically resolved key
        sent.clear()
        with mock.patch.object(input_sim, "resolve_scancode", return_value=(0x28, False)):
            self.assertTrue(sender.press("ä"))
        with mock.patch.object(input_sim, "resolve_scancode", return_value=(0x27, False)):
            sender.release_all()
        self.assertEqual(sent, [(0x28, False, False), (0x28, False, True)])

    def test_make_overlay_clickthrough_returns_false_on_failure(self) -> None:
        if not input_sim.IS_WINDOWS:
            self.assertFalse(input_sim.make_overlay_clickthrough(12345))
            return
        with mock.patch.object(input_sim, "_get_window_long", return_value=0):
            with mock.patch.object(input_sim, "_set_window_long", return_value=0):
                with mock.patch.object(input_sim.user32, "SetWindowPos", return_value=0):
                    self.assertFalse(input_sim.make_overlay_clickthrough(12345))

    def test_non_windows_import_safe(self) -> None:
        try:
            with mock.patch.object(sys, "platform", "linux"):
                reloaded = importlib.reload(input_sim)
                self.assertFalse(reloaded.IS_WINDOWS)
                self.assertEqual(reloaded.normalize_key_name("leertaste"), "SPACE")
                self.assertIsNone(reloaded.resolve_scancode("ö"))
                self.assertFalse(reloaded.is_key_currently_down(reloaded.VK_F6))
                self.assertFalse(reloaded.is_running_as_admin())
        finally:
            importlib.reload(input_sim)

    def test_win64_input_struct_size(self) -> None:
        if not input_sim.IS_WINDOWS:
            self.skipTest("Windows-only struct ABI test")
        import ctypes, struct

        expected = 40 if struct.calcsize("P") * 8 == 64 else 28
        self.assertEqual(ctypes.sizeof(input_sim.INPUT), expected)


class SettingsAndGeneratorTests(unittest.TestCase):
    def test_parse_german_float(self) -> None:
        self.assertAlmostEqual(anti_afk.parse_german_float("2,5"), 2.5)
        self.assertAlmostEqual(anti_afk.parse_german_float("1.000,5"), 1000.5)
        self.assertAlmostEqual(anti_afk.parse_german_float("3.25"), 3.25)
        for bad in ("", "nan", "inf", "-inf", "1e309", "abc"):
            with self.assertRaises(ValueError, msg=bad):
                anti_afk.parse_german_float(bad)

    def test_load_settings_sanitizes_malformed_json(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            cfg = Path(tmp) / "config.json"

            # Non-dict JSON root
            cfg.write_text("[1, 2, 3]", encoding="utf-8")
            self.assertEqual(anti_afk.load_settings(cfg), anti_afk.Settings())

            # Wrong types, unhashable types, booleans-as-numbers, negative bounds, NaN/Inf
            malformed = (
                '{"overlay_opacity": "abc", "overlay_mode": [], "overlay_position": {}, '
                '"toggle_hotkey": [], "extra_keys": null, "use_w": "false", '
                '"min_wait_sec": -5, "max_wait_sec": -10, "min_hold_ms": true, '
                '"max_hold_ms": 999999, "auto_stop_minutes": -1}'
            )
            cfg.write_text(malformed, encoding="utf-8")
            s = anti_afk.load_settings(cfg)
            self.assertEqual(s.overlay_opacity, 0.90)
            self.assertEqual(s.overlay_mode, "active_only")
            self.assertEqual(s.overlay_position, "top_right")
            self.assertEqual(s.toggle_hotkey, "F6")
            self.assertEqual(s.extra_keys, "")
            self.assertTrue(s.use_w)
            self.assertEqual(s.min_wait_sec, anti_afk.MIN_WAIT_SEC)
            self.assertEqual(s.max_wait_sec, anti_afk.MIN_WAIT_SEC)
            self.assertEqual(s.min_hold_ms, 120)
            self.assertEqual(s.max_hold_ms, anti_afk.MAX_HOLD_MS)
            self.assertEqual(s.auto_stop_minutes, 0)

            # Reject JSON NaN / Infinity
            cfg.write_text('{"min_wait_sec": NaN, "max_wait_sec": Infinity}', encoding="utf-8")
            self.assertEqual(anti_afk.load_settings(cfg), anti_afk.Settings())

    def test_save_settings_atomic_roundtrip(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            cfg = Path(tmp) / "config.json"
            s = anti_afk.Settings(toggle_hotkey="F10", min_wait_sec=3.5, auto_stop_minutes=30)
            self.assertTrue(anti_afk.save_settings(s, cfg))
            loaded = anti_afk.load_settings(cfg)
            self.assertEqual(loaded, s)
            # No leftover temp files
            leftovers = list(Path(tmp).glob(".anti_afk_*.tmp"))
            self.assertEqual(leftovers, [])

    def test_random_action_generator_bounds_and_no_opposites(self) -> None:
        gen = anti_afk.RandomActionGenerator()
        keys = ["W", "A", "S", "D", "SPACE", "R"]
        for _ in range(500):
            chosen = gen.choose_keys(keys, allow_combos=True)
            self.assertTrue(1 <= len(chosen) <= 2)
            self.assertEqual(len(chosen), len(set(chosen)))
            if len(chosen) == 2:
                self.assertNotIn(frozenset(chosen), anti_afk.OPPOSITE_PAIRS)
            for k in chosen:
                h = gen.choose_hold_seconds(k, 120, 850)
                self.assertTrue(0.119 <= h <= 0.851, h)
            w = gen.choose_wait_seconds(2.0, 15.0)
            self.assertTrue(2.0 <= w <= 15.0, w)
        # Non-finite safety guard
        self.assertEqual(gen.choose_wait_seconds(math.nan, math.inf), anti_afk.MIN_WAIT_SEC)

    def test_chime_player_serializes_threads(self) -> None:
        player = anti_afk._ChimePlayer()
        active = 0
        max_active = 0
        lock = threading.Lock()

        def fake_beep(_freq: int, _dur: int) -> None:
            nonlocal active, max_active
            with lock:
                active += 1
                max_active = max(max_active, active)
            time.sleep(0.01)
            with lock:
                active -= 1

        fake_ws = SimpleNamespace(Beep=fake_beep)
        with mock.patch.object(anti_afk, "winsound", fake_ws):
            for _ in range(10):
                player.play("on", True)
            time.sleep(0.15)
        self.assertEqual(max_active, 1)

    def test_extra_keys_bounded_and_deduplicated(self) -> None:
        s = anti_afk.Settings(extra_keys=",".join(["R"] * 1000))
        self.assertEqual(s.enabled_keys(), ["W", "A", "S", "D", "SPACE", "R"])


@unittest.skipUnless(TK_AVAILABLE, "Tkinter display unavailable")
class GuiAndOverlayTests(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self._orig_cfg = anti_afk.CONFIG_PATH
        anti_afk.CONFIG_PATH = Path(self._tmp.name) / "config.json"
        self.root = tk.Tk()
        self.root.withdraw()
        self.app = anti_afk.AntiAFKApp(self.root)
        self.app.sender = input_sim.KeySender(dry_run=True)

    def tearDown(self) -> None:
        try:
            self.app._on_close()
        except Exception:
            pass
        anti_afk.CONFIG_PATH = self._orig_cfg
        self._tmp.cleanup()

    def test_wcag_contrast_ratios(self) -> None:
        self.assertGreaterEqual(_wcag_contrast(THEME["text_dim"], THEME["surface"]), 4.5)
        self.assertGreaterEqual(_wcag_contrast(THEME["text_dim"], THEME["surface_alt"]), 4.5)
        self.assertGreaterEqual(_wcag_contrast(THEME["text_muted"], THEME["surface"]), 4.5)
        self.assertGreaterEqual(_wcag_contrast("#ffffff", THEME["accent"]), 4.5)
        self.assertGreaterEqual(_wcag_contrast("#ffffff", THEME["red"]), 4.5)

    def test_widget_destroy_safety_and_button_drag(self) -> None:
        var = tk.BooleanVar(value=False)
        sw = ToggleSwitch(self.root, var)
        kc = KeycapWidget(self.root, "W", var)
        var.set(True)
        sw.destroy()
        kc.destroy()
        # Mutating BooleanVar after destroy must not raise TclError
        var.set(False)

        calls = 0

        def on_click() -> None:
            nonlocal calls
            calls += 1

        btn = RoundedButton(self.root, "Test", on_click, width=80, height=32)
        btn.pack()
        btn.update_idletasks()
        with mock.patch.object(btn, "winfo_width", return_value=80), mock.patch.object(
            btn, "winfo_height", return_value=32
        ):
            # Release without prior press inside must not fire
            ev = SimpleNamespace(x=10, y=10)
            btn._on_release(ev)  # type: ignore[arg-type]
            self.assertEqual(calls, 0)
            # Press + release inside fires once
            btn._on_press(ev)  # type: ignore[arg-type]
            btn._on_release(ev)  # type: ignore[arg-type]
            self.assertEqual(calls, 1)
        # Keyboard focus enabled
        self.assertEqual(str(btn.cget("takefocus")), "1")
        btn.destroy()

    def test_validation_rejects_nan_and_switches_tab(self) -> None:
        self.app._switch_tab("control")
        self.app.var_min_wait.set("nan")
        with mock.patch.object(anti_afk.messagebox, "showerror") as err:
            self.assertIsNone(self.app._collect_settings())
            self.assertTrue(err.called)
        self.assertEqual(self.app._active_tab, "settings")

    def test_stale_queued_event_cannot_overwrite_emergency_stop(self) -> None:
        self.app._running = True
        gen = self.app._session_gen
        self.app._enqueue_ui(
            gen,
            lambda: self.app._set_visual_state("pressing", "ANTI-AFK: AN", "Drückt: W", 1.0, active_keys="W"),
        )
        with mock.patch.object(anti_afk, "play_chime"):
            self.app.stop(emergency=True)
        self.app._drain_ui_queue()
        self.assertEqual(self.app._ui_state, "emergency")
        self.assertEqual(self.app.banner_title.cget("text"), "NOT-AUS GESTOPPT")

    def test_rapid_stop_start_uses_distinct_stop_events(self) -> None:
        self.app.var_countdown.set(False)
        self.app.var_min_wait.set("0.5")
        self.app.var_max_wait.set("0.6")
        with mock.patch.object(anti_afk, "play_chime"):
            self.app.start()
            ev1 = self.app._stop_event
            gen1 = self.app._session_gen
            self.app.stop()
            self.app.start()
            ev2 = self.app._stop_event
            gen2 = self.app._session_gen
            self.assertTrue(ev1.is_set())
            self.assertFalse(ev2.is_set())
            self.assertIsNot(ev1, ev2)
            self.assertNotEqual(gen1, gen2)
            self.app.stop()

    def test_overlay_double_preview_restores_idle_and_off_cancels(self) -> None:
        ov = self.app.overlay
        ov.configure("active_only", "top_right", 0.9)
        ov.set_state("idle", "ANTI-AFK AUS", "Bereit")
        ov.show_preview("F6")
        ov.show_preview("F6")
        self.assertEqual(ov._saved_preview_state[0], "idle")  # type: ignore[index]
        ov.configure("off", "top_right", 0.9)
        self.assertFalse(ov._preview_active)
        self.assertFalse(ov._visible)

    def test_distribution_ranks_top_6_keeps_highest_extra_key(self) -> None:
        self.app._key_counts = {"W": 4, "A": 3, "S": 2, "D": 1, "SPACE": 5, "Q": 9, "E": 7}
        ranked = self.app._rank_distribution_keys()
        self.assertIn("Q", ranked)
        self.assertIn("E", ranked)
        self.assertEqual(ranked[0], "Q")
        self.assertEqual(len(ranked), 6)

    def test_clear_log_resets_counters_and_chart(self) -> None:
        self.app._action_count = 12
        self.app._key_counts = {"W": 12}
        self.app.stat_actions.configure(text="12")
        self.app._clear_log()
        self.assertEqual(self.app._action_count, 0)
        self.assertEqual(self.app._key_counts, {})
        self.assertEqual(self.app.stat_actions.cget("text"), "0")

    def test_make_status_icon(self) -> None:
        img = make_status_icon(THEME["green"], THEME["green_border"])
        self.assertEqual(img.width(), 32)
        self.assertEqual(img.height(), 32)

    def test_overlay_corners_and_no_excess_topmost_calls(self) -> None:
        ov = self.app.overlay
        with mock.patch("overlay.keep_overlay_topmost") as mock_top:
            ov.set_state("active", "ANTI-AFK AN", "Nächste Taste in 5,0 s", progress=0.5)
            ov.set_state("active", "ANTI-AFK AN", "Nächste Taste in 4,8 s", progress=0.52)
            ov.set_state("active", "ANTI-AFK AN", "Nächste Taste in 4,6 s", progress=0.55)
            self.assertEqual(mock_top.call_count, 1)
        for pos_key in OVERLAY_POSITIONS:
            ov.configure("always", pos_key, 0.85)
            self.root.update_idletasks()


if __name__ == "__main__":
    unittest.main()
