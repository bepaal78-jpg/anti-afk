"""Anti-AFK Tool — Modern Windows UI with live keycap visualizer & in-game HUD overlay.

Uses OS cryptographic randomness (random.SystemRandom) for unpredictable timing
and Win32 SendInput hardware scancodes so games register input reliably.
"""

from __future__ import annotations

import argparse
import datetime
import json
import math
import os
import queue
import random
import tempfile
import threading
import time
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional, Tuple

try:
    import winsound
except ImportError:
    winsound = None  # type: ignore[assignment]

try:
    import tkinter as tk
    from tkinter import messagebox, ttk
except ImportError:  # pragma: no cover - headless Linux CI without python3-tk
    tk = None  # type: ignore[assignment]
    messagebox = None  # type: ignore[assignment]
    ttk = None  # type: ignore[assignment]

from input_sim import (
    HOTKEY_VKS,
    VK_F9,
    KeySender,
    display_key_name,
    enable_dpi_awareness,
    is_key_currently_down,
    is_running_as_admin,
    normalize_key_name,
    resolve_scancode,
    set_dark_titlebar,
)

if tk is not None:
    from overlay import OVERLAY_MODES, OVERLAY_POSITIONS, StatusOverlay
    from ui_widgets import (
        THEME,
        KeycapWidget,
        RoundedButton,
        SmoothProgressBar,
        StatusDot,
        ToggleSwitch,
        make_status_icon,
    )
else:  # pragma: no cover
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

__version__ = "1.0.0"

APP_DIR = Path(__file__).resolve().parent
CONFIG_PATH = APP_DIR / "config.json"

MAX_WAIT_SEC = 86400.0
MIN_WAIT_SEC = 0.2
MAX_HOLD_MS = 60000
MIN_HOLD_MS = 30
MAX_EXTRA_KEYS_LEN = 256
MAX_EXTRA_KEYS_TOKENS = 24
MAX_LOG_LINES = 200
KEEP_LOG_LINES = 180

OPPOSITE_PAIRS = {
    frozenset(("W", "S")),
    frozenset(("A", "D")),
}
MOVEMENT_KEYS = {"W", "A", "S", "D"}

PRESETS: Dict[str, Tuple[float, float, int, int]] = {
    "Dezent": (8.0, 28.0, 90, 450),
    "Standard": (2.0, 15.0, 120, 850),
    "Aktiv": (1.0, 6.0, 150, 950),
}

AUTO_STOP_OPTIONS: Dict[str, int] = {
    "Aus": 0,
    "15 Min.": 15,
    "30 Min.": 30,
    "60 Min.": 60,
    "120 Min.": 120,
}

OPACITY_OPTIONS: Dict[str, float] = {
    "65 %": 0.65,
    "80 %": 0.80,
    "90 %": 0.90,
    "100 %": 1.00,
}


@dataclass
class Settings:
    use_w: bool = True
    use_a: bool = True
    use_s: bool = True
    use_d: bool = True
    use_space: bool = True
    extra_keys: str = ""
    min_wait_sec: float = 2.0
    max_wait_sec: float = 15.0
    min_hold_ms: int = 120
    max_hold_ms: int = 850
    allow_combos: bool = True
    start_countdown: bool = True
    always_on_top: bool = False
    toggle_hotkey: str = "F6"
    sound_enabled: bool = True
    overlay_mode: str = "active_only"
    overlay_position: str = "top_right"
    overlay_opacity: float = 0.90
    auto_stop_minutes: int = 0

    def enabled_keys(self) -> List[str]:
        keys: List[str] = []
        seen = set()
        for flag, name in (
            (self.use_w, "W"),
            (self.use_a, "A"),
            (self.use_s, "S"),
            (self.use_d, "D"),
            (self.use_space, "SPACE"),
        ):
            if flag:
                keys.append(name)
                seen.add(name)

        extra = self.extra_keys if isinstance(self.extra_keys, str) else ""
        if extra.strip():
            for raw in extra[:MAX_EXTRA_KEYS_LEN].replace(";", ",").split(",")[:MAX_EXTRA_KEYS_TOKENS]:
                norm = normalize_key_name(raw)
                if norm and norm not in seen and resolve_scancode(norm) is not None:
                    keys.append(norm)
                    seen.add(norm)
        return keys


def _reject_json_constant(token: str) -> Any:
    raise ValueError(f"Non-standard JSON constant rejected: {token}")


def _validate_bool(value: Any, default: bool) -> bool:
    return value if isinstance(value, bool) else default


def _validate_str(value: Any, default: str, max_len: int = MAX_EXTRA_KEYS_LEN) -> str:
    if not isinstance(value, str):
        return default
    return value[:max_len]


def _validate_float(value: Any, default: float, lo: float, hi: float) -> float:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return default
    val = float(value)
    if not math.isfinite(val):
        return default
    return max(lo, min(hi, val))


def _validate_int(value: Any, default: int, lo: int, hi: int) -> int:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return default
    val = float(value)
    if not math.isfinite(val):
        return default
    return max(lo, min(hi, int(round(val))))


def load_settings(config_path: Optional[Path] = None) -> Settings:
    path = config_path if config_path is not None else CONFIG_PATH
    defaults = Settings()
    if not path.exists():
        return defaults
    try:
        raw_text = path.read_text(encoding="utf-8")
        data = json.loads(raw_text, parse_constant=_reject_json_constant)
    except (OSError, ValueError, TypeError):
        return defaults
    if not isinstance(data, dict):
        return defaults

    min_wait = _validate_float(data.get("min_wait_sec"), defaults.min_wait_sec, MIN_WAIT_SEC, MAX_WAIT_SEC)
    max_wait = _validate_float(data.get("max_wait_sec"), defaults.max_wait_sec, MIN_WAIT_SEC, MAX_WAIT_SEC)
    if max_wait < min_wait:
        max_wait = min_wait

    min_hold = _validate_int(data.get("min_hold_ms"), defaults.min_hold_ms, MIN_HOLD_MS, MAX_HOLD_MS)
    max_hold = _validate_int(data.get("max_hold_ms"), defaults.max_hold_ms, MIN_HOLD_MS, MAX_HOLD_MS)
    if max_hold < min_hold:
        max_hold = min_hold

    raw_hk = data.get("toggle_hotkey")
    hotkey = raw_hk if isinstance(raw_hk, str) and raw_hk in HOTKEY_VKS else defaults.toggle_hotkey

    raw_mode = data.get("overlay_mode")
    ov_mode = raw_mode if isinstance(raw_mode, str) and raw_mode in OVERLAY_MODES else defaults.overlay_mode

    raw_pos = data.get("overlay_position")
    ov_pos = raw_pos if isinstance(raw_pos, str) and raw_pos in OVERLAY_POSITIONS else defaults.overlay_position

    raw_auto = _validate_int(data.get("auto_stop_minutes"), defaults.auto_stop_minutes, 0, 1440)
    auto_stop = raw_auto if raw_auto in AUTO_STOP_OPTIONS.values() else defaults.auto_stop_minutes

    return Settings(
        use_w=_validate_bool(data.get("use_w"), defaults.use_w),
        use_a=_validate_bool(data.get("use_a"), defaults.use_a),
        use_s=_validate_bool(data.get("use_s"), defaults.use_s),
        use_d=_validate_bool(data.get("use_d"), defaults.use_d),
        use_space=_validate_bool(data.get("use_space"), defaults.use_space),
        extra_keys=_validate_str(data.get("extra_keys"), defaults.extra_keys),
        min_wait_sec=min_wait,
        max_wait_sec=max_wait,
        min_hold_ms=min_hold,
        max_hold_ms=max_hold,
        allow_combos=_validate_bool(data.get("allow_combos"), defaults.allow_combos),
        start_countdown=_validate_bool(data.get("start_countdown"), defaults.start_countdown),
        always_on_top=_validate_bool(data.get("always_on_top"), defaults.always_on_top),
        toggle_hotkey=hotkey,
        sound_enabled=_validate_bool(data.get("sound_enabled"), defaults.sound_enabled),
        overlay_mode=ov_mode,
        overlay_position=ov_pos,
        overlay_opacity=_validate_float(data.get("overlay_opacity"), defaults.overlay_opacity, 0.45, 1.0),
        auto_stop_minutes=auto_stop,
    )


