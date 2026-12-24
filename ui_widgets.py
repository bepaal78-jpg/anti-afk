"""Custom Canvas-based dark-mode UI widgets for the Anti-AFK Tool.

Zero external dependencies — crisp rounded buttons, interactive glowing keycaps,
animated toggle switches, pulsing status dots, smooth progress bar, keyboard
focus support, and an in-memory dynamic taskbar/titlebar icon generator.
"""

from __future__ import annotations

import math
import tkinter as tk
from typing import Callable, Optional


# Shared Obsidian Design System (WCAG 2.1 AA contrast-checked for normal text)
THEME = {
    "bg": "#0b0e14",
    "surface": "#131722",
    "surface_alt": "#1a2030",
    "surface_hover": "#21293d",
    "border": "#262f45",
    "border_strong": "#364463",
    "text": "#f1f4fa",
    "text_muted": "#9aa6bf",   # >= 6.4:1 on #131722
    "text_dim": "#838fa8",     # >= 4.7:1 on #131722 and #1a2030
    "accent": "#2563eb",       # >= 5.1:1 with white text
    "accent_hover": "#1d4ed8",
    "accent_soft": "#172642",
    "focus_ring": "#60a5fa",
    "green": "#22c55e",
    "green_glow": "#4ade80",
    "green_bg": "#10281a",
    "green_border": "#1d6039",
    "amber": "#f5a623",
    "amber_bg": "#2b200e",
    "amber_border": "#724e14",
    "red": "#dc2626",          # >= 4.8:1 with white text
    "red_hover": "#b91c1c",
    "red_bg": "#2e1416",
    "red_border": "#75252b",
}


def draw_rounded_rect(
    canvas: tk.Canvas,
    x1: float,
    y1: float,
    x2: float,
    y2: float,
    r: float,
    **kwargs,
) -> int:
    """Draw a smooth rounded rectangle polygon on a Canvas."""
    r = max(0.0, min(r, (x2 - x1) / 2.0, (y2 - y1) / 2.0))
    points = [
        x1 + r, y1,
        x2 - r, y1,
        x2, y1,
        x2, y1 + r,
        x2, y2 - r,
        x2, y2,
        x2 - r, y2,
        x1 + r, y2,
        x1, y2,
        x1, y2 - r,
        x1, y1 + r,
        x1, y1,
    ]
    return canvas.create_polygon(points, smooth=True, **kwargs)


def make_status_icon(dot_color: str, ring_color: str, size: int = 32) -> tk.PhotoImage:
    """Generate a crisp rounded square app icon with a colored status dot."""
    img = tk.PhotoImage(width=size, height=size)
    bg = "#131722"
    cx = cy = (size - 1) / 2.0
    dot_r = size * 0.21
    glow_r = size * 0.30
    corner_r = size * 0.24
    half = size / 2.0

    def hex_to_rgb(h: str) -> tuple[int, int, int]:
        h = h.lstrip("#")
        return int(h[0:2], 16), int(h[2:4], 16), int(h[4:6], 16)

    def blend(c1: str, c2: str, t: float) -> str:
        r1, g1, b1 = hex_to_rgb(c1)
        r2, g2, b2 = hex_to_rgb(c2)
        return (
            f"#{int(r1 + (r2 - r1) * t):02x}"
            f"{int(g1 + (g2 - g1) * t):02x}"
            f"{int(b1 + (b2 - b1) * t):02x}"
        )

    glow_col = blend(bg, dot_color, 0.30)
    rows = []
    transparent_pixels = []
    for y in range(size):
        row = []
        for x in range(size):
            qx = max(abs(x + 0.5 - half) - (half - corner_r - 1), 0.0)
            qy = max(abs(y + 0.5 - half) - (half - corner_r - 1), 0.0)
            box_d = (qx * qx + qy * qy) ** 0.5 - corner_r
            if box_d > 0.6:
                row.append(bg)
                transparent_pixels.append((x, y))
                continue
            dist = ((x - cx) ** 2 + (y - cy) ** 2) ** 0.5
            if dist <= dot_r:
                row.append(dot_color)
            elif dist <= glow_r:
                row.append(glow_col)
            elif box_d >= -1.4:
                row.append(ring_color)
            else:
                row.append(bg)
        rows.append("{" + " ".join(row) + "}")
    img.put(" ".join(rows))
    for x, y in transparent_pixels:
        img.transparency_set(x, y, True)
    return img


