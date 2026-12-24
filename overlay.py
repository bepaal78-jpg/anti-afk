"""Click-through floating HUD status overlay for in-game Anti-AFK visibility.

Never steals focus, lets mouse clicks pass straight through, stays cleanly
above borderless/windowed games, and automatically hides when inactive
(unless set to 'always').
"""

from __future__ import annotations

import math
import tkinter as tk
from tkinter import font as tkfont
from typing import Optional, Tuple

from input_sim import keep_overlay_topmost, make_overlay_clickthrough
from ui_widgets import THEME, draw_rounded_rect

TRANSPARENT_KEY = "#010203"

OVERLAY_MODES = {
    "active_only": "Nur wenn aktiv",
    "always": "Immer sichtbar",
    "off": "Aus",
}

OVERLAY_POSITIONS = {
    "top_right": "Oben rechts",
    "top_left": "Oben links",
    "bottom_right": "Unten rechts",
    "bottom_left": "Unten links",
}


class StatusOverlay:
    """Floating pill HUD showing Anti-AFK state, active key press, and timer."""

    WIDTH = 304
    HEIGHT = 60
    MARGIN_X = 22
    MARGIN_Y = 22
    TASKBAR_OFFSET = 48

    def __init__(self, root: tk.Tk) -> None:
        self._root = root
        self._scale = max(1.0, root.winfo_fpixels("1i") / 96.0)
        self._win_w = int(round(self.WIDTH * self._scale))
        self._win_h = int(round(self.HEIGHT * self._scale))
        self._win: Optional[tk.Toplevel] = None
        self._canvas: Optional[tk.Canvas] = None
        self._visible = False
        self._hide_job: Optional[str] = None
        self._topmost_tick = 0

        self._mode = "active_only"
        self._position = "top_right"
        self._opacity = 0.90

        # Current real display state
        self._state = "idle"  # idle | countdown | active | pressing | emergency
        self._title = "ANTI-AFK AUS"
        self._subtitle = "F6 zum Starten"
        self._active_keys = ""
        self._progress = 0.0
        self._pulse_phase = 0.0
        self._preview_active = False
        self._saved_preview_state: Optional[Tuple[str, str, str, str, float]] = None

        self._title_font = tkfont.Font(family="Segoe UI", size=9, weight="bold")
        self._sub_font = tkfont.Font(family="Segoe UI", size=8)
        self._chip_font = tkfont.Font(family="Segoe UI", size=8, weight="bold")

    def configure(self, mode: str, position: str, opacity: float) -> None:
        self._mode = mode if mode in OVERLAY_MODES else "active_only"
        self._position = position if position in OVERLAY_POSITIONS else "top_right"
        self._opacity = max(0.45, min(1.0, opacity))

        if self._win is not None:
            try:
                self._win.attributes("-alpha", self._opacity)
            except tk.TclError:
                pass
            self._apply_geometry()

        if self._mode == "off":
            self._restore_preview_state_if_needed()
            self.hide()
        elif self._mode == "always":
            self.show()
            self._redraw()
        elif self._mode == "active_only" and self._state in ("idle", "emergency") and not self._preview_active:
            self.hide()

    def _restore_preview_state_if_needed(self) -> None:
        if self._preview_active and self._saved_preview_state is not None:
            self._state, self._title, self._subtitle, self._active_keys, self._progress = (
                self._saved_preview_state
            )
        self._saved_preview_state = None
        self._preview_active = False

    def _ensure_window(self) -> None:
        if self._win is not None:
            return

        win = tk.Toplevel(self._root)
        win.withdraw()
        win.overrideredirect(True)
        win.configure(bg=TRANSPARENT_KEY)
        win.attributes("-topmost", True)
        try:
            win.attributes("-transparentcolor", TRANSPARENT_KEY)
        except tk.TclError:
            pass
        try:
            win.attributes("-alpha", self._opacity)
        except tk.TclError:
            pass

        canvas = tk.Canvas(
            win,
            width=self._win_w,
            height=self._win_h,
            bg=TRANSPARENT_KEY,
            highlightthickness=0,
            bd=0,
        )
        canvas.pack(fill="both", expand=True)

        self._win = win
        self._canvas = canvas
        self._apply_geometry()
        win.update_idletasks()
        make_overlay_clickthrough(win.winfo_id())

    def _apply_geometry(self) -> None:
        if self._win is None:
            return
        sw = self._root.winfo_screenwidth()
        sh = self._root.winfo_screenheight()
        mx = int(round(self.MARGIN_X * self._scale))
        my = int(round(self.MARGIN_Y * self._scale))
        tb = int(round(self.TASKBAR_OFFSET * self._scale))
        if self._position == "top_left":
            x, y = mx, my
        elif self._position == "bottom_left":
            x, y = mx, max(0, sh - self._win_h - my - tb)
        elif self._position == "bottom_right":
            x, y = max(0, sw - self._win_w - mx), max(0, sh - self._win_h - my - tb)
        else:  # top_right
            x, y = max(0, sw - self._win_w - mx), my
        self._win.geometry(f"{self._win_w}x{self._win_h}+{x}+{y}")

    def show(self, redraw: bool = True) -> None:
        self._ensure_window()
        self._cancel_hide()
        if self._win is None:
            return
        if not self._visible:
            self._apply_geometry()
            self._win.deiconify()
            self._win.update_idletasks()
            make_overlay_clickthrough(self._win.winfo_id())
            self._visible = True
            keep_overlay_topmost(self._win.winfo_id())
        if redraw:
            self._redraw()

    def hide(self) -> None:
        self._cancel_hide()
        if self._win is not None and self._visible:
            self._win.withdraw()
            self._visible = False

    def _cancel_hide(self) -> None:
        if self._hide_job is not None:
            try:
                self._root.after_cancel(self._hide_job)
            except tk.TclError:
                pass
            self._hide_job = None

    def _schedule_hide(self, delay_ms: int) -> None:
        self._cancel_hide()

        def do_hide() -> None:
            self._hide_job = None
            if self._mode != "always" and self._state in ("idle", "emergency"):
                self.hide()

        self._hide_job = self._root.after(delay_ms, do_hide)

    def set_state(
        self,
        state: str,
        title: str,
        subtitle: str = "",
        active_keys: str = "",
        progress: float = 0.0,
        flash_ms: int = 0,
    ) -> None:
        self._saved_preview_state = None
        self._preview_active = False
        self._state = state
        self._title = title
        self._subtitle = subtitle
        self._active_keys = active_keys
        self._progress = max(0.0, min(1.0, progress))

        if self._mode == "off":
            self.hide()
            return

        if state in ("countdown", "active", "pressing"):
            self.show(redraw=False)
        elif state in ("idle", "emergency"):
            if self._mode == "always":
                self.show(redraw=False)
            elif flash_ms > 0:
                self.show(redraw=False)
                self._schedule_hide(flash_ms)
            else:
                self.hide()
                return

        self._redraw()

    def show_preview(self, hotkey: str) -> None:
        """Temporarily display the HUD pill so the user can inspect position & opacity."""
        if not self._preview_active:
            self._saved_preview_state = (
                self._state,
                self._title,
                self._subtitle,
                self._active_keys,
                self._progress,
            )
        self._preview_active = True
        self._state = "pressing"
        self._title = "ANTI-AFK AN"
        self._subtitle = f"Vorschau · {hotkey} Start/Stopp"
        self._active_keys = "W + D"
        self._progress = 0.65
        self.show(redraw=True)

        def restore() -> None:
            self._hide_job = None
            self._restore_preview_state_if_needed()
            if self._mode == "off" or (
                self._mode == "active_only" and self._state in ("idle", "emergency")
            ):
                self.hide()
            else:
                self._redraw()

        self._hide_job = self._root.after(2600, restore)

    def tick(self) -> None:
        """Advance pulse animation and periodically re-assert topmost without stealing focus."""
        if not self._visible or self._win is None:
            return
        if self._state in ("active", "pressing", "countdown"):
            self._pulse_phase = (self._pulse_phase + 0.22) % (math.pi * 2)
            self._redraw()
        self._topmost_tick += 1
        if self._topmost_tick >= 20:  # ~2 s
            self._topmost_tick = 0
            keep_overlay_topmost(self._win.winfo_id())

    def _fit_text(self, text: str, font_obj: tkfont.Font, max_px: float) -> str:
        if max_px <= 16 or font_obj.measure(text) <= max_px:
            return text
        ellipsis = "…"
        trimmed = text
        while trimmed and font_obj.measure(trimmed + ellipsis) > max_px:
            trimmed = trimmed[:-1]
        return (trimmed.rstrip() + ellipsis) if trimmed else ellipsis

    def _redraw(self) -> None:
        if self._canvas is None:
            return
        c = self._canvas
        c.delete("all")
        s = self._scale
        w, h = self._win_w, self._win_h

        if self._state in ("active", "pressing"):
            accent = THEME["green"]
            glow = "#1c4a2d"
            border = THEME["green_border"] if self._state == "active" else THEME["green_glow"]
        elif self._state == "countdown":
            accent = THEME["amber"]
            glow = "#4b3511"
            border = THEME["amber_border"]
        elif self._state == "emergency":
            accent = THEME["red"]
            glow = "#4c1a1e"
            border = THEME["red_border"]
        else:
            accent = THEME["text_dim"]
            glow = "#202738"
            border = THEME["border_strong"]

        draw_rounded_rect(c, 2, 2, w - 2, h - 2, 14 * s, fill="#0e121b", outline=border, width=1.5)

        cx, cy = 22 * s, 26 * s
        if self._state in ("active", "pressing", "countdown"):
            ratio = (math.sin(self._pulse_phase) + 1.0) / 2.0
            rr = (7.5 + 4.0 * ratio) * s
            c.create_oval(cx - rr, cy - rr, cx + rr, cy + rr, fill=glow, outline="")
        dr = 5.0 * s
        c.create_oval(cx - dr, cy - dr, cx + dr, cy + dr, fill=accent, outline="")

        text_x = 40 * s
        right_edge = w - 14 * s
        if self._active_keys:
            chip_text = self._active_keys
            chip_w = max(46 * s, self._chip_font.measure(chip_text) + 18 * s)
            x2 = w - 12 * s
            x1 = x2 - chip_w
            draw_rounded_rect(
                c, x1, 14 * s, x2, 38 * s, 7 * s, fill="#164e2e", outline=THEME["green_glow"], width=1
            )
            c.create_text(
                (x1 + x2) / 2,
                26 * s,
                text=chip_text,
                fill="#ffffff",
                font=self._chip_font,
            )
            right_edge = x1 - 10 * s

        avail_px = max(20.0, right_edge - text_x)
        title_str = self._fit_text(self._title, self._title_font, avail_px)
        c.create_text(text_x, 19 * s, text=title_str, fill=THEME["text"], font=self._title_font, anchor="w")
        if self._subtitle:
            sub_str = self._fit_text(self._subtitle, self._sub_font, avail_px)
            c.create_text(
                text_x, 36 * s, text=sub_str, fill=THEME["text_muted"], font=self._sub_font, anchor="w"
            )

        bar_x1, bar_x2 = 14 * s, w - 14 * s
        bar_y1, bar_y2 = h - 10 * s, h - 5 * s
        draw_rounded_rect(c, bar_x1, bar_y1, bar_x2, bar_y2, 2.5 * s, fill="#1c2333", outline="")
        if self._progress > 0.01:
            fw = max(5 * s, (bar_x2 - bar_x1) * self._progress)
            draw_rounded_rect(c, bar_x1, bar_y1, bar_x1 + fw, bar_y2, 2.5 * s, fill=accent, outline="")

    def destroy(self) -> None:
        self._cancel_hide()
        self._saved_preview_state = None
        self._preview_active = False
        if self._win is not None:
            try:
                self._win.destroy()
            except tk.TclError:
                pass
            self._win = None
            self._canvas = None
