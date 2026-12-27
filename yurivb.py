"""
YuriVB - a lightweight Windows text-to-speech app with an in-game pop-out.

Modes
  Game mode : Windows built-in (SAPI) voices only. No AI libraries, no network. As light as possible.
  Idle mode : AI voice - ElevenLabs, OpenAI (with a style prompt) or Piper (local / offline).

Hotkeys
  Ctrl+Enter            (global, configurable) show / hide the pop-out, even over a game
  Shift+Enter           (in any YuriVB text box) speak the text
  Esc                   (in the pop-out) hide it
  Ctrl+Shift+Backspace  (global, configurable) stop speaking

Settings are saved to %APPDATA%\\YuriVB\\settings.json, errors to yurivb.log next to it.
"""

from __future__ import annotations

import collections
import ctypes
import io
import json
import math
from html import escape as html_escape
import os
import queue
import shutil
import re
import sys
import tempfile
import threading
import time
import traceback
import uuid
import urllib.error
import urllib.parse
import urllib.request
import wave

from string import Template

APP_VERSION = "1.9.8"

from PySide6.QtCore import QObject, QPoint, QRect, QRectF, QRegularExpression, QSize, Qt, QTimer, QUrl, Signal
from PySide6.QtGui import (QActionGroup, QColor, QDesktopServices, QFont, QFontMetrics, QGuiApplication, QIcon,
                           QImage, QLinearGradient, QPainter, QPainterPath, QPalette, QPen, QPixmap,
                           QRegularExpressionValidator)
from PySide6.QtWidgets import (QAbstractItemView, QApplication, QButtonGroup, QCheckBox, QColorDialog, QComboBox,
                               QDialog,
                               QDoubleSpinBox, QFileDialog,
                               QInputDialog, QListWidgetItem, QMenu, QMessageBox, QStyle, QStyledItemDelegate,
                               QFrame, QGridLayout, QHBoxLayout, QHeaderView, QLabel, QLineEdit, QListWidget,
                               QPlainTextEdit, QProgressBar, QPushButton, QRadioButton, QScrollArea, QSlider,
                               QStackedWidget, QTextBrowser, QToolButton, QTreeWidget, QTreeWidgetItem,
                               QVBoxLayout, QWidget)

IS_WIN = sys.platform == "win32"
APP_NAME = "YuriVB"
APP_DIR = os.path.join(os.environ.get("APPDATA") or os.path.expanduser("~"), APP_NAME)
CONFIG_PATH = os.path.join(APP_DIR, "settings.json")
LOG_PATH = os.path.join(APP_DIR, "yurivb.log")
os.makedirs(APP_DIR, exist_ok=True)


def log(msg: str) -> None:
    try:
        with open(LOG_PATH, "a", encoding="utf-8") as f:
            f.write(time.strftime("%Y-%m-%d %H:%M:%S ") + msg.rstrip() + "\n")
    except OSError:
        pass


if sys.stdout is None:   # windowed .exe has no console; some libraries write to it
    sys.stdout = open(os.devnull, "w")
if sys.stderr is None:
    sys.stderr = open(os.devnull, "w")
os.environ.setdefault("HF_HUB_DISABLE_PROGRESS_BARS", "1")
os.environ.setdefault("HF_HUB_DISABLE_SYMLINKS_WARNING", "1")

sys.excepthook = lambda *exc: log("".join(traceback.format_exception(*exc)))

MISSING = []
try:
    import numpy as np
except ImportError:
    np = None
    MISSING.append("numpy")
try:
    import sounddevice as sd
except Exception:  # also catches "PortAudio library not found"
    sd = None
    MISSING.append("sounddevice")
try:
    import keyboard
except Exception:
    keyboard = None
    MISSING.append("keyboard")

# --------------------------------------------------------------------------- settings

AI_ENGINES = ["ElevenLabs", "OpenAI", "Piper (local)", "Kokoro (local)"]
# Kokoro voices: (id, label). The first letter of the id is the accent: a = American, b = British.
KOKORO_VOICES = [("af_bella", "Bella - cute and lively (American)"), ("af_heart", "Heart - warm (American)"),
                 ("af_sky", "Sky - soft (American)"), ("af_nicole", "Nicole - whispery (American)"),
                 ("af_nova", "Nova (American)"), ("af_sarah", "Sarah (American)"),
                 ("bf_emma", "Emma (British)"), ("bf_isabella", "Isabella (British)"),
                 ("am_adam", "Adam (American, male)"), ("bm_george", "George (British, male)")]
OPENAI_VOICES = ["alloy", "ash", "ballad", "coral", "echo", "fable", "nova", "onyx", "sage", "shimmer", "verse"]

DEFAULTS = {
    "mode": "game",                      # "game" or "idle"
    "sapi_voice": "",
    "sapi_rate": 0,                      # -10 .. 10
    "ai_engine": "ElevenLabs",
    "eleven_api_key": "",
    "eleven_voice_id": "",
    "eleven_model": "eleven_multilingual_v2",
    "openai_api_key": "",
    "openai_voice": "onyx",
    "openai_model": "gpt-4o-mini-tts",
    "openai_style": "Speak like a calm, gravelly narrator with a dry sense of humour.",
    "piper_model": "",
    "kokoro_model": "",                  # kokoro-v1.0.onnx; voices-v1.0.bin sits next to it
    "kokoro_voice": "af_bella",
    "kokoro_speed": 1.08,
    "output_device": "",                 # "" = system default
    "monitor_device": "",                # "" = off
    "input_device": "",                  # "" = system default
    "mic_passthrough": False,
    "tts_volume": 100,                   # percent
    "popout_hotkey": "ctrl+enter",
    "stop_hotkey": "ctrl+shift+backspace",
    "close_after_speak": True,
    "minimize_in_game_mode": False,
    "popout_x": None,
    "popout_y": None,
    "popout_opacity": 60,                # pop-out background, percent (text stays solid)
    "game_opacity": 100,                 # main window opacity in game mode, percent
    "theme": "system",                   # "system", "dark" or "light"
    "accent_mode": "windows",            # "windows" or "custom"
    "accent_hex": "#7c5cff",
    "unlocked_themes": [],
    "win_geom": None,
    "sounds": [],                        # [{id, name, path, hotkey, volume, folder, trim_start, trim_end, lufs, length}]
    "sb_volume": 100,
    "sb_balance": True,                  # play every sound at the same loudness (quiet ones raised, loud ones lowered)
    "sb_monitor": True,                  # soundboard also plays on the "Also play on" device
    "sb_press_again_stops": False,
    "sb_one_at_a_time": False,           # playing a sound cuts off the sound that's playing
    "sb_stop_hotkey": "",                # stops every sound, but not speech
    "sb_folders": [],                    # [{id, name, color}]; a sound's "folder" is a folder id, "" = Unsorted
    "sb_current_folder": "*",            # "*" = All sounds
    "stt_enabled": False,                # voice input (speech to text) mode
    "stt_on_startup": False,
    "stt_model": "large-v3-turbo",
    "stt_device": "auto",                # auto / gpu / cpu
    "stt_ptt_key": "f8",
    "stt_ptt_style": "hold",             # hold / toggle
    "stt_auto": False,                   # auto listening: starts when you talk, stops after a pause
    "stt_vad_db": -50,                   # auto listening threshold, dB (lower = more sensitive, for whispers)
    "stt_vad_silence_ms": 1000,          # auto listening stops after this much quiet
    "stt_auto_pause_speaking": True,     # auto listening ignores the mic while YuriVB is speaking
    "stt_popout_text": True,             # show what you say in the pop-out (without taking focus)
    "stt_live_text": True,               # update that text live while you're still talking
    "stt_toggle_hotkey": "",
    "stt_vr_ptt": True,                  # SteamVR controller button as push-to-talk (bound in SteamVR)
    "stt_vr_captions": True,             # show what you say at the bottom of the VR view (SteamVR overlay)
    "stt_echo_filter": True,             # take headset / game sound out of the mic (echo cancellation)
    "stt_echo_device": "",               # the output whose sound is filtered out; "" = Windows default output
    "stt_show_first": False,             # show recognised text in the pop-out before speaking
    "stt_cues": True,
    "stt_words": "",
    "update_auto": True,                 # check GitHub for a new version (idle mode only, about once a day)
    "update_last_check": 0,              # time of the last automatic check
    "update_skip": "",                   # a version the user chose to skip
}


def load_config() -> dict:
    cfg = dict(DEFAULTS)
    try:
        with open(CONFIG_PATH, encoding="utf-8") as f:
            data = json.load(f)
        cfg.update({k: v for k, v in data.items() if k in DEFAULTS})
    except (OSError, ValueError):
        pass
    return cfg


def save_config(cfg: dict) -> None:
    tmp = CONFIG_PATH + ".tmp"
    try:
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump(cfg, f, indent=2)
        os.replace(tmp, CONFIG_PATH)
    except OSError as e:
        log(f"save_config failed: {e}")

# --------------------------------------------------------------------------- Win32 helpers

if IS_WIN:
    from ctypes import wintypes

    user32 = ctypes.windll.user32
    kernel32 = ctypes.windll.kernel32
    user32.GetForegroundWindow.restype = wintypes.HWND
    user32.SetForegroundWindow.argtypes = [wintypes.HWND]
    user32.BringWindowToTop.argtypes = [wintypes.HWND]
    user32.IsWindow.argtypes = [wintypes.HWND]
    user32.GetWindowThreadProcessId.argtypes = [wintypes.HWND, ctypes.c_void_p]
    user32.GetWindowThreadProcessId.restype = wintypes.DWORD
    user32.AttachThreadInput.argtypes = [wintypes.DWORD, wintypes.DWORD, wintypes.BOOL]
    user32.SetWindowPos.argtypes = [wintypes.HWND, wintypes.HWND, ctypes.c_int, ctypes.c_int,
                                    ctypes.c_int, ctypes.c_int, wintypes.UINT]
    HWND_TOPMOST = wintypes.HWND(-1)
    SWP_NOSIZE, SWP_NOMOVE, SWP_SHOWWINDOW = 0x0001, 0x0002, 0x0040


def get_foreground():
    return user32.GetForegroundWindow() if IS_WIN else None


def force_foreground(hwnd, topmost: bool = False) -> None:
    """Bring a window to the front and give it keyboard focus, even while a game has focus."""
    if not IS_WIN or not hwnd or not user32.IsWindow(hwnd):
        return
    fg = user32.GetForegroundWindow()
    cur = kernel32.GetCurrentThreadId()
    fg_tid = user32.GetWindowThreadProcessId(fg, None) if fg else 0
    attached = False
    if fg_tid and fg_tid != cur:
        attached = bool(user32.AttachThreadInput(fg_tid, cur, True))
    try:
        if topmost:
            user32.SetWindowPos(hwnd, HWND_TOPMOST, 0, 0, 0, 0, SWP_NOMOVE | SWP_NOSIZE | SWP_SHOWWINDOW)
        user32.BringWindowToTop(hwnd)
        user32.SetForegroundWindow(hwnd)
    finally:
        if attached:
            user32.AttachThreadInput(fg_tid, cur, False)

# --------------------------------------------------------------------------- audio

def _preferred_hostapi():
    """DirectSound: full device names, any sample rate, works with VB-Cable. Falls back to default."""
    try:
        for i, api in enumerate(sd.query_hostapis()):
            if "DirectSound" in api["name"]:
                return i
        return sd.default.hostapi
    except Exception:
        return 0


def list_devices(kind: str) -> list[str]:
    if sd is None:
        return []
    ha, names = _preferred_hostapi(), []
    try:
        for d in sd.query_devices():
            if d["hostapi"] == ha and d[f"max_{kind}_channels"] > 0 and d["name"] not in names:
                names.append(d["name"])
    except Exception as e:
        log(f"list_devices: {e}")
    return names


def device_index(name: str, kind: str):
    """Device name -> PortAudio index (None = system default)."""
    if not name or sd is None:
        return None
    ha = _preferred_hostapi()
    for i, d in enumerate(sd.query_devices()):
        if d["name"] == name and d["hostapi"] == ha and d[f"max_{kind}_channels"] > 0:
            return i
    log(f"{kind} device not found, using default: {name}")
    return None