class RoundedButton(tk.Canvas):
    """Smooth rounded button with hover, press-inside, disabled, and keyboard focus states."""

    def __init__(
        self,
        parent: tk.Widget,
        text: str,
        command: Callable[[], None],
        bg_color: str = THEME["accent"],
        hover_color: str = THEME["accent_hover"],
        fg_color: str = "#ffffff",
        border_color: str = "",
        parent_bg: str = THEME["bg"],
        height: int = 44,
        radius: int = 10,
        font: tuple = ("Segoe UI", 11, "bold"),
        width: Optional[int] = None,
    ) -> None:
        super().__init__(
            parent,
            height=height,
            width=width if width is not None else 60,
            bg=parent_bg,
            highlightthickness=0,
            bd=0,
            takefocus=1,
            cursor="hand2",
        )
        self._text = text
        self._command = command
        self._bg_color = bg_color
        self._hover_color = hover_color
        self._fg_color = fg_color
        self._border_color = border_color
        self._radius = radius
        self._font = font
        self._hovered = False
        self._pressed_inside = False
        self._focused = False
        self._enabled = True

        self.bind("<Configure>", lambda _e: self._redraw())
        self.bind("<Enter>", self._on_enter)
        self.bind("<Leave>", self._on_leave)
        self.bind("<ButtonPress-1>", self._on_press)
        self.bind("<ButtonRelease-1>", self._on_release)
        self.bind("<FocusIn>", self._on_focus_in)
        self.bind("<FocusOut>", self._on_focus_out)
        self.bind("<Return>", self._on_key_activate)
        self.bind("<space>", self._on_key_activate)

    def set_style(
        self,
        text: Optional[str] = None,
        bg_color: Optional[str] = None,
        hover_color: Optional[str] = None,
        fg_color: Optional[str] = None,
        border_color: Optional[str] = None,
    ) -> None:
        if text is not None:
            self._text = text
        if bg_color is not None:
            self._bg_color = bg_color
        if hover_color is not None:
            self._hover_color = hover_color
        if fg_color is not None:
            self._fg_color = fg_color
        if border_color is not None:
            self._border_color = border_color
        self._redraw()

    def set_enabled(self, enabled: bool) -> None:
        self._enabled = bool(enabled)
        self.configure(cursor="hand2" if self._enabled else "arrow")
        self._redraw()

    def _on_enter(self, _event: tk.Event) -> None:
        self._hovered = True
        self._redraw()

    def _on_leave(self, _event: tk.Event) -> None:
        self._hovered = False
        self._pressed_inside = False
        self._redraw()

    def _on_press(self, _event: tk.Event) -> None:
        if self._enabled:
            self._pressed_inside = True
            self.focus_set()

    def _on_release(self, event: tk.Event) -> None:
        was_pressed = self._pressed_inside
        self._pressed_inside = False
        if not self._enabled or not was_pressed:
            return
        w = self.winfo_width()
        h = self.winfo_height()
        if 0 <= event.x <= w and 0 <= event.y <= h:
            self._command()

    def _on_focus_in(self, _event: tk.Event) -> None:
        self._focused = True
        self._redraw()

    def _on_focus_out(self, _event: tk.Event) -> None:
        self._focused = False
        self._redraw()

    def _on_key_activate(self, _event: tk.Event) -> None:
        if self._enabled:
            self._command()

    def _redraw(self) -> None:
        self.delete("all")
        w = max(self.winfo_width(), 20)
        h = max(self.winfo_height(), 20)
        if not self._enabled:
            fill = THEME["surface_alt"]
            fg = THEME["text_dim"]
            outline = THEME["border"]
        else:
            fill = self._hover_color if self._hovered else self._bg_color
            fg = self._fg_color
            outline = THEME["focus_ring"] if self._focused else (self._border_color or fill)
        draw_rounded_rect(
            self,
            1,
            1,
            w - 1,
            h - 1,
            self._radius,
            fill=fill,
            outline=outline,
            width=2 if self._focused and self._enabled else 1,
        )
        self.create_text(w / 2, h / 2, text=self._text, fill=fg, font=self._font)


