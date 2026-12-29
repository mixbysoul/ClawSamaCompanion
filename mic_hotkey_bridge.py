"""Always-on microphone bridge for the 냥냥 companion.

The microphone stream stays open. An energy VAD cuts speech into
sentence-sized segments (pre-roll + hangover silence), each segment is
sent to http://127.0.0.1:18765/asr with source="always_on" and routed
into the existing chat pipeline (Muse queue / local tools).

Anti-feedback: while 냥냥 is speaking (GET /playback is_playing or a
non-empty speech queue) the bridge discards audio, plus a short hangover
after playback ends, so the companion never transcribes its own voice.

Controls:
  F9 / Ctrl+Shift+M  pause / resume listening (low beep = paused,
                     high beep = listening)
  claw_sama_settings.json  asrAlwaysOn (default true) enables the mode;
                     optional tuning: asrVadThreshold, asrSilenceMs,
                     asrMinSpeechMs, asrMaxSegmentSec

Single-instance lock: binds 127.0.0.1:18766.
Log: mic_bridge.log next to this file.
"""

from __future__ import annotations

import ctypes
from ctypes import wintypes
from collections import deque
import json
import os
import socket
import tempfile
import threading
import time
import urllib.request
import wave
import winsound

import numpy as np
import sounddevice as sd

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
SETTINGS_PATH = os.path.join(BASE_DIR, "claw_sama_settings.json")
LOG_PATH = os.path.join(BASE_DIR, "mic_bridge.log")
NOTIFY_BASE = os.environ.get("NOTIFY_BASE", "http://127.0.0.1:18765")
ASR_URL = NOTIFY_BASE + "/asr"
PLAYBACK_URL = NOTIFY_BASE + "/playback"
LOCK_HOST = "127.0.0.1"
LOCK_PORT = 18766
SAMPLE_RATE = 16000
CHANNELS = 1
FRAME_MS = 30
FRAME_LEN = SAMPLE_RATE * FRAME_MS // 1000  # 480 samples
PRE_ROLL_FRAMES = 12  # ~360ms before speech onset
START_CONFIRM_FRAMES = 3  # ~90ms above threshold to open a segment
PLAYBACK_HANGOVER_SEC = 0.8

MOD_CONTROL = 0x0002
MOD_SHIFT = 0x0004
MOD_NOREPEAT = 0x4000
VK_M = 0x4D
VK_F9 = 0x78
WM_HOTKEY = 0x0312
HOTKEY_ID_BASE = 1

user32 = ctypes.windll.user32

_lock_sock: socket.socket | None = None
_log_lock = threading.Lock()


def log(msg: str) -> None:
    line = f"{time.strftime('%Y-%m-%d %H:%M:%S')} {msg}"
    with _log_lock:
        try:
            with open(LOG_PATH, "a", encoding="utf-8") as fh:
                fh.write(line + "\n")
        except OSError:
            pass
    print(line, flush=True)