def save_settings(settings: Settings, config_path: Optional[Path] = None) -> bool:
    """Atomically write settings JSON to disk. Returns True on success."""
    path = config_path if config_path is not None else CONFIG_PATH
    payload = json.dumps(asdict(settings), indent=2, ensure_ascii=False) + "\n"
    tmp_path: Optional[Path] = None
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        fd, tmp_name = tempfile.mkstemp(prefix=".anti_afk_", suffix=".tmp", dir=str(path.parent))
        tmp_path = Path(tmp_name)
        with os.fdopen(fd, "w", encoding="utf-8", newline="\n") as fh:
            fh.write(payload)
        os.replace(tmp_path, path)
        return True
    except OSError:
        if tmp_path is not None:
            try:
                tmp_path.unlink(missing_ok=True)
            except OSError:
                pass
        return False


class _ChimePlayer:
    """Serialized non-blocking chime player that never spawns unbounded threads."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._pending: Optional[str] = None
        self._worker_running = False

    def play(self, kind: str, enabled: bool) -> None:
        if not enabled or winsound is None:
            return
        with self._lock:
            self._pending = kind
            if self._worker_running:
                return
            self._worker_running = True
        threading.Thread(target=self._run, daemon=True).start()

    def _run(self) -> None:
        while True:
            with self._lock:
                kind = self._pending
                self._pending = None
                if kind is None:
                    self._worker_running = False
                    return
            try:
                if kind == "on":
                    winsound.Beep(587, 75)   # D5
                    winsound.Beep(880, 105)  # A5
                elif kind == "off":
                    winsound.Beep(740, 75)   # F#5
                    winsound.Beep(494, 115)  # B4
                elif kind == "emergency":
                    for _ in range(3):
                        winsound.Beep(420, 65)
                        time.sleep(0.03)
            except RuntimeError:
                pass


_CHIME_PLAYER = _ChimePlayer()


def play_chime(kind: str, enabled: bool) -> None:
    _CHIME_PLAYER.play(kind, enabled)


class RandomActionGenerator:
    """Produces non-uniform, unpredictable key actions and wait times."""

    def __init__(self) -> None:
        self._rng = random.SystemRandom()

    def choose_keys(self, enabled_keys: List[str], allow_combos: bool) -> List[str]:
        if not enabled_keys:
            return []

        first = self._rng.choice(enabled_keys)
        chosen = [first]

        if allow_combos and len(enabled_keys) >= 2 and self._rng.random() < 0.28:
            candidates = []
            for k in enabled_keys:
                if k == first:
                    continue
                if frozenset((first, k)) in OPPOSITE_PAIRS:
                    continue
                if first in MOVEMENT_KEYS and (k in MOVEMENT_KEYS or k == "SPACE"):
                    candidates.append(k)
                elif first == "SPACE" and k in MOVEMENT_KEYS:
                    candidates.append(k)
            if candidates:
                chosen.append(self._rng.choice(candidates))

        return chosen

    def choose_hold_seconds(self, key: str, min_ms: int, max_ms: int) -> float:
        lo = max(MIN_HOLD_MS, min_ms) / 1000.0
        hi = max(lo * 1000.0, max_ms) / 1000.0
        if key == "SPACE":
            space_hi = min(hi, max(lo, 0.24))
            val = self._rng.triangular(lo, space_hi, lo + (space_hi - lo) * 0.35)
        else:
            if self._rng.random() < 0.55:
                val = self._rng.uniform(lo, hi)
            else:
                mode = self._rng.uniform(lo, hi)
                val = self._rng.triangular(lo, hi, mode)
        return max(0.03, val)

    def choose_wait_seconds(self, min_sec: float, max_sec: float) -> float:
        if not math.isfinite(min_sec) or not math.isfinite(max_sec):
            return MIN_WAIT_SEC
        lo = max(MIN_WAIT_SEC, min_sec)
        hi = max(lo, max_sec)
        if hi <= lo:
            return lo
        roll = self._rng.random()
        if roll < 0.5:
            return self._rng.uniform(lo, hi)
        elif roll < 0.8:
            span = hi - lo
            return self._rng.triangular(lo, hi, lo + span * 0.25)
        else:
            span = hi - lo
            return self._rng.triangular(lo, hi, lo + span * 0.8)

    def choose_stagger_seconds(self) -> float:
        return self._rng.uniform(0.018, 0.095)


def parse_german_float(raw: str) -> float:
    cleaned = raw.strip()
    if not cleaned:
        raise ValueError("Empty number")
    # Support optional German thousands dots when a comma decimal separator is used
    if "," in cleaned and "." in cleaned:
        if cleaned.rfind(",") > cleaned.rfind("."):
            cleaned = cleaned.replace(".", "").replace(",", ".")
        else:
            cleaned = cleaned.replace(",", "")
    else:
        cleaned = cleaned.replace(",", ".")
    val = float(cleaned)
    if not math.isfinite(val):
        raise ValueError("Non-finite number")
    return val


def fmt_duration(seconds: float) -> str:
    total = max(0, int(seconds))
    h, rem = divmod(total, 3600)
    m, s = divmod(rem, 60)
    return f"{h:02d}:{m:02d}:{s:02d}"


def _reverse_lookup(mapping: Dict[str, Any], value: Any, fallback: str) -> str:
    for label, val in mapping.items():
        if val == value:
            return label
    return fallback


class AntiAFKApp:
    def __init__(self, root: "tk.Tk") -> None:
        self.root = root
        self.root.title("Anti-AFK")
        self.root.configure(bg=THEME["bg"])
        self.root.resizable(False, False)

        self._scale = max(1.0, root.winfo_fpixels("1i") / 96.0)
        self.settings = load_settings()
        self.sender = KeySender()
        self.generator = RandomActionGenerator()
        self.overlay = StatusOverlay(root)

        self._ui_queue: "queue.Queue[Tuple[Optional[int], Callable[[], None]]]" = queue.Queue()
        self._stop_event = threading.Event()
        self._hotkey_stop_event = threading.Event()
        self._worker: Optional[threading.Thread] = None
        self._session_gen = 0
        self._running = False
        self._ui_state = "idle"  # idle | countdown | active | pressing | emergency | warning
        self._session_start_mono: Optional[float] = None
        self._action_count = 0
        self._key_counts: Dict[str, int] = {}
        self._recent_entries: List[str] = []
        self._active_tab = "control"
        self._icon_img: Optional[Any] = None
        self._tick_job: Optional[str] = None
        self._closed = False
        self._building = True

        self._toggle_was_down = False
        self._f9_was_down = False
        self._hotkey_lock = threading.Lock()

        # Tkinter variables
        self.var_w = tk.BooleanVar(value=self.settings.use_w)
        self.var_a = tk.BooleanVar(value=self.settings.use_a)
        self.var_s = tk.BooleanVar(value=self.settings.use_s)
        self.var_d = tk.BooleanVar(value=self.settings.use_d)
        self.var_space = tk.BooleanVar(value=self.settings.use_space)
        self.var_extra = tk.StringVar(value=self.settings.extra_keys)

        self.var_min_wait = tk.StringVar(value=self._fmt_num(self.settings.min_wait_sec))
        self.var_max_wait = tk.StringVar(value=self._fmt_num(self.settings.max_wait_sec))
        self.var_min_hold = tk.StringVar(value=str(self.settings.min_hold_ms))
        self.var_max_hold = tk.StringVar(value=str(self.settings.max_hold_ms))

        self.var_combos = tk.BooleanVar(value=self.settings.allow_combos)
        self.var_countdown = tk.BooleanVar(value=self.settings.start_countdown)
        self.var_ontop = tk.BooleanVar(value=self.settings.always_on_top)
        self.var_sound = tk.BooleanVar(value=self.settings.sound_enabled)

        default_hk = self.settings.toggle_hotkey if self.settings.toggle_hotkey in HOTKEY_VKS else "F6"
        self.var_hotkey = tk.StringVar(value=default_hk)
        self._active_hotkey_name = default_hk
        self._active_hotkey_vk = HOTKEY_VKS[default_hk]

        ov_mode_label = OVERLAY_MODES.get(self.settings.overlay_mode, OVERLAY_MODES["active_only"])
        self.var_overlay_mode = tk.StringVar(value=ov_mode_label)
        ov_pos_label = OVERLAY_POSITIONS.get(self.settings.overlay_position, OVERLAY_POSITIONS["top_right"])
        self.var_overlay_pos = tk.StringVar(value=ov_pos_label)
        ov_op_label = _reverse_lookup(OPACITY_OPTIONS, round(self.settings.overlay_opacity, 2), "90 %")
        self.var_overlay_opacity = tk.StringVar(value=ov_op_label)
        auto_stop_label = _reverse_lookup(AUTO_STOP_OPTIONS, self.settings.auto_stop_minutes, "Aus")
        self.var_auto_stop = tk.StringVar(value=auto_stop_label)

        # Widget refs
        self.keycaps: Dict[str, KeycapWidget] = {}
        self.preset_buttons: Dict[str, RoundedButton] = {}
        self.tab_buttons: Dict[str, RoundedButton] = {}
        self.tab_frames: Dict[str, tk.Frame] = {}

        self._build_ui()
        self._building = False

        # Trace dynamic updates & auto-persist
        self.var_hotkey.trace_add("write", lambda *_: self._on_hotkey_changed())
        self.var_overlay_mode.trace_add("write", lambda *_: self._on_overlay_setting_changed())
        self.var_overlay_pos.trace_add("write", lambda *_: self._on_overlay_setting_changed())
        self.var_overlay_opacity.trace_add("write", lambda *_: self._on_overlay_setting_changed())
        self.var_auto_stop.trace_add("write", lambda *_: self._on_restart_setting_changed())
        self.var_sound.trace_add("write", lambda *_: self._persist_safely())
        self.var_combos.trace_add("write", lambda *_: self._on_restart_setting_changed())
        self.var_countdown.trace_add("write", lambda *_: self._on_restart_setting_changed())
        self.var_ontop.trace_add("write", lambda *_: self._persist_safely())
        for v in (self.var_w, self.var_a, self.var_s, self.var_d, self.var_space, self.var_extra):
            v.trace_add("write", lambda *_: self._on_restart_setting_changed())
        for v in (self.var_min_wait, self.var_max_wait, self.var_min_hold, self.var_max_hold):
            v.trace_add("write", lambda *_: self._refresh_preset_highlights())

        self._apply_always_on_top()
        self._apply_overlay_settings()
        self._set_visual_state("idle", "ANTI-AFK: AUS", f"Bereit · {default_hk} zum Starten", 0.0)
        self._refresh_preset_highlights()

        self.root.update_idletasks()
        set_dark_titlebar(self.root.winfo_id())
        self._update_app_icon("idle")

        self.root.protocol("WM_DELETE_WINDOW", self._on_close)
        self._start_hotkey_listener()
        self._schedule_ui_tick()

    def _px(self, value: float) -> int:
        return int(round(value * self._scale))

    @staticmethod
    def _fmt_num(val: float) -> str:
        return f"{val:g}"

    def _enqueue_ui(self, gen: Optional[int], fn: Callable[[], None]) -> None:
        if not self._closed:
            self._ui_queue.put((gen, fn))

    def _drain_ui_queue(self) -> None:
        while not self._closed:
            try:
                gen, fn = self._ui_queue.get_nowait()
            except queue.Empty:
                break
            if gen is not None and (gen != self._session_gen or not self._running):
                continue
            try:
                fn()
            except tk.TclError:
                pass

    # ------------------------------------------------------------------
    # UI Construction
    # ------------------------------------------------------------------
    def _build_ui(self) -> None:
        bg = THEME["bg"]
        outer = tk.Frame(self.root, bg=bg, padx=self._px(16), pady=self._px(14))
        outer.pack(fill="both", expand=True)

        # ---- Persistent Live Status Banner ----
        self.banner = tk.Frame(
            outer,
            bg=THEME["surface"],
            padx=self._px(14),
            pady=self._px(12),
            highlightthickness=1,
            highlightbackground=THEME["border"],
        )
        self.banner.pack(fill="x", pady=(0, self._px(12)))

        self.status_dot = StatusDot(self.banner, parent_bg=THEME["surface"], size=self._px(28))
        self.status_dot.pack(side="left", padx=(0, self._px(10)))

        banner_text = tk.Frame(self.banner, bg=THEME["surface"])
        banner_text.pack(side="left", fill="x", expand=True)
        self._banner_text_frame = banner_text

        self.banner_title = tk.Label(
            banner_text,
            text="ANTI-AFK: AUS",
            font=("Segoe UI", 13, "bold"),
            fg=THEME["text"],
            bg=THEME["surface"],
            anchor="w",
        )
        self.banner_title.pack(fill="x")

        self.banner_sub = tk.Label(
            banner_text,
            text=f"Bereit · {self._active_hotkey_name} zum Starten",
            font=("Segoe UI", 9),
            fg=THEME["text_muted"],
            bg=THEME["surface"],
            anchor="w",
        )
        self.banner_sub.pack(fill="x")

        self.hotkey_badge = tk.Label(
            self.banner,
            text=self._active_hotkey_name,
            font=("Segoe UI", 10, "bold"),
            fg=THEME["text"],
            bg=THEME["surface_alt"],
            padx=self._px(12),
            pady=self._px(5),
            highlightthickness=1,
            highlightbackground=THEME["border_strong"],
        )
        self.hotkey_badge.pack(side="right", padx=(self._px(10), 0))

        # ---- Segmented Tab Bar ----
        tab_bar = tk.Frame(
            outer,
            bg=THEME["surface"],
            padx=self._px(4),
            pady=self._px(4),
            highlightthickness=1,
            highlightbackground=THEME["border"],
        )
        tab_bar.pack(fill="x", pady=(0, self._px(12)))

        for key, label in [
            ("control", "Steuerung"),
            ("settings", "Einstellungen"),
            ("log", "Verlauf"),
        ]:
            btn = RoundedButton(
                tab_bar,
                text=label,
                command=lambda k=key: self._switch_tab(k),
                bg_color=THEME["surface_alt"] if key == "control" else THEME["surface"],
                hover_color=THEME["surface_hover"],
                fg_color=THEME["text"] if key == "control" else THEME["text_muted"],
                parent_bg=THEME["surface"],
                height=self._px(34),
                width=self._px(110),
                radius=self._px(7),
                font=("Segoe UI", 9, "bold"),
            )
            btn.pack(side="left", fill="x", expand=True, padx=self._px(2))
            self.tab_buttons[key] = btn

        # ---- Tab Content Container (auto-sized to tallest/widest tab) ----
        self.content_holder = tk.Frame(outer, bg=bg)
        self.content_holder.pack(fill="both", expand=True)

        self._build_control_tab()
        self._build_settings_tab()
        self._build_log_tab()

        max_w, max_h = self._px(460), self._px(460)
        for frame in self.tab_frames.values():
            frame.pack(fill="both", expand=True)
            frame.update_idletasks()
            max_w = max(max_w, frame.winfo_reqwidth())
            max_h = max(max_h, frame.winfo_reqheight())
            frame.pack_forget()
        self.content_holder.configure(width=max_w, height=max_h)
        self.content_holder.pack_propagate(False)

        self._switch_tab("control")

        # ---- Footer ----
        footer = tk.Frame(outer, bg=bg)
        footer.pack(fill="x", pady=(self._px(10), 0))

        self.footer_hint = tk.Label(
            footer,
            text=f"{self._active_hotkey_name} Start/Stopp   ·   F9 Not-Aus",
            font=("Segoe UI", 8),
            fg=THEME["text_dim"],
            bg=bg,
        )
        self.footer_hint.pack(side="left")

        admin = is_running_as_admin()
        tk.Label(
            footer,
            text="Admin aktiv" if admin else "Standard-Modus",
            font=("Segoe UI", 8, "bold"),
            fg=THEME["green"] if admin else THEME["text_dim"],
            bg=bg,
        ).pack(side="right")

    def _make_card(self, parent: "tk.Widget", title: str = "", pady: Tuple[int, int] = (0, 10)) -> "tk.Frame":
        card = tk.Frame(
            parent,
            bg=THEME["surface"],
            padx=self._px(14),
            pady=self._px(11),
            highlightthickness=1,
            highlightbackground=THEME["border"],
        )
        card.pack(fill="x", pady=(self._px(pady[0]), self._px(pady[1])))
        if title:
            tk.Label(
                card,
                text=title.upper(),
                font=("Segoe UI", 8, "bold"),
                fg=THEME["text_dim"],
                bg=THEME["surface"],
            ).pack(anchor="w", pady=(0, self._px(7)))
        return card

    def _build_control_tab(self) -> None:
        tab = tk.Frame(self.content_holder, bg=THEME["bg"])
        self.tab_frames["control"] = tab

        kb_card = self._make_card(tab, "Aktive Tasten (klicken oder Leertaste)")

        cluster = tk.Frame(kb_card, bg=THEME["surface"])
        cluster.pack(pady=(self._px(2), self._px(8)))

        kw, kh = self._px(64), self._px(50)
        row_top = tk.Frame(cluster, bg=THEME["surface"])
        row_top.pack()
        kc_w = KeycapWidget(row_top, "W", self.var_w, parent_bg=THEME["surface"], width=kw, height=kh)
        kc_w.pack(pady=(0, self._px(6)))
        self.keycaps["W"] = kc_w

        row_mid = tk.Frame(cluster, bg=THEME["surface"])
        row_mid.pack()
        for k, var in [("A", self.var_a), ("S", self.var_s), ("D", self.var_d)]:
            kc = KeycapWidget(row_mid, k, var, parent_bg=THEME["surface"], width=kw, height=kh)
            kc.pack(side="left", padx=self._px(4))
            self.keycaps[k] = kc

        row_space = tk.Frame(cluster, bg=THEME["surface"])
        row_space.pack(pady=(self._px(6), 0))
        kc_sp = KeycapWidget(
            row_space,
            "LEERTASTE",
            self.var_space,
            parent_bg=THEME["surface"],
            width=kw * 3 + self._px(16),
            height=self._px(42),
        )
        kc_sp.pack()
        self.keycaps["SPACE"] = kc_sp

        extra_row = tk.Frame(kb_card, bg=THEME["surface"])
        extra_row.pack(fill="x", pady=(self._px(6), 0))
        tk.Label(
            extra_row,
            text="Extra-Tasten (z. B. R, E):",
            font=("Segoe UI", 9),
            fg=THEME["text_muted"],
            bg=THEME["surface"],
        ).pack(side="left")

        tk.Entry(
            extra_row,
            textvariable=self.var_extra,
            font=("Segoe UI", 9),
            fg=THEME["text"],
            bg=THEME["surface_alt"],
            insertbackground=THEME["text"],
            relief="flat",
            width=16,
            justify="center",
            highlightthickness=1,
            highlightbackground=THEME["border_strong"],
            highlightcolor=THEME["accent"],
        ).pack(side="right", ipady=self._px(3))

        self.live_edit_hint = tk.Label(
            kb_card,
            text="",
            font=("Segoe UI", 8),
            fg=THEME["amber"],
            bg=THEME["surface"],
            anchor="w",
        )
        self.live_edit_hint.pack(fill="x", pady=(self._px(4), 0))

        preset_row = tk.Frame(tab, bg=THEME["bg"])
        preset_row.pack(fill="x", pady=(0, self._px(10)))

        for name in PRESETS:
            lo_w, hi_w, _, _ = PRESETS[name]
            label = f"{name} ({lo_w:g}–{hi_w:g}s)"
            btn = RoundedButton(
                preset_row,
                text=label,
                command=lambda n=name: self._apply_preset(n),
                bg_color=THEME["surface"],
                hover_color=THEME["surface_hover"],
                fg_color=THEME["text_muted"],
                border_color=THEME["border"],
                parent_bg=THEME["bg"],
                height=self._px(34),
                width=self._px(136),
                radius=self._px(8),
                font=("Segoe UI", 8, "bold"),
            )
            btn.pack(side="left", fill="x", expand=True, padx=self._px(3))
            self.preset_buttons[name] = btn

        self.toggle_btn = RoundedButton(
            tab,
            text=f"Anti-AFK starten  ({self._active_hotkey_name})",
            command=self.toggle,
            bg_color=THEME["accent"],
            hover_color=THEME["accent_hover"],
            fg_color="#ffffff",
            parent_bg=THEME["bg"],
            height=self._px(48),
            radius=self._px(11),
            font=("Segoe UI", 11, "bold"),
        )
        self.toggle_btn.pack(fill="x", pady=(0, self._px(10)))

        self.progress_bar = SmoothProgressBar(
            tab,
            parent_bg=THEME["bg"],
            height=self._px(7),
            track_color=THEME["surface_alt"],
            fill_color=THEME["green"],
        )
        self.progress_bar.pack(fill="x", pady=(0, self._px(10)))

        stats_row = tk.Frame(tab, bg=THEME["bg"])
        stats_row.pack(fill="x", pady=(0, self._px(10)))

        self.stat_runtime = self._make_stat_tile(stats_row, "LAUFZEIT", "00:00:00")
        self.stat_actions = self._make_stat_tile(stats_row, "AKTIONEN", "0")
        self.stat_next = self._make_stat_tile(stats_row, "NÄCHSTE", "—")

        feed_card = self._make_card(tab, "Letzte Aktionen", pady=(0, 0))
        self.feed_label = tk.Label(
            feed_card,
            text="Noch keine Aktionen in dieser Sitzung.\n\n",
            height=3,
            font=("Consolas", 9),
            fg=THEME["text_muted"],
            bg=THEME["surface"],
            justify="left",
            anchor="nw",
        )
        self.feed_label.pack(fill="x")

    def _make_stat_tile(self, parent: "tk.Frame", title: str, initial: str) -> "tk.Label":
        tile = tk.Frame(
            parent,
            bg=THEME["surface"],
            padx=self._px(10),
            pady=self._px(8),
            highlightthickness=1,
            highlightbackground=THEME["border"],
        )
        tile.pack(side="left", fill="x", expand=True, padx=self._px(3))

        tk.Label(
            tile,
            text=title,
            font=("Segoe UI", 7, "bold"),
            fg=THEME["text_dim"],
            bg=THEME["surface"],
        ).pack()

        val = tk.Label(
            tile,
            text=initial,
            font=("Segoe UI", 11, "bold"),
            fg=THEME["text"],
            bg=THEME["surface"],
        )
        val.pack(pady=(self._px(1), 0))
        return val

    def _build_settings_tab(self) -> None:
        tab = tk.Frame(self.content_holder, bg=THEME["bg"])
        self.tab_frames["settings"] = tab

        timing_card = self._make_card(tab, "Zufalls-Timings & Verhalten")
        grid = tk.Frame(timing_card, bg=THEME["surface"])
        grid.pack(fill="x", pady=(0, self._px(6)))
        grid.grid_columnconfigure(0, weight=1)

        self._make_range_row(grid, 0, "Pause zwischen Tasten (Sek.)", self.var_min_wait, self.var_max_wait)
        self._make_range_row(grid, 1, "Taste gedrückt halten (ms)", self.var_min_hold, self.var_max_hold)

        self._make_switch_row(timing_card, "Gelegentlich 2 Tasten kombinieren (z. B. W + D)", self.var_combos)
        self._make_switch_row(timing_card, "3 Sek. Countdown beim Start", self.var_countdown)
        self._make_option_row(timing_card, "Auto-Stopp-Timer", self.var_auto_stop, list(AUTO_STOP_OPTIONS.keys()))

        hud_card = self._make_card(tab, "In-Game Overlay, Ton & Steuerung")
        self._make_option_row(hud_card, "Start/Stopp-Hotkey (global)", self.var_hotkey, list(HOTKEY_VKS.keys()))
        self._make_option_row(hud_card, "Overlay-Anzeige", self.var_overlay_mode, list(OVERLAY_MODES.values()))
        self._make_option_row(hud_card, "Overlay-Position", self.var_overlay_pos, list(OVERLAY_POSITIONS.values()))

        op_row = tk.Frame(hud_card, bg=THEME["surface"])
        op_row.pack(fill="x", pady=self._px(3))
        tk.Label(
            op_row,
            text="Overlay-Deckkraft",
            font=("Segoe UI", 9),
            fg=THEME["text"],
            bg=THEME["surface"],
        ).pack(side="left")

        preview_btn = RoundedButton(
            op_row,
            text="Vorschau",
            command=self._preview_overlay,
            bg_color=THEME["surface_alt"],
            hover_color=THEME["surface_hover"],
            fg_color=THEME["text"],
            border_color=THEME["border_strong"],
            parent_bg=THEME["surface"],
            height=self._px(28),
            width=self._px(88),
            radius=self._px(6),
            font=("Segoe UI", 8, "bold"),
        )
        preview_btn.pack(side="right", padx=(self._px(8), 0))

        self._create_styled_menu(op_row, self.var_overlay_opacity, list(OPACITY_OPTIONS.keys()), width=7).pack(
            side="right"
        )

        self._make_switch_row(hud_card, "Ton-Feedback bei AN / AUS / Not-Aus", self.var_sound)
        self._make_switch_row(
            hud_card,
            "Hauptfenster immer im Vordergrund",
            self.var_ontop,
            on_change=self._apply_always_on_top,
        )

        tk.Label(
            tab,
            text="Hinweis: Das Overlay ist klickdurchlässig und sichtbar im Fenstermodus / randlosen Vollbild.\n"
            "Bei Spielen mit Admin-Rechten: Start_AntiAFK.bat als Administrator ausführen.",
            font=("Segoe UI", 8),
            fg=THEME["text_dim"],
            bg=THEME["bg"],
            justify="left",
            anchor="w",
        ).pack(fill="x", padx=self._px(2), pady=(0, self._px(2)))

    def _build_log_tab(self) -> None:
        tab = tk.Frame(self.content_holder, bg=THEME["bg"])
        self.tab_frames["log"] = tab

        dist_card = self._make_card(tab, "Top-6 Verteilung dieser Sitzung")
        self.dist_canvas = tk.Canvas(
            dist_card,
            width=self._px(380),
            height=self._px(90),
            bg=THEME["surface"],
            highlightthickness=0,
            bd=0,
        )
        self.dist_canvas.pack(fill="x")
        self.dist_canvas.bind("<Configure>", lambda _e: self._redraw_distribution())
        self._redraw_distribution()

        log_card = tk.Frame(
            tab,
            bg=THEME["surface"],
            padx=self._px(14),
            pady=self._px(11),
            highlightthickness=1,
            highlightbackground=THEME["border"],
        )
        log_card.pack(fill="both", expand=True)

        header = tk.Frame(log_card, bg=THEME["surface"])
        header.pack(fill="x", pady=(0, self._px(7)))
        tk.Label(
            header,
            text=f"AKTIVITÄTSPROTOKOLL (MAX. {MAX_LOG_LINES} ZEILEN)",
            font=("Segoe UI", 8, "bold"),
            fg=THEME["text_dim"],
            bg=THEME["surface"],
        ).pack(side="left")

        RoundedButton(
            header,
            text="Zurücksetzen",
            command=self._clear_log,
            bg_color=THEME["surface_alt"],
            hover_color=THEME["surface_hover"],
            fg_color=THEME["text_muted"],
            border_color=THEME["border_strong"],
            parent_bg=THEME["surface"],
            height=self._px(26),
            width=self._px(96),
            radius=self._px(6),
            font=("Segoe UI", 8, "bold"),
        ).pack(side="right")

        log_frame = tk.Frame(log_card, bg=THEME["surface_alt"])
        log_frame.pack(fill="both", expand=True)

        style = ttk.Style()
        try:
            style.theme_use("clam")
        except tk.TclError:
            pass
        style.configure(
            "Dark.Vertical.TScrollbar",
            gripcount=0,
            background=THEME["border_strong"],
            darkcolor=THEME["border_strong"],
            lightcolor=THEME["border_strong"],
            troughcolor=THEME["surface_alt"],
            bordercolor=THEME["surface_alt"],
            arrowcolor=THEME["text_muted"],
            relief="flat",
        )
        style.map(
            "Dark.Vertical.TScrollbar",
            background=[("active", "#4a5d85"), ("pressed", THEME["accent"])],
        )

        self.log_text = tk.Text(
            log_frame,
            width=48,
            height=10,
            font=("Consolas", 9),
            fg="#cfd8ea",
            bg=THEME["surface_alt"],
            relief="flat",
            bd=0,
            padx=self._px(8),
            pady=self._px(6),
            state="disabled",
            wrap="none",
        )
        scrollbar = ttk.Scrollbar(
            log_frame,
            orient="vertical",
            style="Dark.Vertical.TScrollbar",
            command=self.log_text.yview,
        )
        self.log_text.configure(yscrollcommand=scrollbar.set)
        self.log_text.pack(side="left", fill="both", expand=True)
        scrollbar.pack(side="right", fill="y")

    def _make_range_row(
        self,
        parent: "tk.Frame",
        row: int,
        label: str,
        min_var: "tk.StringVar",
        max_var: "tk.StringVar",
    ) -> None:
        tk.Label(
            parent,
            text=label,
            font=("Segoe UI", 9),
            fg=THEME["text"],
            bg=THEME["surface"],
            anchor="w",
        ).grid(row=row, column=0, sticky="w", pady=self._px(4))

        controls = tk.Frame(parent, bg=THEME["surface"])
        controls.grid(row=row, column=1, sticky="e", pady=self._px(4), padx=(self._px(10), 0))

        for widget_idx, var in enumerate((min_var, max_var)):
            if widget_idx == 1:
                tk.Label(
                    controls,
                    text="bis",
                    font=("Segoe UI", 9),
                    fg=THEME["text_muted"],
                    bg=THEME["surface"],
                    padx=self._px(6),
                ).pack(side="left")
            tk.Entry(
                controls,
                textvariable=var,
                font=("Segoe UI", 9),
                fg=THEME["text"],
                bg=THEME["surface_alt"],
                insertbackground=THEME["text"],
                relief="flat",
                width=7,
                justify="center",
                highlightthickness=1,
                highlightbackground=THEME["border_strong"],
                highlightcolor=THEME["accent"],
            ).pack(side="left", ipady=self._px(3))

    def _make_switch_row(
        self,
        parent: "tk.Frame",
        label: str,
        variable: "tk.BooleanVar",
        on_change=None,
    ) -> None:
        row = tk.Frame(parent, bg=THEME["surface"])
        row.pack(fill="x", pady=self._px(4))
        tk.Label(
            row,
            text=label,
            font=("Segoe UI", 9),
            fg=THEME["text"],
            bg=THEME["surface"],
            anchor="w",
        ).pack(side="left")
        ToggleSwitch(
            row,
            variable=variable,
            on_change=on_change,
            parent_bg=THEME["surface"],
            active_color=THEME["green"],
            width=self._px(42),
            height=self._px(22),
        ).pack(side="right")

    def _create_styled_menu(
        self,
        parent: "tk.Frame",
        variable: "tk.StringVar",
        options: List[str],
        width: int = 13,
    ) -> "tk.OptionMenu":
        menu = tk.OptionMenu(parent, variable, *options)
        menu.configure(
            font=("Segoe UI", 9, "bold"),
            fg=THEME["text"],
            bg=THEME["surface_alt"],
            activebackground=THEME["surface_hover"],
            activeforeground=THEME["text"],
            highlightthickness=1,
            highlightbackground=THEME["border_strong"],
            relief="flat",
            bd=0,
            cursor="hand2",
            width=width,
        )
        menu["menu"].configure(
            font=("Segoe UI", 9),
            fg=THEME["text"],
            bg=THEME["surface_alt"],
            activebackground=THEME["accent"],
            activeforeground="#ffffff",
        )
        return menu

    def _make_option_row(
        self,
        parent: "tk.Frame",
        label: str,
        variable: "tk.StringVar",
        options: List[str],
    ) -> None:
        row = tk.Frame(parent, bg=THEME["surface"])
        row.pack(fill="x", pady=self._px(3))
        tk.Label(
            row,
            text=label,
            font=("Segoe UI", 9),
            fg=THEME["text"],
            bg=THEME["surface"],
            anchor="w",
        ).pack(side="left")
        self._create_styled_menu(row, variable, options).pack(side="right")

    # ------------------------------------------------------------------
    # Tabs, Presets & Appearance Helpers
    # ------------------------------------------------------------------
    def _switch_tab(self, tab_key: str) -> None:
        self._active_tab = tab_key
        for k, frame in self.tab_frames.items():
            if k == tab_key:
                frame.pack(fill="both", expand=True)
            else:
                frame.pack_forget()
        for k, btn in self.tab_buttons.items():
            if k == tab_key:
                btn.set_style(bg_color=THEME["surface_alt"], fg_color=THEME["text"])
            else:
                btn.set_style(bg_color=THEME["surface"], fg_color=THEME["text_muted"])
        if tab_key == "log":
            self._redraw_distribution()

    def _apply_preset(self, name: str) -> None:
        min_w, max_w, min_h, max_h = PRESETS[name]
        self.var_min_wait.set(self._fmt_num(min_w))
        self.var_max_wait.set(self._fmt_num(max_w))
        self.var_min_hold.set(str(min_h))
        self.var_max_hold.set(str(max_h))
        self._refresh_preset_highlights()
        self._on_restart_setting_changed()

    def _refresh_preset_highlights(self) -> None:
        try:
            cur = (
                round(parse_german_float(self.var_min_wait.get()), 2),
                round(parse_german_float(self.var_max_wait.get()), 2),
                int(round(parse_german_float(self.var_min_hold.get()))),
                int(round(parse_german_float(self.var_max_hold.get()))),
            )
        except (ValueError, OverflowError):
            cur = None

        for name, btn in self.preset_buttons.items():
            if cur == PRESETS[name]:
                btn.set_style(
                    bg_color=THEME["accent_soft"],
                    hover_color=THEME["accent_soft"],
                    fg_color="#93c5fd",
                    border_color=THEME["accent"],
                )
            else:
                btn.set_style(
                    bg_color=THEME["surface"],
                    hover_color=THEME["surface_hover"],
                    fg_color=THEME["text_muted"],
                    border_color=THEME["border"],
                )

    def _on_restart_setting_changed(self) -> None:
        if self._building:
            return
        if self._running and hasattr(self, "live_edit_hint"):
            self.live_edit_hint.configure(text="Änderungen an Tasten/Timings greifen ab dem nächsten Start.")
        self._persist_safely()

    def _on_overlay_setting_changed(self) -> None:
        if self._building:
            return
        self._apply_overlay_settings()
        self._persist_safely()

    def _current_hotkey_name(self) -> str:
        hk = self.var_hotkey.get()
        return hk if hk in HOTKEY_VKS else "F6"

    def _on_hotkey_changed(self) -> None:
        hk = self._current_hotkey_name()
        vk = HOTKEY_VKS[hk]
        with self._hotkey_lock:
            self._active_hotkey_name = hk
            self._active_hotkey_vk = vk
            # Seed current physical state so switching to a held key does not auto-toggle
            self._toggle_was_down = is_key_currently_down(vk)
        if hasattr(self, "hotkey_badge"):
            self.hotkey_badge.configure(text=hk)
        if hasattr(self, "footer_hint"):
            self.footer_hint.configure(text=f"{hk} Start/Stopp   ·   F9 Not-Aus")
        if hasattr(self, "toggle_btn"):
            prefix = "Anti-AFK stoppen" if self._running else "Anti-AFK starten"
            self.toggle_btn.set_style(text=f"{prefix}  ({hk})")
        if not self._running and hasattr(self, "banner_sub"):
            self.banner_sub.configure(text=f"Bereit · {hk} zum Starten")
        self._persist_safely()

    def _resolve_overlay_config(self) -> Tuple[str, str, float]:
        mode_key = _reverse_lookup(OVERLAY_MODES, self.var_overlay_mode.get(), "active_only")
        pos_key = _reverse_lookup(OVERLAY_POSITIONS, self.var_overlay_pos.get(), "top_right")
        opacity = OPACITY_OPTIONS.get(self.var_overlay_opacity.get(), 0.90)
        return mode_key, pos_key, opacity

    def _apply_overlay_settings(self) -> None:
        mode_key, pos_key, opacity = self._resolve_overlay_config()
        self.overlay.configure(mode_key, pos_key, opacity)

    def _preview_overlay(self) -> None:
        self._apply_overlay_settings()
        self.overlay.show_preview(self._active_hotkey_name)

    def _apply_always_on_top(self) -> None:
        try:
            self.root.attributes("-topmost", bool(self.var_ontop.get()))
        except tk.TclError:
            pass

    def _update_app_icon(self, state: str) -> None:
        try:
            if state in ("active", "pressing"):
                img = make_status_icon(THEME["green"], THEME["green_border"])
            elif state == "countdown":
                img = make_status_icon(THEME["amber"], THEME["amber_border"])
            elif state == "warning":
                img = make_status_icon(THEME["amber"], THEME["amber_border"])
            elif state == "emergency":
                img = make_status_icon(THEME["red"], THEME["red_border"])
            else:
                img = make_status_icon(THEME["text_dim"], THEME["border_strong"])
            self._icon_img = img
            self.root.iconphoto(False, img)
        except tk.TclError:
            pass

    def _set_visual_state(
        self,
        state: str,
        title: str,
        subtitle: str,
        progress: float,
        active_keys: str = "",
        next_text: str = "—",
        flash_overlay_ms: int = 0,
    ) -> None:
        if self._closed:
            return
        state_changed = state != self._ui_state
        self._ui_state = state

        if state in ("active", "pressing"):
            bg = THEME["green_bg"]
            border = THEME["green_glow"] if state == "pressing" else THEME["green_border"]
            dot_col = THEME["green_glow"] if state == "pressing" else THEME["green"]
            dot_glow = "#1a5330"
            pulse = True
            bar_col = THEME["green_glow"] if state == "pressing" else THEME["green"]
            badge_fg = THEME["green_glow"]
        elif state in ("countdown", "warning"):
            bg = THEME["amber_bg"]
            border = THEME["amber_border"]
            dot_col = THEME["amber"]
            dot_glow = "#4f3710"
            pulse = state == "countdown"
            bar_col = THEME["amber"]
            badge_fg = THEME["amber"]
        elif state == "emergency":
            bg = THEME["red_bg"]
            border = THEME["red_border"]
            dot_col = THEME["red"]
            dot_glow = "#501b1f"
            pulse = False
            bar_col = THEME["red"]
            badge_fg = THEME["red"]
        else:
            bg = THEME["surface"]
            border = THEME["border"]
            dot_col = THEME["text_dim"]
            dot_glow = THEME["surface_alt"]
            pulse = False
            bar_col = THEME["accent"]
            badge_fg = THEME["text"]

        self.banner.configure(bg=bg, highlightbackground=border)
        self._banner_text_frame.configure(bg=bg)
        self.banner_title.configure(text=title, bg=bg, fg=THEME["text"])
        self.banner_sub.configure(text=subtitle, bg=bg, fg=THEME["text_muted"])
        self.status_dot.set_parent_bg(bg)
        self.status_dot.set_state(dot_col, dot_glow, pulse=pulse)
        self.hotkey_badge.configure(fg=badge_fg, highlightbackground=border)
        self.progress_bar.set_progress(progress, fill_color=bar_col)
        self.stat_next.configure(text=next_text)

        if state_changed:
            self._update_app_icon(state)

        ov_title = (
            "ANTI-AFK AN"
            if state in ("active", "pressing")
            else "COUNTDOWN"
            if state == "countdown"
            else "BLOCKIERT"
            if state == "warning"
            else "NOT-AUS"
            if state == "emergency"
            else "ANTI-AFK AUS"
        )
        self.overlay.set_state(
            state="countdown" if state == "warning" else state,
            title=ov_title,
            subtitle=subtitle,
            active_keys=active_keys,
            progress=progress,
            flash_ms=flash_overlay_ms,
        )

    def _set_keycap_pressed(self, key: str, pressed: bool) -> None:
        norm = normalize_key_name(key)
        kc = self.keycaps.get(norm)
        if kc is not None:
            kc.set_pressed(pressed)

    def _clear_pressed_keycaps(self) -> None:
        for kc in self.keycaps.values():
            kc.set_pressed(False)

    def _rank_distribution_keys(self) -> List[str]:
        """Return up to 6 keys sorted by highest count so active extra keys are never dropped."""
        defaults = ["W", "A", "S", "D", "SPACE"]
        if not self._key_counts:
            return defaults
        ranked = sorted(self._key_counts.items(), key=lambda item: (-item[1], item[0]))
        keys = [k for k, _ in ranked[:6]]
        for d in defaults:
            if len(keys) >= 6:
                break
            if d not in keys:
                keys.append(d)
        return keys[:6]

    def _redraw_distribution(self) -> None:
        c = self.dist_canvas
        c.delete("all")
        w = max(c.winfo_width(), self._px(380))
        display_keys = self._rank_distribution_keys()
        max_count = max([self._key_counts.get(k, 0) for k in display_keys] + [1])
        col_w = w / len(display_keys)
        bar_w = min(self._px(38), col_w - self._px(16))
        bar_top = self._px(22)
        bar_bot = self._px(64)

        for i, k in enumerate(display_keys):
            count = self._key_counts.get(k, 0)
            cx = i * col_w + col_w / 2
            ratio = count / max_count if count > 0 else 0.0

            c.create_rectangle(
                cx - bar_w / 2,
                bar_top,
                cx + bar_w / 2,
                bar_bot,
                fill=THEME["surface_alt"],
                outline="",
            )
            if ratio > 0:
                fill_top = bar_bot - max(self._px(4), (bar_bot - bar_top) * ratio)
                c.create_rectangle(
                    cx - bar_w / 2,
                    fill_top,
                    cx + bar_w / 2,
                    bar_bot,
                    fill=THEME["green"],
                    outline="",
                )
            c.create_text(
                cx,
                self._px(10),
                text=str(count),
                fill=THEME["text_muted"],
                font=("Segoe UI", 8, "bold"),
            )
            lbl = "SPACE" if k == "SPACE" else k
            c.create_text(
                cx,
                self._px(78),
                text=lbl,
                fill=THEME["text"],
                font=("Segoe UI", 8, "bold"),
            )

    # ------------------------------------------------------------------
    # Settings & Validation
    # ------------------------------------------------------------------
    def _build_settings_from_ui(self) -> Settings:
        mode_key, pos_key, opacity = self._resolve_overlay_config()
        auto_stop_min = AUTO_STOP_OPTIONS.get(self.var_auto_stop.get(), 0)
        return Settings(
            use_w=self.var_w.get(),
            use_a=self.var_a.get(),
            use_s=self.var_s.get(),
            use_d=self.var_d.get(),
            use_space=self.var_space.get(),
            extra_keys=self.var_extra.get().strip(),
            min_wait_sec=parse_german_float(self.var_min_wait.get()),
            max_wait_sec=parse_german_float(self.var_max_wait.get()),
            min_hold_ms=int(round(parse_german_float(self.var_min_hold.get()))),
            max_hold_ms=int(round(parse_german_float(self.var_max_hold.get()))),
            allow_combos=self.var_combos.get(),
            start_countdown=self.var_countdown.get(),
            always_on_top=self.var_ontop.get(),
            toggle_hotkey=self._current_hotkey_name(),
            sound_enabled=self.var_sound.get(),
            overlay_mode=mode_key,
            overlay_position=pos_key,
            overlay_opacity=opacity,
            auto_stop_minutes=auto_stop_min,
        )

    def _persist_safely(self) -> None:
        if self._building:
            return
        try:
            s = self._build_settings_from_ui()
        except (ValueError, OverflowError):
            return
        if not save_settings(s):
            self._append_log_local("Warnung: Einstellungen konnten nicht gespeichert werden.")

    def _collect_settings(self) -> Optional[Settings]:
        try:
            s = self._build_settings_from_ui()
        except (ValueError, OverflowError):
            self._switch_tab("settings")
            messagebox.showerror(
                "Ungültige Eingabe",
                "Bitte gültige, endliche Zahlen für Pausen und Haltedauer eingeben.",
            )
            return None

        if (
            not math.isfinite(s.min_wait_sec)
            or not math.isfinite(s.max_wait_sec)
            or s.min_wait_sec < MIN_WAIT_SEC
            or s.max_wait_sec > MAX_WAIT_SEC
            or s.max_wait_sec < s.min_wait_sec
        ):
            self._switch_tab("settings")
            messagebox.showerror(
                "Ungültige Pause",
                f"Pause muss zwischen {MIN_WAIT_SEC:g} und {MAX_WAIT_SEC:g} Sek. liegen (Max ≥ Min).",
            )
            return None

        if (
            s.min_hold_ms < MIN_HOLD_MS
            or s.max_hold_ms > MAX_HOLD_MS
            or s.max_hold_ms < s.min_hold_ms
        ):
            self._switch_tab("settings")
            messagebox.showerror(
                "Ungültige Haltedauer",
                f"Haltedauer muss zwischen {MIN_HOLD_MS} und {MAX_HOLD_MS} ms liegen (Max ≥ Min).",
            )
            return None

        if len(s.extra_keys) > MAX_EXTRA_KEYS_LEN:
            messagebox.showerror(
                "Zu viele Extra-Tasten",
                f"Maximal {MAX_EXTRA_KEYS_LEN} Zeichen im Feld Extra-Tasten erlaubt.",
            )
            return None

        if s.extra_keys:
            parts = [p.strip() for p in s.extra_keys.replace(";", ",").split(",") if p.strip()]
            if len(parts) > MAX_EXTRA_KEYS_TOKENS:
                messagebox.showerror(
                    "Zu viele Extra-Tasten",
                    f"Maximal {MAX_EXTRA_KEYS_TOKENS} Extra-Tasten erlaubt.",
                )
                return None
            invalid = []
            for part in parts:
                if resolve_scancode(part) is None:
                    invalid.append(part)
            if invalid:
                preview = ", ".join(invalid[:10])
                if len(invalid) > 10:
                    preview += f" … (+{len(invalid) - 10} weitere)"
                messagebox.showerror(
                    "Unbekannte Taste(n)",
                    f"Folgende Extra-Tasten werden nicht unterstützt: {preview}",
                )
                return None

        if not s.enabled_keys():
            messagebox.showerror(
                "Keine Tasten gewählt",
                "Bitte mindestens eine Taste aktivieren.",
            )
            return None

        return s

    # ------------------------------------------------------------------
    # Logging
    # ------------------------------------------------------------------
    def _append_log_local(self, msg: str) -> None:
        if self._closed or not hasattr(self, "log_text"):
            return
        ts = datetime.datetime.now().strftime("%H:%M:%S")
        line = f"[{ts}] {msg}"
        try:
            self.log_text.configure(state="normal")
            self.log_text.insert("end", line + "\n")
            line_count = int(self.log_text.index("end-1c").split(".")[0])
            if line_count > MAX_LOG_LINES:
                self.log_text.delete("1.0", f"{line_count - KEEP_LOG_LINES}.0")
            self.log_text.see("end")
            self.log_text.configure(state="disabled")

            self._recent_entries.append(line)
            if len(self._recent_entries) > 3:
                self._recent_entries = self._recent_entries[-3:]
            self.feed_label.configure(text="\n".join(self._recent_entries), fg="#cfd8ea")
        except tk.TclError:
            pass

    def _log(self, msg: str, gen: Optional[int] = None) -> None:
        self._enqueue_ui(gen, lambda m=msg: self._append_log_local(m))

    def _clear_log(self) -> None:
        self._recent_entries.clear()
        self._action_count = 0
        self._key_counts.clear()
        self.stat_actions.configure(text="0")
        self.log_text.configure(state="normal")
        self.log_text.delete("1.0", "end")
        self.log_text.configure(state="disabled")
        self.feed_label.configure(text="Verlauf und Zähler zurückgesetzt.\n\n", fg=THEME["text_muted"])
        self._redraw_distribution()

    # ------------------------------------------------------------------
    # Core Control Loop
    # ------------------------------------------------------------------
    def toggle(self) -> None:
        if self._running:
            self.stop()
        else:
            self.start()

    def start(self) -> None:
        if self._running:
            return
        settings = self._collect_settings()
        if settings is None:
            return
        self.settings = settings
        if not save_settings(settings):
            self._append_log_local("Warnung: Einstellungen konnten nicht gespeichert werden.")
        self._apply_overlay_settings()

        # Fresh per-session Event + generation ID prevent dual-worker races and stale UI updates
        self._session_gen += 1
        gen = self._session_gen
        stop_event = threading.Event()
        self._stop_event = stop_event
        self._running = True
        self._session_start_mono = time.monotonic()
        self.live_edit_hint.configure(text="")

        self.toggle_btn.set_style(
            text=f"Anti-AFK stoppen  ({self._active_hotkey_name})",
            bg_color=THEME["red"],
            hover_color=THEME["red_hover"],
        )

        enabled_display = ", ".join(display_key_name(k) for k in settings.enabled_keys())
        self._append_log_local(f"Gestartet — Tasten: {enabled_display}")
        play_chime("on", settings.sound_enabled)

        self._worker = threading.Thread(
            target=self._run_loop,
            args=(settings, stop_event, gen),
            daemon=True,
        )
        self._worker.start()

    def stop(self, emergency: bool = False, auto_timeout: bool = False) -> None:
        # Advance session generation immediately so queued worker UI events are dropped
        self._session_gen += 1
        self._stop_event.set()
        self.sender.release_all()
        self._clear_pressed_keycaps()
        was_running = self._running
        self._running = False
        self._session_start_mono = None
        if hasattr(self, "live_edit_hint"):
            self.live_edit_hint.configure(text="")

        self.toggle_btn.set_style(
            text=f"Anti-AFK starten  ({self._active_hotkey_name})",
            bg_color=THEME["accent"],
            hover_color=THEME["accent_hover"],
        )

        if was_running or emergency:
            if emergency:
                self._append_log_local("NOT-AUS (F9) — alle Tasten losgelassen")
                play_chime("emergency", self.var_sound.get())
                self._set_visual_state(
                    "emergency",
                    "NOT-AUS GESTOPPT",
                    "Alle Tasten sofort losgelassen",
                    0.0,
                    flash_overlay_ms=2600,
                )
            elif auto_timeout:
                self._append_log_local("Auto-Stopp-Timer abgelaufen — gestoppt")
                play_chime("off", self.var_sound.get())
                self._set_visual_state(
                    "idle",
                    "ANTI-AFK: AUS",
                    "Auto-Stopp-Timer abgelaufen",
                    0.0,
                    flash_overlay_ms=2600,
                )
            else:
                self._append_log_local("Gestoppt — alle Tasten losgelassen")
                play_chime("off", self.var_sound.get())
                self._set_visual_state(
                    "idle",
                    "ANTI-AFK: AUS",
                    f"Gestoppt · {self._active_hotkey_name} zum Starten",
                    0.0,
                    flash_overlay_ms=2000,
                )

    def _run_loop(self, settings: Settings, stop_event: threading.Event, gen: int) -> None:
        enabled_keys = settings.enabled_keys()
        try:
            if settings.start_countdown:
                for remaining in (3, 2, 1):
                    if stop_event.is_set():
                        return
                    prog = (4 - remaining) / 3.0
                    self._enqueue_ui(
                        gen,
                        lambda r=remaining, p=prog: self._set_visual_state(
                            "countdown",
                            f"STARTET IN {r} …",
                            "Jetzt ins Spiel wechseln",
                            p,
                            next_text=f"{r} s",
                        ),
                    )
                    if stop_event.wait(1.0):
                        return

            while not stop_event.is_set():
                keys = self.generator.choose_keys(enabled_keys, settings.allow_combos)
                if not keys:
                    break

                press_events: List[Tuple[float, str]] = []
                release_events: List[Tuple[float, str]] = []
                press_offset = 0.0
                hold_ms_map: Dict[str, int] = {}

                for idx, key in enumerate(keys):
                    if idx > 0:
                        press_offset += self.generator.choose_stagger_seconds()
                    hold_sec = self.generator.choose_hold_seconds(
                        key, settings.min_hold_ms, settings.max_hold_ms
                    )
                    hold_ms_map[key] = int(round(hold_sec * 1000))
                    press_events.append((press_offset, key))
                    release_events.append((press_offset + hold_sec, key))

                events: List[Tuple[float, str, str]] = []
                for t, k in press_events:
                    events.append((t, "down", k))
                for t, k in release_events:
                    events.append((t, "up", k))
                events.sort(key=lambda item: (item[0], 0 if item[1] == "up" else 1))

                short_keys = " + ".join("SPACE" if k == "SPACE" else k for k in keys)
                label = " + ".join(display_key_name(k) for k in keys)
                max_hold_ms = max(hold_ms_map.values())
                pressed_any_ok = False
                pressed_keys_ok: List[str] = []
                blocked_error: Optional[int] = None

                start_mono = time.monotonic()
                for offset, kind, key in events:
                    wait_for = (start_mono + offset) - time.monotonic()
                    if wait_for > 0:
                        if stop_event.wait(wait_for):
                            return
                    if stop_event.is_set():
                        return
                    if kind == "down":
                        ok = self.sender.press(key)
                        if ok:
                            pressed_any_ok = True
                            pressed_keys_ok.append(key)
                            self._enqueue_ui(
                                gen,
                                lambda lbl=label, sk=short_keys, hm=max_hold_ms, k=key: (
                                    self._set_keycap_pressed(k, True),
                                    self._set_visual_state(
                                        "pressing",
                                        "ANTI-AFK: AN",
                                        f"Drückt: {lbl} ({hm} ms)",
                                        1.0,
                                        active_keys=sk,
                                        next_text=sk,
                                    ),
                                ),
                            )
                        else:
                            blocked_error = self.sender.last_error
                    else:
                        self.sender.release(key)
                        self._enqueue_ui(gen, lambda k=key: self._set_keycap_pressed(k, False))

                self.sender.release_all()
                self._enqueue_ui(gen, self._clear_pressed_keycaps)

                if pressed_any_ok:
                    sent_keys = list(dict.fromkeys(pressed_keys_ok))

                    def record_action(ks: List[str] = sent_keys) -> None:
                        self._action_count += 1
                        for k in ks:
                            self._key_counts[k] = self._key_counts.get(k, 0) + 1
                        self.stat_actions.configure(text=str(self._action_count))
                        if self._active_tab == "log":
                            self._redraw_distribution()

                    self._enqueue_ui(gen, record_action)
                    next_wait = self.generator.choose_wait_seconds(settings.min_wait_sec, settings.max_wait_sec)
                    details = ", ".join(f"{display_key_name(k)} {hold_ms_map[k]}ms" for k in sent_keys)
                    self._log(f"{details} → Pause {next_wait:.1f}s".replace(".", ","), gen=gen)
                else:
                    err_code = blocked_error if blocked_error is not None else 0
                    self._log(
                        f"Warnung: SendInput blockiert (Code {err_code}) — ggf. als Admin starten.",
                        gen=gen,
                    )
                    self._enqueue_ui(
                        gen,
                        lambda: self._set_visual_state(
                            "warning",
                            "INPUT BLOCKIERT",
                            "Ziel-Fenster blockiert Eingabe — als Admin starten?",
                            0.0,
                            next_text="Blockiert",
                        ),
                    )
                    next_wait = self.generator.choose_wait_seconds(settings.min_wait_sec, settings.max_wait_sec)

                wait_end = time.monotonic() + next_wait
                while not stop_event.is_set():
                    left = wait_end - time.monotonic()
                    if left <= 0:
                        break
                    frac = 1.0 - (left / next_wait) if next_wait > 0 else 1.0
                    left_str = f"{left:.1f} s".replace(".", ",")
                    if pressed_any_ok:
                        self._enqueue_ui(
                            gen,
                            lambda ls=left_str, p=frac: self._set_visual_state(
                                "active",
                                "ANTI-AFK: AN",
                                f"Nächste Taste in {ls}",
                                p,
                                next_text=ls,
                            ),
                        )
                    sleep_step = min(0.18, left)
                    if stop_event.wait(sleep_step):
                        return
        finally:
            self.sender.release_all()
            if not self._closed:
                self._enqueue_ui(gen, self._clear_pressed_keycaps)

    # ------------------------------------------------------------------
    # Timers & Hotkey Listener
    # ------------------------------------------------------------------
    def _schedule_ui_tick(self) -> None:
        if self._closed:
            return
        self._drain_ui_queue()
        self.status_dot.step_pulse()
        self.overlay.tick()

        if self._running and self._session_start_mono is not None:
            elapsed = time.monotonic() - self._session_start_mono
            if self.settings.auto_stop_minutes > 0:
                limit_sec = self.settings.auto_stop_minutes * 60
                remaining = max(0.0, limit_sec - elapsed)
                self.stat_runtime.configure(text=f"{fmt_duration(elapsed)} (-{fmt_duration(remaining)})")
                if elapsed >= limit_sec:
                    self.stop(auto_timeout=True)
            else:
                self.stat_runtime.configure(text=fmt_duration(elapsed))

        self._tick_job = self.root.after(100, self._schedule_ui_tick)

    def _start_hotkey_listener(self) -> None:
        def poll() -> None:
            while not self._hotkey_stop_event.is_set():
                with self._hotkey_lock:
                    hk_vk = self._active_hotkey_vk
                    prev_toggle = self._toggle_was_down
                toggle_down = is_key_currently_down(hk_vk)
                f9_down = is_key_currently_down(VK_F9)

                if toggle_down and not prev_toggle:
                    self._enqueue_ui(None, self.toggle)
                if f9_down and not self._f9_was_down:
                    self._enqueue_ui(None, lambda: self.stop(emergency=True))

                with self._hotkey_lock:
                    # Only update if hotkey wasn't switched mid-poll
                    if self._active_hotkey_vk == hk_vk:
                        self._toggle_was_down = toggle_down
                self._f9_was_down = f9_down
                self._hotkey_stop_event.wait(0.05)

        threading.Thread(target=poll, daemon=True).start()

    def _on_close(self) -> None:
        self._closed = True
        if self._tick_job is not None:
            try:
                self.root.after_cancel(self._tick_job)
            except tk.TclError:
                pass
            self._tick_job = None
        self._hotkey_stop_event.set()
        self._session_gen += 1
        self._stop_event.set()
        self.sender.release_all()
        self._persist_safely()
        self.overlay.destroy()
        self.root.destroy()


def main(argv: Optional[List[str]] = None) -> int:
    parser = argparse.ArgumentParser(
        prog="anti-afk",
        description="Windows Anti-AFK utility with randomized WASD/Space input and click-through HUD overlay.",
    )
    parser.add_argument("--version", action="version", version=f"%(prog)s {__version__}")
    parser.parse_args(argv)

    if tk is None:
        raise SystemExit("tkinter is required to launch the Anti-AFK GUI.")

    enable_dpi_awareness()
    root = tk.Tk()
    AntiAFKApp(root)
    root.mainloop()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