class ToggleSwitch(tk.Canvas):
    """Smooth modern pill toggle switch bound to a BooleanVar with clean teardown."""

    def __init__(
        self,
        parent: tk.Widget,
        variable: tk.BooleanVar,
        on_change: Optional[Callable[[], None]] = None,
        parent_bg: str = THEME["surface"],
        active_color: str = THEME["green"],
        width: int = 40,
        height: int = 22,
    ) -> None:
        super().__init__(
            parent,
            width=width,
            height=height,
            bg=parent_bg,
            highlightthickness=0,
            bd=0,
            takefocus=1,
            cursor="hand2",
        )
        self._var = variable
        self._on_change = on_change
        self._active_color = active_color
        self._cw = width
        self._ch = height
        self._progress = 1.0 if variable.get() else 0.0
        self._anim_id: Optional[str] = None
        self._focused = False
        self._destroyed = False

        self.bind("<Button-1>", self._toggle)
        self.bind("<FocusIn>", self._on_focus_in)
        self.bind("<FocusOut>", self._on_focus_out)
        self.bind("<Return>", self._toggle)
        self.bind("<space>", self._toggle)
        self.bind("<Destroy>", self._on_destroy)
        self._trace_id = self._var.trace_add("write", self._on_var_write)
        self._draw()

    def _on_var_write(self, *_args) -> None:
        if not self._destroyed:
            self._animate_to(1.0 if self._var.get() else 0.0)

    def _on_destroy(self, _event: tk.Event) -> None:
        self._destroyed = True
        if self._anim_id is not None:
            try:
                self.after_cancel(self._anim_id)
            except tk.TclError:
                pass
            self._anim_id = None
        if self._trace_id:
            try:
                self._var.trace_remove("write", self._trace_id)
            except tk.TclError:
                pass
            self._trace_id = ""

    def _on_focus_in(self, _event: tk.Event) -> None:
        self._focused = True
        self._draw()

    def _on_focus_out(self, _event: tk.Event) -> None:
        self._focused = False
        self._draw()

    def _toggle(self, _event: tk.Event) -> None:
        self.focus_set()
        self._var.set(not self._var.get())
        if self._on_change is not None:
            self._on_change()

    def _animate_to(self, target: float) -> None:
        if self._destroyed:
            return
        if self._anim_id is not None:
            try:
                self.after_cancel(self._anim_id)
            except tk.TclError:
                pass
            self._anim_id = None

        diff = target - self._progress
        if abs(diff) < 0.08:
            self._progress = target
            self._draw()
            return
        self._progress += diff * 0.45
        self._draw()
        try:
            self._anim_id = self.after(16, lambda: self._animate_to(target))
        except tk.TclError:
            self._anim_id = None

    def _draw(self) -> None:
        if self._destroyed:
            return
        self.delete("all")
        w, h = self._cw, self._ch
        on = self._progress > 0.5
        track = self._active_color if on else "#2a3347"
        border = THEME["focus_ring"] if self._focused else (self._active_color if on else "#465473")
        draw_rounded_rect(
            self,
            1,
            1,
            w - 1,
            h - 1,
            (h - 2) / 2,
            fill=track,
            outline=border,
            width=2 if self._focused else 1,
        )
        pad = 3
        knob_d = h - pad * 2
        x_start = pad
        x_end = w - pad - knob_d
        kx = x_start + (x_end - x_start) * self._progress
        self.create_oval(kx, pad, kx + knob_d, pad + knob_d, fill="#ffffff", outline="")


class StatusDot(tk.Canvas):
    """Status indicator dot with smooth pulsing ring when active."""

    def __init__(self, parent: tk.Widget, parent_bg: str = THEME["surface"], size: int = 22) -> None:
        super().__init__(
            parent,
            width=size,
            height=size,
            bg=parent_bg,
            highlightthickness=0,
            bd=0,
        )
        self._size = size
        self._color = THEME["text_dim"]
        self._glow = THEME["surface_alt"]
        self._pulse = False
        self._phase = 0.0
        self._draw()

    def set_parent_bg(self, bg: str) -> None:
        self.configure(bg=bg)

    def set_state(self, color: str, glow: str, pulse: bool = False) -> None:
        self._color = color
        self._glow = glow
        self._pulse = pulse
        self._draw()

    def step_pulse(self) -> None:
        if not self._pulse:
            return
        self._phase = (self._phase + 0.16) % (math.pi * 2)
        self._draw()

    def _draw(self) -> None:
        self.delete("all")
        s = self._size
        c = s / 2.0
        if self._pulse:
            ratio = (math.sin(self._phase) + 1.0) / 2.0
            ring_r = s * (0.29 + 0.17 * ratio)
            self.create_oval(c - ring_r, c - ring_r, c + ring_r, c + ring_r, fill=self._glow, outline="")
        dot_r = s * 0.23
        self.create_oval(c - dot_r, c - dot_r, c + dot_r, c + dot_r, fill=self._color, outline="")


class SmoothProgressBar(tk.Canvas):
    """Rounded progress bar for wait countdown and active key hold."""

    def __init__(
        self,
        parent: tk.Widget,
        parent_bg: str = THEME["surface"],
        height: int = 8,
        track_color: str = THEME["surface_alt"],
        fill_color: str = THEME["green"],
    ) -> None:
        super().__init__(
            parent,
            height=height,
            bg=parent_bg,
            highlightthickness=0,
            bd=0,
        )
        self._height = height
        self._track = track_color
        self._fill = fill_color
        self._value = 0.0
        self.bind("<Configure>", lambda _e: self._draw())

    def set_progress(self, value: float, fill_color: Optional[str] = None) -> None:
        self._value = max(0.0, min(1.0, value))
        if fill_color is not None:
            self._fill = fill_color
        self._draw()

    def _draw(self) -> None:
        self.delete("all")
        w = max(self.winfo_width(), 12)
        h = self._height
        r = h / 2.0
        draw_rounded_rect(self, 0, 0, w, h, r, fill=self._track, outline=THEME["border"], width=1)
        if self._value > 0.01:
            fw = max(h, w * self._value)
            draw_rounded_rect(self, 0, 0, fw, h, r, fill=self._fill, outline="")