class Bridge:
    def __init__(self) -> None:
        self.settings: dict = {}
        self.paused = False
        self.mute_until = 0.0
        self.noise_floor = 0.003
        self.pre_roll: deque[np.ndarray] = deque(maxlen=PRE_ROLL_FRAMES)
        self.segment: list[np.ndarray] = []
        self.speaking = False
        self.above_count = 0
        self.silence_count = 0
        self.voiced_frames = 0
        self.segment_peak = 0.0
        self.last_state_log = ""

    # -- settings -----------------------------------------------------
    def reload_settings(self) -> None:
        try:
            with open(SETTINGS_PATH, encoding="utf-8-sig") as fh:
                self.settings = json.load(fh)
        except Exception:
            pass

    @property
    def enabled(self) -> bool:
        return bool(self.settings.get("asrAlwaysOn", True)) and not self.paused

    @property
    def base_threshold(self) -> float:
        try:
            return float(self.settings.get("asrVadThreshold", 0.012))
        except (TypeError, ValueError):
            return 0.012

    @property
    def silence_frames_needed(self) -> int:
        try:
            ms = float(self.settings.get("asrSilenceMs", 900))
        except (TypeError, ValueError):
            ms = 900
        return max(5, int(ms / FRAME_MS))

    @property
    def min_voiced_frames(self) -> int:
        try:
            ms = float(self.settings.get("asrMinSpeechMs", 400))
        except (TypeError, ValueError):
            ms = 400
        return max(3, int(ms / FRAME_MS))

    @property
    def max_segment_frames(self) -> int:
        try:
            sec = float(self.settings.get("asrMaxSegmentSec", 20))
        except (TypeError, ValueError):
            sec = 20
        return max(50, int(sec * 1000 / FRAME_MS))

    def threshold(self) -> float:
        return min(0.04, max(self.base_threshold, self.noise_floor * 4.0))

    # -- playback anti-feedback ---------------------------------------
    def playback_poll_loop(self) -> None:
        while True:
            try:
                with urllib.request.urlopen(PLAYBACK_URL, timeout=2) as resp:
                    data = json.loads(resp.read().decode("utf-8"))
                if data.get("is_playing") or int(data.get("queue_size", 0)) > 0:
                    self.mute_until = time.time() + PLAYBACK_HANGOVER_SEC
            except Exception:
                pass
            time.sleep(0.3)

    def settings_poll_loop(self) -> None:
        while True:
            self.reload_settings()
            time.sleep(2.0)

    # -- segment handling ---------------------------------------------
    def _reset_segment(self) -> None:
        self.segment = []
        self.speaking = False
        self.above_count = 0
        self.silence_count = 0
        self.voiced_frames = 0
        self.segment_peak = 0.0

    def _finish_segment(self, reason: str) -> None:
        frames = self.segment
        voiced = self.voiced_frames
        peak = self.segment_peak
        self._reset_segment()
        if not frames:
            return
        dur = len(frames) * FRAME_MS / 1000.0
        if voiced < self.min_voiced_frames or peak < 0.02:
            log(f"[MIC] segment discarded ({reason}, {dur:.2f}s, voiced={voiced}, peak={peak:.3f})")
            return
        audio = np.concatenate(frames, axis=0)
        with tempfile.NamedTemporaryFile(suffix=".wav", delete=False) as tf:
            wav_path = tf.name
        with wave.open(wav_path, "wb") as wf:
            wf.setnchannels(CHANNELS)
            wf.setsampwidth(2)
            wf.setframerate(SAMPLE_RATE)
            wf.writeframes(audio.tobytes())
        log(f"[MIC] segment sent ({reason}, {dur:.2f}s, voiced={voiced}, peak={peak:.3f})")
        threading.Thread(target=self._post_wav_to_asr, args=(wav_path,), daemon=True).start()

    def _post_wav_to_asr(self, wav_path: str) -> None:
        try:
            payload = json.dumps(
                {"wav_path": wav_path, "auto_chat": True, "source": "always_on"},
                ensure_ascii=False,
            ).encode("utf-8")
            req = urllib.request.Request(
                ASR_URL,
                data=payload,
                headers={"Content-Type": "application/json; charset=utf-8"},
                method="POST",
            )
            with urllib.request.urlopen(req, timeout=60) as resp:
                result = json.loads(resp.read().decode("utf-8"))
            log(f"[MIC] ASR result: {result.get('text', '')!r} (status={result.get('status')})")
        except Exception as exc:
            log(f"[MIC] ASR POST error: {exc}")
        finally:
            try:
                if os.path.exists(wav_path):
                    os.remove(wav_path)
            except OSError:
                pass

    # -- audio ---------------------------------------------------------
    def audio_callback(self, indata: np.ndarray, frames: int, time_info: object, status: object) -> None:
        if not self.enabled or time.time() < self.mute_until:
            if self.speaking:
                self._reset_segment()
            self.pre_roll.clear()
            self.above_count = 0
            return

        frame = indata.copy()
        samples = frame[:, 0].astype(np.float32) / 32768.0
        rms = float(np.sqrt(np.mean(samples * samples))) if len(samples) else 0.0
        peak = float(np.max(np.abs(samples))) if len(samples) else 0.0
        thr = self.threshold()

        if not self.speaking:
            if rms < thr:
                # Adapt to the room's noise floor while nobody is talking.
                self.noise_floor = 0.98 * self.noise_floor + 0.02 * rms
                self.above_count = 0
                self.pre_roll.append(frame)
                return
            self.above_count += 1
            self.pre_roll.append(frame)
            if self.above_count < START_CONFIRM_FRAMES:
                return
            # Speech onset confirmed: open a segment with the pre-roll.
            self.speaking = True
            self.segment = list(self.pre_roll)
            self.pre_roll.clear()
            self.voiced_frames = self.above_count
            self.silence_count = 0
            self.segment_peak = peak
            return

        # Inside a segment.
        self.segment.append(frame)
        self.segment_peak = max(self.segment_peak, peak)
        if rms >= thr:
            self.voiced_frames += 1
            self.silence_count = 0
        else:
            self.silence_count += 1

        if self.silence_count >= self.silence_frames_needed:
            self._finish_segment("silence")
        elif len(self.segment) >= self.max_segment_frames:
            self._finish_segment("max_length")

    def toggle_pause(self) -> None:
        self.paused = not self.paused
        if self.paused:
            self._reset_segment()
            winsound.Beep(440, 150)
            log("[MIC] listening PAUSED (F9 to resume)")
        else:
            winsound.Beep(880, 150)
            log("[MIC] listening RESUMED")