def read_wav(src):
    """WAV path or file object -> (mono float32 array, sample rate)."""
    with wave.open(src, "rb") as wf:
        sr, ch, sw = wf.getframerate(), wf.getnchannels(), wf.getsampwidth()
        raw = wf.readframes(wf.getnframes())
    if sw == 2:
        a = np.frombuffer(raw, dtype="<i2").astype(np.float32) / 32768.0
    elif sw == 1:
        a = (np.frombuffer(raw, dtype=np.uint8).astype(np.float32) - 128.0) / 128.0
    elif sw == 4:
        a = np.frombuffer(raw, dtype="<i4").astype(np.float32) / 2147483648.0
    else:
        raise RuntimeError(f"Unsupported WAV sample width: {sw}")
    if ch > 1:
        a = a[: len(a) // ch * ch].reshape(-1, ch).mean(axis=1)
    return a, sr


def pcm16_to_float(raw: bytes):
    return np.frombuffer(raw[: len(raw) // 2 * 2], dtype="<i2").astype(np.float32) / 32768.0


def resample(a, sr: int, new_sr: int):
    if sr == new_sr or len(a) == 0:
        return a
    n = int(round(len(a) * new_sr / sr))
    x, xp = np.linspace(0, len(a) - 1, n), np.arange(len(a))
    if a.ndim == 1:
        return np.interp(x, xp, a).astype(np.float32)
    return np.column_stack([np.interp(x, xp, a[:, i]) for i in range(a.shape[1])]).astype(np.float32)


def load_audio_file(path: str):
    """Any WAV/MP3/OGG/FLAC file -> (stereo float32 array, sample rate)."""
    try:
        import soundfile as sf
        data, sr = sf.read(path, dtype="float32", always_2d=True)
    except ImportError:
        if not path.lower().endswith(".wav"):
            raise RuntimeError("MP3/OGG/FLAC support is missing from this build - use WAV or rebuild.")
        mono, sr = read_wav(path)
        data = mono[:, None]
    if data.shape[1] == 1:
        data = np.repeat(data, 2, axis=1)
    elif data.shape[1] > 2:
        data = data[:, :2]
    return np.ascontiguousarray(resample(data, sr, 48000)), 48000


# ---- soundboard: loudness balancing and trimming
SB_TARGET_LUFS = -16.0     # every sound is brought to about this loudness when "balance" is on
SB_MAX_BOOST_DB = 24.0     # quiet sounds are raised by at most this much (so near-silence isn't blown up)
SB_MAX_CUT_DB = 24.0
SB_PEAK_CEILING = 0.89     # about -1 dBFS: peaks above this are smoothly held down instead of clipping
SB_EDGE_FADE_S = 0.005     # tiny fade at trimmed edges, so a cut in mid-sound doesn't click


def _k_weighting_power(n_fft: int, sr: int):
    """|H|^2 of the ITU-R BS.1770 K-weighting filter at each rfft bin (coefficients are for 48 kHz)."""
    w = 2 * np.pi * np.fft.rfftfreq(n_fft, 1.0 / sr) / sr
    z1, z2 = np.exp(-1j * w), np.exp(-2j * w)
    shelf = ((1.53512485958697 - 2.69169618940638 * z1 + 1.19839281085285 * z2)
             / (1.0 - 1.69065929318241 * z1 + 0.73248077421585 * z2))
    hp = (1.0 - 2.0 * z1 + z2) / (1.0 - 1.99004745483398 * z1 + 0.99007225036621 * z2)
    return np.abs(shelf * hp) ** 2


def loudness_lufs(data, sr: int):
    """Integrated loudness (BS.1770-style, gated) of a mono or stereo clip, or None if it's silent."""
    if data is None or len(data) == 0:
        return None
    x = data if data.ndim == 2 else data[:, None]
    if sr != 48000:
        x = resample(x, sr, 48000)
        sr = 48000
    n = len(x)
    # Filter in chunks of a few seconds (FFT of the whole clip is slow for long sounds). Each chunk carries
    # 0.1 s of the audio before it so the filter has settled, and zero padding so its tail doesn't wrap.
    chunk, pre = 1 << 18, sr // 10
    n_fft = 1 << int(math.ceil(math.log2(min(n, chunk) + 2 * pre)))
    mag = np.sqrt(_k_weighting_power(n_fft, sr))
    power = np.zeros(n, dtype=np.float64)
    for s in range(0, n, chunk):
        a = max(0, s - pre)
        seg = x[a:s + chunk].astype(np.float64)
        y = np.fft.irfft(np.fft.rfft(seg, n_fft, axis=0) * mag[:, None], n_fft, axis=0)[s - a:len(seg)]
        power[s:s + len(y)] = (y * y).sum(axis=1)
    block, step = int(0.4 * sr), int(0.1 * sr)
    if n <= block:
        z = np.array([power.mean()])
    else:
        csum = np.concatenate(([0.0], np.cumsum(power)))
        starts = np.arange(0, n - block + 1, step)
        z = (csum[starts + block] - csum[starts]) / block
    lk = -0.691 + 10 * np.log10(np.maximum(z, 1e-20))
    z = z[lk > -70.0]                                        # absolute gate
    if len(z) == 0:
        return None
    rel = -0.691 + 10 * np.log10(z.mean()) - 10.0            # relative gate
    z = z[-0.691 + 10 * np.log10(z) > rel]
    return float(-0.691 + 10 * np.log10(z.mean()))


def limit_peaks(x, sr: int = 48000, ceiling: float = SB_PEAK_CEILING):
    """Hold peaks under `ceiling` with a smooth look-ahead limiter, instead of hard clipping."""
    env = np.abs(x).max(axis=1) if x.ndim == 2 else np.abs(x)
    if len(env) == 0 or env.max() <= ceiling:
        return x
    blk = 64
    nb = -(-len(env) // blk)
    padded = np.zeros(nb * blk, dtype=env.dtype)
    padded[:len(env)] = env
    need = np.minimum(1.0, ceiling / np.maximum(padded.reshape(nb, blk).max(axis=1), 1e-9))
    g = need.copy()
    for k in (1, 2, 3):                                      # look ahead ~4 ms so the gain is already down
        g[:-k] = np.minimum(g[:-k], need[k:])
    rel = math.exp(-blk / (0.08 * sr))                       # then let go over ~80 ms
    gl = g.tolist()
    for i in range(1, nb):
        back = 1.0 - (1.0 - gl[i - 1]) * rel
        if back < gl[i]:
            gl[i] = back
    g = np.array(gl)
    edges = np.minimum(np.concatenate(([g[0]], g)), np.concatenate((g, [g[-1]])))   # never above either block
    gain = np.interp(np.arange(nb * blk), np.arange(nb + 1) * blk, edges)[:len(env)].astype(np.float32)
    y = x * (gain[:, None] if x.ndim == 2 else gain)
    return np.clip(y, -1.0, 1.0).astype(np.float32)


_MEASURE = object()


def balance_loudness(data, sr: int, lufs=_MEASURE):
    """Bring a clip to SB_TARGET_LUFS. `lufs` is its loudness if already known (None = silent).
    Returns (new data, gain in dB applied)."""
    if lufs is _MEASURE:
        lufs = loudness_lufs(data, sr)
    if lufs is None:
        return data, 0.0
    gain_db = max(-SB_MAX_CUT_DB, min(SB_MAX_BOOST_DB, SB_TARGET_LUFS - lufs))
    y = (data * (10 ** (gain_db / 20))).astype(np.float32)
    return limit_peaks(y, sr), gain_db


def trim_range(n: int, sr: int, start: float = 0.0, end: float = 0.0):
    """A sound's trim settings (seconds; end 0 = to the end) -> sample range (a, b) inside 0..n."""
    a = min(n, max(0, int(round((start or 0) * sr))))
    b = n if not end or end <= 0 else min(n, int(round(end * sr)))
    return a, max(a, b)


def prepare_sound(data, sr: int, start: float = 0.0, end: float = 0.0, balance: bool = True, lufs=_MEASURE):
    """Cut a soundboard clip to its trim range and (optionally) balance its loudness.
    `lufs`: the trimmed clip's loudness if already known. Returns (audio, gain in dB applied by balancing)."""
    n = len(data)
    a, b = trim_range(n, sr, start, end)
    y = np.array(data[a:b], dtype=np.float32, copy=True)
    fade = min(int(SB_EDGE_FADE_S * sr), len(y) // 2)
    if fade > 1:
        ramp = np.linspace(0.0, 1.0, fade, dtype=np.float32)
        if y.ndim == 2:
            ramp = ramp[:, None]
        if a > 0:
            y[:fade] *= ramp
        if b < n:
            y[-fade:] *= ramp[::-1]
    if balance and len(y):
        return balance_loudness(y, sr, lufs)
    return y, 0.0


class _Clip:
    __slots__ = ("data", "pos", "done")

    def __init__(self, data):
        self.data, self.pos, self.done = data, 0, threading.Event()


class DeviceOutput:
    """One output device, opened once and kept open, mixing any number of clips together.

    Clips are keyed: "tts" for speech, a sound's id for soundboard sounds. Submitting a key
    that is already playing restarts it. Keeping the stream open avoids drivers that hang
    when a stream is opened and closed for every line.
    """

    def __init__(self, name: str):
        self.name = name
        self.lock = threading.Lock()
        self.clips: dict = {}
        idx = device_index(name, "output")
        info = sd.query_devices(idx) if idx is not None else sd.query_devices(kind="output")
        self.sr = int(info["default_samplerate"]) or 48000
        self.stream = sd.OutputStream(device=idx, samplerate=self.sr, channels=2, dtype="float32",
                                      callback=self._callback)
        self.stream.start()
        log(f"opened output '{name or 'default'}' at {self.sr} Hz")

    def _callback(self, outdata, frames, t, status):
        outdata.fill(0)
        with self.lock:
            if not self.clips:
                return
            for key, c in list(self.clips.items()):
                chunk = c.data[c.pos:c.pos + frames]
                n = len(chunk)
                outdata[:n] += chunk
                c.pos += n
                if c.pos >= len(c.data):
                    del self.clips[key]
                    c.done.set()
        np.clip(outdata, -1.0, 1.0, out=outdata)

    def submit(self, key, data, sr: int) -> _Clip:
        if data.ndim == 1:
            data = np.column_stack((data, data))
        clip = _Clip(np.ascontiguousarray(resample(data, sr, self.sr), dtype=np.float32))
        with self.lock:
            old = self.clips.pop(key, None)
            self.clips[key] = clip
        if old:
            old.done.set()
        return clip

    def cancel(self, key=None, keep=()):
        """Cancel one clip, or every clip except those in `keep`."""
        with self.lock:
            keys = [key] if key is not None else [k for k in self.clips if k not in keep]
            for k in keys:
                c = self.clips.pop(k, None)
                if c:
                    c.done.set()

    def playing(self, key) -> bool:
        with self.lock:
            return key in self.clips

    @property
    def healthy(self) -> bool:
        try:
            return self.stream.active
        except Exception:
            return False

    def close(self):
        self.cancel()
        try:
            self.stream.abort()
            self.stream.close()
        except Exception:
            pass


class Player:
    """Speech (blocking, one line at a time) and soundboard sounds (fire-and-forget), mixed together."""

    TTS = "tts"

    def __init__(self):
        self.stop_event = threading.Event()
        self.outputs: dict = {}
        self.lock = threading.RLock()
        self.reset_requested = False   # set by the UI when devices change

    def stop(self):
        """Stop the current speech line."""
        self.stop_event.set()

    def stop_sounds(self):
        with self.lock:
            for out in self.outputs.values():
                out.cancel(keep=(self.TTS,))

    def reset(self):
        with self.lock:
            for out in self.outputs.values():
                out.close()
            self.outputs.clear()

    def _output(self, name):   # call with self.lock held
        if self.reset_requested:
            self.reset_requested = False
            self.reset()
        out = self.outputs.get(name)
        if out is not None and not out.healthy:
            log(f"output '{name or 'default'}' stopped responding - reopening")
            out.close()
            out = None
        if out is None:
            out = self.outputs[name] = DeviceOutput(name)
        return out

    def _submit_all(self, key, data, sr, device_names):
        clips, errors = [], []
        with self.lock:
            for name in device_names:
                try:
                    clips.append(self._output(name).submit(key, data, sr))
                except Exception as e:
                    log(traceback.format_exc())
                    stale = self.outputs.pop(name, None)
                    if stale:
                        stale.close()
                    errors.append(f"{name or 'default output'}: {e}")
        return clips, errors

    def play(self, audio, sr: int, device_names: list, volume: float):
        """Speak one line and wait until it has finished (or been stopped)."""
        with self.lock:
            for name in [n for n in self.outputs if n not in device_names]:   # devices no longer used
                self.outputs.pop(name).close()
        self.stop_event.clear()
        audio = np.clip(audio * volume, -1.0, 1.0).astype(np.float32)
        clips, errors = self._submit_all(self.TTS, audio, sr, device_names)

        deadline = time.monotonic() + len(audio) / sr + 3.0
        while clips and not all(c.done.is_set() for c in clips):
            if self.stop_event.is_set():
                break
            if time.monotonic() > deadline:
                # The device stopped pulling audio - reopen it next time instead of hanging.
                log("playback timed out - resetting audio outputs")
                self.reset()
                errors.append("audio device stopped responding (it will be reopened next time)")
                break
            time.sleep(0.03)
        with self.lock:
            for out in self.outputs.values():
                out.cancel(self.TTS)
        if errors:
            raise RuntimeError("; ".join(errors))

    def play_sound(self, key, data, sr: int, device_names: list, volume: float, solo: bool = False):
        """Start a soundboard sound and return straight away. `solo` cuts off the other sounds first."""
        if solo:
            with self.lock:
                for out in self.outputs.values():
                    out.cancel(keep=(self.TTS, "cue"))
        clips, errors = self._submit_all(key, data * volume if volume != 1.0 else data, sr, device_names)
        if errors:
            raise RuntimeError("; ".join(errors))

    def is_playing(self, key) -> bool:
        with self.lock:
            return any(o.playing(key) for o in self.outputs.values())

    def cancel_sound(self, key):
        with self.lock:
            for o in self.outputs.values():
                o.cancel(key)


class Passthrough:
    """Routes a microphone into the output device (e.g. a virtual cable) so friends hear you AND the TTS."""

    SR, BLOCK = 48000, 480

    def __init__(self):
        self.streams = []
        self.buf = collections.deque(maxlen=25)  # ~250 ms max latency, drops oldest if it drifts

    def start(self, in_name: str, out_name: str):
        self.stop()

        def on_in(indata, frames, t, status):
            self.buf.append(indata[:, 0].copy())

        def on_out(outdata, frames, t, status):
            need, pieces = frames, []
            while need > 0 and self.buf:
                chunk = self.buf[0]
                if len(chunk) <= need:
                    pieces.append(self.buf.popleft())
                    need -= len(chunk)
                else:
                    pieces.append(chunk[:need])
                    self.buf[0] = chunk[need:]
                    need = 0
            mono = np.concatenate(pieces) if pieces else np.zeros(0, np.float32)
            if len(mono) < frames:
                mono = np.concatenate((mono, np.zeros(frames - len(mono), np.float32)))
            outdata[:, 0] = mono
            outdata[:, 1] = mono

        try:
            i = sd.InputStream(device=device_index(in_name, "input"), channels=1, samplerate=self.SR,
                               blocksize=self.BLOCK, dtype="float32", callback=on_in)
            o = sd.OutputStream(device=device_index(out_name, "output"), channels=2, samplerate=self.SR,
                                blocksize=self.BLOCK, dtype="float32", callback=on_out)
            self.streams = [i, o]
            i.start()
            o.start()
        except Exception:
            self.stop()
            raise

    def stop(self):
        for s in self.streams:
            try:
                s.abort()
                s.close()
            except Exception:
                pass
        self.streams = []
        self.buf.clear()

# --------------------------------------------------------------------------- voices

class SapiEngine:
    """Windows built-in voices (SAPI 5). Create it on the thread that will use it."""

    def __init__(self):
        if not IS_WIN:
            raise RuntimeError("Windows voices are only available on Windows.")
        import pythoncom
        import win32com.client
        pythoncom.CoInitialize()
        self.client = win32com.client
        self.voice = win32com.client.Dispatch("SAPI.SpVoice")
        self.current = None

    @staticmethod
    def list_voices() -> list[str]:
        if not IS_WIN:
            return []
        try:
            import win32com.client
            toks = win32com.client.Dispatch("SAPI.SpVoice").GetVoices()
            return [toks.Item(i).GetDescription() for i in range(toks.Count)]
        except Exception as e:
            log(f"list SAPI voices: {e}")
            return []

    def synth(self, text: str, cfg: dict):
        name = cfg["sapi_voice"]
        if name and name != self.current:
            toks = self.voice.GetVoices()
            for i in range(toks.Count):
                if toks.Item(i).GetDescription() == name:
                    self.voice.Voice = toks.Item(i)
                    break
            self.current = name
        self.voice.Rate = max(-10, min(10, int(cfg["sapi_rate"])))
        self.voice.Volume = 100
        fd, path = tempfile.mkstemp(prefix="yurivb_", suffix=".wav")
        os.close(fd)
        try:
            stream = self.client.Dispatch("SAPI.SpFileStream")
            stream.Open(path, 3, False)            # SSFMCreateForWrite
            self.voice.AudioOutputStream = stream
            try:
                self.voice.Speak(text, 16)         # SVSFIsNotXML, synchronous
            finally:
                stream.Close()
            return read_wav(path)
        finally:
            try:
                os.remove(path)
            except OSError:
                pass


def voice_sort_key(name: str):
    """Natural offline voices first, then natural online voices, then classic voices."""
    low = name.lower()
    if "natural" in low and "online" not in low:
        return (0, name)
    if "natural" in low or "online" in low:
        return (1, name)
    return (2, name)


def http_post(url: str, payload: dict, headers: dict, timeout: int = 60) -> bytes:
    req = urllib.request.Request(url, data=json.dumps(payload).encode("utf-8"), method="POST",
                                 headers={"Content-Type": "application/json", **headers})
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            return r.read()
    except urllib.error.HTTPError as e:
        detail = e.read().decode("utf-8", "replace")[:300]
        raise RuntimeError(f"HTTP {e.code}: {detail}") from None
    except urllib.error.URLError as e:
        raise RuntimeError(f"Network error: {e.reason}") from None


class ElevenLabsEngine:
    def synth(self, text: str, cfg: dict):
        key, vid = cfg["eleven_api_key"].strip(), cfg["eleven_voice_id"].strip()
        if not key or not vid:
            raise RuntimeError("Add your ElevenLabs API key and Voice ID in the Voice tab.")
        url = (f"https://api.elevenlabs.io/v1/text-to-speech/{urllib.parse.quote(vid)}"
               f"?output_format=pcm_22050")
        raw = http_post(url, {"text": text, "model_id": cfg["eleven_model"].strip() or "eleven_multilingual_v2"},
                        {"xi-api-key": key})
        return pcm16_to_float(raw), 22050


class OpenAIEngine:
    def synth(self, text: str, cfg: dict):
        key = cfg["openai_api_key"].strip()
        if not key:
            raise RuntimeError("Add your OpenAI API key in the Voice tab.")
        model = cfg["openai_model"].strip() or "gpt-4o-mini-tts"
        body = {"model": model, "voice": cfg["openai_voice"].strip() or "alloy",
                "input": text, "response_format": "pcm"}
        style = cfg["openai_style"].strip()
        if style and not model.startswith("tts-1"):   # older tts-1 models ignore/forbid instructions
            body["instructions"] = style
        raw = http_post("https://api.openai.com/v1/audio/speech", body, {"Authorization": f"Bearer {key}"})
        return pcm16_to_float(raw), 24000


class PiperEngine:
    def __init__(self):
        self.path, self.voice = None, None

    def synth(self, text: str, cfg: dict):
        path = cfg["piper_model"]
        if not path or not os.path.isfile(path):
            raise RuntimeError("Choose a Piper voice model (.onnx) in the Voice tab.")
        if path != self.path:
            try:
                from piper import PiperVoice
            except ImportError:
                raise RuntimeError("Piper isn't in this build. Rebuild with:  build.bat piper") from None
            self.voice, self.path = PiperVoice.load(path), path
        buf = io.BytesIO()
        with wave.open(buf, "wb") as wf:
            if hasattr(self.voice, "synthesize_wav"):   # piper-tts 1.3+
                self.voice.synthesize_wav(text, wf)
            else:                                        # older piper-tts
                self.voice.synthesize(text, wf)
        buf.seek(0)
        return read_wav(buf)


class KokoroEngine:
    """Kokoro: a free offline voice engine that sounds more natural than Piper."""

    def __init__(self):
        self.path, self.kokoro = None, None

    @staticmethod
    def voices_file(model_path: str) -> str:
        folder = os.path.dirname(model_path)
        for name in ("voices-v1.0.bin", "voices.bin"):
            if os.path.isfile(os.path.join(folder, name)):
                return os.path.join(folder, name)
        raise RuntimeError("Keep voices-v1.0.bin in the same folder as the Kokoro model.")

    def synth(self, text: str, cfg: dict):
        path = cfg["kokoro_model"]
        if not path or not os.path.isfile(path):
            raise RuntimeError("Choose the Kokoro model (kokoro-v1.0.onnx) in the Voice tab.")
        if path != self.path:
            try:
                from kokoro_onnx import Kokoro
            except ImportError:
                raise RuntimeError("Kokoro isn't in this build. Rebuild with:  build.bat piper") from None
            self.kokoro, self.path = Kokoro(path, self.voices_file(path)), path
        voice = (cfg.get("kokoro_voice") or "af_bella").strip()
        lang = "en-gb" if voice[:1] == "b" else "en-us"
        speed = min(max(float(cfg.get("kokoro_speed") or 1.0), 0.5), 2.0)
        audio, sr = self.kokoro.create(text, voice=voice, speed=speed, lang=lang)
        return np.asarray(audio, dtype=np.float32), sr


ENGINE_CLASSES = {"sapi": SapiEngine, "ElevenLabs": ElevenLabsEngine,
                  "OpenAI": OpenAIEngine, "Piper (local)": PiperEngine, "Kokoro (local)": KokoroEngine}


class SpeechWorker(threading.Thread):
    """Generates and plays speech one line at a time, off the UI thread."""

    def __init__(self, app):
        super().__init__(daemon=True)
        self.app = app
        self.q: queue.Queue = queue.Queue()
        self.player = Player()
        self.engines: dict = {}
        self.generation = 0
        self.speaking = False
        self.quiet_after = 0.0   # auto listening waits until this time after a line ends

    def say(self, text: str, mode: str):
        self.q.put((text, mode, self.generation))

    def stop(self):
        self.generation += 1
        try:
            while True:
                self.q.get_nowait()
        except queue.Empty:
            pass
        self.player.stop()

    def unload_ai(self):
        """Free AI engines (e.g. a loaded Piper model) when switching to game mode."""
        for name in list(self.engines):
            if name != "sapi":
                self.engines.pop(name, None)

    def run(self):
        while True:
            text, mode, gen = self.q.get()
            if gen != self.generation:
                continue
            cfg = dict(self.app.cfg)
            name = "sapi" if mode == "game" else cfg["ai_engine"]
            try:
                if np is None or sd is None:
                    raise RuntimeError("Audio libraries missing: " + ", ".join(MISSING))
                self.app.post("status", "Speaking…" if name == "sapi" else f"Generating with {name}…")
                engine = self.engines.get(name)
                if engine is None:
                    engine = self.engines[name] = ENGINE_CLASSES[name]()
                t0 = time.monotonic()
                audio, sr = engine.synth(text, cfg)
                log(f"{name}: {len(audio) / max(sr, 1):.1f}s of audio in {time.monotonic() - t0:.1f}s")
                if gen != self.generation or len(audio) == 0:
                    continue
                self.app.post("status", "Speaking…")
                outs = [cfg["output_device"]]
                if cfg["monitor_device"] and cfg["monitor_device"] != cfg["output_device"]:
                    outs.append(cfg["monitor_device"])
                self.speaking = True
                try:
                    self.player.play(audio, sr, outs, cfg["tts_volume"] / 100.0)
                finally:
                    self.speaking = False
                    self.quiet_after = time.monotonic() + 0.4
                self.app.post("status", "Ready")
            except Exception as e:
                log(traceback.format_exc())
                self.app.post("status", f"Error: {e}")

# --------------------------------------------------------------------------- speech to text

SPEECH_PACK_DIR = os.path.join(APP_DIR, "speechpack")
MODELS_DIR = os.path.join(APP_DIR, "models")
STT_MODELS = [  # (faster-whisper name, label, approx download)
    ("large-v3-turbo", "Large v3 Turbo - best accuracy (graphics card)", "1.6 GB"),
    ("distil-large-v3", "Distil Large v3 - fast and accurate", "1.5 GB"),
    ("medium.en", "Medium (English) - good", "1.5 GB"),
    ("small.en", "Small (English) - light, good on processor", "480 MB"),
    ("base.en", "Base (English) - lightest", "150 MB"),
]
# Phrases Whisper tends to invent from silence or breath noise.
HALLUCINATIONS = {"thank you", "thank you.", "thanks for watching!", "thanks for watching.", "thank you so much.",
                  "you", "you.", "bye.", "bye", ".", "...", "thank you very much.", "okay.",
                  "subtitles by the amara.org community", "please subscribe."}
SPEECH_PACK_PARTS = [  # (PyPI package, required major version, folder of DLLs inside the wheel)
    ("nvidia-cublas-cu12", "12", "nvidia/cublas/bin/"),
    ("nvidia-cudnn-cu12", "9", "nvidia/cudnn/bin/"),
]


def speech_pack_ready() -> bool:
    try:
        names = {n.lower() for n in os.listdir(SPEECH_PACK_DIR)}
    except OSError:
        return False
    return "cublas64_12.dll" in names and any(n.startswith("cudnn64_9") for n in names)


def prepare_speech_pack_dlls():
    """Let CTranslate2 find the CUDA libraries from the downloaded speech pack."""
    if IS_WIN and os.path.isdir(SPEECH_PACK_DIR):
        try:
            os.add_dll_directory(SPEECH_PACK_DIR)
        except (OSError, AttributeError):
            pass
        if SPEECH_PACK_DIR not in os.environ.get("PATH", ""):
            os.environ["PATH"] = SPEECH_PACK_DIR + os.pathsep + os.environ.get("PATH", "")


def _version_key(v: str):
    return tuple(int(p) if p.isdigit() else 0 for p in re.split(r"[.\-+]", v))


def download_speech_pack(progress):
    """Fetch NVIDIA's cuBLAS 12 + cuDNN 9 DLLs (the official pip wheels) into SPEECH_PACK_DIR.

    progress(fraction, message) is called from this (background) thread.
    """
    import zipfile
    os.makedirs(SPEECH_PACK_DIR, exist_ok=True)
    plan = []
    for pkg, major, inner in SPEECH_PACK_PARTS:
        with urllib.request.urlopen(f"https://pypi.org/pypi/{pkg}/json", timeout=30) as r:
            meta = json.load(r)
        best = None
        for ver, files in meta["releases"].items():
            if not ver.startswith(major + ".") or re.search(r"[A-Za-z]", ver):
                continue   # wrong major version, or a dev / pre-release build
            for f in files:
                if f["filename"].endswith("win_amd64.whl") and not f.get("yanked"):
                    if best is None or _version_key(ver) > _version_key(best[0]):
                        best = (ver, f)
        if best is None:
            raise RuntimeError(f"No Windows download found for {pkg}")
        plan.append((pkg, inner, best[1]))
    total = sum(f["size"] for _, _, f in plan) or 1
    done = 0
    for pkg, inner, f in plan:
        tmp = os.path.join(tempfile.gettempdir(), f["filename"])
        try:
            with urllib.request.urlopen(f["url"], timeout=60) as r, open(tmp, "wb") as out:
                while True:
                    chunk = r.read(1 << 20)
                    if not chunk:
                        break
                    out.write(chunk)
                    done += len(chunk)
                    progress(done / total, f"Downloading speech pack… {done / 1e6:,.0f} / {total / 1e6:,.0f} MB")
            progress(done / total, f"Unpacking {pkg}…")
            with zipfile.ZipFile(tmp) as z:
                for name in z.namelist():
                    if name.startswith(inner) and name.lower().endswith(".dll"):
                        with z.open(name) as src, open(os.path.join(SPEECH_PACK_DIR, os.path.basename(name)), "wb") as dst:
                            shutil.copyfileobj(src, dst, 1 << 20)
        finally:
            try:
                os.remove(tmp)
            except OSError:
                pass
    if not speech_pack_ready():
        raise RuntimeError("The speech pack downloaded but some files are missing.")


# --------------------------------------------------------------------------- self-updater
# New versions are published as GitHub Releases with the installer (YuriVB-Setup-<version>.exe) attached.
# The app finds the newest one, downloads the installer, checks its SHA-256 against GitHub's, then closes
# and lets a small helper script run the installer silently over the existing install and reopen YuriVB.
# Settings, sounds and models in %APPDATA%\YuriVB are untouched (only uninstalling removes them).

UPDATE_REPO = "Yuribababuri/YuriVB"
UPDATE_API = f"https://api.github.com/repos/{UPDATE_REPO}/releases?per_page=20"
UPDATE_PAGE = f"https://github.com/{UPDATE_REPO}/releases/latest"
UPDATE_DIR = os.path.join(os.environ.get("LOCALAPPDATA") or APP_DIR, APP_NAME, "updates")
UPDATE_PENDING = os.path.join(UPDATE_DIR, "pending.json")
UPDATE_CHECK_EVERY = 20 * 3600          # automatic checks: at most about once a day
_VERSION_RE = re.compile(r"(?<![\d.])v?(\d+(?:\.\d+){1,3})(?!\.?\d)", re.I)
_SETUP_RE = re.compile(r"^YuriVB-Setup.*\.exe$", re.I)


def version_tuple(v: str) -> tuple:
    parts = [int(p) for p in re.findall(r"\d+", v or "")[:4]]
    return tuple(parts + [0] * (4 - len(parts)))


def _release_version(rel: dict, setups: list):
    """A release's version: from its tag (v1.8.2), else an installer name (YuriVB-Setup-1.8.2.exe), else its title."""
    tag = (rel.get("tag_name") or "").strip()
    m = re.fullmatch(r"v?(\d+(?:\.\d+){1,3})", tag, re.I)
    if m:
        return m.group(1)
    for a in setups:
        m = _VERSION_RE.search(a["name"])
        if m:
            return m.group(1)
    m = _VERSION_RE.search(rel.get("name") or "")
    return m.group(1) if m else None


def pick_update(releases: list, current: str = APP_VERSION):
    """Newest published release that is newer than `current` and has an installer, or None."""
    best = None
    newer = {}                     # version -> patch notes, for every release newer than `current`
    prefix = f"https://github.com/{UPDATE_REPO}/releases/download/".lower()
    for rel in releases or []:
        if not isinstance(rel, dict) or rel.get("draft") or rel.get("prerelease"):
            continue
        setups = [a for a in rel.get("assets") or []
                  if _SETUP_RE.match(a.get("name") or "")
                  and (a.get("browser_download_url") or "").lower().startswith(prefix)]
        ver = _release_version(rel, setups)
        if not ver or version_tuple(ver) <= version_tuple(current):
            continue
        newer.setdefault(ver, (rel.get("body") or "").strip())
        if not setups:
            continue

        def asset_version(a):
            m = _VERSION_RE.search(a["name"])
            return version_tuple(m.group(1)) if m else None
        named = [a for a in setups if asset_version(a) == version_tuple(ver)]
        if named:
            asset = named[0]
        elif len(setups) == 1:
            asset = setups[0]
        else:
            continue   # several installers and none is clearly this version: don't guess
        if best is not None and version_tuple(ver) <= version_tuple(best["version"]):
            continue
        digest = asset.get("digest") or ""
        best = {
            "version": ver,
            "title": rel.get("name") or f"{APP_NAME} {ver}",
            "page": rel.get("html_url") or UPDATE_PAGE,
            "asset": asset["name"],
            "url": asset["browser_download_url"],
            "size": int(asset.get("size") or 0),
            "sha256": digest[7:].lower() if digest.lower().startswith("sha256:") else "",
        }
    if best:
        # Patch notes for every version between yours and the new one, newest first
        vers = sorted((v for v in newer if version_tuple(v) <= version_tuple(best["version"])),
                      key=version_tuple, reverse=True)
        best["notes"] = "\n\n".join(f"## {APP_NAME} {v}\n\n{_strip_version_heading(newer[v], v)}"
                                     for v in vers if newer[v])
    return best


def _strip_version_heading(md: str, ver: str) -> str:
    """Release notes made from CHANGELOG.md may start with their own '## 1.8.2' line: drop it."""
    lines = md.strip().splitlines()
    if lines and lines[0].startswith("#") and ver in lines[0]:
        lines = lines[1:]
    return "\n".join(lines).strip()


# Patch notes ship inside the app as CHANGELOG.md: "## <version>" then "### Added", "### Fixed" (and
# "### Changed") lists. The release workflow also copies that version's part into the GitHub Release.
PATCH_NOTE_ICONS = {"added": "✨ Added", "new": "✨ New", "fixed": "🔧 Fixed", "changed": "🔄 Changed",
                    "improved": "🔄 Improved", "removed": "🗑 Removed"}


def changelog_section(text: str, version: str) -> str:
    """The part of CHANGELOG.md for one version (without its '## version' line), or ''."""
    out, inside = [], False
    for line in (text or "").splitlines():
        m = re.match(r"^##\s+(?!#)(.*)$", line)
        if m:
            if inside:
                break
            v = _VERSION_RE.search(m.group(1))
            inside = bool(v) and version_tuple(v.group(1)) == version_tuple(version)
            continue
        if inside:
            out.append(line)
    return "\n".join(out).strip()


def pretty_patch_notes(md: str) -> str:
    """Give the Added / Fixed / Changed headings an icon so they're easy to tell apart."""
    def heading(m):
        word = m.group(2).strip().rstrip(":")
        return f"{m.group(1)} {PATCH_NOTE_ICONS.get(word.lower(), word)}"
    return re.sub(r"^(#{3,4})\s+([A-Za-z]+:?)\s*$", heading, md or "", flags=re.M)


def local_changelog() -> str:
    try:
        with open(resource_path("CHANGELOG.md"), encoding="utf-8") as f:
            return f.read()
    except OSError:
        return ""


def _github_request(url: str):
    return urllib.request.Request(url, headers={
        "User-Agent": f"{APP_NAME}-updater/{APP_VERSION}",
        "Accept": "application/vnd.github+json",
        "X-GitHub-Api-Version": "2022-11-28",
    })


def check_for_update(current: str = APP_VERSION):
    """Ask GitHub for the newest release. Returns pick_update()'s dict or None. Raises RuntimeError."""
    try:
        with urllib.request.urlopen(_github_request(UPDATE_API), timeout=20) as r:
            releases = json.load(r)
    except urllib.error.HTTPError as e:
        if e.code in (403, 429):
            raise RuntimeError("GitHub is limiting update checks right now - try again in an hour.")
        if e.code == 404:
            raise RuntimeError("The YuriVB releases page wasn't found on GitHub.")
        raise RuntimeError(f"GitHub answered with error {e.code}.")
    except (urllib.error.URLError, OSError, ValueError) as e:
        raise RuntimeError(f"Couldn't reach GitHub ({getattr(e, 'reason', e)}).")
    return pick_update(releases, current)


def download_update(info: dict, progress, cancelled=lambda: False) -> str:
    """Download the installer into UPDATE_DIR and verify it. Returns its path.

    progress(fraction, message) is called from this (background) thread.
    """
    import hashlib
    os.makedirs(UPDATE_DIR, exist_ok=True)
    final = os.path.join(UPDATE_DIR, os.path.basename(info["asset"]))
    for name in os.listdir(UPDATE_DIR):             # old installers and half downloads
        p = os.path.join(UPDATE_DIR, name)
        if p != final and name.lower().endswith((".exe", ".part")):
            try:
                os.remove(p)
            except OSError:
                pass

    def sha256_of(path):
        h = hashlib.sha256()
        with open(path, "rb") as f:
            for chunk in iter(lambda: f.read(1 << 20), b""):
                h.update(chunk)
        return h.hexdigest()

    if os.path.isfile(final) and info.get("sha256") and sha256_of(final) == info["sha256"]:
        progress(1.0, "Update already downloaded")
        return final
    tmp = final + ".part"
    h = hashlib.sha256()
    done, total = 0, info.get("size") or 0
    try:
        with urllib.request.urlopen(_github_request(info["url"]), timeout=60) as r, open(tmp, "wb") as out:
            total = total or int(r.headers.get("Content-Length") or 0)
            while True:
                if cancelled():
                    raise RuntimeError("Download cancelled.")
                chunk = r.read(1 << 20)
                if not chunk:
                    break
                if done == 0 and not chunk.startswith(b"MZ"):
                    raise RuntimeError("The download isn't a Windows program - not installing it.")
                out.write(chunk)
                h.update(chunk)
                done += len(chunk)
                if total:
                    progress(min(done / total, 1.0), f"Downloading update… {done / 1e6:,.0f} / {total / 1e6:,.0f} MB")
                else:
                    progress(0.0, f"Downloading update… {done / 1e6:,.0f} MB")
        if info.get("size") and done != info["size"]:
            raise RuntimeError("The download was incomplete - please try again.")
        if info.get("sha256") and h.hexdigest() != info["sha256"]:
            raise RuntimeError("The download failed its safety check (SHA-256 mismatch) - not installing it.")
        os.replace(tmp, final)
    except urllib.error.URLError as e:
        raise RuntimeError(f"Download failed ({getattr(e, 'reason', e)}).")
    finally:
        if os.path.exists(tmp):
            try:
                os.remove(tmp)
            except OSError:
                pass
    progress(1.0, "Update downloaded")
    return final


def _bat_quote(path: str) -> str:
    return path.replace("%", "%%")


def update_script(setup: str, app_exe: str, pid: int, log_path: str) -> str:
    """The helper .cmd: waits for YuriVB to close, runs the installer silently, then reopens YuriVB."""
    s, a, lg = _bat_quote(setup), _bat_quote(app_exe), _bat_quote(log_path)
    return "\r\n".join([
        "@echo off",
        "chcp 65001 >nul",
        "setlocal",
        f"set PID={int(pid)}",
        "set /a N=0",
        ":wait",
        'tasklist /FI "PID eq %PID%" /NH 2>nul | find " %PID% " >nul',
        "if errorlevel 1 goto install",
        "set /a N+=1",
        "if %N% geq 60 goto install",
        "ping -n 2 127.0.0.1 >nul",
        "goto wait",
        ":install",
        f'start "" /wait "{s}" /SILENT /SUPPRESSMSGBOXES /NORESTART /CLOSEAPPLICATIONS /LOG="{lg}"',
        f'del "{s}" >nul 2>&1',
        f'start "" "{a}"',
        '(goto) 2>nul & del "%~f0"',
        "",
    ])


def can_self_install() -> bool:
    """Only the installed app (a PyInstaller build on Windows) can update itself in place."""
    return IS_WIN and bool(getattr(sys, "frozen", False))


def start_update_install(setup: str, version: str) -> None:
    """Start the helper script (hidden). The caller must then close YuriVB straight away."""
    import subprocess
    os.makedirs(UPDATE_DIR, exist_ok=True)
    script = os.path.join(UPDATE_DIR, "install-update.cmd")
    with open(script, "w", encoding="utf-8", newline="") as f:
        f.write(update_script(setup, sys.executable, os.getpid(), os.path.join(UPDATE_DIR, "install.log")))
    with open(UPDATE_PENDING, "w", encoding="utf-8") as f:
        json.dump({"from": APP_VERSION, "to": version, "time": time.time()}, f)
    flags = 0x08000000 | 0x00000200        # CREATE_NO_WINDOW | CREATE_NEW_PROCESS_GROUP
    kw = dict(cwd=UPDATE_DIR, close_fds=True, stdin=subprocess.DEVNULL,
              stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    try:   # leave any job object, so the helper survives YuriVB closing
        subprocess.Popen(["cmd.exe", "/c", script], creationflags=flags | 0x01000000, **kw)
    except OSError:
        subprocess.Popen(["cmd.exe", "/c", script], creationflags=flags, **kw)
    log(f"Update to {version}: started installer helper {script}")


def finished_update_message():
    """After an update, say how it went (once). Returns a status message or None."""
    try:
        with open(UPDATE_PENDING, encoding="utf-8") as f:
            pending = json.load(f)
        os.remove(UPDATE_PENDING)
    except (OSError, ValueError):
        return None
    want = str(pending.get("to") or "")
    if version_tuple(APP_VERSION) >= version_tuple(want):
        log(f"Updated from {pending.get('from')} to {APP_VERSION}")
        return f"✓ Updated to {APP_NAME} {APP_VERSION}"
    log(f"Update to {want} didn't finish; still on {APP_VERSION}. See {os.path.join(UPDATE_DIR, 'install.log')}")
    return f"The update to {want} didn't finish - try again from Settings → Updates"


def cuda_available() -> bool:
    try:
        prepare_speech_pack_dlls()
        import ctranslate2
        return ctranslate2.get_cuda_device_count() > 0
    except Exception:
        return False


def make_cue(freq_from: float, freq_to: float, ms: int = 70, sr: int = 48000):
    """Short soft blip used as a listening start/stop cue."""
    n = int(sr * ms / 1000)
    t = np.arange(n) / sr
    freq = np.linspace(freq_from, freq_to, n)
    wave_ = np.sin(2 * np.pi * np.cumsum(freq) / sr) * 0.25
    env = np.minimum(1, np.minimum(t / 0.005, (ms / 1000 - t) / 0.02))
    mono = (wave_ * np.clip(env, 0, 1)).astype(np.float32)
    return np.column_stack((mono, mono))


def clean_transcript(segments) -> str:
    parts = []
    for seg in segments:
        if seg.no_speech_prob > 0.6 and seg.avg_logprob < -1.0:
            continue   # Whisper itself thinks this bit was not speech
        parts.append(seg.text.strip())
    text = " ".join(p for p in parts if p).strip()
    if text.lower().startswith("names and words"):
        return ""   # Whisper read back the "Names and words" hint instead of hearing anything
    return "" if text.lower() in HALLUCINATIONS else text


def stt_token_limit(seconds: float) -> int:
    """Most words Whisper may write for a take this long. Fast talk is about 5 tokens a second, so this is
    plenty for real speech, but it stops Whisper looping on a noise ("Barararara…") for seconds at a time.
    Kept under 200 so it always fits next to the "Names and words" hint (Whisper caps the hint at 223)."""
    return int(min(200, 24 + 10 * seconds))


def level_db(x) -> float:
    """Loudness of a block of samples in dBFS (RMS, DC removed)."""
    if len(x) == 0:
        return -100.0
    x = x - float(np.mean(x))
    rms = float(np.sqrt(np.mean(x * x)))
    return 20.0 * math.log10(rms) if rms > 1e-5 else -100.0


class EchoFilter:
    """Takes what's playing in your headset (or speakers) out of the microphone: echo cancellation.

    A thread records the output device through WASAPI loopback (the `soundcard` package) and feeds it to
    WebRTC's echo canceller (AEC3, from the `livekit` package). Each 10 ms of mic audio then goes through
    the canceller, so game sound, other players' voices and YuriVB's own voice that leak from the headset
    into the mic are removed before auto listening or Whisper hear them. With "" as the device it follows
    the Windows default output, which SteamVR switches to the headset.
    """

    SR = 48000
    BLOCK = 480                     # 10 ms: the only frame size the canceller accepts

    def __init__(self):
        self.device = ""
        self.state = "off"          # off / on / no_package / error
        self.error = ""
        self.loop_name = ""         # the output device being listened to
        self._apm = None
        self._rtc = None
        self._lock = threading.Lock()
        self._pending = np.zeros(0, np.float32) if np is not None else None
        self._stop = threading.Event()
        self._thread = None

    @property
    def active(self) -> bool:
        return self._apm is not None

    def start(self, device: str = "") -> bool:
        """Start filtering. Returns False (with state and error set) if it can't run here."""
        self.stop()
        self.device = device or ""
        try:
            from livekit import rtc
            import soundcard   # noqa: F401  (checked here; used in the loopback thread)
        except Exception as e:
            log(f"echo filter unavailable: {e}")
            self.state, self.error = "no_package", str(e)
            return False
        try:
            self._rtc = rtc
            self._apm = rtc.AudioProcessingModule(echo_cancellation=True, high_pass_filter=True)
        except Exception as e:
            log(traceback.format_exc())
            self._apm = None
            self.state, self.error = "error", str(e)
            return False
        self._pending = np.zeros(0, np.float32)
        self._stop.clear()
        self._thread = threading.Thread(target=self._loopback, daemon=True, name="EchoLoopback")
        self._thread.start()
        self.state, self.error = "on", ""
        return True

    def stop(self):
        self._stop.set()
        if self._thread is not None:
            self._thread.join(timeout=1.0)
        self._thread = None
        with self._lock:
            self._apm = None
        self.loop_name = ""
        if self.state == "on":
            self.state = "off"

    def _frame(self, block):
        pcm = (np.clip(block, -1.0, 1.0) * 32767.0).astype(np.int16)
        return self._rtc.AudioFrame(pcm.tobytes(), self.SR, 1, self.BLOCK)

    def process(self, data):
        """Mic audio (48 kHz mono float32) in, the same with the headset sound taken out. Any block size."""
        apm = self._apm
        if apm is None:
            return data
        buf = np.concatenate((self._pending, data)) if len(self._pending) else data
        n = (len(buf) // self.BLOCK) * self.BLOCK
        out = np.empty(n, np.float32)
        try:
            for i in range(0, n, self.BLOCK):
                frame = self._frame(buf[i:i + self.BLOCK])
                apm.set_stream_delay_ms(0)   # AEC3 finds the real delay itself (tested up to 400 ms)
                apm.process_stream(frame)
                out[i:i + self.BLOCK] = np.frombuffer(bytes(frame.data), np.int16) / 32768.0
        except Exception as e:
            log(f"echo filter: {e}")
            self._apm = None   # fail open: the mic keeps working without the filter
            self.state, self.error = "error", str(e)
            return data
        self._pending = buf[n:].copy()
        return out

    def _pick_loopback(self, sc):
        """The loopback 'microphone' for the chosen output device (or the current default output)."""
        if self.device:
            speakers = sc.all_speakers()
            want = self.device.lower()
            spk = next((s for s in speakers if s.name.lower() == want), None) or \
                next((s for s in speakers if want in s.name.lower() or s.name.lower().startswith(want)), None)
            if spk is None:
                log(f"echo filter: output '{self.device}' not found, using the default output")
                spk = sc.default_speaker()
        else:
            spk = sc.default_speaker()
        for m in sc.all_microphones(include_loopback=True):
            if getattr(m, "isloopback", False) and m.id == spk.id:
                return spk, m
        return spk, sc.get_microphone(spk.id, include_loopback=True)

    def _loopback(self):
        try:
            import soundcard as sc
        except Exception as e:
            log(f"echo filter loopback: {e}")
            return
        while not self._stop.is_set():
            try:
                spk, mic = self._pick_loopback(sc)
                self.loop_name = spk.name
                log(f"echo filter: listening to {spk.name}")
                with mic.recorder(samplerate=self.SR, channels=2, blocksize=self.BLOCK) as rec:
                    checks = 0
                    while not self._stop.is_set():
                        block = rec.record(numframes=self.BLOCK)
                        mono = block.mean(axis=1).astype(np.float32) if block.ndim == 2 else block
                        apm = self._apm
                        if apm is None:
                            return
                        apm.process_reverse_stream(self._frame(mono))
                        checks += 1
                        if not self.device and checks >= 200:   # every 2 s: did the default output change?
                            checks = 0
                            if sc.default_speaker().id != spk.id:
                                log("echo filter: default output changed")
                                break
            except Exception as e:
                log(f"echo filter loopback: {e}")
                self._stop.wait(3)


class MicRecorder:
    """Keeps the microphone open while voice input is on, with a short pre-roll so first words aren't cut.

    With auto listening on, it also starts a take by itself when the mic level stays above the threshold
    for a moment, and ends it after a set time of quiet. Those events go to `listener` (called from the
    audio thread, outside the lock): ("auto_start",), ("auto_stop", audio, sr) or ("auto_drop",).
    """

    PREROLL = 0.35          # seconds kept from before the key was pressed
    AUTO_PREROLL = 0.6      # longer in auto mode, so the soft start of a whisper isn't cut
    MAX_SECONDS = 60
    AUTO_MAX_SECONDS = 30   # an auto take ends after this even if the room never goes quiet
    AUTO_START = 0.15       # seconds of sound above the threshold before auto listening starts
    AUTO_GAP = 0.12         # a dip shorter than this doesn't reset the start count
    AUTO_MIN_VOICE = 0.3    # a take with less sound than this was a noise (a click, a cough) - dropped
    AUTO_HYSTERESIS = 4.0   # dB: once listening, quieter sound still counts as talking (whispers trail off)
    AUTO_KEEP_TAIL = 0.3    # seconds of the closing quiet kept on the end of a take

    def __init__(self):
        self.stream, self.sr = None, 16000
        self.lock = threading.Lock()
        self.pre = collections.deque()
        self.pre_frames = 0
        self.chunks = None
        self.rec_frames = 0
        self.source = None            # who started the take: "key", "button" or "auto"
        self.level = -100.0           # latest mic level in dBFS, for the meter
        self.auto = False
        self.threshold_db = -50.0
        self.silence_s = 1.0
        self.is_paused = lambda: False   # auto listening doesn't start while this returns True
        self.listener = None
        self.echo = None                 # EchoFilter, when the headset sound filter is on
        self._reset_vad()

    def _reset_vad(self):
        self._run = 0.0         # sound above the threshold, before a take
        self._gap = 0.0
        self._voiced = 0.0      # sound counted as talking, during a take
        self._quiet = 0.0       # quiet since the last sound, during a take
        self._take_len = 0.0

    def open(self, device_name: str, echo: "EchoFilter | None" = None):
        self.close()
        idx = device_index(device_name, "input")
        info = sd.query_devices(idx) if idx is not None else sd.query_devices(kind="input")
        self.echo = echo if echo is not None and echo.active else None
        if self.echo is not None:
            try:   # the echo canceller works at 48 kHz in 10 ms blocks (DirectSound converts the rate)
                self.sr = EchoFilter.SR
                self.stream = sd.InputStream(device=idx, channels=1, samplerate=self.sr, dtype="float32",
                                             blocksize=EchoFilter.BLOCK, callback=self._callback)
                self.stream.start()
                return
            except Exception as e:
                log(f"mic at 48 kHz for the echo filter failed, opening without it: {e}")
                self.echo.stop()
                self.echo.state, self.echo.error = "error", f"the microphone can't record at 48 kHz ({e})"
                self.echo = None
                self.stream = None
        self.sr = int(info["default_samplerate"]) or 48000
        self.stream = sd.InputStream(device=idx, channels=1, samplerate=self.sr, dtype="float32",
                                     callback=self._callback)
        self.stream.start()

    def _callback(self, indata, frames, t, status):
        data = indata[:, 0].copy()
        if self.echo is not None:
            data = self.echo.process(data)
            if not len(data):
                return
        event = self.process(data)
        if event is not None and self.listener is not None:
            try:
                self.listener(*event)
            except Exception as e:
                log(f"auto listen: {e}")

    def process(self, data):
        """Handle one block of mic audio. Returns an auto listening event, or None."""
        dur = len(data) / self.sr
        lvl = self.level = level_db(data)
        with self.lock:
            if self.chunks is not None:
                if self.rec_frames < self.MAX_SECONDS * self.sr:
                    self.chunks.append(data)
                    self.rec_frames += len(data)
                if self.source == "auto":
                    return self._auto_track(lvl, dur)
                return None
            self.pre.append(data)
            self.pre_frames += len(data)
            keep = self.AUTO_PREROLL if self.auto else self.PREROLL
            while self.pre and self.pre_frames - len(self.pre[0]) >= keep * self.sr:
                self.pre_frames -= len(self.pre.popleft())
            if not self.auto:
                self._run = self._gap = 0.0
                return None
            if lvl >= self.threshold_db:
                self._run += dur
                self._gap = 0.0
            else:
                self._gap += dur
                if self._gap > self.AUTO_GAP:
                    self._run = 0.0
            if self._run >= self.AUTO_START:
                try:
                    paused = self.is_paused()
                except Exception:
                    paused = False
                if paused:
                    self._run = 0.0
                    return None
                voiced = self._run
                self._begin("auto")
                self._voiced = voiced
                return ("auto_start",)
        return None

    def _auto_track(self, lvl, dur):   # call with self.lock held
        self._take_len += dur
        if lvl >= self.threshold_db - self.AUTO_HYSTERESIS:
            self._voiced += dur
            self._quiet = 0.0
        else:
            self._quiet += dur
        if self._quiet < self.silence_s and self._take_len < self.AUTO_MAX_SECONDS:
            return None
        quiet, voiced = self._quiet, self._voiced
        audio = self._end()
        if voiced < self.AUTO_MIN_VOICE:
            return ("auto_drop",)
        cut = int(max(0.0, quiet - self.AUTO_KEEP_TAIL) * self.sr)   # Whisper invents words in long silences
        if 0 < cut < len(audio):
            audio = audio[:-cut]
        return ("auto_stop", audio, self.sr)

    @property
    def recording(self) -> bool:
        return self.chunks is not None

    def _begin(self, source):   # call with self.lock held
        self.chunks = list(self.pre)
        self.rec_frames = sum(len(c) for c in self.chunks)
        self.source = source
        self._reset_vad()

    def _end(self):   # call with self.lock held
        chunks, self.chunks = self.chunks, None
        self.source = None
        self.rec_frames = 0
        self.pre.clear()
        self.pre_frames = 0
        self._reset_vad()
        if not chunks:
            return np.zeros(0, np.float32)
        return np.concatenate(chunks)

    def start(self, source="key"):
        with self.lock:
            if self.chunks is None:
                self._begin(source)
            else:
                self.source = source   # take over an auto take: now it ends the way this source ends it

    def stop(self):
        with self.lock:
            return self._end(), self.sr

    def snapshot(self, max_seconds=30):
        """Copy of the take so far (the last max_seconds of it), for live text."""
        with self.lock:
            if not self.chunks:
                return np.zeros(0, np.float32), self.sr
            audio = np.concatenate(self.chunks)
        return audio[-int(max_seconds * self.sr):], self.sr

    def close(self):
        with self.lock:
            self.chunks = None
            self.source = None
            self._reset_vad()
        self.level = -100.0
        if self.stream is not None:
            try:
                self.stream.abort()
                self.stream.close()
            except Exception:
                pass
        self.stream = None
        self.echo = None


class SpeechToText(threading.Thread):
    """Loads Whisper when voice input is switched on, turns recordings into text, unloads when switched off."""

    def __init__(self, app):
        super().__init__(daemon=True)
        self.app = app
        self.q: queue.Queue = queue.Queue()
        self.model = None
        self.device = None
        self.partial_busy = False

    def load(self):
        self.q.put(("load",))

    def unload(self):
        self.q.put(("unload",))

    def transcribe(self, audio, sr):
        self.q.put(("audio", audio, sr))

    def transcribe_partial(self, audio, sr, take):
        """Live text while still talking: quick pass, skipped if a final recording is already waiting."""
        self.partial_busy = True
        self.q.put(("partial", audio, sr, take))

    def run(self):
        while True:
            cmd = self.q.get()
            try:
                if cmd[0] == "load":
                    self._load()
                elif cmd[0] == "unload":
                    self._unload()
                elif cmd[0] == "audio":
                    self._transcribe(cmd[1], cmd[2])
                elif cmd[0] == "partial":
                    try:
                        if self.q.empty():   # the final recording, if waiting, matters more
                            self._partial(cmd[1], cmd[2], cmd[3])
                    finally:
                        self.partial_busy = False
            except Exception as e:
                log(traceback.format_exc())
                self.app.post("stt_state", "error", f"Voice input error: {e}")

    def _unload(self):
        if self.model is not None:
            self.model = None
            import gc
            gc.collect()
            log("speech model unloaded")

    def _load(self):
        cfg = self.app.cfg
        name = cfg["stt_model"]
        want = cfg["stt_device"]   # auto / gpu / cpu
        use_gpu = want != "cpu" and speech_pack_ready() and cuda_available()
        note = ""
        if want == "gpu" and not use_gpu:
            note = " (graphics card not available - download the speech pack in Voice settings)"
        size = next((s for n, _, s in STT_MODELS if n == name), "")
        self.app.post("stt_state", "loading",
                      f"Loading speech model{' - first time downloads ' + size if not self._is_cached(name) else ''}…")
        prepare_speech_pack_dlls()
        from faster_whisper import WhisperModel
        os.makedirs(MODELS_DIR, exist_ok=True)
        self._unload()
        try:
            if use_gpu:
                self.model = self._open(WhisperModel, name, device="cuda", compute_type="float16")
                self.device = "graphics card"
        except Exception as e:
            log(f"GPU load failed, using processor: {e}")
            note = " (graphics card failed - using processor)"
            self.model = None
        if self.model is None:
            self.model = self._open(WhisperModel, name, device="cpu", compute_type="int8",
                                    cpu_threads=max(2, (os.cpu_count() or 4) // 2))
            self.device = "processor"
        log(f"speech model {name} loaded on {self.device}")
        if not cfg["stt_enabled"]:   # switched off while loading
            self._unload()
            return
        self.app.post("stt_state", "ready", f"Voice input ready on {self.device}{note}")

    @staticmethod
    def _open(WhisperModel, name, **kw):
        try:
            return WhisperModel(name, download_root=MODELS_DIR, **kw)
        except ValueError:
            # Older faster-whisper without the turbo shortcut: use the converted model directly.
            if name == "large-v3-turbo":
                return WhisperModel("deepdml/faster-whisper-large-v3-turbo-ct2", download_root=MODELS_DIR, **kw)
            raise

    @staticmethod
    def _is_cached(name: str) -> bool:
        try:
            key = name.replace("distil-", "distil-whisper-")   # Systran/faster-distil-whisper-large-v3
            return any(name in d or key in d for d in os.listdir(MODELS_DIR))
        except OSError:
            return False

    def _transcribe(self, audio, sr):
        if self.model is None:
            self.app.post("stt_state", "ready", "Speech model is still loading - try again in a moment")
            return
        if len(audio) < 0.3 * sr:
            self.app.post("stt_state", "ready", "Too short - hold the key while you speak")
            return
        peak = float(np.max(np.abs(audio))) if len(audio) else 0.0
        if peak < 0.002:
            self.app.post("stt_state", "ready", "Didn't hear anything - check the microphone in Audio settings")
            return
        audio = resample(audio * (0.9 / peak), sr, 16000)   # boost quiet/whispered speech
        self.app.post("stt_state", "thinking", "Recognising…")
        t0 = time.monotonic()
        words = self.app.cfg["stt_words"].strip()
        segments, _info = self.model.transcribe(
            audio, language="en", beam_size=5, condition_on_previous_text=False, without_timestamps=True,
            max_new_tokens=stt_token_limit(len(audio) / 16000),
            initial_prompt=(f"Names and words: {words}." if words else None))
        text = clean_transcript(segments)
        log(f"stt: {len(audio) / 16000:.1f}s -> {time.monotonic() - t0:.2f}s: {text!r}")
        if not text:
            self.app.post("stt_state", "ready", "Didn't catch that - try again")
            return
        self.app.post("stt_text", text)
        self.app.post("stt_state", "ready", f"Heard: {text[:60]}")

    def _partial(self, audio, sr, take):
        if self.model is None or len(audio) < 0.5 * sr:
            return
        peak = float(np.max(np.abs(audio)))
        if peak < 0.002:
            return
        audio = resample(audio * (0.9 / peak), sr, 16000)
        words = self.app.cfg["stt_words"].strip()
        segments, _info = self.model.transcribe(
            audio, language="en", beam_size=1, condition_on_previous_text=False, without_timestamps=True,
            vad_filter=False, temperature=0.0, max_new_tokens=stt_token_limit(len(audio) / 16000),
            initial_prompt=(f"Names and words: {words}." if words else None))
        text = clean_transcript(segments)
        if text:
            self.app.post("stt_partial", take, text)


# --------------------------------------------------------------------------- hotkeys

class HotkeyMatcher:
    """Decides which hotkeys a key press triggers.

    The keyboard library only fires a hotkey when exactly its keys are down, so holding W to walk blocked
    every sound key. Here other keys may be held too. "Loose" hotkeys (the soundboard's) also ignore extra
    Ctrl / Shift / Alt, which games use for sprinting and crouching. If the keys held match several hotkeys,
    the more specific one wins: Ctrl+F1 doesn't also trigger F1.
    """
    REPEAT_S = 1.2        # a key-down this soon after the last one, with no key-up, is Windows' auto-repeat
    STALE_S = 2.0         # after this long, check that a modifier is really still down (its key-up can get lost)

    def __init__(self, bindings, modifiers: dict, really_down=lambda group: True):
        """bindings: [(parts, event, loose)]; parts: one collection of scan codes per key in the hotkey.
        modifiers: {scan code: "ctrl" / "shift" / "alt" / "alt gr" / "windows"}."""
        self.modifiers, self.really_down = modifiers, really_down
        self.bindings = []
        for parts, event, loose in bindings:
            parts = [frozenset(p) for p in parts]
            plain = [p for p in parts if not any(c in modifiers for c in p)]
            # The press that triggers it: any of its normal keys, or for Ctrl+Shift and the like, any of its keys.
            self.bindings.append((parts, frozenset().union(*(plain or parts)), event, loose))
        self.held: dict = {}      # scan code -> time of its last key-down

    def key_up(self, code):
        self.held.pop(code, None)

    def key_down(self, code, now: float) -> list:
        """The events to fire for this key press."""
        last = self.held.get(code)
        self.held[code] = now
        if last is not None and now - last < self.REPEAT_S:
            return []
        for c, since in list(self.held.items()):
            if c in self.modifiers and now - since > self.STALE_S and not self.really_down(self.modifiers[c]):
                self.held.pop(c, None)
        held = set(self.held)
        matches = []
        for parts, triggers, event, loose in self.bindings:
            if code not in triggers or not all(p & held for p in parts):
                continue
            used = set().union(*(p & held for p in parts))
            extra = {self.modifiers[c] for c in held - used if c in self.modifiers}
            if extra and (not loose or "windows" in extra):
                continue
            matches.append((used, event))
        return [event for used, event in matches if not any(used < other for other, _e in matches)]


class Hotkeys:
    VK = {"shift": (0x10,), "ctrl": (0x11,), "alt": (0x12,), "alt gr": (0xA5,), "windows": (0x5B, 0x5C)}

    def __init__(self, app):
        self.app, self.handles, self.hook, self.matcher = app, [], None, None

    def apply(self, toggle: str, stop: str, sounds=(), extra=()) -> str:
        """sounds: soundboard hotkeys, which also work with extra modifiers held. Both are [(keys, event)]."""
        if keyboard is None:
            return "Global hotkeys unavailable (keyboard module missing)."
        self.clear()
        errors, matched = [], []
        bindings = [(toggle, ("toggle_popout",), False), (stop, ("stop",), False)]
        bindings += [(combo, event, False) for combo, event in extra]
        bindings += [(combo, event, True) for combo, event in sounds]
        for combo, event, loose in bindings:
            combo = (combo or "").strip().lower()
            if not combo:
                continue
            try:
                steps = keyboard.parse_hotkey(combo)
                if len(steps) == 1:
                    matched.append((steps[0], event, loose))
                else:   # "ctrl+k, x": keys pressed one after another are left to the library
                    self.handles.append(keyboard.add_hotkey(combo, lambda e=event: self.app.post(*e)))
            except Exception as ex:
                errors.append(f"'{combo}': {ex}")
        if matched:
            try:
                modifiers = {code: name for name in ("ctrl", "shift", "alt", "alt gr", "windows")
                             for code in keyboard.key_to_scan_codes(name, False)}
                self.matcher = HotkeyMatcher(matched, modifiers, self._really_down)
                self.hook = keyboard.hook(self._event)
            except Exception as ex:
                errors.append(str(ex))
        return "; ".join(errors)

    def _really_down(self, group: str) -> bool:
        if not IS_WIN or group not in self.VK:
            return True
        return any(ctypes.windll.user32.GetAsyncKeyState(vk) & 0x8000 for vk in self.VK[group])

    def _event(self, e):   # on the keyboard library's thread; returning something true would stop other handlers
        matcher = self.matcher
        if matcher is None:
            return
        if e.event_type == keyboard.KEY_UP:
            matcher.key_up(e.scan_code)
            return
        for event in matcher.key_down(e.scan_code, time.monotonic()):
            self.app.post(*event)

    def clear(self):
        for h in self.handles:
            try:
                keyboard.remove_hotkey(h)
            except Exception:
                pass
        self.handles = []
        if self.hook is not None:
            try:
                keyboard.unhook(self.hook)
            except Exception:
                pass
        self.hook = self.matcher = None

# --------------------------------------------------------------------------- SteamVR controller input

VR_APP_KEY = "yurivb.app"
VR_CAPTION_DIR = os.path.join(APP_DIR, "vr")
VR_STATUS_TEXT = {
    "off": "Off",
    "no_openvr": "The SteamVR part of YuriVB is missing (openvr package) - reinstall YuriVB",
    "no_steamvr": "SteamVR isn't installed on this PC",
    "waiting": "Waiting for SteamVR - start SteamVR and it connects by itself",
    "connected": "Connected to SteamVR",
    "error": "SteamVR error - see yurivb.log",
}


def render_vr_caption(text: str, live: bool = False, theme: dict | None = None, opacity: int = 80,
                      width: int = 1000):
    """Draw a caption as RGBA pixels for the SteamVR overlay, up to 3 lines, styled like the pop-out:
    the theme's card colour (at the pop-out's opacity, but never so see-through it's hard to read in VR),
    an accent outline, and the theme's text colours and font."""
    t = theme or {}
    card, accent = t.get("card", "#1b1b22"), t.get("accent", "#7c5cff")
    fg = t.get("muted", "#c8c8d2") if live else t.get("text", "#ffffff")
    alpha = max(190, min(255, int(opacity * 2.55)))
    max_lines, pad, border = 3, 30, 4
    font = QFont()
    font.setFamilies(([t["font"]] if t.get("font") else []) + ["Segoe UI Variable Text", "Segoe UI", "Arial"])
    font.setPixelSize(40)
    font.setItalic(live)
    fm = QFontMetrics(font)
    inner = width - 2 * pad
    flags = int(Qt.AlignmentFlag.AlignHCenter | Qt.AlignmentFlag.AlignVCenter | Qt.TextFlag.TextWordWrap)
    words = text.split()
    while len(words) > 1:   # long text: keep the newest words, like live subtitles
        r = fm.boundingRect(0, 0, inner, 10000, flags, text)
        if round(r.height() / fm.lineSpacing()) <= max_lines:
            break
        words = words[1:]
        text = "… " + " ".join(words)
    r = fm.boundingRect(0, 0, inner, 10000, flags, text)
    height = min(r.height(), fm.height() + fm.lineSpacing() * (max_lines - 1)) + 2 * pad
    img = QImage(width, height, QImage.Format.Format_RGBA8888)
    img.fill(QColor(0, 0, 0, 0))
    p = QPainter(img)
    p.setRenderHint(QPainter.RenderHint.Antialiasing)
    p.setRenderHint(QPainter.RenderHint.TextAntialiasing)
    edge = QColor(accent)
    edge.setAlpha(230)
    fill = QColor(card)
    fill.setAlpha(alpha)
    pen = QPen(edge, border)
    p.setPen(pen)
    p.setBrush(fill)
    half = border / 2
    p.drawRoundedRect(QRectF(half, half, width - border, height - border), 26, 26)
    p.setFont(font)
    p.setPen(QColor(fg))
    p.drawText(pad, pad, inner, height - 2 * pad, flags, text)
    p.end()
    return bytes(img.constBits())[:width * height * 4], width, height


class SteamVRInput(threading.Thread):
    """Reads YuriVB's "Push to talk" action from SteamVR, so any VR controller button can be push-to-talk.

    YuriVB joins SteamVR as a background app: it never starts SteamVR, and SteamVR closing doesn't close
    YuriVB. The button is chosen in SteamVR's own binding screen (defaults are in the steamvr folder).
    When SteamVR or the openvr package isn't there, this just waits and costs nothing.
    """

    POLL_S = 1 / 60

    def __init__(self, on_button, on_status):
        super().__init__(daemon=True, name="SteamVRInput")
        self.on_button = on_button        # on_button(down: bool), called on this thread
        self.on_status = on_status        # on_status(state: str), called on this thread
        self.state = "off"
        self._wanted = False
        self._wake = threading.Event()
        self._open_bindings = False
        self._ovr = None
        self._caption = None              # (rgba bytes, width, height) for the VR caption, or None = hidden
        self._caption_dirty = False
        self._caption_lock = threading.Lock()
        self._caption_errors = set()      # caption error kinds already logged (so the log isn't flooded)

    # called from the UI thread
    def set_wanted(self, on: bool):
        if on != self._wanted:
            self._wanted = on
            self._wake.set()

    def open_bindings(self):
        self._open_bindings = True

    def set_caption(self, image):
        """image: (rgba bytes, width, height, png path) to show at the bottom of the VR view, or None to hide."""
        with self._caption_lock:
            self._caption = image
            self._caption_dirty = True

    # Caption overlay placement, relative to the headset: below eye level, tilted up to face you
    CAPTION_DISTANCE = 1.2     # metres in front
    CAPTION_DROP = 0.42        # metres below eye level
    CAPTION_WIDTH = 1.0        # metres wide

    def _make_caption_overlay(self, ovr):
        try:
            overlay = ovr.VROverlay()
            handle = overlay.createOverlay("yurivb.captions", "YuriVB captions")
            overlay.setOverlayWidthInMeters(handle, self.CAPTION_WIDTH)
            tilt = math.atan2(self.CAPTION_DROP, self.CAPTION_DISTANCE)
            c, s = math.cos(tilt), math.sin(tilt)
            m = ovr.HmdMatrix34_t()
            rows = ((1.0, 0.0, 0.0, 0.0),
                    (0.0, c, s, -self.CAPTION_DROP),
                    (0.0, -s, c, -self.CAPTION_DISTANCE))
            for i, row in enumerate(rows):
                for j, v in enumerate(row):
                    m.m[i][j] = v
            overlay.setOverlayTransformTrackedDeviceRelative(handle, ovr.k_unTrackedDeviceIndex_Hmd, m)
            overlay.hideOverlay(handle)
            with self._caption_lock:
                self._caption_dirty = True     # show the current caption, if any
            return overlay, handle
        except Exception as e:
            log(f"SteamVR caption overlay unavailable: {e}")
            return None, None

    def _update_caption(self, overlay, handle):
        with self._caption_lock:
            if not self._caption_dirty:
                return
            self._caption_dirty = False
            image = self._caption
        try:
            if image is None:
                overlay.hideOverlay(handle)
                return
            data, w, h, path = image
            try:
                # From a file: SteamVR loads the picture itself. setOverlayRaw (raw pixels) stopped working for
                # good once Piper had spoken in 1.9.2, so it's only the fallback now.
                overlay.setOverlayFromFile(handle, path)
            except Exception as e:
                self._caption_error("file", e)
                buf = (ctypes.c_ubyte * len(data)).from_buffer_copy(data)
                overlay.setOverlayRaw(handle, buf, w, h, 4)
            overlay.showOverlay(handle)
        except Exception as e:
            self._caption_error("raw", e)

    def _caption_error(self, how: str, e: Exception):
        kind = f"{how}: {type(e).__name__} {e}".strip()
        if kind not in self._caption_errors:
            self._caption_errors.add(kind)
            log(f"SteamVR caption failed ({kind})")

    def _set_state(self, state: str):
        if state != self.state:
            self.state = state
            log(f"SteamVR: {state}")
            self.on_status(state)

    def _sleep(self, seconds: float):
        """Wait, but wake straight away when switched on or off."""
        self._wake.wait(seconds)
        self._wake.clear()

    def run(self):
        while True:
            if not self._wanted:
                self._set_state("off")
                self._sleep(3600)
                continue
            if self._ovr is None:
                try:
                    import openvr
                    self._ovr = openvr
                except Exception as e:
                    log(f"openvr unavailable: {e}")
                    self._set_state("no_openvr")
                    self._sleep(3600)
                    continue
            ovr = self._ovr
            try:
                if not ovr.isRuntimeInstalled():
                    self._set_state("no_steamvr")
                    self._sleep(60)
                    continue
                ovr.init(ovr.VRApplication_Background)
            except ovr.error_code.OpenVRError:
                self._set_state("waiting")   # SteamVR isn't running yet (or is still starting)
                self._sleep(3)
                continue
            except Exception:
                log(traceback.format_exc())
                self._set_state("error")
                self._sleep(30)
                continue
            try:
                self._session(ovr)
            except Exception:
                log(traceback.format_exc())
                self._set_state("error")
                self._sleep(5)
            finally:
                try:
                    ovr.shutdown()
                except Exception:
                    pass
            self._sleep(3)   # SteamVR quit or failed: give it a moment before connecting again

    def _register(self, ovr) -> str:
        """Tell SteamVR about the actions and default bindings. Returns the action manifest path."""
        actions = resource_path(os.path.join("steamvr", "actions.json"))
        manifest = os.path.join(APP_DIR, "yurivb.vrmanifest")
        app = {"app_key": VR_APP_KEY, "launch_type": "binary", "binary_path_windows": sys.executable,
               "is_dashboard_overlay": True, "action_manifest_path": actions,
               "strings": {"en_us": {"name": APP_NAME, "description": "Text to speech and voice input"}}}
        try:
            with open(manifest, "w", encoding="utf-8") as f:
                json.dump({"source": "builtin", "applications": [app]}, f, indent=2)
            apps = ovr.VRApplications()
            apps.addApplicationManifest(manifest, True)   # temporary: SteamVR won't list or auto-start it
            apps.identifyApplication(os.getpid(), VR_APP_KEY)
        except Exception as e:
            # Not fatal: SteamVR then names the app after the .exe, and the binding still works
            log(f"SteamVR app manifest not registered: {e}")
        return actions

    def _session(self, ovr):
        vr_input = ovr.VRInput()
        vr_input.setActionManifestPath(self._register(ovr))
        action_set = vr_input.getActionSetHandle("/actions/yurivb")
        ptt = vr_input.getActionHandle("/actions/yurivb/in/push_to_talk")
        sets = (ovr.VRActiveActionSet_t * 1)()
        sets[0].ulActionSet = action_set
        system = ovr.VRSystem()
        event = ovr.VREvent_t()
        down = False
        overlay, caption_handle = self._make_caption_overlay(ovr)
        self._set_state("connected")
        try:
            while self._wanted:
                while system.pollNextEvent(event):
                    if event.eventType == ovr.VREvent_Quit:
                        system.acknowledgeQuit_Exiting()
                        self._set_state("waiting")
                        return
                if self._open_bindings:
                    self._open_bindings = False
                    try:
                        vr_input.openBindingUI(VR_APP_KEY, action_set, ovr.k_ulInvalidInputValueHandle, True)
                    except Exception as e:
                        log(f"openBindingUI: {e}")
                if overlay is not None:
                    self._update_caption(overlay, caption_handle)
                vr_input.updateActionState(sets)
                data = vr_input.getDigitalActionData(ptt, ovr.k_ulInvalidInputValueHandle)
                now = bool(data.bActive and data.bState)
                if now != down:
                    down = now
                    self.on_button(down)
                time.sleep(self.POLL_S)
        finally:
            if down:
                self.on_button(False)   # never leave a hold-to-talk take running

# --------------------------------------------------------------------------- theme

DARK = dict(bg="#202020", title="#1b1b1b", card="#2b2b2b", input="#1e1e1e", hover="#383838",
            border="#3b3b3b", text="#ffffff", muted="#a8a8a8")
LIGHT = dict(bg="#f3f3f3", title="#e9e9e9", card="#ffffff", input="#ffffff", hover="#e4e4e4",
             border="#d9d9d9", text="#1a1a1a", muted="#5d5d5d")
PRESET_ACCENTS = ["#7c5cff", "#0078d4", "#00b294", "#10893e", "#ffb900", "#ff8c00", "#e74856", "#e3008c"]
GAME_COLOR, IDLE_COLOR = "#2ecc71", "#b48cff"
HEX_RE = re.compile(r"^#?([0-9a-fA-F]{6})$")


def norm_hex(s: str):
    m = HEX_RE.match((s or "").strip())
    return "#" + m.group(1).lower() if m else None


def _rgb(h):
    h = h.lstrip("#")
    return int(h[0:2], 16), int(h[2:4], 16), int(h[4:6], 16)


def mix(a: str, b: str, t: float) -> str:
    return "#%02x%02x%02x" % tuple(round(x + (y - x) * t) for x, y in zip(_rgb(a), _rgb(b)))


def rgba(h: str, alpha: int) -> str:
    r, g, b = _rgb(h)
    return f"rgba({r},{g},{b},{max(0, min(255, int(alpha)))})"


def luminance(h: str) -> float:
    def ch(c):
        c /= 255
        return c / 12.92 if c <= 0.03928 else ((c + 0.055) / 1.055) ** 2.4
    r, g, b = _rgb(h)
    return 0.2126 * ch(r) + 0.7152 * ch(g) + 0.0722 * ch(b)


def windows_theme_is_light() -> bool:
    if not IS_WIN:
        return False
    try:
        import winreg
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER,
                            r"Software\Microsoft\Windows\CurrentVersion\Themes\Personalize") as k:
            return winreg.QueryValueEx(k, "AppsUseLightTheme")[0] == 1
    except OSError:
        return False


def windows_accent() -> str:
    if IS_WIN:
        try:
            import winreg
            with winreg.OpenKey(winreg.HKEY_CURRENT_USER, r"Software\Microsoft\Windows\DWM") as k:
                v = winreg.QueryValueEx(k, "AccentColor")[0] & 0xFFFFFFFF   # stored as 0xAABBGGRR
            return "#%02x%02x%02x" % (v & 0xFF, (v >> 8) & 0xFF, (v >> 16) & 0xFF)
        except OSError:
            pass
    return "#0078d4"


def _theme(name, light, colors, a, b, title, root, hint=None, code_hash=None, font=None, deco="",
           accent=None, stripes=None, pattern=None, title_line=None):
    """a/b: button gradient. accent: highlight colour for tabs, borders and focus (defaults to a).
    stripes: two colours for striped sliders/progress bars. pattern: background pattern name.
    title_line: colour of a thicker line under the title bar."""
    bg, tbar, card, inp, hover, border, text, muted = colors
    return dict(name=name, light=light, a=a, b=b, title_grad=title, root_grad=root, hint=hint, code_hash=code_hash,
                font=font, deco=deco, accent=accent, stripes=stripes, pattern=pattern, title_line=title_line,
                colors=dict(bg=bg, title=tbar, card=card, input=inp, hover=hover, border=border, text=text,
                            muted=muted))


# Special themes. Secret ones carry SHA-256 hashes of "YuriVB:" + each accepted code (letters and digits only,
# upper case), so the codes themselves are not stored in the app. Several wordings of a phrase are accepted.
#            name                  light   bg / title / card / input / hover / border / text / muted
THEMES = {
    "christmas": _theme("Christmas", False,
                        ("#0b2416", "#7a0e18", "#10301e", "#0a1f13", "#1c4630", "#2c5e40", "#fffaf0", "#cfe3d2"),
                        "#d62839", "#9e1b2b", ("#8b0f1a", "#c0172e"), ("#0d2a18", "#081a10"), deco="🎄",
                        accent="#f2c14e", stripes=("#e3263a", "#fff7f0"), pattern="snow", title_line="#f2c14e"),
    "halloween": _theme("Halloween", False,
                        ("#0d0a12", "#140e1c", "#1a1224", "#120c19", "#2b1d3b", "#3b2950", "#fff4e6", "#c4a98f"),
                        "#ff7518", "#9b4dff", ("#3a1a05", "#24103d"), ("#140a1c", "#1c0d05"), deco="🎃"),
    "aurora": _theme("YuriVB Aurora", False,
                     ("#170f1d", "#1d1124", "#231829", "#1a1220", "#35243d", "#3d2a47", "#ffffff", "#b8a6c4"),
                     "#ec18c4", "#5ee6be", ("#3b0f36", "#0f3a33"), ("#1e0f24", "#0d1f1c"),
                     hint="A special code from the creator of YuriVB.", code_hash=("7aaf0e925296ef4499bd4cb5e5283332e744985ec3a8250a309ba5de2e9aec21",)),
    "synthwave": _theme("Synthwave", False,
                        ("#160b2e", "#1d0f3a", "#221446", "#1a0f38", "#34205e", "#3f2a6e", "#fdf3ff", "#b9a3d9"),
                        "#ff2fb3", "#ff9a3c", ("#3a0f5c", "#5c1240"), ("#1b0c3a", "#2a0b2e"),
                        hint="Neon sunsets, palm trees and fast cars in 1985.", code_hash=("9cbdfc895a005a51f4f5fc6447c3500985fcfbb5b79ed1a4ed9f402ab853ea1a",
                   "088393e8b7c4bc2304ad6f1625f9b9c5baf639723ac3d71035d64143abfd642d",
                   "846a505c02e2adb0e737186338e00e9b4fd1f7c2a5b3a7ccaa89fd332b5b10f7")),
    "terminal": _theme("Green Terminal", False,
                       ("#050a05", "#081208", "#0b160b", "#071007", "#133113", "#1d4a1d", "#4cff6a", "#2fa344"),
                       "#2bff55", "#0fbf3a", ("#071a07", "#0b240b"), ("#040904", "#061206"),
                       hint="There is no spoon.", code_hash=("15c083b98a8db57c95dea393ab7a740241ea2b8f65a2817294bad2c9e73a0e8b",
                   "076b3214647a5a6700741993f940df073c70d36446ecdb79506334d30ae0a062",
                   "9412809adb21d5a3d16dbe62bbba147d066889647bfd14541ad086d603af9535",
                   "d55eee79420deb61d06aff1c59cb2adc5e979a81a551afa9827dcc088b43b0d7"), font="Consolas"),
    "ocean": _theme("Ocean Deep", False,
                    ("#071a2b", "#0a2236", "#0d2940", "#08203a", "#143a58", "#1d4766", "#e8f7ff", "#8fb8d0"),
                    "#1fb6ff", "#29e6d2", ("#0b2a4a", "#0a3b45"), ("#06182a", "#052a2f"),
                    hint="Where the whales sing in the dark.", code_hash=("c2d5cea40b7314253a11c516631f366ad9b7511c4b45846086b6446658d70c70",
                   "536fb6d750588fbaa5357385c07c4edbca4db22b525790a68505921d425d91a4",
                   "abed27c439f39ebbc86336e44e62b597f8bd8a2450d731115add15f18d1cd727")),
    "sakura": _theme("Sakura", True,
                     ("#fff5f8", "#ffe6ef", "#ffffff", "#fffafc", "#ffe3ec", "#f5c9d8", "#4a2333", "#9a6b7d"),
                     "#ff6fa5", "#ffb3c9", ("#ffd6e5", "#ffeef4"), ("#fff3f7", "#fffafc"),
                     hint="Springtime in Kyoto, pink petals everywhere.", code_hash=("9f0733a465546df41f500f58ab64bd09c7b2e5cb52f707f8937f535151908154",
                   "e6991838367b07994dde3ab1d737f194329bf6b158dbb1c7664597b6d27a01cc",
                   "af072fd525bedca97b83831b1982a1687ee716c9ee48f6d0ba7c6a492fe1f706",
                   "aca5aa97a73619223dab6887112c8a1a40afc7c5f7fc980aa9100970ec3565c3")),
    "gold": _theme("Noir & Gold", False,
                   ("#0b0a08", "#12100c", "#16130e", "#0f0d0a", "#262016", "#3a301c", "#f6ecd2", "#b8a57a"),
                   "#d4af37", "#f7e08a", ("#1a1408", "#0c0b08"), ("#0e0c08", "#050504"),
                   hint="Luxury. Unwrap the chocolate bar and hope it's inside…", code_hash=("92223fb9382e5cb45f32c4560ad2edb885399bf9d81537e64c999e9a1d47bc5c",
                   "fdf75e0d6f95da3f68871ee31e3916b8a5966a527bbc3c6fe614f3a8fbea17d0",
                   "41585903c892f8c370bf368488778ecfe72e1d6d69a831567ea8f866661516f9"),
                   font="Georgia", deco="♛"),
    "matcha": _theme("Matcha Latte", True,
                     ("#f4f1e6", "#e8ecd6", "#fbfaf3", "#ffffff", "#e6ead2", "#d3d9b8", "#2f3a22", "#6f7a5a"),
                     "#6f9a3b", "#a6c46a", ("#dfe8c6", "#eef0e0"), ("#f3f2e4", "#eef3e0"),
                     hint="Whisked green tea, with milk.", code_hash=("10d04b6ec5c4520bf913ccce260ec300e1c9c033b5a5384306a5f1ee21d0376f",
                   "161535deb5688244a5be8950dfb8910337b90639f9a890493ddfba2950e25483")),
    "volcano": _theme("Volcano", False,
                      ("#120505", "#1a0606", "#1f0909", "#160606", "#3a1010", "#4a1414", "#fff1e8", "#d19a85"),
                      "#ff3d1f", "#ffb01f", ("#3a0a06", "#1a0505"), ("#1a0606", "#0d0303"),
                      hint="Quick, don't touch the floor!", code_hash=("227597b86ab498e036a0656d835235ee325bdc45f581b4fdc8b467985579bce8",
                   "eda6a0588a2e9e558ba2941d1aa746b6043d42dfd8a09985ad1dae573ce47580")),
    "parchment": _theme("Old Parchment", True,
                        ("#f3e9d2", "#e9dcbc", "#faf3e3", "#fffaf0", "#eadcb9", "#d6c29a", "#3d2b1a", "#7d6548"),
                        "#6e4320", "#9a6532", ("#e4d3ac", "#efe3c6"), ("#f2e6cb", "#f7efdc"),
                        hint="Every good fairy tale begins with these words.", code_hash=("9fddb2423094a61899c75ed2e858e81b54f5b325130bd8d49998b017313ce854",),
                        font="Georgia"),
    "mono": _theme("Monochrome", False,
                   ("#000000", "#000000", "#0d0d0d", "#000000", "#262626", "#4d4d4d", "#ffffff", "#b3b3b3"),
                   "#ffffff", "#bdbdbd", ("#000000", "#151515"), ("#000000", "#000000"),
                   hint="Like an old film: no colour at all.", code_hash=("a0f3cb0861e59679054abf5e11009108595eca6b56233276b7c6cdb439679cfa",
                   "3192f6c686f72ca81ab61e77d407f520df7437bced4b5a96ab3a468a104ba3a0",
                   "79bba994ae5ed92d32178bf98fefa402b2a3a10c992aae8ccd88535c162ff806")),
    "candy": _theme("Cotton Candy", True,
                    ("#f7f3ff", "#efe6ff", "#ffffff", "#ffffff", "#f0e6ff", "#ddd0f5", "#3b2f57", "#7f73a0"),
                    "#ff8ccf", "#7cc8ff", ("#ffd9f0", "#d9eeff"), ("#fbf2ff", "#eef7ff"),
                    hint="Sweet, fluffy and sold at the fair.", code_hash=("8d2bb602fcbf64960290b0fc320ca1964cada7df29c7b697ebe99b8ffd7ea709",
                   "8c29b3634773c04eb606b7866bc39f53d30a66620bb870e32e625e84c4fedd4a",
                   "c12fe1b62e99f0454d4f2df32dc2c17080b20f2c5eaf83d83669d559e0b60c8a")),
}
FREE_THEMES = ["system", "dark", "light", "christmas", "halloween"]
SECRET_THEMES = {tid: th["code_hash"] for tid, th in THEMES.items() if th["code_hash"]}
THEME_NAMES = {"system": "Match Windows", "dark": "Dark", "light": "Light",
               **{tid: th["name"] + ("  ✦" if th["code_hash"] else "") for tid, th in THEMES.items()}}


def check_unlock_code(code: str):
    """Return the theme id this code unlocks, or None."""
    import hashlib
    norm = re.sub(r"[^A-Za-z0-9]", "", code or "").upper()
    digest = hashlib.sha256(("YuriVB:" + norm).encode()).hexdigest()
    return next((tid for tid, hashes in SECRET_THEMES.items() if digest in hashes), None)


def contrast(c1: str, c2: str) -> float:
    l1, l2 = luminance(c1), luminance(c2)
    return (max(l1, l2) + 0.05) / (min(l1, l2) + 0.05)


def best_text_on(*backgrounds) -> str:
    """Black or white, whichever stays most readable across every colour of a gradient."""
    return max(("#ffffff", "#000000"), key=lambda c: min(contrast(c, bg) for bg in backgrounds))


def _grad(a: str, b: str, diagonal: bool = False) -> str:
    end = "x2:1, y2:1" if diagonal else "x2:1, y2:0"
    return f"qlineargradient(x1:0, y1:0, {end}, stop:0 {a}, stop:1 {b})"


LOGO_A, LOGO_B = "#e81dc3", "#5fe5be"   # the app icon's gradient: magenta (top left) to seafoam (bottom right)
SB_TILE_COLORS = [("Orange", "#e8831f"), ("Red", "#d01515"), ("Pink", "#e0559b"), ("Purple", "#9a6be0"),
                  ("Blue", "#3f8fe0"), ("Teal", "#23b3a0"), ("Green", "#5bab3a"), ("Yellow", "#e0b020")]


def _soundboard_colors(t: dict) -> dict:
    """The soundboard's own colours: charcoal, or the theme's colours in a special theme."""
    if not t["custom_accent"]:
        return dict(sb_side=t["card"], sb_bg=t["input"], sb_sel=mix(t["card"], t["text"], 0.16),
                    sb_line=mix(t["card"], t["text"], 0.24), sb_text=mix(t["text"], t["card"], 0.12))
    if t["light"]:
        return dict(sb_side="#e9e9e9", sb_bg="#ffffff", sb_sel="#d6d6d6", sb_line="#c4c4c4", sb_text="#303030")
    return dict(sb_side="#323232", sb_bg="#282828", sb_sel="#4a4a4a", sb_line="#5c5c5c", sb_text="#d2d2d2")


def build_theme(cfg: dict) -> dict:
    t = _build_theme(cfg)
    t.update(_soundboard_colors(t))
    t["logo_fill"] = _grad(LOGO_A, LOGO_B, diagonal=True)
    t["logo_fill_hover"] = _grad(mix(LOGO_A, "#ffffff", 0.18), mix(LOGO_B, "#ffffff", 0.18), diagonal=True)
    return t


def _build_theme(cfg: dict) -> dict:
    tid = cfg["theme"]
    spec = THEMES.get(tid)
    if spec and (not spec["code_hash"] or tid in cfg.get("unlocked_themes", [])):
        t = dict(spec["colors"])
        a, b = spec["a"], spec["b"]
        lift = "#000000" if spec["light"] else "#ffffff"
        hi = spec["accent"] or a
        stripes = spec["stripes"]
        t.update(bar_fill=(f"qlineargradient(spread:repeat, x1:0, y1:0, x2:0.035, y2:1, stop:0 {stripes[0]}, "
                           f"stop:0.5 {stripes[0]}, stop:0.52 {stripes[1]}, stop:1 {stripes[1]})")
                 if stripes else _grad(a, b),
                 title_line=f"2px solid {spec['title_line']}" if spec["title_line"] else f"1px solid {t['border']}",
                 pattern=spec["pattern"])
        t.update(light=spec["light"], accent=hi, accent_hover=mix(hi, lift, 0.15), custom_accent=False,
                 on_accent=best_text_on(a, b),
                 accent_fill=_grad(a, b), accent_fill_hover=_grad(mix(a, lift, 0.15), mix(b, lift, 0.15)),
                 title_bg=_grad(*spec["title_grad"]), root_bg=_grad(*spec["root_grad"], diagonal=True),
                 font=spec["font"], deco=spec["deco"], theme_name=spec["name"])
        return t
    light = windows_theme_is_light() if tid not in ("dark", "light") else tid == "light"
    t = dict(LIGHT if light else DARK)
    accent = windows_accent() if cfg["accent_mode"] == "windows" else (norm_hex(cfg["accent_hex"]) or "#7c5cff")
    hover = mix(accent, "#000000" if light else "#ffffff", 0.15)
    t.update(light=light, accent=accent, accent_hover=hover, custom_accent=True,
             on_accent="#000000" if luminance(accent) > 0.45 else "#ffffff",
             accent_fill=accent, accent_fill_hover=hover, title_bg=t["title"], root_bg=t["bg"],
             font=None, deco="", theme_name="", bar_fill=accent, title_line=f"1px solid {t['border']}",
             pattern=None)
    return t


def _snow_svg() -> str:
    """A soft, seamless tile of snowflakes and flecks for the Christmas background."""
    import random
    rnd = random.Random(25)
    parts = ['<svg xmlns="http://www.w3.org/2000/svg" width="240" height="240" viewBox="0 0 240 240">']
    for _ in range(9):   # six-armed flakes
        x, y, r = rnd.uniform(10, 230), rnd.uniform(10, 230), rnd.uniform(4, 9)
        op = rnd.uniform(0.07, 0.16)
        arms = []
        for k in range(3):
            ang = k * 60
            arms.append(f'<line x1="{-r}" y1="0" x2="{r}" y2="0" transform="rotate({ang})"/>')
        parts.append(f'<g transform="translate({x:.1f} {y:.1f})" stroke="#ffffff" stroke-opacity="{op:.2f}" '
                     f'stroke-width="1.3" stroke-linecap="round">{"".join(arms)}</g>')
    for _ in range(26):  # little flecks of snow
        parts.append(f'<circle cx="{rnd.uniform(0, 240):.1f}" cy="{rnd.uniform(0, 240):.1f}" '
                     f'r="{rnd.uniform(0.8, 1.8):.1f}" fill="#ffffff" fill-opacity="{rnd.uniform(0.08, 0.2):.2f}"/>')
    parts.append("</svg>")
    return "".join(parts)


def _theme_icons(t: dict):
    d = os.path.join(APP_DIR, "theme")
    os.makedirs(d, exist_ok=True)
    files = {
        "check": (f"check_{t['on_accent'][1:]}.svg",
                  '<svg xmlns="http://www.w3.org/2000/svg" width="18" height="18" viewBox="0 0 18 18">'
                  f'<path d="M4.5 9.5l3 3L13.5 6" fill="none" stroke="{t["on_accent"]}" stroke-width="2" '
                  'stroke-linecap="round" stroke-linejoin="round"/></svg>'),
        "arrow": (f"arrow_{t['text'][1:]}.svg",
                  '<svg xmlns="http://www.w3.org/2000/svg" width="10" height="10" viewBox="0 0 10 10">'
                  f'<path d="M1.5 3.5L5 7l3.5-3.5" fill="none" stroke="{t["text"]}" stroke-width="1.4" '
                  'stroke-linecap="round" stroke-linejoin="round"/></svg>'),
    }
    if t.get("pattern") == "snow":
        files["pattern"] = ("snow_v1.svg", _snow_svg())
    out = {}
    for key, (name, svg) in files.items():
        path = os.path.join(d, name)
        if not os.path.exists(path):
            with open(path, "w", encoding="utf-8") as f:
                f.write(svg)
        out[key] = path.replace("\\", "/")
    return out


QSS = Template("""
* { outline: none; }
QWidget { color: $text; }
#root { background: $root_bg; border: 1px solid $border; }
#titlebar { background: $title_bg; border-bottom: $title_line; }
#appname { font-weight: 600; padding-right: 10px; }
QPushButton#tab { background: transparent; border: none; border-bottom: 2px solid transparent;
                  border-radius: 0; padding: 0 14px; color: $muted; min-height: 40px; }
QPushButton#tab:hover { color: $text; background: $hover; }
QPushButton#tab:checked { color: $text; border-bottom: 2px solid $accent; font-weight: 600; }
QPushButton#winbtn, QPushButton#closebtn { background: transparent; border: none; border-radius: 0;
                  min-width: 46px; max-width: 46px; min-height: 40px; padding: 0; }
QPushButton#winbtn:hover { background: $hover; }
QPushButton#closebtn:hover { background: #c42b1c; color: #ffffff; }
QPushButton#iconbtn { background: transparent; border: none; border-radius: 5px; padding: 0;
                  min-width: 34px; max-width: 34px; min-height: 32px; }
QPushButton#iconbtn:hover { background: $hover; color: $accent; }
QPushButton#iconbtn[on="true"] { color: $accent; }
QPushButton#keybtn { min-width: 130px; font-weight: 600; }
QPushButton#keybtn[bound="true"] { border: 1px solid $accent; color: $accent; }
QFrame#sbframe { background: $sb_bg; border: 1px solid $border; }
QFrame#sbside, QFrame#sbbar { background: $sb_side; border: none; }
QListWidget#folders { background: $sb_side; border: none; border-radius: 0; padding: 0; }
QListWidget#folders QLineEdit { padding: 2px 4px; }
QPushButton#sbnew { background: transparent; border: none; border-radius: 0; padding: 9px 10px; text-align: left;
                  color: $muted; }
QPushButton#sbnew:hover { background: $hover; color: $text; }
QPushButton#sbplay { background: $logo_fill; color: #ffffff; border: none; border-radius: 3px; padding: 0;
                  min-width: 40px; max-width: 40px; min-height: 32px; }
QPushButton#sbplay:hover { background: $logo_fill_hover; }
QPushButton#sbplay:disabled { background: $sb_sel; }
QTreeWidget#sounds { background: $sb_bg; border: none; color: $sb_text; font-size: 9pt; }
QTreeWidget#sounds::item { height: 22px; border: none; padding: 0 4px; }
QTreeWidget#sounds::item:hover:!selected { background: $sb_side; }
QTreeWidget#sounds::item:selected { background: $sb_sel; color: $text; border-top: 1px solid $sb_line;
                  border-bottom: 1px solid $sb_line; }
QTreeWidget#sounds QLineEdit { padding: 0 3px; border-radius: 0; }
QTreeWidget#sounds QHeaderView { background: $sb_side; border: none; }
QTreeWidget#sounds QHeaderView::section { background: $sb_side; color: $muted; border: none; padding: 5px 4px;
                  font-size: 9pt; }
QToolButton#menubtn { background: $card; border: 1px solid $border; border-radius: 5px; padding: 7px 16px; }
QToolButton#menubtn:hover { background: $hover; }
QToolButton#menubtn::menu-indicator { image: none; }
QMenu { background: $card; border: 1px solid $border; border-radius: 6px; padding: 4px; }
QMenu::item { padding: 6px 28px 6px 12px; border-radius: 4px; }
QMenu::item:selected { background: $hover; color: $text; }
QMenu::item:disabled { color: $muted; }
QMenu::separator { height: 1px; background: $border; margin: 4px 8px; }
QScrollArea, #page { background: transparent; border: none; }
QLabel#pagetitle { font-size: 20pt; font-weight: 600; }
QFrame#card { background: $card; border: 1px solid $border; border-radius: 8px; }
QLabel#cardtitle { font-size: 11pt; font-weight: 600; }
QLabel#muted { color: $muted; }
QDialog#notesdlg { background: $root_bg; }
QTextBrowser#notes { background: $card; border: 1px solid $border; border-radius: 8px; padding: 8px 12px; }
QLineEdit, QPlainTextEdit, QComboBox, QAbstractSpinBox { background: $input; border: 1px solid $border;
                  border-bottom: 1px solid $muted; border-radius: 5px; padding: 6px 8px;
                  selection-background-color: $accent; selection-color: $on_accent; }
QLineEdit:focus, QPlainTextEdit:focus, QComboBox:focus, QComboBox:on, QAbstractSpinBox:focus { border-bottom: 2px solid $accent; }
QComboBox::drop-down { border: none; width: 28px; }
QComboBox::down-arrow { image: url("$arrow"); width: 10px; height: 10px; }
QComboBox QAbstractItemView { background: $card; border: 1px solid $border; padding: 4px;
                  selection-background-color: $hover; selection-color: $text; }
QPushButton { background: $card; border: 1px solid $border; border-radius: 5px; padding: 7px 16px; }
QPushButton:hover { background: $hover; }
QPushButton:pressed { background: $bg; }
QPushButton#accent { background: $accent_fill; color: $on_accent; border: none; padding: 8px 17px; font-weight: 600; }
QPushButton#accent:hover { background: $accent_fill_hover; }
QPushButton#seg { border-radius: 0; padding: 7px 20px; }
QPushButton#segL { border-top-right-radius: 0; border-bottom-right-radius: 0; padding: 7px 20px; }
QPushButton#segR { border-top-left-radius: 0; border-bottom-left-radius: 0; padding: 7px 20px; border-left: none; }
QPushButton#segL:checked, QPushButton#segR:checked { background: $accent_fill; color: $on_accent;
                  border-color: $accent; font-weight: 600; }
QProgressBar { background: $border; border: none; border-radius: 3px; }
QProgressBar::chunk { background: $bar_fill; border-radius: 3px; }
QSlider::groove:horizontal { height: 4px; background: $border; border-radius: 2px; }
QSlider::sub-page:horizontal { background: $bar_fill; border-radius: 2px; }
QSlider::handle:horizontal { background: $accent; border: 4px solid $card; width: 12px; height: 12px;
                  margin: -8px 0; border-radius: 10px; }
QSlider::handle:horizontal:hover { border-width: 3px; }
QCheckBox, QRadioButton { spacing: 10px; background: transparent; }
QCheckBox::indicator { width: 18px; height: 18px; border: 1px solid $muted; border-radius: 4px; background: $input; }
QCheckBox::indicator:checked { background: $accent_fill; border-color: $accent; image: url("$check"); }
QRadioButton::indicator { width: 18px; height: 18px; border: 1px solid $muted; border-radius: 10px; background: $input; }
QRadioButton::indicator:checked { width: 10px; height: 10px; border: 5px solid $accent; background: $on_accent; }
QListWidget { background: $card; border: 1px solid $border; border-radius: 8px; padding: 4px; }
QListWidget::item { padding: 7px 10px; border-radius: 4px; }
QListWidget::item:hover { background: $hover; }
QListWidget::item:selected { background: $hover; color: $text; }
QScrollBar:vertical { background: transparent; width: 10px; margin: 2px; }
QScrollBar::handle:vertical { background: $border; border-radius: 3px; min-height: 30px; }
QScrollBar::handle:vertical:hover { background: $muted; }
QScrollBar::add-line, QScrollBar::sub-line { height: 0; width: 0; }
QScrollBar::add-page, QScrollBar::sub-page { background: none; }
#statusbar { background: $title_bg; border-top: 1px solid $border; }
#statusbar QLabel { color: $muted; padding: 5px 14px; }
QToolTip { background: $card; color: $text; border: 1px solid $border; padding: 4px; }
QScrollArea > QWidget#qt_scrollarea_viewport { background: transparent; }
$pattern_rule
""")


def apply_palette(app, t):
    p = QPalette()
    R = QPalette.ColorRole
    for role, key in ((R.Window, "bg"), (R.WindowText, "text"), (R.Base, "input"), (R.AlternateBase, "card"),
                      (R.Text, "text"), (R.Button, "card"), (R.ButtonText, "text"), (R.Highlight, "accent"),
                      (R.HighlightedText, "on_accent"), (R.ToolTipBase, "card"), (R.ToolTipText, "text"),
                      (R.PlaceholderText, "muted"), (R.Link, "accent")):
        p.setColor(role, QColor(t[key]))
    app.setPalette(p)

# --------------------------------------------------------------------------- widgets

def resource_path(name: str) -> str:
    return os.path.join(getattr(sys, "_MEIPASS", os.path.dirname(os.path.abspath(__file__))), name)


def icon_font(px: int = 10) -> QFont:
    f = QFont()
    f.setFamilies(["Segoe Fluent Icons", "Segoe MDL2 Assets"])
    f.setPixelSize(px)
    return f


STT_STATE_STYLE = {   # state -> (colour, title bar text)
    "off": ("#8a8a8a", "MIC OFF"),
    "loading": ("#ffb900", "MIC LOADING"),
    "ready": ("#2ecc71", "MIC ON"),
    "listening": ("#ff5c5c", "●  LISTENING"),
    "thinking": ("#4cc2ff", "MIC …"),
    "error": ("#ff5c5c", "MIC ERROR"),
}
GLYPH_MIN, GLYPH_MAX, GLYPH_RESTORE, GLYPH_CLOSE = "", "", "", ""


UPDATE_COLOR = "#2ec4a6"   # seafoam, from the icon


class Bus(QObject):
    """Carries events from other threads (hotkeys, speech worker) to the UI thread."""
    event = Signal(object)


class SpeakEdit(QPlainTextEdit):
    submitted = Signal()
    escaped = Signal()

    def keyPressEvent(self, e):
        if e.key() in (Qt.Key.Key_Return, Qt.Key.Key_Enter):
            if e.modifiers() & Qt.KeyboardModifier.ShiftModifier:
                self.submitted.emit()
                return
            if e.modifiers() & Qt.KeyboardModifier.ControlModifier:
                return   # Ctrl+Enter belongs to the global pop-out hotkey
        if e.key() == Qt.Key.Key_Escape:
            self.escaped.emit()
            return
        super().keyPressEvent(e)


class Card(QFrame):
    def __init__(self, title=None, subtitle=None):
        super().__init__()
        self.setObjectName("card")
        self.v = QVBoxLayout(self)
        self.v.setContentsMargins(20, 16, 20, 18)
        self.v.setSpacing(10)
        if title:
            lab = QLabel(title)
            lab.setObjectName("cardtitle")
            self.v.addWidget(lab)
        if subtitle:
            sub = QLabel(subtitle)
            sub.setObjectName("muted")
            sub.setWordWrap(True)
            self.v.addWidget(sub)
        self.grid = QGridLayout()
        self.grid.setHorizontalSpacing(18)
        self.grid.setVerticalSpacing(8)
        self.grid.setColumnMinimumWidth(0, 150)
        self.grid.setColumnStretch(1, 1)
        self.v.addLayout(self.grid)
        self._r = 0

    def row(self, label, widget, hint=None):
        if label is None:
            self.grid.addWidget(widget, self._r, 0, 1, 2)
        else:
            self.grid.addWidget(QLabel(label), self._r, 0, Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter)
            self.grid.addWidget(widget, self._r, 1)
        self._r += 1
        if hint:
            h = QLabel(hint)
            h.setObjectName("muted")
            h.setWordWrap(True)
            self.grid.addWidget(h, self._r, 1)
            self._r += 1
        return widget


class Grip(QWidget):
    """Invisible strip on a window edge that resizes the frameless window."""

    def __init__(self, parent, edges, cursor):
        super().__init__(parent)
        self.edges = edges
        self.setCursor(cursor)

    def mousePressEvent(self, e):
        if e.button() == Qt.MouseButton.LeftButton:
            self.window().windowHandle().startSystemResize(self.edges)


class TitleBar(QWidget):
    """Explorer-style bar: logo, the four sections, mode pill, and minimise / maximise / close."""

    def __init__(self, main, sections):
        super().__init__()
        self.main = main
        self.setObjectName("titlebar")
        self.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        self.setFixedHeight(42)
        h = QHBoxLayout(self)
        h.setContentsMargins(12, 0, 0, 0)
        h.setSpacing(2)

        logo = QLabel()
        if os.path.isfile(resource_path("yurivb.ico")):
            logo.setPixmap(QIcon(resource_path("yurivb.ico")).pixmap(18, 18))
        h.addWidget(logo)
        h.addSpacing(6)
        name = self.appname = QLabel(APP_NAME)
        name.setObjectName("appname")
        h.addWidget(name)

        self.tabs = QButtonGroup(self)
        self.tabs.setExclusive(True)
        for i, label in enumerate(sections):
            b = QPushButton(label)
            b.setObjectName("tab")
            b.setCheckable(True)
            b.setCursor(Qt.CursorShape.PointingHandCursor)
            self.tabs.addButton(b, i)
            h.addWidget(b)
        self.tabs.button(0).setChecked(True)
        h.addStretch(1)

        self.upd = QPushButton()
        self.upd.setCursor(Qt.CursorShape.PointingHandCursor)
        self.upd.setToolTip("A new version of YuriVB is out: click to see what's new and update")
        self.upd.clicked.connect(main.show_update_dialog)
        self.upd.setStyleSheet(f"QPushButton {{ background: {rgba(UPDATE_COLOR, 38)}; color: {UPDATE_COLOR}; "
                               f"border: 1px solid {rgba(UPDATE_COLOR, 110)}; border-radius: 11px; padding: 3px 12px; "
                               f"font-size: 8pt; font-weight: 700; }} "
                               f"QPushButton:hover {{ background: {rgba(UPDATE_COLOR, 70)}; }}")
        self.upd.setVisible(False)
        h.addWidget(self.upd)
        h.addSpacing(6)
        self.pill = QPushButton()
        self.pill.setCursor(Qt.CursorShape.PointingHandCursor)
        self.pill.setToolTip("Click to switch between game mode and idle mode")
        self.pill.clicked.connect(lambda: main.set_mode("idle" if main.cfg["mode"] == "game" else "game"))
        h.addWidget(self.pill)
        h.addSpacing(6)
        self.mic = QPushButton()
        self.mic.setCursor(Qt.CursorShape.PointingHandCursor)
        self.mic.setToolTip("Voice input (speech to text): click to switch on or off")
        self.mic.clicked.connect(lambda: main.set_stt(not main.cfg["stt_enabled"]))
        h.addWidget(self.mic)
        h.addSpacing(10)

        self.btn_min = self._winbtn(GLYPH_MIN, "Minimise", main.showMinimized)
        self.btn_max = self._winbtn(GLYPH_MAX, "Maximise", main.toggle_maximized)
        self.btn_close = self._winbtn(GLYPH_CLOSE, "Close", main.close, "closebtn")
        for b in (self.btn_min, self.btn_max, self.btn_close):
            h.addWidget(b)

    def _winbtn(self, glyph, tip, slot, name="winbtn"):
        b = QPushButton(glyph)
        b.setObjectName(name)
        b.setFont(icon_font(10))
        b.setToolTip(tip)
        b.clicked.connect(slot)
        return b

    def set_mode(self, mode: str):
        game = mode == "game"
        color = GAME_COLOR if game else IDLE_COLOR
        self.pill.setText("●  GAME MODE" if game else "●  IDLE MODE")
        self.pill.setStyleSheet(f"QPushButton {{ background: {rgba(color, 38)}; color: {color}; border: 1px solid "
                                f"{rgba(color, 110)}; border-radius: 11px; padding: 3px 12px; font-size: 8pt; "
                                f"font-weight: 700; }} QPushButton:hover {{ background: {rgba(color, 70)}; }}")

    def set_mic(self, state: str):
        color, text = STT_STATE_STYLE.get(state, STT_STATE_STYLE["off"])
        self.mic.setText(text)
        self.mic.setStyleSheet(f"QPushButton {{ background: {rgba(color, 38)}; color: {color}; border: 1px solid "
                               f"{rgba(color, 110)}; border-radius: 11px; padding: 3px 12px; font-size: 8pt; "
                               f"font-weight: 700; }} QPushButton:hover {{ background: {rgba(color, 70)}; }}")

    def set_update(self, version):
        self.upd.setText(f"⬆  UPDATE {version}" if version else "")
        self.upd.setVisible(bool(version))

    def set_maximized(self, maxed: bool):
        self.btn_max.setText(GLYPH_RESTORE if maxed else GLYPH_MAX)
        self.btn_max.setToolTip("Restore down" if maxed else "Maximise")

    def mousePressEvent(self, e):
        if e.button() == Qt.MouseButton.LeftButton:
            if self.main.maximized:
                self.main.restore_for_drag(e.globalPosition().toPoint())
            self.window().windowHandle().startSystemMove()

    def mouseDoubleClickEvent(self, e):
        if e.button() == Qt.MouseButton.LeftButton:
            self.main.toggle_maximized()


class Popout(QWidget):
    """See-through, always-on-top box you can summon over a game."""

    def __init__(self, main):
        super().__init__(None, Qt.WindowType.Tool | Qt.WindowType.FramelessWindowHint |
                         Qt.WindowType.WindowStaysOnTopHint)
        self.main, self.prev = main, None
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground)
        self.setWindowTitle(f"{APP_NAME} pop-out")
        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        self.card = QFrame()
        self.card.setObjectName("popcard")
        outer.addWidget(self.card)
        v = QVBoxLayout(self.card)
        v.setContentsMargins(14, 10, 14, 10)
        v.setSpacing(6)

        head = QHBoxLayout()
        title = QLabel(APP_NAME)
        title.setObjectName("poptitle")
        self.mode = QLabel()
        head.addWidget(title)
        head.addStretch(1)
        head.addWidget(self.mode)
        v.addLayout(head)

        # what voice input heard: live while you talk, then the final text
        self.caption = QLabel()
        self.caption.setObjectName("popcaption")
        self.caption.setWordWrap(True)
        self.caption.setVisible(False)
        v.addWidget(self.caption)
        self.passive = False   # shown only for the caption, without taking focus from the game
        self._cap_timer = QTimer(self, singleShot=True, timeout=self._caption_timeout)

        self.edit = SpeakEdit()
        self.edit.setObjectName("popedit")
        self.edit.setPlaceholderText("Type, then Shift+Enter to speak…")
        self.edit.setFixedHeight(82)
        self.edit.submitted.connect(self._speak)
        self.edit.escaped.connect(self.hide_pop)
        v.addWidget(self.edit)

        foot = QHBoxLayout()
        hint = self.hint = QLabel("Shift+Enter speak  ·  Esc hide  ·  Ctrl+Enter toggle")
        hint.setObjectName("pophint")
        self.status = QLabel()
        self.status.setObjectName("pophint")
        foot.addWidget(hint)
        foot.addStretch(1)
        foot.addWidget(self.status)
        v.addLayout(foot)
        self.setFixedWidth(580)

    def apply_theme(self, t: dict):
        a = int(self.main.cfg["popout_opacity"] * 2.55)
        self.setStyleSheet(f"""
            #popcard {{ background: {rgba(t['card'], a)}; border: 1px solid {rgba(t['accent'], 210)};
                        border-radius: 12px; }}
            #poptitle {{ font-weight: 600; background: transparent; }}
            #pophint {{ color: {t['muted']}; font-size: 8pt; background: transparent; }}
            #popedit {{ background: {rgba(t['input'], max(a - 25, 20))}; color: {t['text']};
                        border: 1px solid {rgba(t['border'], 220)}; border-radius: 8px; padding: 6px 8px;
                        font-size: 12pt; }}
            #popedit:focus {{ border: 1px solid {t['accent']}; }}
            #popcaption {{ color: {t['text']}; font-size: 13pt; background: transparent; padding: 2px 0; }}
            #popcaption[live="true"] {{ color: {t['muted']}; font-style: italic; }}
        """)

    def set_status(self, msg: str):
        self.status.setText(msg[:55])
        self.status.setStyleSheet("color: #ff7b7b;" if msg.startswith("Error") else "")

    def toggle(self):
        if self.isVisible() and not self.passive:
            self.hide_pop()
        else:
            self.show_pop()

    def set_caption(self, text: str, live: bool = False, hide_after: float = 0):
        """Show what voice input heard. Pops up without taking focus if the pop-out isn't open."""
        self.main.vr_caption(text, live)
        self.caption.setText(text)
        self.caption.setProperty("live", live)
        self.caption.style().unpolish(self.caption)
        self.caption.style().polish(self.caption)
        self.caption.setVisible(bool(text))
        if not self.isVisible():
            self.passive = True
            self._set_compact(True)
            self._place()
            self.setAttribute(Qt.WidgetAttribute.WA_ShowWithoutActivating, True)
            self.show()
            self.raise_()
        else:
            self.adjustSize()
        if hide_after:
            self._cap_timer.start(int(hide_after * 1000))
        else:
            self._cap_timer.stop()

    def _caption_timeout(self):
        self.main.vr_caption("")
        if self.passive:
            self.hide_pop()
        else:
            self.caption.clear()
            self.caption.setVisible(False)
            self.adjustSize()

    def _set_compact(self, on: bool):
        self.edit.setVisible(not on)
        self.hint.setVisible(not on)
        self.adjustSize()

    def _place(self):
        cfg = self.main.cfg
        game = cfg["mode"] == "game"
        color = GAME_COLOR if game else IDLE_COLOR
        self.mode.setText("GAME MODE" if game else "IDLE MODE · AI")
        self.mode.setStyleSheet(f"color: {color}; font-size: 8pt; font-weight: 700; background: transparent;")
        self.adjustSize()
        x, y = cfg.get("popout_x"), cfg.get("popout_y")
        if x is None or y is None or QGuiApplication.screenAt(QPoint(x + 30, y + 30)) is None:
            geo = QGuiApplication.primaryScreen().availableGeometry()
            x, y = geo.x() + (geo.width() - self.width()) // 2, geo.y() + int(geo.height() * 0.68)
        self.move(x, y)

    def show_pop(self, prefill=None):
        if prefill is not None:
            self.edit.setPlainText(prefill)
            self.edit.moveCursor(self.edit.textCursor().MoveOperation.End)
        if self.isVisible() and self.passive:   # caption-only: open it fully and take focus now
            self.passive = False
            self._cap_timer.stop()
            self._set_compact(False)
            self.setAttribute(Qt.WidgetAttribute.WA_ShowWithoutActivating, False)
            self.prev = get_foreground()
            self._grab()
            QTimer.singleShot(80, self._grab)
            return
        if self.isVisible():
            self._grab()
            return
        self.passive = False
        self._set_compact(False)
        self.setAttribute(Qt.WidgetAttribute.WA_ShowWithoutActivating, False)
        self.prev = get_foreground()
        cfg = self.main.cfg
        game = cfg["mode"] == "game"
        color = GAME_COLOR if game else IDLE_COLOR
        self.mode.setText("GAME MODE" if game else "IDLE MODE · AI")
        self.mode.setStyleSheet(f"color: {color}; font-size: 8pt; font-weight: 700; background: transparent;")
        self.adjustSize()
        x, y = cfg.get("popout_x"), cfg.get("popout_y")
        if x is None or y is None or QGuiApplication.screenAt(QPoint(x + 30, y + 30)) is None:
            geo = QGuiApplication.primaryScreen().availableGeometry()
            x, y = geo.x() + (geo.width() - self.width()) // 2, geo.y() + int(geo.height() * 0.68)
        self.move(x, y)
        self.show()
        self._grab()
        QTimer.singleShot(80, self._grab)   # some games grab focus straight back

    def _grab(self):
        if not self.isVisible():
            return
        self.raise_()
        self.activateWindow()
        force_foreground(int(self.winId()), topmost=True)
        self.edit.setFocus()

    def hide_pop(self):
        if not self.isVisible():
            return
        self.main.cfg["popout_x"], self.main.cfg["popout_y"] = self.x(), self.y()
        self.main.save_later()
        self.hide()
        self._cap_timer.stop()
        self.caption.clear()
        self.caption.setVisible(False)
        was_passive, self.passive = self.passive, False
        if self.prev and not was_passive:
            force_foreground(self.prev)   # hand focus back to the game

    def _speak(self):
        text = self.edit.toPlainText().strip()
        if text:
            self.main.speak(text)
            self.edit.clear()
            if self.main.cfg["close_after_speak"]:
                self.hide_pop()

    def mousePressEvent(self, e):
        if e.button() == Qt.MouseButton.LeftButton:
            self.windowHandle().startSystemMove()

# --------------------------------------------------------------------------- main window

def sound_length(snd: dict):
    """How long a sound plays for, in seconds, after trimming. None = not known (yet, or the file won't open)."""
    full = snd.get("length")
    if not full:
        return None
    end = min(snd.get("trim_end") or full, full)
    return max(end - snd.get("trim_start", 0), 0.0)


def pretty_length(seconds) -> str:
    return "" if seconds is None else f"{int(seconds) // 60}:{int(seconds) % 60:02d}"


def tile_fill(r: QRectF, color) -> QLinearGradient:
    """The gradient for a folder tile: the YuriVB logo's, or a shaded single colour the user picked."""
    fill = QLinearGradient(r.topLeft(), r.bottomLeft() if color else r.bottomRight())
    fill.setColorAt(0, QColor(color or LOGO_A))
    fill.setColorAt(1, QColor(mix(color, "#000000", 0.19) if color else LOGO_B))
    return fill


def draw_folder_tile(p: QPainter, r: QRectF, color, letter: str) -> None:
    """A folder's square tile with its first letter. An empty letter draws a house (All sounds)."""
    fill = tile_fill(r, color)
    p.setPen(Qt.PenStyle.NoPen)
    p.setBrush(fill)
    if not letter:
        w, h = r.width(), r.height()
        house = QPainterPath()
        for i, (x, y) in enumerate(((.5, .02), (1, .5), (.86, .5), (.86, .98), (.6, .98), (.6, .62), (.4, .62),
                                    (.4, .98), (.14, .98), (.14, .5), (0, .5))):
            at = (r.x() + x * w, r.y() + y * h)
            house.moveTo(*at) if i == 0 else house.lineTo(*at)
        house.closeSubpath()
        p.drawPath(house)
        return
    p.drawRoundedRect(r, 3, 3)
    font = QFont(p.font())
    font.setPixelSize(int(r.height() * 0.84))
    font.setWeight(QFont.Weight.Bold)
    p.setFont(font)
    p.setPen(QColor("#2d2d2d" if color and contrast(color, "#2d2d2d") >= 2.3 else "#ffffff"))
    p.drawText(r, Qt.AlignmentFlag.AlignCenter, letter)


class FolderDelegate(QStyledItemDelegate):
    """A soundboard folder: letter tile, name, and how many sounds are in it."""
    ROW, TILE = 40, 32
    COUNT = Qt.ItemDataRole.UserRole + 1
    COLOR = Qt.ItemDataRole.UserRole + 2

    def __init__(self, main, parent):
        super().__init__(parent)
        self.main = main

    def sizeHint(self, option, index):
        return QSize(0, self.ROW)

    def _tile(self, r: QRect) -> QRect:
        return QRect(r.x() + 2, r.y() + (r.height() - self.TILE) // 2, self.TILE, self.TILE)

    def paint(self, p, option, index):
        t, r = self.main.theme, option.rect
        selected = bool(option.state & QStyle.StateFlag.State_Selected)
        p.save()
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        if selected or option.state & QStyle.StateFlag.State_MouseOver:
            p.fillRect(r, QColor(t["sb_sel"] if selected else t["hover"]))
        font = QFont(option.font)
        font.setPointSize(9)
        font.setBold(selected)
        tile = self._tile(r)
        name = index.data(Qt.ItemDataRole.DisplayRole) or ""
        letter = "" if index.data(Qt.ItemDataRole.UserRole) == "*" else (name.strip()[:1] or "?")
        p.setFont(font)
        draw_folder_tile(p, QRectF(tile), index.data(self.COLOR), letter)
        p.setFont(font)
        p.setPen(QColor(t["text"] if selected else t["sb_text"]))
        fm = QFontMetrics(font)
        count = str(index.data(self.COUNT))
        text = QRect(tile.right() + 6, r.y(), r.right() - tile.right() - 12, r.height())
        middle = Qt.AlignmentFlag.AlignVCenter
        p.drawText(text, middle | Qt.AlignmentFlag.AlignRight, count)
        text.setRight(text.right() - fm.horizontalAdvance(count) - 8)
        p.drawText(text, middle | Qt.AlignmentFlag.AlignLeft,
                   fm.elidedText(name, Qt.TextElideMode.ElideMiddle, text.width()))
        p.restore()

    def updateEditorGeometry(self, editor, option, index):
        r = option.rect
        left = self._tile(r).right() + 3
        editor.setGeometry(QRect(left, r.y() + 6, r.right() - left - 3, r.height() - 12))


class SoundList(QTreeWidget):
    """The numbered list of sounds. Double-click or Enter plays one, F2 renames it."""
    NUMBER, NAME, LENGTH, HOTKEY, FOLDER = range(5)
    play = Signal(str)

    def __init__(self, main):
        super().__init__()
        self.main = main
        self.setObjectName("sounds")
        self.setHeaderLabels(["", "Name", "Length", "Hotkey", "Folder"])
        self.setRootIsDecorated(False)
        self.setIndentation(0)
        self.setUniformRowHeights(True)
        self.setAllColumnsShowFocus(True)
        self.setTextElideMode(Qt.TextElideMode.ElideMiddle)
        self.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        head = self.header()
        head.setSectionsMovable(False)
        head.setStretchLastSection(False)
        head.setDefaultAlignment(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter)
        for col, width in ((self.NUMBER, 44), (self.LENGTH, 54), (self.HOTKEY, 150), (self.FOLDER, 110)):
            head.setSectionResizeMode(col, QHeaderView.ResizeMode.Fixed)
            head.resizeSection(col, width)
        head.setSectionResizeMode(self.NAME, QHeaderView.ResizeMode.Stretch)
        self.itemDoubleClicked.connect(lambda it, _col: self.play.emit(it.data(0, Qt.ItemDataRole.UserRole)))

    def rename(self, it=None):
        it = it or self.currentItem()
        if it:
            self.editItem(it, self.NAME)

    def keyPressEvent(self, e):
        if self.main._capturing:   # a key is being chosen for a sound: don't play or rename with it
            return
        if self.state() == QAbstractItemView.State.EditingState:   # Enter that ends a rename lands here too
            return
        it = self.currentItem()
        if it and e.key() in (Qt.Key.Key_Return, Qt.Key.Key_Enter):
            self.play.emit(it.data(0, Qt.ItemDataRole.UserRole))
        elif it and e.key() == Qt.Key.Key_F2:
            self.rename(it)
        else:
            super().keyPressEvent(e)


class WaveformView(QWidget):
    """Shows a sound's waveform with two handles (trim start and end) you drag with the mouse."""

    changed = Signal()
    MIN_LEN_S = 0.05

    def __init__(self, data, sr: int, theme: dict):
        super().__init__()
        env = np.abs(data).max(axis=1) if data.ndim == 2 else np.abs(data)
        self.n, self.sr, self.t = len(env), sr, theme
        per = max(1, -(-self.n // 4000))
        padded = np.zeros(-(-self.n // per) * per, dtype=np.float32)
        padded[:self.n] = env
        self.peaks = padded.reshape(-1, per).max(axis=1)
        top = float(self.peaks.max()) if len(self.peaks) else 0.0
        if top > 0:
            self.peaks = self.peaks / top   # scale to fit, so quiet sounds are still easy to see
        self.per = per
        self.start, self.end = 0, self.n
        self.playhead = None
        self._drag = None
        self.setMinimumHeight(150)
        self.setMouseTracking(True)

    # sample <-> pixel
    def _x(self, s: int) -> float:
        return 6 + (self.width() - 12) * (s / max(1, self.n))

    def _s(self, x: float) -> int:
        return int(round((x - 6) / max(1, self.width() - 12) * self.n))

    def set_range(self, start: int, end: int):
        gap = min(self.n, int(self.MIN_LEN_S * self.sr))
        start = max(0, min(start, self.n - gap))
        end = max(start + gap, min(end, self.n))
        if (start, end) != (self.start, self.end):
            self.start, self.end = start, end
            self.update()
            self.changed.emit()

    def set_playhead(self, s):
        self.playhead = s
        self.update()

    def paintEvent(self, _e):
        t = self.t
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        w, h = self.width(), self.height()
        p.setPen(QPen(QColor(t["border"]), 1))
        p.setBrush(QColor(t["input"]))
        p.drawRoundedRect(QRectF(0.5, 0.5, w - 1, h - 1), 6, 6)
        mid, amp = h / 2, h / 2 - 10
        cols = max(1, w - 12)
        edges = np.linspace(0, len(self.peaks), cols + 1).astype(int)
        p.setRenderHint(QPainter.RenderHint.Antialiasing, False)
        inside, outside = QColor(t["accent"]), QColor(t["muted"])
        outside.setAlpha(110)
        for i in range(cols):
            a, b = edges[i], max(edges[i] + 1, edges[i + 1])
            v = float(self.peaks[a:b].max()) if a < len(self.peaks) else 0.0
            s = (a + b) / 2 * self.per
            p.setPen(inside if self.start <= s <= self.end else outside)
            y = max(0.5, v * amp)
            p.drawLine(int(6 + i), int(mid - y), int(6 + i), int(mid + y))
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        shade = QColor(t["bg"])
        shade.setAlpha(120)
        x0, x1 = self._x(self.start), self._x(self.end)
        p.fillRect(QRectF(1, 1, x0 - 1, h - 2), shade)
        p.fillRect(QRectF(x1, 1, w - x1 - 1, h - 2), shade)
        for x in (x0, x1):
            p.setPen(QPen(QColor(t["accent"]), 2))
            p.drawLine(QPoint(int(x), 4), QPoint(int(x), h - 4))
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(QColor(t["accent"]))
            p.drawRoundedRect(QRectF(x - 5, 2, 10, 14), 3, 3)
        if self.playhead is not None:
            p.setPen(QPen(QColor(t["text"]), 1.5))
            xp = self._x(self.playhead)
            p.drawLine(QPoint(int(xp), 2), QPoint(int(xp), h - 2))
        p.end()

    def _nearest(self, x: float) -> str:
        return "start" if abs(x - self._x(self.start)) <= abs(x - self._x(self.end)) else "end"

    def _move(self, which: str, x: float):
        s = self._s(x)
        if which == "start":
            self.set_range(s, self.end)
        else:
            self.set_range(self.start, s)

    def mousePressEvent(self, e):
        if e.button() == Qt.MouseButton.LeftButton:
            x = e.position().x()
            self._drag = self._nearest(x)   # clicking anywhere moves the closest edge there
            self._move(self._drag, x)

    def mouseMoveEvent(self, e):
        x = e.position().x()
        if self._drag:
            self._move(self._drag, x)
            return
        near = min(abs(x - self._x(self.start)), abs(x - self._x(self.end))) < 10
        self.setCursor(Qt.CursorShape.SizeHorCursor if near else Qt.CursorShape.ArrowCursor)

    def mouseReleaseEvent(self, _e):
        self._drag = None


class TrimDialog(QDialog):
    """Cut the start and end off a soundboard sound, with a preview."""

    PREVIEW = "trim_preview"

    def __init__(self, main, snd: dict, data, sr: int):
        super().__init__(main)
        self.main, self.snd, self.data, self.sr = main, snd, data, sr
        self.dur = len(data) / sr
        self.setObjectName("notesdlg")
        self.setWindowTitle(f"Trim {snd['name']}")
        self.resize(720, 360)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(20, 18, 20, 16)
        lay.setSpacing(12)
        head = QLabel(f"Trim {snd['name']}")
        head.setObjectName("cardtitle")
        lay.addWidget(head)
        hint = QLabel("Drag the two handles (or click where an edge should go) to keep only the part you want. "
                      "The rest isn't deleted, so you can always widen it again.")
        hint.setObjectName("muted")
        hint.setWordWrap(True)
        lay.addWidget(hint)

        self.wave = WaveformView(data, sr, main.theme)
        a, b = trim_range(len(data), sr, snd.get("trim_start", 0), snd.get("trim_end", 0))
        self.wave.set_range(a, b)
        self.wave.changed.connect(self._wave_changed)
        lay.addWidget(self.wave, 1)

        row = QHBoxLayout()
        row.setSpacing(8)
        self.start_box, self.end_box = self._time_box(), self._time_box()
        for label, box in (("Start", self.start_box), ("End", self.end_box)):
            lab = QLabel(label)
            lab.setObjectName("muted")
            row.addWidget(lab)
            row.addWidget(box)
            row.addSpacing(10)
        self.start_box.valueChanged.connect(lambda v: self.wave.set_range(int(round(v * sr)), self.wave.end))
        self.end_box.valueChanged.connect(lambda v: self.wave.set_range(self.wave.start, int(round(v * sr))))
        self.length = QLabel()
        self.length.setObjectName("muted")
        row.addWidget(self.length)
        row.addStretch(1)
        lay.addLayout(row)

        btns = QHBoxLayout()
        self.play_btn = QPushButton("▶  Preview")
        self.play_btn.clicked.connect(self._toggle_preview)
        btns.addWidget(self.play_btn)
        reset = QPushButton("Use whole sound")
        reset.clicked.connect(lambda: self.wave.set_range(0, len(data)))
        btns.addWidget(reset)
        btns.addStretch(1)
        cancel = QPushButton("Cancel")
        cancel.clicked.connect(self.reject)
        save = QPushButton("Save")
        save.setObjectName("accent")
        save.setDefault(True)
        save.clicked.connect(self.accept)
        btns.addWidget(cancel)
        btns.addWidget(save)
        lay.addLayout(btns)

        self._t0 = None
        self.timer = QTimer(self)
        self.timer.setInterval(30)
        self.timer.timeout.connect(self._tick)
        self._wave_changed()

    def _time_box(self):
        box = QDoubleSpinBox()
        box.setDecimals(2)
        box.setSingleStep(0.05)
        box.setSuffix(" s")
        box.setRange(0, round(self.dur, 2))
        box.setButtonSymbols(QDoubleSpinBox.ButtonSymbols.NoButtons)
        box.setFixedWidth(90)
        return box

    def _wave_changed(self):
        for box, s in ((self.start_box, self.wave.start), (self.end_box, self.wave.end)):
            box.blockSignals(True)
            box.setValue(s / self.sr)
            box.blockSignals(False)
        self.length.setText(f"Keeps {(self.wave.end - self.wave.start) / self.sr:.2f} s of {self.dur:.2f} s")
        if self._t0 is not None:
            self._stop_preview()

    def _toggle_preview(self):
        if self._t0 is not None:
            self._stop_preview()
            return
        cfg, snd = self.main.cfg, self.snd
        start, end = self.wave.start / self.sr, self.wave.end / self.sr
        try:
            audio, _gain = prepare_sound(self.data, self.sr, start, end, cfg["sb_balance"])
            volume = snd.get("volume", 100) / 100 * cfg["sb_volume"] / 100
            self.main.worker.player.play_sound(self.PREVIEW, audio, self.sr, self.main.sound_outputs(), volume)
        except Exception as e:
            log(traceback.format_exc())
            self.main.set_status(f"Couldn't preview: {e}")
            return
        self._t0 = time.monotonic()
        self.play_btn.setText("■  Stop")
        self.timer.start()

    def _tick(self):
        if self._t0 is None:
            return
        s = self.wave.start + int((time.monotonic() - self._t0) * self.sr)
        if s >= self.wave.end or not self.main.worker.player.is_playing(self.PREVIEW):
            self._stop_preview()
            return
        self.wave.set_playhead(s)

    def _stop_preview(self):
        self._t0 = None
        self.timer.stop()
        self.wave.set_playhead(None)
        self.play_btn.setText("▶  Preview")
        self.main.worker.player.cancel_sound(self.PREVIEW)

    def done(self, r):
        self._stop_preview()
        super().done(r)

    def result_range(self):
        """(trim_start, trim_end) in seconds, with 0 meaning 'from the beginning' / 'to the end'."""
        start = round(self.wave.start / self.sr, 3)
        end = 0 if self.wave.end >= len(self.data) else round(self.wave.end / self.sr, 3)
        return start, end


SECTIONS = ["Speak", "Soundboard", "Voice", "Audio", "Settings"]


class MainWindow(QWidget):
    def __init__(self):
        super().__init__(None, Qt.WindowType.Window | Qt.WindowType.FramelessWindowHint)
        self.cfg = load_config()
        self.setWindowTitle(APP_NAME)
        self.setObjectName("root")
        self.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        self.setMinimumSize(960, 600)
        self.maximized, self._normal_geom, self._tweaked = False, None, False
        self.device_refreshers = []
        self.sound_cache: dict = {}
        self._sound_pressed: dict = {}
        self._capturing = None
        self._sound_turn = 0         # goes up when sounds are cut off, so one that's still loading doesn't start
        self._sb_selected = None     # id of the sound selected in the soundboard list
        self._lengths_tried = set()  # sound files whose length has been read (or couldn't be)
        self.theme = build_theme(self.cfg)
        self._theme_key = None

        self.bus = Bus()
        self.bus.event.connect(self._handle)
        self._last_toggle = 0.0
        self._save_timer = QTimer(self, singleShot=True, interval=400, timeout=lambda: save_config(self.cfg))

        self.worker = SpeechWorker(self)
        self.worker.start()
        self.recorder = MicRecorder()
        self.echo = EchoFilter()
        self.stt = SpeechToText(self)
        self.stt.start()
        self.stt_state = "off"
        self._ptt_hooks = []
        self._ptt_down = False
        self._ptt_last = 0.0      # time of the last key-down event from the push-to-talk key
        self._ptt_toggled = 0.0
        self._take = 0            # counts listening takes, so late live text from an old take is ignored
        self._live_timer = QTimer(self, interval=900, timeout=self._live_tick)
        self.recorder.listener = lambda *ev: self.post("stt_auto", *ev)
        self.recorder.is_paused = self._auto_paused
        self._apply_auto_settings()
        self._cues = (make_cue(660, 990), make_cue(880, 520)) if np is not None else None
        self.passthrough = Passthrough()
        self.hotkeys = Hotkeys(self)
        self.vr = SteamVRInput(self._vr_button, lambda st: self.post("vr_state", st))
        self.vr.start()
        self.update_info = None      # newest release from GitHub, when it's newer than this version
        self._update_path = None     # downloaded installer
        self._update_busy = False

        root = QVBoxLayout(self)
        root.setContentsMargins(1, 1, 1, 1)
        root.setSpacing(0)
        self.titlebar = TitleBar(self, SECTIONS)
        root.addWidget(self.titlebar)
        self.stack = QStackedWidget()
        self.stack.setObjectName("pages")
        for build in (self._page_speak, self._page_soundboard, self._page_voice, self._page_audio,
                      self._page_settings):
            self.stack.addWidget(build())
        self.titlebar.tabs.idClicked.connect(self.stack.setCurrentIndex)
        root.addWidget(self.stack, 1)
        bar = QFrame()
        bar.setObjectName("statusbar")
        bl = QHBoxLayout(bar)
        bl.setContentsMargins(0, 0, 0, 0)
        self.status = QLabel("Ready")
        bl.addWidget(self.status)
        root.addWidget(bar)

        C = Qt.CursorShape
        E = Qt.Edge
        self.grips = [Grip(self, e, c) for e, c in (
            (E.TopEdge, C.SizeVerCursor), (E.BottomEdge, C.SizeVerCursor),
            (E.LeftEdge, C.SizeHorCursor), (E.RightEdge, C.SizeHorCursor),
            (E.TopEdge | E.LeftEdge, C.SizeFDiagCursor), (E.BottomEdge | E.RightEdge, C.SizeFDiagCursor),
            (E.TopEdge | E.RightEdge, C.SizeBDiagCursor), (E.BottomEdge | E.LeftEdge, C.SizeBDiagCursor))]

        self.popout = Popout(self)
        self.apply_theme()
        self._theme_timer = QTimer(self, interval=3000, timeout=self._check_system_theme)
        self._theme_timer.start()

        geom = self.cfg.get("win_geom")
        if geom and QGuiApplication.screenAt(QPoint(geom[0] + 50, geom[1] + 20)) is not None:
            self.setGeometry(*geom)
        else:
            self.resize(1040, 720)

        err = self.apply_hotkeys()
        self._apply_passthrough()
        self.set_mode(self.cfg["mode"], startup=True)
        self.cfg["stt_enabled"] = False
        self._show_stt_state("off", "")
        if self.cfg["stt_on_startup"]:
            QTimer.singleShot(500, lambda: self.set_stt(True))
        if MISSING:
            self.set_status("Missing packages: " + ", ".join(MISSING) + " - run build.bat")
        elif err:
            self.set_status(err)
        self._after_update_check_startup()
        self._update_timer = QTimer(self, interval=3600_000, timeout=self._maybe_auto_check)
        self._update_timer.start()

    # ---------------------------------------------------------------- plumbing
    def post(self, *event):
        """Thread-safe: hand an event to the UI thread."""
        self.bus.event.emit(event)

    def _handle(self, event):
        kind = event[0]
        if kind == "toggle_popout":
            now = time.monotonic()
            if now - self._last_toggle > 0.35:   # ignore key auto-repeat
                self._last_toggle = now
                self.popout.toggle()
        elif kind == "stop":
            self.stop()
        elif kind == "stop_sounds":
            self.stop_sounds()
        elif kind == "sound":
            self.play_sound(event[1])
        elif kind == "key_captured":
            self._on_key_captured(event[1], event[2])
        elif kind == "status":
            self.set_status(event[1])
        elif kind == "sound_lengths":   # how long each sound file is, for the soundboard list
            self._show_lengths(event[1])
        elif kind == "sound_lufs":   # a sound's measured loudness, saved so it isn't measured again
            snd = self._sound(event[1])
            if snd:
                snd["lufs"] = event[2]
                self.save_later()
        elif kind == "stt_toggle":
            self.set_stt(not self.cfg["stt_enabled"])
        elif kind == "stt_state":
            if self.cfg["stt_enabled"] or event[1] == "error":
                self._show_stt_state(event[1], event[2])
        elif kind == "stt_text":
            self._stt_text(event[1])
        elif kind == "stt_auto":
            self._on_auto_event(event[1:])
        elif kind == "stt_partial":
            if event[1] == self._take and self.stt_state == "listening" and self.cfg["stt_popout_text"]:
                self.popout.set_caption(f"● {event[2]}…", live=True)
        elif kind == "vr_state":
            self._show_vr_state(event[1])
        elif kind == "ptt_captured":
            self._on_ptt_captured(event[1])
        elif kind == "speechpack":
            self._speechpack_progress(event[1], event[2])
        elif kind == "speechpack_done":
            self._speechpack_done(event[1])
        elif kind == "update_checked":
            self._update_checked(event[1], event[2], event[3])
        elif kind == "update_progress":
            self._update_progress(event[1], event[2])
        elif kind == "update_downloaded":
            self._update_downloaded(event[1], event[2])

    def set_status(self, msg: str):
        self.status.setText(msg)
        self.popout.set_status(msg)

    def save_later(self):
        self._save_timer.start()

    # ---------------------------------------------------------------- window chrome
    def showEvent(self, e):
        super().showEvent(e)
        if IS_WIN and not self._tweaked:
            self._tweaked = True
            hwnd = int(self.winId())
            try:   # keep minimise-from-taskbar and the minimise animation on a frameless window
                user32.GetWindowLongW.argtypes = [wintypes.HWND, ctypes.c_int]
                user32.SetWindowLongW.argtypes = [wintypes.HWND, ctypes.c_int, ctypes.c_long]
                style = user32.GetWindowLongW(hwnd, -16)
                user32.SetWindowLongW(hwnd, -16, style | 0x00020000 | 0x00010000)   # MINIMIZEBOX | MAXIMIZEBOX
            except Exception:
                pass
            self._round_corners(True)

    def _round_corners(self, on: bool):
        if not IS_WIN:
            return
        try:   # Windows 11 rounded corners (ignored on Windows 10)
            pref = ctypes.c_int(2 if on else 1)
            ctypes.windll.dwmapi.DwmSetWindowAttribute(wintypes.HWND(int(self.winId())), 33,
                                                       ctypes.byref(pref), ctypes.sizeof(pref))
        except Exception:
            pass

    def resizeEvent(self, e):
        super().resizeEvent(e)
        self._layout_grips()

    def _layout_grips(self):
        w, h, g, c = self.width(), self.height(), 5, 10
        rects = [(c, 0, w - 2 * c, g), (c, h - g, w - 2 * c, g), (0, c, g, h - 2 * c), (w - g, c, g, h - 2 * c),
                 (0, 0, c, c), (w - c, h - c, c, c), (w - c, 0, c, c), (0, h - c, c, c)]
        for grip, r in zip(self.grips, rects):
            grip.setGeometry(*r)
            grip.setVisible(not self.maximized)
            grip.raise_()

    def toggle_maximized(self):
        if self.maximized:
            self.maximized = False
            self.setGeometry(self._normal_geom)
        else:
            self._normal_geom = self.geometry()
            self.maximized = True
            self.setGeometry(self.screen().availableGeometry())
        self.titlebar.set_maximized(self.maximized)
        self._round_corners(not self.maximized)
        self._layout_grips()

    def restore_for_drag(self, gp: QPoint):
        ratio = (gp.x() - self.x()) / max(self.width(), 1)
        g = self._normal_geom
        self.maximized = False
        self.titlebar.set_maximized(False)
        self._round_corners(True)
        self._layout_grips()
        self.setGeometry(gp.x() - int(g.width() * ratio), gp.y() - 20, g.width(), g.height())

    # ---------------------------------------------------------------- theme
    def apply_theme(self):
        self.theme = t = build_theme(self.cfg)
        self._theme_key = (t["light"], t["accent"])
        icons = _theme_icons(t)
        app = QApplication.instance()
        apply_palette(app, t)
        font = QFont()
        font.setFamilies(([t["font"]] if t["font"] else []) + ["Segoe UI Variable Text", "Segoe UI"])
        font.setPointSize(10)
        app.setFont(font)   # icon buttons keep their own icon font
        pattern_rule = (f'QStackedWidget#pages {{ background-image: url("{icons["pattern"]}"); '
                        f'background-repeat: repeat-xy; background-color: transparent; }}'
                        if "pattern" in icons else "")
        app.setStyleSheet(QSS.substitute(t, check=icons["check"], arrow=icons["arrow"], pattern_rule=pattern_rule))
        self.titlebar.appname.setText(f"{APP_NAME}  {t['deco']}".strip())
        self.popout.apply_theme(t)
        self.titlebar.set_mode(self.cfg["mode"])
        if hasattr(self, "swatch"):
            self.swatch.setStyleSheet(f"background: {t['accent']}; border: 1px solid {t['border']}; border-radius: 6px;")

    def _fill_theme_combo(self):
        cb = self.theme_combo
        cb.blockSignals(True)
        cb.clear()
        for tid in FREE_THEMES + [t for t in SECRET_THEMES if t in self.cfg["unlocked_themes"]]:
            cb.addItem(THEME_NAMES.get(tid, tid), tid)
        cb.setCurrentIndex(max(cb.findData(self.cfg["theme"]), 0))
        cb.blockSignals(False)

    def _fill_secret_list(self):
        found = sum(1 for t in SECRET_THEMES if t in self.cfg["unlocked_themes"])
        lines = [f"<b>{found} of {len(SECRET_THEMES)} found.</b> Each code is a word or phrase; the hints point the way."]
        for tid in SECRET_THEMES:
            th = THEMES[tid]
            if tid in self.cfg["unlocked_themes"]:
                lines.append(f"✓&nbsp; <b>{html_escape(th['name'])}</b>")
            else:
                lines.append(f"🔒&nbsp; ???&nbsp; - <i>{html_escape(th['hint'])}</i>")
        self.secret_list.setText("<br>".join(lines))

    def _sync_accent_controls(self):
        if not hasattr(self, "_accent_widgets"):
            return
        custom = self.theme.get("custom_accent", True)
        for w in self._accent_widgets:
            w.setEnabled(custom)
        self.aurora_note.setVisible(not custom)

    def _check_system_theme(self):
        if self.cfg["theme"] == "system" or self.cfg["accent_mode"] == "windows":
            t = build_theme(self.cfg)
            if (t["light"], t["accent"]) != self._theme_key:
                self.apply_theme()

    # ---------------------------------------------------------------- actions
    def speak(self, text: str):
        self.history.insertItem(0, text)
        while self.history.count() > 30:
            self.history.takeItem(30)
        self.worker.say(text, self.cfg["mode"])

    def stop(self):
        self.worker.stop()
        self._sound_turn += 1
        self.worker.player.stop_sounds()
        self.set_status("Stopped")

    def set_mode(self, mode: str, startup: bool = False):
        self.cfg["mode"] = mode
        self.save_later()
        game = mode == "game"
        self.seg_game.setChecked(game)
        self.seg_idle.setChecked(not game)
        self.titlebar.set_mode(mode)
        self._apply_opacity()
        if game:
            self.worker.unload_ai()
            if self.cfg["minimize_in_game_mode"] and not startup:
                self.showMinimized()
        elif not startup:
            QTimer.singleShot(3000, self._maybe_auto_check)

    def _apply_opacity(self):
        self.setWindowOpacity(self.cfg["game_opacity"] / 100 if self.cfg["mode"] == "game" else 1.0)

    def _register_hotkeys(self) -> str:
        sounds = [(x["hotkey"], ("sound", x["id"])) for x in self.cfg["sounds"] if x.get("hotkey")]
        sounds.append((self.cfg["sb_stop_hotkey"], ("stop_sounds",)))
        self._show_sb_stop_key()
        extra = [(self.cfg["stt_toggle_hotkey"], ("stt_toggle",))]
        return self.hotkeys.apply(self.cfg["popout_hotkey"], self.cfg["stop_hotkey"], sounds, extra)

    def apply_hotkeys(self) -> str:
        err = self._register_hotkeys()
        self.set_status(err or "Hotkeys active")
        return err

    def _apply_passthrough(self):
        self.passthrough.stop()
        if self.cfg["mic_passthrough"] and sd is not None and np is not None:
            try:
                self.passthrough.start(self.cfg["input_device"], self.cfg["output_device"])
                self.set_status("Mic passthrough on")
            except Exception as e:
                log(traceback.format_exc())
                self.set_status(f"Mic passthrough failed: {e}")

    def closeEvent(self, e):
        g = self._normal_geom if self.maximized and self._normal_geom else self.geometry()
        self.cfg["win_geom"] = [g.x(), g.y(), g.width(), g.height()]
        self.hotkeys.clear()
        self._unhook_ptt()
        self.vr.set_wanted(False)
        self.recorder.close()
        self.echo.stop()
        self.passthrough.stop()
        self.worker.stop()
        self.worker.player.reset()
        self.cfg["stt_enabled"] = False
        save_config(self.cfg)
        self.popout.close()
        e.accept()
        QApplication.instance().quit()

    # ---------------------------------------------------------------- updates
    def _after_update_check_startup(self):
        msg = finished_update_message()
        if msg:
            self.set_status(msg)
            if msg.startswith("✓"):
                notes = changelog_section(local_changelog(), APP_VERSION)
                if notes:
                    QTimer.singleShot(600, lambda: self.show_patch_notes(
                        f"What's new in {APP_NAME} {APP_VERSION}", f"## {APP_NAME} {APP_VERSION}\n\n{notes}"))
        QTimer.singleShot(10_000, self._maybe_auto_check)

    def _maybe_auto_check(self):
        """Automatic check: only in idle mode (game mode stays offline), at most about once a day."""
        if (not self.cfg["update_auto"] or self.cfg["mode"] != "idle" or self._update_busy
                or self.update_info is not None):
            return
        if time.time() - float(self.cfg.get("update_last_check") or 0) < UPDATE_CHECK_EVERY:
            return
        self.cfg["update_last_check"] = time.time()
        self.save_later()
        self.check_updates(manual=False)

    def check_updates(self, manual: bool = True):
        if self._update_busy:
            return
        self._update_busy = True
        if hasattr(self, "upd_check_btn"):
            self.upd_check_btn.setEnabled(False)
            self.upd_info.setText("Checking GitHub for a new version…")

        def job():
            try:
                self.post("update_checked", check_for_update(), None, manual)
            except Exception as e:
                log(f"Update check failed: {e}")
                self.post("update_checked", None, str(e), manual)
        threading.Thread(target=job, daemon=True).start()

    def _update_checked(self, info, err, manual):
        self._update_busy = False
        self.upd_check_btn.setEnabled(True)
        if err:
            self.upd_info.setText(f"Couldn't check for updates: {err}")
            if manual:
                self.set_status("Update check failed")
            return
        if not info:
            self.update_info = None
            self.upd_info.setText(f"You're up to date ({APP_NAME} {APP_VERSION}). "
                                  f"Last checked {time.strftime('%H:%M')}.")
            self._show_update_ui()
            if manual:
                self.set_status(f"{APP_NAME} is up to date")
            return
        log(f"Update available: {info['version']} ({info['asset']})")
        self.update_info = info
        if self._update_path and not os.path.basename(self._update_path) == info["asset"]:
            self._update_path = None
        skipped = not manual and info["version"] == self.cfg["update_skip"]
        self._show_update_ui(hide_pill=skipped)
        if manual:
            self.show_update_dialog()
        elif not skipped:
            self.set_status(f"⬆ {APP_NAME} {info['version']} is available - click UPDATE at the top to see what's new")

    def _show_update_ui(self, hide_pill=False):
        info = self.update_info
        self.titlebar.set_update(None if (info is None or hide_pill) else info["version"])
        self.upd_now_btn.setVisible(info is not None)
        self.upd_notes_btn.setVisible(info is not None)
        if info is not None and not self._update_busy:
            mb = f" ({info['size'] / 1e6:,.0f} MB)" if info.get("size") else ""
            ready = self._update_path is not None
            self.upd_info.setText(f"{APP_NAME} {info['version']} is available - you have {APP_VERSION}."
                                  + (" It's downloaded and ready to install." if ready else ""))
            self.upd_now_btn.setText("Install and restart" if ready else f"Update to {info['version']}{mb}")

    def show_patch_notes(self, title: str, markdown: str, buttons=None):
        """Patch notes in a themed window. buttons: [(label, role_name)]. Returns the chosen role or None."""
        dlg = QDialog(self)
        dlg.setObjectName("notesdlg")
        dlg.setWindowTitle(title)
        dlg.resize(560, 520)
        lay = QVBoxLayout(dlg)
        lay.setContentsMargins(20, 18, 20, 16)
        lay.setSpacing(12)
        head = QLabel(title)
        head.setObjectName("cardtitle")
        head.setWordWrap(True)
        lay.addWidget(head)
        view = QTextBrowser()
        view.setObjectName("notes")
        view.setOpenExternalLinks(True)
        view.setMarkdown(pretty_patch_notes(markdown) or "_No patch notes were written for this version._")
        lay.addWidget(view, 1)
        row = QHBoxLayout()
        row.addStretch(1)
        chosen = {"role": None}
        for label, role in (buttons or [("Close", None)]):
            b = QPushButton(label)
            if role == "update":
                b.setObjectName("accent")
                b.setDefault(True)

            def pick(_=False, role=role):
                chosen["role"] = role
                dlg.accept()
            b.clicked.connect(pick)
            row.addWidget(b)
        lay.addLayout(row)
        dlg.exec()
        return chosen["role"]

    def show_update_dialog(self):
        info = self.update_info
        if info is None:
            self.check_updates(manual=True)
            return
        size = f" · {info['size'] / 1e6:,.0f} MB download" if info.get("size") else ""
        title = f"{APP_NAME} {info['version']} is available (you have {APP_VERSION}){size}"
        if can_self_install():
            buttons = [("Skip this version", "skip"), ("Later", None),
                       ("Install and restart" if self._update_path else "Update now", "update")]
        else:
            buttons = [("Later", None), ("Open download page", "page")]
        role = self.show_patch_notes(title, info.get("notes") or "", buttons)
        if role == "skip":
            self.cfg["update_skip"] = info["version"]
            self.save_later()
            self.titlebar.set_update(None)
            self.set_status(f"Skipped {info['version']} - you can still update from Settings → Updates")
        elif role == "page":
            QDesktopServices.openUrl(QUrl(info.get("page") or UPDATE_PAGE))
        elif role == "update":
            self.start_update()

    def start_update(self):
        info = self.update_info
        if info is None or self._update_busy:
            return
        if not can_self_install():
            QDesktopServices.openUrl(QUrl(info.get("page") or UPDATE_PAGE))
            return
        if self._update_path and os.path.isfile(self._update_path):
            self._install_update()
            return
        self._update_busy = True
        self.upd_now_btn.setEnabled(False)
        self.upd_check_btn.setEnabled(False)
        self.upd_bar.setVisible(True)
        self.upd_bar.setValue(0)

        def job():
            try:
                path = download_update(info, lambda f, m: self.post("update_progress", f, m))
                self.post("update_downloaded", path, None)
            except Exception as e:
                log(traceback.format_exc())
                self.post("update_downloaded", None, str(e))
        threading.Thread(target=job, daemon=True).start()

    def _update_progress(self, frac: float, msg: str):
        self.upd_bar.setValue(int(frac * 100))
        self.upd_info.setText(msg)
        self.set_status(msg)

    def _update_downloaded(self, path, err):
        self._update_busy = False
        self.upd_now_btn.setEnabled(True)
        self.upd_check_btn.setEnabled(True)
        self.upd_bar.setVisible(False)
        if err:
            self.upd_info.setText(f"Update failed: {err}")
            self.set_status("Update download failed")
            return
        self._update_path = path
        self._show_update_ui()
        box = QMessageBox(self)
        box.setWindowTitle(APP_NAME)
        box.setText(f"{APP_NAME} {self.update_info['version']} is ready to install.")
        box.setInformativeText(f"{APP_NAME} will close, update itself, and open again in about half a minute. "
                               "Your settings, sounds and voices are kept.")
        now = box.addButton("Install and restart", QMessageBox.ButtonRole.AcceptRole)
        box.addButton("Later", QMessageBox.ButtonRole.RejectRole)
        box.exec()
        if box.clickedButton() is now:
            self._install_update()
        else:
            self.set_status("Update downloaded - install it any time from Settings → Updates")

    def _install_update(self):
        try:
            start_update_install(self._update_path, self.update_info["version"])
        except Exception as e:
            log(traceback.format_exc())
            self.upd_info.setText(f"Couldn't start the installer: {e}")
            self.set_status("Couldn't start the update")
            return
        self.set_status("Updating - YuriVB will reopen in a moment…")
        QTimer.singleShot(150, self.close)

    # ---------------------------------------------------------------- voice input (speech to text)
    def set_stt(self, on: bool):
        if on == self.cfg["stt_enabled"]:
            return
        if on:
            if np is None or sd is None or keyboard is None:
                self.set_status("Voice input needs: " + ", ".join(MISSING))
                return
            try:
                self._open_mic()
            except Exception as e:
                log(traceback.format_exc())
                self.echo.stop()
                self._show_stt_state("error", f"Couldn't open the microphone: {e}")
                return
            self.cfg["stt_enabled"] = True
            self._hook_ptt()
            self._apply_vr()
            self._show_stt_state("loading", "Loading speech model…")
            self.stt.load()
            if self.cfg["mic_passthrough"]:
                self.set_status("Tip: turn off Mic passthrough (Audio) so people don't hear your whisper too")
        else:
            self.cfg["stt_enabled"] = False
            self._unhook_ptt()
            self._apply_vr()
            self.recorder.close()
            self.echo.stop()
            self._show_echo_state()
            self.stt.unload()
            self._show_stt_state("off", "Voice input off")
        self.save_later()

    def _show_stt_state(self, state: str, msg: str):
        was = self.stt_state
        self.stt_state = state
        self._caption_state(was, state, msg)
        # auto listening only runs once the speech model is ready
        self.recorder.auto = bool(self.cfg["stt_enabled"] and self.cfg["stt_auto"]
                                  and state in ("ready", "listening", "thinking"))
        self.titlebar.set_mic(state)
        if hasattr(self, "stt_toggle_btn"):
            on = self.cfg["stt_enabled"]
            self.stt_toggle_btn.blockSignals(True)
            self.stt_toggle_btn.setChecked(on)
            self.stt_toggle_btn.setText("Voice input: ON" if on else "Voice input: OFF")
            self.stt_toggle_btn.blockSignals(False)
            self.talk_btn.setEnabled(on)
            hold = self.cfg["stt_ptt_style"] == "hold"
            self.talk_btn.setText("Hold to talk" if hold else
                                  ("Stop talking" if state == "listening" else "Start talking"))
            self.auto_btn.blockSignals(True)
            self.auto_btn.setChecked(bool(self.cfg["stt_auto"]))
            self.auto_btn.setText("Auto listen: ON" if self.cfg["stt_auto"] else "Auto listen: OFF")
            self.auto_btn.blockSignals(False)
            key = self.pretty_combo(self.cfg["stt_ptt_key"])
            idle = (f"Hold {key} to talk" if hold else f"Press {key} to start / stop")
            if self.cfg["stt_auto"]:
                idle = f"Auto: just start talking ({key} works too)"
            if state == "ready" and not msg.startswith(("Heard", "Didn't", "Too", "Speech")):
                self.stt_info.setText(f"{idle}  ·  {msg}" if msg else idle)
            elif msg or state == "off":
                self.stt_info.setText(msg or "Off - switch on to talk with your voice")
        if msg:
            self.set_status(msg)

    def _hook_ptt(self):
        self._unhook_ptt()
        key = self.cfg["stt_ptt_key"].strip().lower()
        if not key or keyboard is None:
            return
        try:
            # One hook for both directions. With two hooks on the same key (on_press_key + on_release_key),
            # the keyboard library can only remove the first: the second stayed behind after every re-hook.
            self._ptt_hooks = [keyboard.hook_key(key, self._ptt_event)]
        except Exception as e:
            self.set_status(f"Push-to-talk key '{key}' can't be used: {e}")

    def _unhook_ptt(self):
        for h in self._ptt_hooks:
            try:
                keyboard.unhook(h)
            except Exception:
                pass
        self._ptt_hooks = []
        self._ptt_down = False

    # these run on the keyboard hook thread - keep them quick
    def _ptt_event(self, e):
        if e.event_type == keyboard.KEY_DOWN:
            self._ptt_press(e)
        elif e.event_type == keyboard.KEY_UP:
            self._ptt_release(e)

    def _ptt_press(self, _e=None):
        now = time.monotonic()
        # Windows repeats key-down about 30 times a second while a key is held. If the key-up was lost
        # (some VR and macro tools never send it), a new press comes after a longer gap: don't ignore that.
        repeat = self._ptt_down and now - self._ptt_last < 1.2
        self._ptt_last = now
        if repeat:
            return
        self._ptt_down = True
        if self.cfg["stt_ptt_style"] == "toggle":
            if now - self._ptt_toggled < 0.25:
                return   # one press reported twice
            self._ptt_toggled = now
            self._listen_toggle("key")
        else:
            self._listen_start("key")

    def _ptt_release(self, _e=None):
        self._ptt_down = False
        if self.cfg["stt_ptt_style"] == "hold":
            self._listen_stop("key")

    # SteamVR controller button: runs on the SteamVR thread, like the keyboard hook
    def _vr_button(self, down: bool):
        if down and not self.cfg["stt_vr_ptt"]:
            return
        style = self.cfg["stt_ptt_style"]
        if down:
            if style == "toggle":
                self._listen_toggle("vr")
            else:
                self._listen_start("vr")
        elif style == "hold":
            self._listen_stop("vr")

    def _apply_vr(self):
        use = self.cfg["stt_vr_ptt"] or (self.cfg["stt_vr_captions"] and self.cfg["stt_popout_text"])
        self.vr.set_wanted(bool(self.cfg["stt_enabled"] and use))
        if not self.cfg["stt_vr_captions"]:
            self.vr.set_caption(None)
        self._show_vr_state(self.vr.state)

    def vr_caption(self, text: str, live: bool = False):
        """Mirror the pop-out caption into VR, as an overlay at the bottom of the view."""
        if not text or not self.cfg["stt_vr_captions"] or self.vr.state != "connected":
            self.vr.set_caption(None)
            return
        try:
            data, w, h = render_vr_caption(text, live, self.theme, self.cfg["popout_opacity"])
            # A new file name each time, so SteamVR can't show a cached older picture or read one mid-write.
            # Only the last few are kept.
            n = self._vr_cap_n = getattr(self, "_vr_cap_n", 0) + 1
            os.makedirs(VR_CAPTION_DIR, exist_ok=True)
            path = os.path.join(VR_CAPTION_DIR, f"caption{n % 1000}.png")
            try:
                os.remove(os.path.join(VR_CAPTION_DIR, f"caption{(n - 5) % 1000}.png"))
            except OSError:
                pass
            if not QImage(data, w, h, QImage.Format.Format_RGBA8888).save(path, "PNG"):
                raise OSError(f"couldn't save {path}")
            self.vr.set_caption((data, w, h, path))
        except Exception as e:
            log(f"VR caption render: {type(e).__name__} {e}")

    def _show_vr_state(self, state: str):
        if not hasattr(self, "vr_info"):
            return
        if state == "off":
            text = ("Off" if not (self.cfg["stt_vr_ptt"] or self.cfg["stt_vr_captions"])
                    else "Starts when voice input is on")
        else:
            text = VR_STATUS_TEXT.get(state, state)
        self.vr_info.setText(text)
        self.vr_bind_btn.setEnabled(state == "connected")
        if state == "connected" and self.cfg["stt_enabled"]:
            self.set_status("SteamVR connected - your controller's push-to-talk button is ready")

    def _listen_toggle(self, source):
        if self.recorder.recording and self.recorder.source != "auto":
            self._listen_stop()
        else:
            self._listen_start(source)   # also takes over an auto take, so the next press ends it

    def _listen_start(self, source="button"):
        if not self.cfg["stt_enabled"] or self.recorder.stream is None:
            return
        if self.recorder.recording:
            if self.recorder.source == "auto":   # talking already started it: this key or button now ends it
                self.recorder.start(source)
            return
        self.recorder.start(source)
        self._cue(0)
        self.post("stt_state", "listening", "● Listening…")

    def _listen_stop(self, source=None):
        if not self.recorder.recording:
            return
        if source is not None and self.recorder.source not in (source, None):
            return   # e.g. letting go of the hold key doesn't end a take that auto listening started
        audio, sr = self.recorder.stop()
        self._cue(1)
        self.stt.transcribe(audio, sr)

    # on-screen talk button: follows the push-to-talk style
    def _talk_pressed(self):
        if self.cfg["stt_ptt_style"] == "hold":
            self._listen_start("button")

    def _talk_released(self):
        if self.cfg["stt_ptt_style"] == "hold":
            self._listen_stop("button")

    def _talk_clicked(self):
        if self.cfg["stt_ptt_style"] == "toggle":
            self._listen_toggle("button")

    # ---------------------------------------------------------------- auto listening
    def _auto_paused(self) -> bool:
        """Called from the audio thread: don't start a take while recognising or while YuriVB talks."""
        if self.stt_state == "thinking":
            return True
        if self.cfg["stt_auto_pause_speaking"]:
            w = self.worker
            return w.speaking or time.monotonic() < w.quiet_after
        return False

    def _apply_auto_settings(self):
        self.recorder.threshold_db = float(self.cfg["stt_vad_db"])
        self.recorder.silence_s = max(0.3, self.cfg["stt_vad_silence_ms"] / 1000.0)

    def set_auto(self, on: bool):
        self.cfg["stt_auto"] = bool(on)
        self.save_later()
        if hasattr(self, "auto_check"):
            self.auto_check.blockSignals(True)
            self.auto_check.setChecked(bool(on))
            self.auto_check.blockSignals(False)
        if not on and self.recorder.recording and self.recorder.source == "auto":
            self._listen_stop()
        self._show_stt_state(self.stt_state, "Auto listening on - just start talking" if on and
                             self.cfg["stt_enabled"] else ("Auto listening off" if not on else ""))

    def _on_auto_event(self, ev):
        if not self.cfg["stt_enabled"]:
            return
        if ev[0] == "auto_start":
            self._cue(0)
            self._show_stt_state("listening", "● Listening…")
        elif ev[0] == "auto_stop":
            self._cue(1)
            self.stt.transcribe(ev[1], ev[2])
        elif ev[0] == "auto_drop":
            self._show_stt_state("ready", "")

    def _calibrate_vad(self):
        """Measure the room for 2 seconds and put the threshold a little above it."""
        if not self.cfg["stt_enabled"] or self.recorder.stream is None:
            self.set_status("Switch voice input on first, then stay quiet while it measures")
            return
        self.vad_cal_btn.setEnabled(False)
        self.vad_cal_btn.setText("Stay quiet…")
        samples = []

        def tick():
            samples.append(self.recorder.level)
            if len(samples) < 40:
                return
            timer.stop()
            vals = sorted(v for v in samples if v > -100)
            floor = vals[int(len(vals) * 0.9)] if vals else -70.0   # loudest bits of the quiet
            value = int(max(-75, min(-20, round(floor + 8))))
            self.vad_slider.setValue(value)
            self.vad_cal_btn.setEnabled(True)
            self.vad_cal_btn.setText("Set from room noise")
            self.set_status(f"Room noise about {floor:.0f} dB - threshold set to {value} dB")
        timer = QTimer(self, interval=50, timeout=tick)
        timer.start()

    def _update_vad_meter(self):
        if not hasattr(self, "vad_meter"):
            return
        live = self.cfg["stt_enabled"] and self.recorder.stream is not None
        lvl = self.recorder.level if live else -100.0
        self.vad_meter.setValue(int(max(-80, min(0, lvl))))
        over = lvl >= self.cfg["stt_vad_db"]
        self.vad_level.setText(f"{lvl:.0f} dB  {'● talking' if over else ''}" if live else "mic off")
        self._show_echo_state()

    def _cue(self, which: int):
        if not (self.cfg["stt_cues"] and self._cues is not None):
            return
        try:   # only in your own ears: the 'Also play on' device, or the system default
            self.worker.player.play_sound("cue", self._cues[which], 48000, [self.cfg["monitor_device"]], 0.7)
        except Exception as e:
            log(f"cue: {e}")

    def _stt_text(self, text: str):
        if self.cfg["stt_show_first"]:
            if self.cfg["stt_popout_text"]:
                self.popout.set_caption("")
            self.popout.show_pop(prefill=text)
        else:
            if self.cfg["stt_popout_text"]:
                self.popout.set_caption(text, hide_after=max(4.0, min(12.0, len(text) / 12)))
            self.speak(text)

    # ---------------------------------------------------------------- text in the pop-out
    def _caption_state(self, was: str, state: str, msg: str):
        if state == "listening" and was != "listening":
            self._take += 1
            if self.cfg["stt_popout_text"]:
                self.popout.set_caption("● Listening…", live=True)
                if self.cfg["stt_live_text"]:
                    self._live_timer.start()
        elif state != "listening":
            self._live_timer.stop()
            if not self.cfg["stt_popout_text"] or not self.popout.caption.isVisible():
                return
            if state == "thinking":
                cur = self.popout.caption.text()
                self.popout.set_caption(cur if cur.startswith("● ") and cur != "● Listening…" else "● Recognising…",
                                        live=True)
            elif state == "ready" and msg.startswith(("Didn't", "Too short", "Speech model")):
                self.popout.set_caption(msg, live=True, hide_after=3)
            elif state == "ready" and not msg:   # an auto take that was only a noise
                self.popout.set_caption("", hide_after=0.1)
            elif state in ("off", "error"):
                self.popout.set_caption(msg if state == "error" else "", hide_after=3 if state == "error" else 0.1)

    def _live_tick(self):
        if self.stt_state != "listening" or not self.recorder.recording:
            self._live_timer.stop()
            return
        if self.stt.partial_busy or self.stt.model is None:
            return   # the last one isn't finished: don't pile up work for the graphics card
        audio, sr = self.recorder.snapshot()
        if len(audio) >= 0.6 * sr:
            self.stt.transcribe_partial(audio, sr, self._take)

    def _capture_ptt(self):
        if keyboard is None or self._capturing:
            return
        self._capturing = "ptt"
        self._unhook_ptt()
        self.ptt_btn.setText("Press a key…")

        def wait():
            try:
                name = keyboard.read_key(suppress=False)
            except Exception as e:
                log(f"read_key: {e}")
                name = None
            self.post("ptt_captured", name)
        threading.Thread(target=wait, daemon=True).start()

    def _on_ptt_captured(self, name):
        self._capturing = None
        name = (name or "").strip().lower()
        if name and name not in ("esc", "escape"):
            self.cfg["stt_ptt_key"] = name
            self.save_later()
            self.set_status(f"Push-to-talk key: {self.pretty_combo(name)}")
        self.ptt_btn.setText(self.pretty_combo(self.cfg["stt_ptt_key"]) or "Set key")
        if self.cfg["stt_enabled"]:
            QTimer.singleShot(400, self._hook_ptt)   # after the chosen key has been released
        self._show_stt_state(self.stt_state, "")

    def _download_speech_pack(self):
        self.pack_btn.setEnabled(False)
        self.pack_bar.setVisible(True)
        self.pack_bar.setValue(0)

        def job():
            try:
                download_speech_pack(lambda f, m: self.post("speechpack", f, m))
                self.post("speechpack_done", None)
            except Exception as e:
                log(traceback.format_exc())
                self.post("speechpack_done", str(e))
        threading.Thread(target=job, daemon=True).start()

    def _speechpack_progress(self, frac: float, msg: str):
        self.pack_bar.setValue(int(frac * 100))
        self.pack_info.setText(msg)

    def _speechpack_done(self, err):
        self.pack_btn.setEnabled(True)
        self.pack_bar.setVisible(False)
        if err:
            self.pack_info.setText(f"Download failed: {err}")
            self.set_status("Speech pack download failed")
        else:
            self._update_pack_info()
            self.set_status("Speech pack installed")
            if self.cfg["stt_enabled"]:
                self.stt.load()   # reload onto the graphics card

    def _update_pack_info(self):
        if speech_pack_ready():
            self.pack_info.setText("Installed - voice input can use your NVIDIA graphics card.")
            self.pack_btn.setText("Re-download speech pack")
        else:
            self.pack_info.setText("Not installed - voice input will use your processor. For an NVIDIA graphics card, "
                                   "download the speech pack (about 1 GB, one time only).")
            self.pack_btn.setText("Download speech pack (~1 GB)")

    def _input_changed(self):
        self._apply_passthrough()
        if self.cfg["stt_enabled"]:
            try:
                self._open_mic()
                self.set_status("Voice input now uses the new microphone")
            except Exception as e:
                log(traceback.format_exc())
                self._show_stt_state("error", f"Couldn't open the microphone: {e}")

    # ---------------------------------------------------------------- headset sound filter (echo cancellation)
    def _open_mic(self):
        """Open the microphone for voice input, with the headset sound filter when it's on."""
        if self.cfg["stt_echo_filter"] and np is not None:
            self.echo.start(self.cfg["stt_echo_device"])
        else:
            self.echo.stop()
            self.echo.state = "off"
        self.recorder.open(self.cfg["input_device"], self.echo)
        self._show_echo_state()

    def _echo_changed(self):
        if self.cfg["stt_enabled"]:
            try:
                self._open_mic()
            except Exception as e:
                log(traceback.format_exc())
                self.echo.stop()
                self._show_stt_state("error", f"Couldn't open the microphone: {e}")
                return
            if self.echo.state == "on":
                self.set_status("Headset sound filter on")
        self._show_echo_state()

    def _show_echo_state(self):
        if not hasattr(self, "echo_info"):
            return
        e = self.echo
        if not self.cfg["stt_echo_filter"]:
            text = "Off"
        elif not self.cfg["stt_enabled"]:
            text = "Starts when voice input is on"
        elif e.state == "on":
            text = f"On - removing what's playing on {e.loop_name}" if e.loop_name else "On"
        elif e.state == "no_package":
            text = "The filter is missing from this copy of YuriVB - reinstall it to get the filter"
        elif e.state == "error":
            text = f"Not working: {e.error}" if e.error else "Not working - see yurivb.log"
        else:
            text = "Off"
        if self.echo_info.text() != text:
            self.echo_info.setText(text)

    def _restart_stt(self):
        if self.cfg["stt_enabled"]:
            self.stt.load()

    # ---------------------------------------------------------------- form helpers
    def _page(self, title, scroll=True):
        body = QWidget()
        body.setObjectName("page")
        v = QVBoxLayout(body)
        v.setContentsMargins(28, 22, 28, 22)
        v.setSpacing(14)
        lab = QLabel(title)
        lab.setObjectName("pagetitle")
        v.addWidget(lab)
        if not scroll:
            return body, body, v
        area = QScrollArea()
        area.setWidgetResizable(True)
        area.setFrameShape(QFrame.Shape.NoFrame)
        area.setWidget(body)
        return area, body, v

    def _line(self, key, password=False, placeholder=""):
        w = QLineEdit(str(self.cfg[key]))
        if password:
            w.setEchoMode(QLineEdit.EchoMode.Password)
        w.setPlaceholderText(placeholder)
        w.textChanged.connect(lambda s: (self.cfg.__setitem__(key, s), self.save_later()))
        return w

    def _check(self, key, text, after=None):
        w = QCheckBox(text)
        w.setChecked(bool(self.cfg[key]))

        def changed(on):
            self.cfg[key] = bool(on)
            self.save_later()
            if after:
                after()
        w.toggled.connect(changed)
        return w

    def _slider(self, key, lo, hi, suffix="", after=None):
        w = QWidget()
        h = QHBoxLayout(w)
        h.setContentsMargins(0, 0, 0, 0)
        s = QSlider(Qt.Orientation.Horizontal)
        s.setRange(lo, hi)
        s.setValue(int(self.cfg[key]))
        lab = QLabel(f"{s.value()}{suffix}")
        lab.setMinimumWidth(46)
        lab.setAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)

        def changed(v):
            lab.setText(f"{v}{suffix}")
            self.cfg[key] = v
            self.save_later()
            if after:
                after()
        s.valueChanged.connect(changed)
        h.addWidget(s, 1)
        h.addWidget(lab)
        return w

    def _device_combo(self, key, kind, none_label, after=None, reset_player=True):
        cb = QComboBox()
        cb.setSizeAdjustPolicy(QComboBox.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon)
        cb.setMinimumContentsLength(20)

        def refresh():
            cb.blockSignals(True)
            cb.clear()
            names = list_devices(kind)
            cb.addItem(none_label, "")
            for n in names:
                cb.addItem(n, n)
            cur = self.cfg[key]
            if cur and cur not in names:
                cb.addItem(f"{cur} (not found)", cur)
            cb.setCurrentIndex(max(cb.findData(cur), 0))
            cb.blockSignals(False)

        def changed(i):
            self.cfg[key] = cb.itemData(i) or ""
            self.save_later()
            if kind == "output" and reset_player:
                self.worker.player.reset_requested = True
            if after:
                after()
        cb.currentIndexChanged.connect(changed)
        refresh()
        self.device_refreshers.append(refresh)
        return cb

    # ---------------------------------------------------------------- pages
    def _page_speak(self):
        page, body, v = self._page("Speak", scroll=False)
        seg = QHBoxLayout()
        seg.setSpacing(0)
        self.seg_game = QPushButton("Game mode")
        self.seg_game.setObjectName("segL")
        self.seg_idle = QPushButton("Idle mode")
        self.seg_idle.setObjectName("segR")
        for b, m in ((self.seg_game, "game"), (self.seg_idle, "idle")):
            b.setCheckable(True)
            b.setCursor(Qt.CursorShape.PointingHandCursor)
            b.clicked.connect(lambda _=False, m=m: self.set_mode(m))
            seg.addWidget(b)
        seg.addSpacing(14)
        info = QLabel("Game mode: Windows voice, lightest.   Idle mode: your AI voice.")
        info.setObjectName("muted")
        seg.addWidget(info)
        seg.addStretch(1)
        v.addLayout(seg)

        vi = QHBoxLayout()
        self.stt_toggle_btn = QPushButton("Voice input: OFF")
        self.stt_toggle_btn.setObjectName("segL")
        self.stt_toggle_btn.setCheckable(True)
        self.stt_toggle_btn.setStyleSheet("QPushButton#segL { border-radius: 5px; }")
        self.stt_toggle_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.stt_toggle_btn.clicked.connect(lambda on: self.set_stt(on))
        vi.addWidget(self.stt_toggle_btn)
        self.auto_btn = QPushButton("Auto listen: OFF")
        self.auto_btn.setObjectName("segL")
        self.auto_btn.setCheckable(True)
        self.auto_btn.setStyleSheet("QPushButton#segL { border-radius: 5px; }")
        self.auto_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.auto_btn.setToolTip("Listens by itself when you start talking, and stops after a short pause")
        self.auto_btn.clicked.connect(lambda on: self.set_auto(on))
        vi.addWidget(self.auto_btn)
        self.talk_btn = QPushButton("Hold to talk")
        self.talk_btn.setEnabled(False)
        self.talk_btn.pressed.connect(self._talk_pressed)
        self.talk_btn.released.connect(self._talk_released)
        self.talk_btn.clicked.connect(self._talk_clicked)
        vi.addWidget(self.talk_btn)
        vi.addSpacing(10)
        self.stt_info = QLabel()
        self.stt_info.setObjectName("muted")
        vi.addWidget(self.stt_info, 1)
        v.addLayout(vi)

        self.main_edit = SpeakEdit()
        self.main_edit.setPlaceholderText("Type something, then press Shift+Enter to say it…")
        self.main_edit.setFixedHeight(120)
        self.main_edit.submitted.connect(self._speak_main)
        v.addWidget(self.main_edit)

        btns = QHBoxLayout()
        speak = QPushButton("Speak   Shift+Enter")
        speak.setObjectName("accent")
        speak.clicked.connect(self._speak_main)
        stop = QPushButton("Stop")
        stop.clicked.connect(self.stop)
        pop = QPushButton("Open pop-out   Ctrl+Enter")
        pop.clicked.connect(lambda: self.post("toggle_popout"))
        btns.addWidget(speak)
        btns.addWidget(stop)
        btns.addStretch(1)
        btns.addWidget(pop)
        v.addLayout(btns)

        hl = QLabel("History  ·  double-click a line to say it again")
        hl.setObjectName("muted")
        v.addSpacing(6)
        v.addWidget(hl)
        self.history = QListWidget()
        self.history.itemDoubleClicked.connect(lambda it: self.worker.say(it.text(), self.cfg["mode"]))
        v.addWidget(self.history, 1)
        return page

    def _speak_main(self):
        text = self.main_edit.toPlainText().strip()
        if text:
            self.speak(text)
            self.main_edit.clear()

    # ---------------------------------------------------------------- soundboard
    def _page_soundboard(self):
        page, body, v = self._page("Soundboard", scroll=False)
        v.takeAt(0)
        self.sb_title = body.findChild(QLabel, "pagetitle")
        self.sb_count = QLabel()
        self.sb_count.setObjectName("muted")
        top = QHBoxLayout()
        top.setSpacing(8)
        top.addWidget(self.sb_title)
        top.addSpacing(4)
        top.addWidget(self.sb_count)
        top.addStretch(1)
        master = QLabel("Master volume")
        master.setObjectName("muted")
        top.addWidget(master)
        mv = self._slider("sb_volume", 0, 150, "%")
        mv.setFixedWidth(170)
        top.addWidget(mv)
        self.sb_stop = stop = QPushButton("Stop all")
        stop.clicked.connect(self.stop_sounds)
        top.addWidget(stop)
        opts = QToolButton()
        opts.setObjectName("menubtn")
        opts.setText("Options")
        opts.setPopupMode(QToolButton.ToolButtonPopupMode.InstantPopup)
        menu = QMenu(opts)
        for key, text in (("sb_balance", "Balance sound volumes, so quiet and loud sounds play at the same level"),
                          ("sb_monitor", "Also play sounds on my 'Also play on' device, so I hear them too"),
                          ("sb_one_at_a_time", "One sound at a time: playing a sound cuts off the current one"),
                          ("sb_press_again_stops", "Playing a sound again stops it (otherwise it restarts)")):
            act = menu.addAction(text)
            act.setCheckable(True)
            act.setChecked(bool(self.cfg[key]))
            act.toggled.connect(lambda on, key=key: (self.cfg.__setitem__(key, on), self.save_later()))
        menu.addSeparator()
        self.sb_stop_action = menu.addAction("", self._capture_stop_key)
        opts.setMenu(menu)
        top.addWidget(opts)
        add = QPushButton("Add sounds…")
        add.setObjectName("accent")
        add.clicked.connect(self.add_sounds)
        top.addWidget(add)
        v.addLayout(top)

        frame = QFrame()
        frame.setObjectName("sbframe")
        split = QHBoxLayout(frame)
        split.setContentsMargins(1, 1, 1, 1)
        split.setSpacing(0)
        side = QFrame()
        side.setObjectName("sbside")
        side.setFixedWidth(190)
        sv = QVBoxLayout(side)
        sv.setContentsMargins(0, 0, 0, 0)
        sv.setSpacing(0)
        self.sb_folders_list = lw = QListWidget()
        lw.setObjectName("folders")
        lw.setItemDelegate(FolderDelegate(self, lw))
        lw.setMouseTracking(True)
        lw.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        lw.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        lw.customContextMenuRequested.connect(self._folder_menu)
        lw.currentItemChanged.connect(self._folder_selected)
        lw.itemChanged.connect(self._folder_renamed)
        sv.addWidget(lw, 1)
        newf = QPushButton("+  New folder")
        newf.setObjectName("sbnew")
        newf.clicked.connect(lambda: self.new_folder(edit=True))
        sv.addWidget(newf)
        split.addWidget(side)

        right = QVBoxLayout()
        right.setSpacing(0)
        self.sb_empty = QLabel()
        self.sb_empty.setObjectName("muted")
        self.sb_empty.setWordWrap(True)
        self.sb_empty.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.sb_empty.setMargin(40)
        right.addWidget(self.sb_empty, 1)
        self.sb_table = tw = SoundList(self)
        tw.play.connect(self.play_sound)
        tw.currentItemChanged.connect(self._sb_select)
        tw.itemChanged.connect(self._sound_renamed)
        tw.customContextMenuRequested.connect(self._sound_menu)
        right.addWidget(tw, 1)
        right.addWidget(self._sb_bar())
        split.addLayout(right, 1)
        v.addWidget(frame, 1)
        for snd in self.cfg["sounds"]:
            snd.setdefault("folder", "")
        if self.cfg["sb_current_folder"] not in ["*", ""] + [f["id"] for f in self.cfg["sb_folders"]]:
            self.cfg["sb_current_folder"] = "*"
        self._sb_folders_rebuild()
        self._sb_rebuild()
        self._read_lengths()
        return page

    def _sb_bar(self):
        """The strip under the list: everything you can do with the selected sound."""
        self.sb_bar = bar = QFrame()
        bar.setObjectName("sbbar")
        h = QHBoxLayout(bar)
        h.setContentsMargins(10, 7, 8, 7)
        h.setSpacing(6)

        def icon(glyph, tip, run):
            b = QPushButton(glyph)
            b.setObjectName("iconbtn")
            b.setFont(icon_font(14))
            b.setToolTip(tip)
            b.clicked.connect(lambda: run(self._sb_selected))
            return b
        play = icon("\ue768", "Play (or double-click the sound, or press Enter)", self.play_sound)
        play.setObjectName("sbplay")
        h.addWidget(play)
        self.sb_name = QLabel()
        self.sb_name.setMinimumWidth(60)
        h.addWidget(self.sb_name, 1)
        self.sb_key = QPushButton()
        self.sb_key.setObjectName("keybtn")
        self.sb_key.setFocusPolicy(Qt.FocusPolicy.NoFocus)   # so Space/Enter while choosing don't click it again
        self.sb_key.setToolTip("Click, then press any key or combination, e.g. F9, Num 5, Ctrl+1 or Alt+Shift+H.\n"
                               "Esc cancels, Backspace removes the key. Keys work everywhere, even in games, and\n"
                               "the game still gets the key press, so pick keys the game doesn't use. They also work\n"
                               "while you hold other keys, like W to walk or Shift to run.")
        self.sb_key.clicked.connect(lambda: self._capture_key(self._sb_selected))
        h.addWidget(self.sb_key)
        self.sb_vol = QSlider(Qt.Orientation.Horizontal)
        self.sb_vol.setRange(0, 150)
        self.sb_vol.setFixedWidth(110)
        self.sb_vol.valueChanged.connect(self._sb_volume_changed)
        h.addWidget(self.sb_vol)
        self.sb_cut = icon("\ue8c6", "", self.trim_sound)
        h.addWidget(self.sb_cut)
        h.addWidget(icon("\ue8ac", "Rename (F2)", lambda _sid: self.sb_table.rename()))
        mv = icon("\ue8de", "Move to folder", lambda sid: self._move_menu(sid, mv))
        h.addWidget(mv)
        h.addWidget(icon("\ue74d", "Remove", self.remove_sound))
        return bar

    def _sb_volume_changed(self, val):
        self.sb_vol.setToolTip(f"Volume of this sound: {val}%")
        snd = self._sound(self._sb_selected)
        if snd:
            snd["volume"] = val
            self.save_later()

    def _sb_show_selected(self):
        """Update the strip under the list for the selected sound."""
        snd = self._sound(self._sb_selected)
        self.sb_bar.setEnabled(bool(snd))
        self.sb_bar.setVisible(bool(self.sb_table.topLevelItemCount()))
        self.sb_name.setText(QFontMetrics(self.sb_name.font()).elidedText(
            snd["name"], Qt.TextElideMode.ElideMiddle, 220) if snd else "Click a sound to select it")
        combo = snd.get("hotkey", "") if snd else ""
        self.sb_key.setText("Press keys…" if snd and self._capturing == snd["id"]
                            else self.pretty_combo(combo) or "Set key")
        self.sb_key.setProperty("bound", bool(combo))
        self.sb_vol.blockSignals(True)
        self.sb_vol.setValue(int(snd.get("volume", 100)) if snd else 100)
        self.sb_vol.blockSignals(False)
        self.sb_vol.setToolTip(f"Volume of this sound: {self.sb_vol.value()}%")
        trimmed = bool(snd and (snd.get("trim_start") or snd.get("trim_end")))
        self.sb_cut.setProperty("on", trimmed)
        self.sb_cut.setToolTip("Trim (cut the start or end)" + (
            f"\nNow plays {snd.get('trim_start', 0):.2f} s to "
            + (f"{snd['trim_end']:.2f} s" if snd.get("trim_end") else "the end") if trimmed else ""))
        for w in (self.sb_key, self.sb_cut):   # so the style sheet notices the changed properties
            w.style().unpolish(w)
            w.style().polish(w)

    def _sb_select(self, cur, _prev=None):
        self._sb_selected = cur.data(0, Qt.ItemDataRole.UserRole) if cur else None
        self._sb_show_selected()

    def _sound_renamed(self, it, col):
        snd = self._sound(it.data(0, Qt.ItemDataRole.UserRole))
        if not snd or col != SoundList.NAME:
            return
        snd["name"] = it.text(col).strip() or snd["name"]
        self.sb_table.blockSignals(True)
        it.setText(col, snd["name"])
        self.sb_table.blockSignals(False)
        self.save_later()
        self._sb_show_selected()

    def _sound_menu(self, pos):
        it = self.sb_table.itemAt(pos)
        if not it:
            return
        sid = it.data(0, Qt.ItemDataRole.UserRole)
        menu = QMenu(self)
        menu.addAction("Play", lambda: self.play_sound(sid))
        menu.addSeparator()
        menu.addAction("Rename", lambda: self.sb_table.rename(it))
        menu.addAction("Set key…", lambda: self._capture_key(sid))
        menu.addAction("Trim…", lambda: self.trim_sound(sid))
        self._fill_move_menu(menu.addMenu("Move to folder"), sid)
        menu.addSeparator()
        menu.addAction("Remove", lambda: self.remove_sound(sid))
        menu.exec(self.sb_table.viewport().mapToGlobal(pos))

    def _read_lengths(self):
        """Read how long new sounds are, in the background. Each length is saved, so it's only read once."""
        todo = [(x["id"], x["path"]) for x in self.cfg["sounds"]
                if not x.get("length") and x["path"] not in self._lengths_tried]
        if not todo:
            return
        self._lengths_tried.update(path for _sid, path in todo)

        def job():
            found = {}
            try:
                import soundfile as sf
            except Exception as e:
                log(f"sound lengths: {e}")
                return
            for sid, path in todo:
                try:
                    found[sid] = round(sf.info(path).duration, 2)
                except Exception as e:
                    log(f"sound length of {os.path.basename(path)}: {e}")
            self.post("sound_lengths", found)
        threading.Thread(target=job, daemon=True).start()

    def _show_lengths(self, found: dict):
        for snd in self.cfg["sounds"]:
            if snd["id"] in found:
                snd["length"] = found[snd["id"]]
        self.save_later()
        self.sb_table.blockSignals(True)
        for i in range(self.sb_table.topLevelItemCount()):
            it = self.sb_table.topLevelItem(i)
            snd = self._sound(it.data(0, Qt.ItemDataRole.UserRole))
            if snd:
                it.setText(SoundList.LENGTH, pretty_length(sound_length(snd)))
        self.sb_table.blockSignals(False)

    # ---- folders
    def _folder_name(self, fid):
        if fid == "*":
            return "All sounds"
        if not fid:
            return "Unsorted"
        return next((f["name"] for f in self.cfg["sb_folders"] if f["id"] == fid), "Unsorted")

    def _sb_folders_rebuild(self):
        lw = self.sb_folders_list
        lw.blockSignals(True)
        lw.clear()
        entries = [("*", "All sounds", None), ("", "Unsorted", None)]
        entries += [(f["id"], f["name"], f.get("color")) for f in self.cfg["sb_folders"]]
        for fid, name, color in entries:
            n = len(self.cfg["sounds"]) if fid == "*" else sum(1 for x in self.cfg["sounds"] if x.get("folder", "") == fid)
            it = QListWidgetItem(name)
            it.setData(Qt.ItemDataRole.UserRole, fid)
            it.setData(FolderDelegate.COUNT, n)
            it.setData(FolderDelegate.COLOR, color)
            it.setToolTip(f"{name}: {n} sound{'s' if n != 1 else ''}"
                          + ("\nDouble-click to rename, right-click for more" if fid not in ("*", "") else ""))
            if fid not in ("*", ""):
                it.setFlags(it.flags() | Qt.ItemFlag.ItemIsEditable)
            lw.addItem(it)
            if fid == self.cfg["sb_current_folder"]:
                lw.setCurrentItem(it)
        lw.blockSignals(False)

    def _folder_item(self, fid):
        lw = self.sb_folders_list
        for i in range(lw.count()):
            if lw.item(i).data(Qt.ItemDataRole.UserRole) == fid:
                return lw.item(i)
        return None

    def _folder_selected(self, cur, _prev=None):
        if cur is None:
            return
        self.cfg["sb_current_folder"] = cur.data(Qt.ItemDataRole.UserRole)
        self.save_later()
        self._sb_rebuild()

    def _folder_renamed(self, it):
        fid = it.data(Qt.ItemDataRole.UserRole)
        folder = next((f for f in self.cfg["sb_folders"] if f["id"] == fid), None)
        if not folder:
            return
        name = it.text().strip()[:40]
        if not name:
            self.sb_folders_list.blockSignals(True)
            it.setText(folder["name"])
            self.sb_folders_list.blockSignals(False)
            return
        folder["name"] = name
        self.save_later()
        self._sb_rebuild()

    def new_folder(self, name=None, edit=False, select=True):
        existing = {f["name"].lower() for f in self.cfg["sb_folders"]}
        base = name or "New folder"
        name, n = base, 1
        while name.lower() in existing:
            n += 1
            name = f"{base} ({n})"
        fid = uuid.uuid4().hex[:10]
        self.cfg["sb_folders"].append({"id": fid, "name": name})
        if select:
            self.cfg["sb_current_folder"] = fid
        self.save_later()
        self._sb_folders_rebuild()
        self._sb_rebuild()
        if edit:
            it = self._folder_item(fid)
            if it:
                self.sb_folders_list.editItem(it)
        return fid

    def delete_folder(self, fid):
        folder = next((f for f in self.cfg["sb_folders"] if f["id"] == fid), None)
        if not folder:
            return
        inside = [x for x in self.cfg["sounds"] if x.get("folder") == fid]
        if inside:
            box = QMessageBox(self)
            box.setWindowTitle("Delete folder")
            box.setText(f"Delete the folder \"{folder['name']}\"?")
            box.setInformativeText(f"It has {len(inside)} sound{'s' if len(inside) != 1 else ''}.")
            move = box.addButton("Move sounds to Unsorted", QMessageBox.ButtonRole.AcceptRole)
            wipe = box.addButton("Delete sounds too", QMessageBox.ButtonRole.DestructiveRole)
            box.addButton(QMessageBox.StandardButton.Cancel)
            box.exec()
            if box.clickedButton() == wipe:
                for snd in inside:
                    self.remove_sound(snd["id"], refresh=False)
            elif box.clickedButton() == move:
                for snd in inside:
                    snd["folder"] = ""
            else:
                return
        self.cfg["sb_folders"].remove(folder)
        if self.cfg["sb_current_folder"] == fid:
            self.cfg["sb_current_folder"] = "*"
        self.save_later()
        self.apply_hotkeys()
        self._sb_folders_rebuild()
        self._sb_rebuild()
        self.set_status(f"Deleted folder {folder['name']}")

    def _folder_menu(self, pos):
        it = self.sb_folders_list.itemAt(pos)
        menu = QMenu(self)
        fid = it.data(Qt.ItemDataRole.UserRole) if it else None
        if it is not None and fid not in ("*", ""):
            menu.addAction("Rename", lambda: self.sb_folders_list.editItem(it))
            self._fill_color_menu(menu.addMenu("Tile colour"), fid)
            menu.addAction("Delete folder…", lambda: self.delete_folder(fid))
            menu.addSeparator()
        menu.addAction("New folder", lambda: self.new_folder(edit=True))
        menu.exec(self.sb_folders_list.viewport().mapToGlobal(pos))

    def _fill_color_menu(self, menu, fid):
        folder = next(f for f in self.cfg["sb_folders"] if f["id"] == fid)
        group = QActionGroup(menu)

        def pick(color):
            folder["color"] = color
            self.save_later()
            self._sb_folders_rebuild()
        for name, color in [("YuriVB logo", None)] + SB_TILE_COLORS:
            pm = QPixmap(16, 16)
            p = QPainter(pm)
            p.fillRect(pm.rect(), tile_fill(QRectF(pm.rect()), color))
            p.end()
            act = menu.addAction(QIcon(pm), name, lambda color=color: pick(color))
            act.setCheckable(True)
            act.setChecked(folder.get("color") == color)
            group.addAction(act)

    def _move_menu(self, sid, button):
        if not self._sound(sid):
            return
        menu = QMenu(self)
        title = menu.addAction("Move to folder")
        title.setEnabled(False)
        self._fill_move_menu(menu, sid)
        menu.exec(button.mapToGlobal(button.rect().bottomLeft()))

    def _fill_move_menu(self, menu, sid):
        snd = self._sound(sid)
        for fid, name in [("", "Unsorted")] + [(f["id"], f["name"]) for f in self.cfg["sb_folders"]]:
            here = snd.get("folder", "") == fid
            act = menu.addAction(("✓  " if here else "     ") + name, lambda fid=fid: self.move_sound(sid, fid))
            act.setEnabled(not here)
        menu.addSeparator()

        def to_new():
            name, ok = QInputDialog.getText(self, "New folder", "Folder name:")
            if ok and name.strip():
                self.move_sound(sid, self.new_folder(name.strip()[:40], select=False))
        menu.addAction("New folder…", to_new)

    def move_sound(self, sid, fid):
        snd = self._sound(sid)
        if snd:
            snd["folder"] = fid
            self.save_later()
            self._sb_folders_rebuild()
            self._sb_rebuild()
            self.set_status(f"Moved {snd['name']} to {self._folder_name(fid)}")

    def _sound(self, sid):
        return next((x for x in self.cfg["sounds"] if x["id"] == sid), None)

    @staticmethod
    def pretty_combo(combo: str) -> str:
        return " + ".join(part.strip().title() for part in combo.split("+")) if combo else ""

    def _sb_rebuild(self):
        cur = self.cfg["sb_current_folder"]
        shown = [x for x in self.cfg["sounds"] if cur == "*" or x.get("folder", "") == cur]
        title = "Soundboard" if cur == "*" else self._folder_name(cur)
        self.sb_title.ensurePolished()
        self.sb_title.setText(self.sb_title.fontMetrics().elidedText(title, Qt.TextElideMode.ElideRight, 230))
        self.sb_title.setToolTip(title)
        self.sb_count.setText(f"{len(shown)} sound{'s' if len(shown) != 1 else ''}")
        self.sb_empty.setText("No sounds yet. Click  Add sounds…  to pick WAV, MP3, OGG or FLAC files."
                              if cur == "*" else "This folder is empty. Click  Add sounds…  to add sounds here, "
                                                 "or right-click a sound in another folder and choose Move to folder.")
        self.sb_empty.setVisible(not shown)
        tw = self.sb_table
        tw.setVisible(bool(shown))
        tw.setColumnHidden(SoundList.FOLDER, cur != "*")
        scroll = tw.verticalScrollBar().value()
        tw.blockSignals(True)
        tw.clear()
        selected = None
        for n, snd in enumerate(shown, 1):
            it = QTreeWidgetItem([str(n), snd["name"], pretty_length(sound_length(snd)),
                                  self.pretty_combo(snd.get("hotkey", "")).replace(" + ", "+"),
                                  self._folder_name(snd.get("folder", ""))])
            it.setData(0, Qt.ItemDataRole.UserRole, snd["id"])
            it.setFlags(it.flags() | Qt.ItemFlag.ItemIsEditable)
            it.setToolTip(SoundList.NAME, f"{snd['name']}\n{snd['path']}")
            tw.addTopLevelItem(it)
            if snd["id"] == self._sb_selected:
                selected = it
        if selected:
            tw.setCurrentItem(selected)
        else:
            self._sb_selected = None
        tw.blockSignals(False)
        tw.verticalScrollBar().setValue(scroll)
        self._sb_show_selected()

    def add_sounds(self):
        files, _ = QFileDialog.getOpenFileNames(self, "Add sounds", "",
                                                "Audio (*.wav *.mp3 *.ogg *.flac);;All files (*.*)")
        if not files:
            return
        folder = os.path.join(APP_DIR, "sounds")
        os.makedirs(folder, exist_ok=True)
        for f in files:
            stem, ext = os.path.splitext(os.path.basename(f))
            target, n = os.path.join(folder, stem + ext), 1
            while os.path.exists(target):
                n += 1
                target = os.path.join(folder, f"{stem} ({n}){ext}")
            try:   # keep a copy so the sound still works if the original is moved or deleted
                shutil.copy2(f, target)
            except OSError:
                target = f
            into = self.cfg["sb_current_folder"] if self.cfg["sb_current_folder"] != "*" else ""
            self.cfg["sounds"].append({"id": uuid.uuid4().hex[:10], "name": stem[:40], "path": target,
                                       "hotkey": "", "volume": 100, "folder": into})
        self.save_later()
        self._sb_folders_rebuild()
        self._sb_rebuild()
        self.sb_table.scrollToBottom()
        self._read_lengths()
        self.set_status(f"Added {len(files)} sound{'s' if len(files) != 1 else ''}")

    def remove_sound(self, sid, refresh=True):
        snd = self._sound(sid)
        if not snd:
            return
        self.worker.player.cancel_sound(sid)
        self.sound_cache.pop(sid, None)
        self.cfg["sounds"].remove(snd)
        if os.path.dirname(os.path.abspath(snd["path"])) == os.path.abspath(os.path.join(APP_DIR, "sounds")):
            try:
                os.remove(snd["path"])
            except OSError:
                pass
        self.save_later()
        if not refresh:
            return
        if snd.get("hotkey"):
            self.apply_hotkeys()
        self._sb_folders_rebuild()
        self._sb_rebuild()
        self.set_status(f"Removed {snd['name']}")

    def play_sound(self, sid):
        snd = self._sound(sid)
        if not snd:
            return
        now = time.monotonic()
        if now - self._sound_pressed.get(sid, 0) < 0.1:   # one press reported twice
            return
        self._sound_pressed[sid] = now
        player = self.worker.player
        if self.cfg["sb_press_again_stops"] and player.is_playing(sid):
            player.cancel_sound(sid)
            return
        outs = self.sound_outputs()
        volume = snd.get("volume", 100) / 100 * self.cfg["sb_volume"] / 100
        balance, solo = self.cfg["sb_balance"], self.cfg["sb_one_at_a_time"]
        if solo:
            self._sound_turn += 1
        turn = self._sound_turn

        def job():
            try:
                if np is None or sd is None:
                    raise RuntimeError("audio libraries missing")
                audio = self._sound_audio(snd, balance)
                if turn != self._sound_turn:   # stopped, or another sound took over, while this one was loading
                    return
                player.play_sound(sid, audio, 48000, outs, volume, solo)
                self.post("status", f"♪  {snd['name']}")
            except Exception as e:
                log(traceback.format_exc())
                self.post("status", f"Error playing {snd['name']}: {e}")
        threading.Thread(target=job, daemon=True).start()

    def stop_sounds(self):
        """Stop every sound, but not speech."""
        self._sound_turn += 1
        self.worker.player.stop_sounds()
        self.set_status("Sounds stopped")

    def _show_sb_stop_key(self):
        combo = self.pretty_combo(self.cfg["sb_stop_hotkey"]).replace(" + ", "+")
        self.sb_stop.setText(f"Stop all ({combo})" if combo and len(combo) <= 12 else "Stop all")
        self.sb_stop.setToolTip("Stop every sound that's playing" + (f"  ({combo})" if combo else "")
                                + "\nSet its key under Options")
        self.sb_stop_action.setText(f"Change the key that stops all sounds ({combo})…" if combo
                                    else "Set a key that stops all sounds…")
        line = getattr(self, "sb_stop_line", None)
        if line is not None and line.text() != self.cfg["sb_stop_hotkey"]:
            line.setText(self.cfg["sb_stop_hotkey"])

    def sound_outputs(self) -> list:
        outs = [self.cfg["output_device"]]
        mon = self.cfg["monitor_device"]
        if self.cfg["sb_monitor"] and mon and mon != self.cfg["output_device"]:
            outs.append(mon)
        return outs

    def _sound_audio(self, snd, balance: bool):
        """A sound, trimmed and balanced, ready to play (48 kHz stereo). Cached until its settings change.
        Its measured loudness is saved in the settings, so it's only measured once."""
        start, end = snd.get("trim_start", 0), snd.get("trim_end", 0)
        key = (snd["path"], start, end, balance)
        hit = self.sound_cache.get(snd["id"])
        if hit and hit[0] == key:
            return hit[1]
        data, sr = load_audio_file(snd["path"])
        lufs = _MEASURE
        if balance:
            known = snd.get("lufs")
            if isinstance(known, list) and len(known) == 3 and known[:2] == [start, end]:
                lufs = known[2]
            else:
                a, b = trim_range(len(data), sr, start, end)
                lufs = loudness_lufs(data[a:b], sr)
                self.post("sound_lufs", snd["id"], [start, end, None if lufs is None else round(lufs, 2)])
        audio, gain = prepare_sound(data, sr, start, end, balance, lufs)
        if balance:
            log(f"sound '{snd['name']}': balanced by {gain:+.1f} dB")
        self.sound_cache[snd["id"]] = (key, audio)
        return audio

    def trim_sound(self, sid):
        snd = self._sound(sid)
        if not snd:
            return
        if np is None:
            self.set_status("Trimming needs the audio libraries")
            return
        QApplication.setOverrideCursor(Qt.CursorShape.WaitCursor)
        try:
            data, sr = load_audio_file(snd["path"])
        except Exception as e:
            log(traceback.format_exc())
            self.set_status(f"Couldn't open {snd['name']}: {e}")
            return
        finally:
            QApplication.restoreOverrideCursor()
        if not len(data):
            self.set_status(f"{snd['name']} has no sound in it")
            return
        dlg = TrimDialog(self, snd, data, sr)
        if dlg.exec() != QDialog.DialogCode.Accepted:
            return
        start, end = dlg.result_range()
        if (start, end) == (snd.get("trim_start", 0), snd.get("trim_end", 0)):
            return
        snd["trim_start"], snd["trim_end"] = start, end
        snd.pop("lufs", None)
        self.sound_cache.pop(sid, None)
        self.save_later()
        self._sb_rebuild()
        self.set_status(f"Trimmed {snd['name']}" if start or end else f"{snd['name']} plays in full again")

    STOP_KEY = "sb_stop"   # stands in for a sound's id while choosing the key that stops all sounds

    def _capture_stop_key(self):
        self._capture_key(self.STOP_KEY)
        if self._capturing == self.STOP_KEY:
            self.set_status("Press the key that should stop all sounds… (Esc cancels, Backspace removes it)")

    def _capture_key(self, sid):
        if sid != self.STOP_KEY and not self._sound(sid):
            return
        if keyboard is None:
            self.set_status("Key binding unavailable (keyboard module missing)")
            return
        if self._capturing:
            return
        self._capturing = sid
        for i in range(self.sb_table.topLevelItemCount()):
            it = self.sb_table.topLevelItem(i)
            if it.data(0, Qt.ItemDataRole.UserRole) == sid:
                self.sb_table.setCurrentItem(it)
                it.setText(SoundList.HOTKEY, "Press keys…")
        self._sb_show_selected()
        self.hotkeys.clear()   # so existing hotkeys don't fire while choosing

        def wait():
            try:
                combo = keyboard.read_hotkey(suppress=False)
            except Exception as e:
                log(f"read_hotkey: {e}")
                combo = None
            self.post("key_captured", sid, combo)
        threading.Thread(target=wait, daemon=True).start()

    def _on_key_captured(self, sid, combo):
        self._capturing = None
        snd = self._sound(sid)
        for_stop = sid == self.STOP_KEY
        what = "Stop all sounds" if for_stop else snd["name"] if snd else ""
        combo = (combo or "").strip().lower()
        if what and combo in ("", "esc", "escape"):
            self.set_status("Key not changed")
        elif what:
            taken = {self.cfg["popout_hotkey"].lower(): "the pop-out", self.cfg["stop_hotkey"].lower(): "Stop",
                     self.cfg["stt_toggle_hotkey"].lower(): "voice input on / off"}
            taken.update({x["hotkey"]: x["name"] for x in self.cfg["sounds"] if x.get("hotkey") and x is not snd})
            if not for_stop:
                taken[self.cfg["sb_stop_hotkey"].lower()] = "Stop all sounds"
            if combo in ("backspace", "delete"):
                combo = ""
                self.set_status(f"Key removed from {what}")
            elif combo in taken:
                self.set_status(f"{self.pretty_combo(combo)} is already used by {taken[combo]}")
                combo = None
            else:
                self.set_status(f"{what} → {self.pretty_combo(combo)}")
            if combo is not None:
                if for_stop:
                    self.cfg["sb_stop_hotkey"] = combo
                else:
                    snd["hotkey"] = combo
                self.save_later()
        err = self._register_hotkeys()
        if err:
            self.set_status(err)
        self._sb_rebuild()

    def _page_voice(self):
        page, body, v = self._page("Voice")
        g = Card("Game mode voice", "Windows voices. Fast and light. Natural voices appear here too once "
                                    "the Natural Voice add-on is installed (see below).")
        vc = QComboBox()
        vc.setEditable(True)                                   # type to search
        vc.setInsertPolicy(QComboBox.InsertPolicy.NoInsert)
        vc.completer().setFilterMode(Qt.MatchFlag.MatchContains)
        vc.completer().setCompletionMode(vc.completer().CompletionMode.PopupCompletion)
        vc.lineEdit().setPlaceholderText("Type to search voices…")

        def load_voices():
            voices = sorted(SapiEngine.list_voices(), key=voice_sort_key)
            vc.blockSignals(True)
            vc.clear()
            vc.addItems(voices)
            if self.cfg["sapi_voice"] in voices:
                vc.setCurrentText(self.cfg["sapi_voice"])
            elif voices:
                vc.setCurrentIndex(0)
                self.cfg["sapi_voice"] = voices[0]
            vc.blockSignals(False)
            natural = sum(1 for x in voices if "natural" in x.lower())
            voice_info.setText(f"{len(voices)} voices found" + (f", {natural} natural." if natural else
                               ". No natural voices yet."))

        def voice_picked(i):
            if i >= 0:
                self.cfg["sapi_voice"] = vc.itemText(i)
                self.save_later()
        vc.currentIndexChanged.connect(voice_picked)
        voice_row = QWidget()
        vr = QHBoxLayout(voice_row)
        vr.setContentsMargins(0, 0, 0, 0)
        refresh_v = QPushButton("Refresh")
        refresh_v.setToolTip("Reload the voice list, e.g. after installing new voices")
        refresh_v.clicked.connect(lambda: (load_voices(), self.set_status("Voice list refreshed")))
        vr.addWidget(vc, 1)
        vr.addWidget(refresh_v)
        voice_info = QLabel()
        voice_info.setObjectName("muted")
        g.row("Voice", voice_row)
        g.row("", voice_info)
        load_voices()
        g.row("Speed", self._slider("sapi_rate", -10, 10))
        test = QPushButton("Test voice")
        test.clicked.connect(lambda: self.worker.say("This is your game mode voice.", "game"))
        g.row("", test)
        v.addWidget(g)

        st = Card("Voice input (speech to text)",
                  "Speak or whisper into your microphone and YuriVB says it with your chosen voice. "
                  "Switch it on with the MIC button in the top bar. When it's off, nothing is loaded or listening.")
        model = QComboBox()
        for name, label, size in STT_MODELS:
            model.addItem(f"{label}  ({size})", name)
        model.setCurrentIndex(max(model.findData(self.cfg["stt_model"]), 0))

        def model_changed(i):
            self.cfg["stt_model"] = model.itemData(i)
            self.save_later()
            self._restart_stt()
        model.currentIndexChanged.connect(model_changed)
        st.row("Model", model, "Downloaded the first time you use it. Large v3 Turbo handles whispers best.")

        dev = QComboBox()
        for label, val in (("Automatic (graphics card if available)", "auto"), ("Graphics card (NVIDIA)", "gpu"),
                           ("Processor", "cpu")):
            dev.addItem(label, val)
        dev.setCurrentIndex(max(dev.findData(self.cfg["stt_device"]), 0))

        def dev_changed(i):
            self.cfg["stt_device"] = dev.itemData(i)
            self.save_later()
            self._restart_stt()
        dev.currentIndexChanged.connect(dev_changed)
        st.row("Run on", dev, "If VR stutters while recognising, try Processor with the Small model.")

        pack = QWidget()
        pl = QVBoxLayout(pack)
        pl.setContentsMargins(0, 0, 0, 0)
        pl.setSpacing(6)
        self.pack_info = QLabel()
        self.pack_info.setObjectName("muted")
        self.pack_info.setWordWrap(True)
        self.pack_bar = QProgressBar()
        self.pack_bar.setRange(0, 100)
        self.pack_bar.setTextVisible(False)
        self.pack_bar.setFixedHeight(6)
        self.pack_bar.setVisible(False)
        self.pack_btn = QPushButton()
        self.pack_btn.clicked.connect(self._download_speech_pack)
        pl.addWidget(self.pack_info)
        pl.addWidget(self.pack_bar)
        prow = QHBoxLayout()
        prow.addWidget(self.pack_btn)
        prow.addStretch(1)
        pl.addLayout(prow)
        self._update_pack_info()
        st.row("Speech pack", pack)

        keyrow = QWidget()
        kh = QHBoxLayout(keyrow)
        kh.setContentsMargins(0, 0, 0, 0)
        self.ptt_btn = QPushButton(self.pretty_combo(self.cfg["stt_ptt_key"]) or "Set key")
        self.ptt_btn.setObjectName("keybtn")
        self.ptt_btn.setProperty("bound", True)
        self.ptt_btn.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.ptt_btn.setToolTip("Click, then press the key to use for push-to-talk")
        self.ptt_btn.clicked.connect(self._capture_ptt)
        style = QComboBox()
        style.addItem("Hold to talk", "hold")
        style.addItem("Press to start, press to stop", "toggle")
        style.setCurrentIndex(max(style.findData(self.cfg["stt_ptt_style"]), 0))

        def style_changed(i):
            self.cfg["stt_ptt_style"] = style.itemData(i)
            self.save_later()
            self._show_stt_state(self.stt_state, "")
        style.currentIndexChanged.connect(style_changed)
        kh.addWidget(self.ptt_btn)
        kh.addWidget(style, 1)
        st.row("Push-to-talk", keyrow, "A single key, e.g. F8, Num 0 or Right Ctrl. The style also applies to "
                                       "the on-screen talk button and the SteamVR controller button.")

        vrrow = QWidget()
        vl = QVBoxLayout(vrrow)
        vl.setContentsMargins(0, 0, 0, 0)
        vl.setSpacing(6)
        vl.addWidget(self._check("stt_vr_ptt", "Use a VR controller button for push-to-talk (SteamVR)",
                                 after=self._apply_vr))
        vrh = QHBoxLayout()
        self.vr_info = QLabel()
        self.vr_info.setObjectName("muted")
        self.vr_info.setWordWrap(True)
        self.vr_bind_btn = QPushButton("Choose button…")
        self.vr_bind_btn.setToolTip("Opens SteamVR's controller binding screen for YuriVB")
        self.vr_bind_btn.clicked.connect(lambda: (self.vr.open_bindings(),
                                                  self.set_status("Opening SteamVR controller bindings…")))
        vrh.addWidget(self.vr_info, 1)
        vrh.addWidget(self.vr_bind_btn)
        vl.addLayout(vrh)
        st.row("VR controller", vrrow, "Works with Index, Quest / Rift, Vive, WMR and other SteamVR controllers. "
                                       "The default is clicking the left thumbstick (left trackpad on Vive wands). "
                                       "To change it: Choose button, or SteamVR > Settings > Controllers > "
                                       "Manage Controller Bindings > YuriVB. Needs SteamVR running; the keyboard key "
                                       "keeps working too.")
        self._show_vr_state(self.vr.state)
        st.row("VR captions", self._check("stt_vr_captions", "Show what I say at the bottom of my VR view (SteamVR)",
                                          after=self._apply_vr),
               "The same text as the pop-out, floating just below your eye line and following your head. Needs "
               "'Show what I say in the pop-out' on and SteamVR running.")

        self.auto_check = QCheckBox("Auto listen: start when I talk, stop when I pause")
        self.auto_check.setChecked(bool(self.cfg["stt_auto"]))
        self.auto_check.toggled.connect(self.set_auto)
        st.row("Auto listen", self.auto_check, "No key needed. The push-to-talk key and button still work too.")

        sens = QWidget()
        sl = QVBoxLayout(sens)
        sl.setContentsMargins(0, 0, 0, 0)
        sl.setSpacing(6)
        srow = QHBoxLayout()
        self.vad_slider = QSlider(Qt.Orientation.Horizontal)
        self.vad_slider.setRange(-75, -20)
        self.vad_slider.setValue(int(self.cfg["stt_vad_db"]))
        vad_lab = QLabel(f"{self.vad_slider.value()} dB")
        vad_lab.setMinimumWidth(56)
        vad_lab.setAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)

        def vad_changed(v):
            vad_lab.setText(f"{v} dB")
            self.cfg["stt_vad_db"] = v
            self._apply_auto_settings()
            self.save_later()
        self.vad_slider.valueChanged.connect(vad_changed)
        srow.addWidget(self.vad_slider, 1)
        srow.addWidget(vad_lab)
        sl.addLayout(srow)
        mrow = QHBoxLayout()
        self.vad_meter = QProgressBar()
        self.vad_meter.setRange(-80, 0)
        self.vad_meter.setValue(-80)
        self.vad_meter.setTextVisible(False)
        self.vad_meter.setFixedHeight(6)
        self.vad_level = QLabel("mic off")
        self.vad_level.setObjectName("muted")
        self.vad_level.setMinimumWidth(110)
        self.vad_cal_btn = QPushButton("Set from room noise")
        self.vad_cal_btn.setToolTip("Stay quiet for 2 seconds; the threshold is set just above your room's noise")
        self.vad_cal_btn.clicked.connect(self._calibrate_vad)
        mrow.addWidget(self.vad_meter, 1)
        mrow.addWidget(self.vad_level)
        mrow.addWidget(self.vad_cal_btn)
        sl.addLayout(mrow)
        st.row("Sensitivity", sens, "Auto listening starts when the mic level goes above this. Lower (further "
                                    "left) picks up quieter whispers; raise it if it starts on its own from "
                                    "background noise. Whisper and watch the meter to check.")
        self._vad_timer = QTimer(self, interval=80, timeout=self._update_vad_meter)
        self._vad_timer.start()

        st.row("Stop after quiet", self._slider("stt_vad_silence_ms", 300, 3000, " ms",
                                                after=self._apply_auto_settings),
               "How long a pause ends what you're saying. 1000 ms = 1 second.")
        echo = QWidget()
        el = QVBoxLayout(echo)
        el.setContentsMargins(0, 0, 0, 0)
        el.setSpacing(6)
        el.addWidget(self._check("stt_echo_filter", "Filter out game and headset sound, so voice input only hears me",
                                 after=self._echo_changed))
        erow = QHBoxLayout()
        erow.addWidget(QLabel("Sound to filter out:"))
        erow.addWidget(self._device_combo("stt_echo_device", "output", "Default output (follows SteamVR)",
                                          after=self._echo_changed, reset_player=False), 1)
        el.addLayout(erow)
        self.echo_info = QLabel()
        self.echo_info.setObjectName("muted")
        self.echo_info.setWordWrap(True)
        el.addWidget(self.echo_info)
        st.row("Headset sound filter", echo, "Stops the mic picking up what you hear: game sound, other people's "
                                             "voices and YuriVB itself leaking from your headset or speakers. It "
                                             "listens to that output and takes the same sound out of the mic, like "
                                             "Discord's echo cancellation. Pick your headset if it isn't the Windows "
                                             "default output.")
        self._show_echo_state()
        st.row(None, self._check("stt_auto_pause_speaking", "Don't auto listen while YuriVB is speaking "
                                                            "(stops it hearing itself through speakers)"))
        st.row("On / off hotkey", self._line("stt_toggle_hotkey", placeholder="optional, e.g. ctrl+alt+m"),
               "Switches voice input on or off from anywhere. Click Apply hotkeys in Settings after changing it.")
        st.row("Words to know", self._line("stt_words", placeholder="e.g. Yuri, VRChat, Beat Saber"),
               "Names and game words that should be spelled correctly, separated by commas.")
        st.row(None, self._check("stt_popout_text", "Show what I say in the pop-out (it appears without taking "
                                                    "focus from your game)", after=self._apply_vr))
        st.row(None, self._check("stt_live_text", "Update that text live while I'm still talking (uses more of the "
                                                  "graphics card or processor; turn off if VR stutters)"))
        st.row(None, self._check("stt_show_first", "Show the text in the pop-out first, and speak it when I press "
                                                   "Shift+Enter (lets you fix mistakes)"))
        st.row(None, self._check("stt_cues", "Play a soft blip in my ears when listening starts and stops"))
        st.row(None, self._check("stt_on_startup", "Turn voice input on when YuriVB starts"))
        tip = QLabel("A headset mic close to your mouth works far better for whispers than a desk mic. The "
                     "microphone is the one chosen in Audio. Keep Mic passthrough off while using voice input.")
        tip.setObjectName("muted")
        tip.setWordWrap(True)
        st.row(None, tip)
        v.addWidget(st)

        nv = Card("Natural Windows voices",
                  "Windows' Natural voices (like Jenny, Aria, Guy, Sonia and Ryan) sound far more human, but "
                  "Microsoft only lets Narrator use them. The free, open-source NaturalVoiceSAPIAdapter add-on "
                  "makes them show up in the list above.")
        steps = QLabel(
            "1.  Click the button below and download the latest release zip.\n"
            "2.  Unzip it and run its installer (the readme explains each option). Make sure the 64-bit engine "
            "is installed, then choose which voices to add:\n"
            "      •  Edge online voices: hundreds of voices with no extra download, but they need internet.\n"
            "      •  Local Narrator voices: work offline. Download them from the links in the add-on's readme.\n"
            "3.  Come back here and click Refresh. Natural voices are listed first.")
        steps.setWordWrap(True)
        nv.row(None, steps)
        warn = QLabel("This is an unofficial workaround, so a Windows update could break it at any time. "
                      "Online voices also need internet. For the fastest response in games, a local or "
                      "classic voice is best.")
        warn.setObjectName("muted")
        warn.setWordWrap(True)
        nv.row(None, warn)
        get = QPushButton("Get the Natural Voice add-on")
        get.setObjectName("accent")
        get.clicked.connect(lambda: QDesktopServices.openUrl(
            QUrl("https://github.com/gexgd0419/NaturalVoiceSAPIAdapter/releases")))
        nv.row("", get)
        v.addWidget(nv)

        a = Card("Idle mode AI voice", "Your custom-styled voice. Pick a service and fill in its details.")
        eng = QComboBox()
        eng.addItems(AI_ENGINES)
        eng.setCurrentText(self.cfg["ai_engine"])
        a.row("Engine", eng)
        stack = QStackedWidget()

        el = Card()
        el.setStyleSheet("#card { border: none; background: transparent; }")
        el.v.setContentsMargins(0, 0, 0, 0)
        el.row("API key", self._line("eleven_api_key", True))
        el.row("Voice ID", self._line("eleven_voice_id"),
               "Design a voice in your style with ElevenLabs Voice Design (or pick one from the Voice "
               "Library), then paste its Voice ID here.")
        el.row("Model", self._line("eleven_model"))

        oa = Card()
        oa.setStyleSheet("#card { border: none; background: transparent; }")
        oa.v.setContentsMargins(0, 0, 0, 0)
        oa.row("API key", self._line("openai_api_key", True))
        ov = QComboBox()
        ov.setEditable(True)
        ov.addItems(OPENAI_VOICES)
        ov.setCurrentText(self.cfg["openai_voice"])
        ov.currentTextChanged.connect(lambda s: (self.cfg.__setitem__("openai_voice", s), self.save_later()))
        oa.row("Base voice", ov)
        oa.row("Model", self._line("openai_model"))
        style = QPlainTextEdit(self.cfg["openai_style"])
        style.setFixedHeight(80)
        style.textChanged.connect(lambda: (self.cfg.__setitem__("openai_style", style.toPlainText().strip()),
                                           self.save_later()))
        oa.row("Style", style, "Describe the voice: accent, mood, pace, character. Works with gpt-4o-mini-tts.")

        pp = Card()
        pp.setStyleSheet("#card { border: none; background: transparent; }")
        pp.v.setContentsMargins(0, 0, 0, 0)
        pick = QWidget()
        ph = QHBoxLayout(pick)
        ph.setContentsMargins(0, 0, 0, 0)
        path = self._line("piper_model", placeholder="…\\en_GB-alan-medium.onnx")
        browse = QPushButton("Browse…")
        browse.clicked.connect(lambda: path.setText(
            QFileDialog.getOpenFileName(self, "Piper voice model", "", "Piper model (*.onnx)")[0] or path.text()))
        ph.addWidget(path, 1)
        ph.addWidget(browse)
        pp.row("Model file", pick, "Free and offline. Download a voice (.onnx + matching .onnx.json) from "
                                   "the Piper voices list and keep both files in the same folder.")

        kk = Card()
        kk.setStyleSheet("#card { border: none; background: transparent; }")
        kk.v.setContentsMargins(0, 0, 0, 0)
        kpick = QWidget()
        kh = QHBoxLayout(kpick)
        kh.setContentsMargins(0, 0, 0, 0)
        kpath = self._line("kokoro_model", placeholder="…\\kokoro-v1.0.onnx")
        kbrowse = QPushButton("Browse…")
        kbrowse.clicked.connect(lambda: kpath.setText(
            QFileDialog.getOpenFileName(self, "Kokoro voice model", "", "Kokoro model (*.onnx)")[0] or kpath.text()))
        kh.addWidget(kpath, 1)
        kh.addWidget(kbrowse)
        kk.row("Model file", kpick, "Free and offline, and more natural than Piper. Unzip the YuriVB Kokoro "
                                    "voice pack and pick kokoro-v1.0.onnx (keep voices-v1.0.bin next to it).")
        kv = QComboBox()
        for vid, label in KOKORO_VOICES:
            kv.addItem(label, vid)
        ki = kv.findData(self.cfg["kokoro_voice"])
        if ki < 0:
            kv.addItem(self.cfg["kokoro_voice"], self.cfg["kokoro_voice"])
            ki = kv.count() - 1
        kv.setCurrentIndex(ki)
        kv.currentIndexChanged.connect(lambda i: (self.cfg.__setitem__("kokoro_voice", kv.itemData(i)),
                                                  self.save_later()))
        kk.row("Voice", kv)
        ks = QSlider(Qt.Orientation.Horizontal)
        ks.setRange(70, 140)
        ks.setValue(int(round(float(self.cfg["kokoro_speed"]) * 100)))
        ks.valueChanged.connect(lambda n: (self.cfg.__setitem__("kokoro_speed", n / 100), self.save_later()))
        kk.row("Speed", ks, "Slide right for a faster, bouncier voice.")

        for w in (el, oa, pp, kk):
            stack.addWidget(w)
        stack.setCurrentIndex(max(AI_ENGINES.index(self.cfg["ai_engine"]) if self.cfg["ai_engine"] in AI_ENGINES else 0, 0))

        def engine_changed(name):
            self.cfg["ai_engine"] = name
            self.save_later()
            stack.setCurrentIndex(AI_ENGINES.index(name))
        eng.currentTextChanged.connect(engine_changed)
        a.row(None, stack)
        test2 = QPushButton("Test AI voice")
        test2.clicked.connect(lambda: self.worker.say("This is your idle mode A I voice.", "idle"))
        a.row("", test2)
        v.addWidget(a)
        v.addStretch(1)
        return page

    def _page_audio(self):
        page, body, v = self._page("Audio")
        o = Card("Output", "Where the voice goes.")
        o.row("Speak into", self._device_combo("output_device", "output", "System default", self._apply_passthrough),
              "To send the voice to Discord or game chat, pick 'CABLE Input (VB-Audio Virtual Cable)' and "
              "choose 'CABLE Output' as your microphone in that app.")
        o.row("Also play on", self._device_combo("monitor_device", "output", "Off"),
              "So you can hear it yourself, e.g. your headphones.")
        o.row("Volume", self._slider("tts_volume", 0, 150, "%"))
        v.addWidget(o)

        i = Card("Input", "Your microphone.")
        i.row("Microphone", self._device_combo("input_device", "input", "System default", self._input_changed))
        i.row(None, self._check("mic_passthrough", "Mic passthrough: mix my microphone into the output device",
                                self._apply_passthrough))
        hint = QLabel("Use this when the output is a virtual cable, so friends hear both your real voice and the "
                      "TTS through one mic. Leave it off if the output is your speakers.")
        hint.setObjectName("muted")
        hint.setWordWrap(True)
        i.row(None, hint)
        v.addWidget(i)

        refresh = QPushButton("Refresh devices")
        refresh.clicked.connect(self._refresh_devices)
        row = QHBoxLayout()
        row.addStretch(1)
        row.addWidget(refresh)
        v.addLayout(row)
        v.addStretch(1)
        return page

    def _refresh_devices(self):
        for r in self.device_refreshers:
            r()
        self.worker.player.reset_requested = True
        self.set_status("Audio devices refreshed")

    def _page_settings(self):
        page, body, v = self._page("Settings")

        ap = Card("Appearance")
        theme = self.theme_combo = QComboBox()
        self._fill_theme_combo()

        def theme_changed(i):
            if i < 0:
                return
            self.cfg["theme"] = theme.itemData(i)
            self.save_later()
            self.apply_theme()
            self._sync_accent_controls()
        theme.currentIndexChanged.connect(theme_changed)
        ap.row("Theme", theme)

        acc_win = QRadioButton("Match my Windows accent colour")
        acc_custom = QRadioButton("Custom highlight colour")
        grp = QButtonGroup(ap)
        grp.addButton(acc_win)
        grp.addButton(acc_custom)
        (acc_win if self.cfg["accent_mode"] == "windows" else acc_custom).setChecked(True)
        ap.row("Highlight", acc_win)
        ap.row("", acc_custom)

        hexrow = QWidget()
        hh = QHBoxLayout(hexrow)
        hh.setContentsMargins(0, 0, 0, 0)
        hh.setSpacing(8)
        self.swatch = QPushButton()
        self.swatch.setFixedSize(32, 32)
        self.swatch.setToolTip("Pick a colour")
        self.swatch.setCursor(Qt.CursorShape.PointingHandCursor)
        hex_edit = QLineEdit(self.cfg["accent_hex"])
        hex_edit.setMaxLength(7)
        hex_edit.setFixedWidth(110)
        hex_edit.setPlaceholderText("#7c5cff")
        hex_edit.setValidator(QRegularExpressionValidator(QRegularExpression(r"#?[0-9A-Fa-f]{0,6}")))
        hh.addWidget(self.swatch)
        hh.addWidget(hex_edit)
        hh.addSpacing(8)
        for c in PRESET_ACCENTS:
            b = QPushButton()
            b.setFixedSize(22, 22)
            b.setToolTip(c)
            b.setCursor(Qt.CursorShape.PointingHandCursor)
            b.setStyleSheet(f"QPushButton {{ background: {c}; border: none; border-radius: 11px; }}"
                            f"QPushButton:hover {{ border: 2px solid #ffffff; }}")
            b.clicked.connect(lambda _=False, c=c: hex_edit.setText(c))
            hh.addWidget(b)
        hh.addStretch(1)
        ap.row("", hexrow, "Type any HEX code (e.g. #ff4f9a), click the square to pick one, or use a preset.")

        def use_custom(hex_value):
            self.cfg["accent_mode"] = "custom"
            self.cfg["accent_hex"] = hex_value
            acc_custom.blockSignals(True)
            acc_custom.setChecked(True)
            acc_custom.blockSignals(False)
            self.save_later()
            self.apply_theme()

        def hex_changed(s):
            val = norm_hex(s)
            hex_edit.setStyleSheet("" if val or len(s.lstrip("#")) < 6 else "border-bottom: 2px solid #e74856;")
            if val:
                use_custom(val)
        hex_edit.textChanged.connect(hex_changed)

        def pick():
            c = QColorDialog.getColor(QColor(self.theme["accent"]), self, "Highlight colour")
            if c.isValid():
                hex_edit.setText(c.name())
        self.swatch.clicked.connect(pick)

        def mode_changed():
            if acc_win.isChecked():
                self.cfg["accent_mode"] = "windows"
            else:
                self.cfg["accent_mode"] = "custom"
                self.cfg["accent_hex"] = norm_hex(hex_edit.text()) or self.cfg["accent_hex"]
            self.save_later()
            self.apply_theme()
        acc_win.toggled.connect(lambda _: mode_changed())
        self._accent_widgets = [acc_win, acc_custom, hexrow]
        self.aurora_note = QLabel("This theme uses its own colours. Switch to Match Windows, Dark or Light to "
                                  "choose a highlight colour.")
        self.aurora_note.setObjectName("muted")
        ap.row("", self.aurora_note)

        unlock = QWidget()
        uh = QHBoxLayout(unlock)
        uh.setContentsMargins(0, 0, 0, 0)
        code = QLineEdit()
        code.setPlaceholderText("Have a code? Enter it here")
        code.setMaxLength(32)
        go = QPushButton("Unlock")
        go.setObjectName("accent")

        def try_code():
            tid = check_unlock_code(code.text())
            if not tid:
                code.setStyleSheet("border-bottom: 2px solid #e74856;")
                self.set_status("That code didn't work - check it and try again")
                return
            code.setStyleSheet("")
            code.clear()
            if tid not in self.cfg["unlocked_themes"]:
                self.cfg["unlocked_themes"].append(tid)
            self.cfg["theme"] = tid
            self.save_later()
            self._fill_theme_combo()
            self.apply_theme()
            self._sync_accent_controls()
            self._fill_secret_list()
            self.set_status(f"✦ Unlocked the {THEMES[tid]['name']} theme!")
        go.clicked.connect(try_code)
        code.returnPressed.connect(try_code)
        code.textChanged.connect(lambda _: code.setStyleSheet(""))
        uh.addWidget(code, 1)
        uh.addWidget(go)
        ap.row("Secret themes", unlock)
        self.secret_list = QLabel()
        self.secret_list.setObjectName("muted")
        self.secret_list.setWordWrap(True)
        self.secret_list.setTextFormat(Qt.TextFormat.RichText)
        ap.row("", self.secret_list)
        self._fill_secret_list()
        self._sync_accent_controls()
        v.addWidget(ap)

        po = Card("Pop-out", "The box that appears over your game with Ctrl+Enter.")
        po.row("Background opacity", self._slider("popout_opacity", 10, 100, "%",
                                                  lambda: self.popout.apply_theme(self.theme)),
               "Lower = more see-through, so you can see the game behind it. The text stays solid.")
        preview = QPushButton("Preview pop-out")
        preview.clicked.connect(lambda: self.post("toggle_popout"))
        po.row("", preview)
        po.row(None, self._check("close_after_speak", "Hide the pop-out after speaking (and return to the game)"))
        v.addWidget(po)

        gm = Card("Game mode")
        gm.row("Window opacity", self._slider("game_opacity", 30, 100, "%",
                                              self._apply_opacity),
               "Makes this main window see-through while you're in game mode.")
        gm.row(None, self._check("minimize_in_game_mode", "Minimise this window when switching to game mode"))
        v.addWidget(gm)

        hk = Card("Hotkeys", "These work everywhere, even while a game has focus. Format: ctrl+enter, alt+t, f8…")
        hk.row("Show / hide pop-out", self._line("popout_hotkey"))
        hk.row("Stop speaking", self._line("stop_hotkey"))
        self.sb_stop_line = self._line("sb_stop_hotkey", placeholder="optional, e.g. f10")
        hk.row("Stop all sounds", self.sb_stop_line, "Stops the soundboard but not speech. Stop speaking stops both.")
        apply = QPushButton("Apply hotkeys")
        apply.setObjectName("accent")
        apply.clicked.connect(self.apply_hotkeys)
        hk.row("", apply, "In text boxes, Shift+Enter speaks. In the pop-out, Esc hides it and you can drag it "
                          "by its edge. The pop-out shows over borderless / windowed full-screen games.")
        v.addWidget(hk)

        up = Card("Updates", f"You have {APP_NAME} {APP_VERSION}. New versions come from YuriVB's GitHub page.")
        uw = QWidget()
        ul = QVBoxLayout(uw)
        ul.setContentsMargins(0, 0, 0, 0)
        ul.setSpacing(6)
        self.upd_info = QLabel("Not checked yet.")
        self.upd_info.setObjectName("muted")
        self.upd_info.setWordWrap(True)
        self.upd_bar = QProgressBar()
        self.upd_bar.setRange(0, 100)
        self.upd_bar.setTextVisible(False)
        self.upd_bar.setFixedHeight(6)
        self.upd_bar.setVisible(False)
        urow = QHBoxLayout()
        self.upd_check_btn = QPushButton("Check for updates")
        self.upd_check_btn.clicked.connect(lambda: self.check_updates(manual=True))
        self.upd_now_btn = QPushButton()
        self.upd_now_btn.setObjectName("accent")
        self.upd_now_btn.clicked.connect(self.start_update)
        self.upd_notes_btn = QPushButton("What's new?")
        self.upd_notes_btn.clicked.connect(self.show_update_dialog)
        my_notes = QPushButton("Patch notes")
        my_notes.setToolTip("Everything that was added and fixed in each version")
        my_notes.clicked.connect(lambda: self.show_patch_notes(f"{APP_NAME} patch notes",
                                                               re.sub(r"^# .*\n", "", local_changelog(), count=1)))
        for b in (self.upd_check_btn, self.upd_now_btn, self.upd_notes_btn):
            urow.addWidget(b)
        urow.addStretch(1)
        urow.addWidget(my_notes)
        ul.addWidget(self.upd_info)
        ul.addWidget(self.upd_bar)
        ul.addLayout(urow)
        up.row(None, uw)
        up.row(None, self._check("update_auto", "Check for updates automatically (about once a day)"),
               None)
        hint = QLabel("Automatic checks only happen in idle mode, so game mode never uses the internet. Updating "
                      "downloads the new installer, checks it, then closes YuriVB, installs and reopens it. "
                      "Your settings, sounds and voices are kept.")
        hint.setObjectName("muted")
        hint.setWordWrap(True)
        up.row(None, hint)
        v.addWidget(up)
        self.upd_now_btn.setVisible(False)
        self.upd_notes_btn.setVisible(False)
        v.addStretch(1)
        return page


def already_running() -> bool:
    """Allow one YuriVB at a time (two would both grab Ctrl+Enter). Brings the running one forward."""
    if not IS_WIN:
        return False
    kernel32.CreateMutexW.restype = wintypes.HANDLE
    kernel32.CreateMutexW.argtypes = [ctypes.c_void_p, wintypes.BOOL, wintypes.LPCWSTR]
    global _instance_mutex
    _instance_mutex = kernel32.CreateMutexW(None, False, "Local\\YuriVB-single-instance")
    if kernel32.GetLastError() != 183:          # ERROR_ALREADY_EXISTS
        return False
    user32.FindWindowW.restype = wintypes.HWND
    user32.FindWindowW.argtypes = [wintypes.LPCWSTR, wintypes.LPCWSTR]
    hwnd = user32.FindWindowW(None, APP_NAME)
    if hwnd:
        user32.ShowWindow.argtypes = [wintypes.HWND, ctypes.c_int]
        user32.ShowWindow(hwnd, 9)              # SW_RESTORE
        force_foreground(hwnd)
    return True


def is_admin() -> bool:
    try:
        return bool(ctypes.windll.shell32.IsUserAnAdmin())
    except Exception:
        return False


def main():
    if already_running():
        return
    if IS_WIN:
        try:   # own taskbar icon/group instead of Python's
            ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID("YuriVB.App")
        except Exception:
            pass
    app = QApplication(sys.argv)
    app.setStyle("Fusion")
    app.setApplicationName(APP_NAME)
    app.setApplicationVersion(APP_VERSION)
    log(f"{APP_NAME} {APP_VERSION} starting")
    font = QFont()
    font.setFamilies(["Segoe UI Variable Text", "Segoe UI"])
    font.setPointSize(10)
    app.setFont(font)
    if os.path.isfile(resource_path("yurivb.ico")):
        app.setWindowIcon(QIcon(resource_path("yurivb.ico")))
    win = MainWindow()
    win.show()
    if IS_WIN and not is_admin():
        win.set_status("Not running as administrator - hotkeys may not work in games that run as admin.")
    sys.exit(app.exec())


if __name__ == "__main__":
    main()