class KeycapWidget(tk.Canvas):
    """Interactive mechanical keycap: click/Space/Enter to toggle, glows emerald when pressed."""

    def __init__(
        self,
        parent: tk.Widget,
        label: str,
        variable: tk.BooleanVar,
        on_toggle: Optional[Callable[[], None]] = None,
        parent_bg: str = THEME["surface"],
        width: int = 58,
        height: int = 50,
    ) -> None:
        super().__init__(
            parent,
            width=width,
            height=height,
            bg=parent_bg,
            highlightthickness=0,
            bd=0,
            takefocus=1,
            cursor="hand2",
        )
        self._label = label
        self._var = variable
        self._on_toggle = on_toggle
        self._cw = width
        self._ch = height
        self._pressed = False
        self._hovered = False
        self._focused = False
        self._destroyed = False

        self.bind("<Enter>", self._on_enter)
        self.bind("<Leave>", self._on_leave)
        self.bind("<Button-1>", self._on_click)
        self.bind("<FocusIn>", self._on_focus_in)
        self.bind("<FocusOut>", self._on_focus_out)
        self.bind("<Return>", self._on_click)
        self.bind("<space>", self._on_click)
        self.bind("<Destroy>", self._on_destroy)
        self._trace_id = self._var.trace_add("write", self._on_var_write)
        self._draw()

    def _on_var_write(self, *_args) -> None:
        if not self._destroyed:
            self._draw()

    def _on_destroy(self, _event: tk.Event) -> None:
        self._destroyed = True
        if self._trace_id:
            try:
                self._var.trace_remove("write", self._trace_id)
            except tk.TclError:
                pass
            self._trace_id = ""

    def set_pressed(self, pressed: bool) -> None:
        if not self._destroyed and self._pressed != pressed:
            self._pressed = pressed
            self._draw()

    def _on_enter(self, _e: tk.Event) -> None:
        self._hovered = True
        self._draw()

    def _on_leave(self, _e: tk.Event) -> None:
        self._hovered = False
        self._draw()

    def _on_focus_in(self, _e: tk.Event) -> None:
        self._focused = True
        self._draw()

    def _on_focus_out(self, _e: tk.Event) -> None:
        self._focused = False
        self._draw()

    def _on_click(self, _e: tk.Event) -> None:
        self.focus_set()
        self._var.set(not self._var.get())
        if self._on_toggle is not None:
            self._on_toggle()

    def _draw(self) -> None:
        if self._destroyed:
            return
        self.delete("all")
        w, h = self._cw, self._ch
        enabled = self._var.get()

        if self._pressed:
            base = "#0f3d23"
            top = "#185c34"
            border = THEME["green_glow"]
            text_col = "#ffffff"
            offset_y = 2
            dot_col = THEME["green_glow"]
        elif enabled:
            base = "#10141e"
            top = "#242c40" if self._hovered else "#1d2436"
            border = THEME["focus_ring"] if self._focused else (THEME["accent"] if self._hovered else THEME["border_strong"])
            text_col = THEME["text"]
            offset_y = 0
            dot_col = THEME["green"]
        else:
            base = "#0d1018"
            top = "#171c28" if self._hovered else "#131722"
            border = THEME["focus_ring"] if self._focused else ("#37435d" if self._hovered else "#263047")
            text_col = THEME["text_dim"]
            offset_y = 0
            dot_col = ""

        draw_rounded_rect(self, 2, 4, w - 2, h - 1, 9, fill=base, outline=border, width=1)
        draw_rounded_rect(
            self,
            2,
            1 + offset_y,
            w - 2,
            h - 5 + offset_y,
            8,
            fill=top,
            outline=border,
            width=2 if self._focused else 1,
        )

        font_size = 9 if len(self._label) > 2 else 12
        self.create_text(
            w / 2,
            (h - 4) / 2 + offset_y - (3 if dot_col else 0),
            text=self._label,
            fill=text_col,
            font=("Segoe UI", font_size, "bold"),
        )
        if dot_col:
            dx = w / 2
            dy = h - 10 + offset_y
            self.create_oval(dx - 2.5, dy - 2.5, dx + 2.5, dy + 2.5, fill=dot_col, outline="")