def acquire_single_instance() -> bool:
    global _lock_sock
    s = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    try:
        s.bind((LOCK_HOST, LOCK_PORT))
        s.listen(1)
        _lock_sock = s
        return True
    except OSError:
        s.close()
        return False


def main() -> None:
    if not acquire_single_instance():
        log(f"[MIC] Already running (port {LOCK_PORT} busy). Exiting.")
        return

    bridge = Bridge()
    bridge.reload_settings()
    try:
        dev = sd.query_devices(kind="input")
        dev_name = dev.get("name", "unknown")
    except Exception as exc:
        dev_name = f"error:{exc}"

    threading.Thread(target=bridge.playback_poll_loop, daemon=True).start()
    threading.Thread(target=bridge.settings_poll_loop, daemon=True).start()

    stream = sd.InputStream(
        samplerate=SAMPLE_RATE,
        channels=CHANNELS,
        dtype="int16",
        blocksize=FRAME_LEN,
        callback=bridge.audio_callback,
    )
    stream.start()
    log(
        f"[MIC] Always-on listening ready | enabled={bridge.enabled} | "
        f"default_input={dev_name!r} | threshold={bridge.threshold():.4f} | "
        f"F9/Ctrl+Shift+M = pause/resume"
    )

    candidates = [
        (HOTKEY_ID_BASE, "Ctrl+Shift+M", MOD_CONTROL | MOD_SHIFT | MOD_NOREPEAT, VK_M),
        (HOTKEY_ID_BASE + 1, "F9", MOD_NOREPEAT, VK_F9),
    ]
    registered: list[tuple[int, str]] = []
    for hid, name, mods, vk in candidates:
        if user32.RegisterHotKey(None, hid, mods, vk):
            registered.append((hid, name))
        else:
            log(f"[MIC] RegisterHotKey FAILED for {name}")
    registered_ids = {hid for hid, _ in registered}

    msg = wintypes.MSG()
    try:
        while user32.GetMessageW(ctypes.byref(msg), None, 0, 0) != 0:
            if msg.message == WM_HOTKEY and msg.wParam in registered_ids:
                bridge.toggle_pause()
    finally:
        for hid, _ in registered:
            user32.UnregisterHotKey(None, hid)
        stream.stop()
        stream.close()


if __name__ == "__main__":
    main()
