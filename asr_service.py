"""Local Korean ASR wrapper with audio preprocessing (VAD trim + peak norm),
faster-whisper (RTX 3090 CUDA large-v3-turbo default), and SenseVoice fallback.
"""

from __future__ import annotations

import os
import threading
import time
import wave
from pathlib import Path
from typing import Any

import numpy as np

MODEL_DIR = Path(
    os.environ.get(
        "SENSEVOICE_MODEL_DIR",
        str(Path(__file__).resolve().parent / "Open-LLM-VTuber" / "models" / "sherpa-onnx-sense-voice-zh-en-ja-ko-yue-2024-07-17"),
    )
)
MODEL_FILE = MODEL_DIR / "model.int8.onnx"
TOKENS_FILE = MODEL_DIR / "tokens.txt"

WHISPER_MODEL_NAME = os.environ.get("WHISPER_MODEL_NAME", "large-v3-turbo")
WHISPER_INITIAL_PROMPT = os.environ.get(
    "WHISPER_INITIAL_PROMPT",
    "냥냥, 냥냥아, SoUL 대표님, 뮤즈, 서울 강남구 신사동, 부산, 오늘 날씨, 음성 인식 테스트, SoulSweetHoney, SoULAntiqueMuseum, Ableton, 리포트, 요약해줘",
)
DEFAULT_ENGINE = os.environ.get("ASR_ENGINE", "faster_whisper").strip().lower()

# Audio preprocessing defaults
TARGET_PEAK = 10 ** (-3.0 / 20.0)  # -3 dBFS (~0.708)
MAX_GAIN = 25.0  # ~28 dB cap to prevent blasting pure noise
MIN_ACTIVE_DURATION_SEC = 0.40
PAD_MS = 250
SILENCE_PEAK_FLOOR = 0.004

_sense_recognizer: Any = None
_sense_lock = threading.Lock()

_whisper_model: Any = None
_whisper_device: str = ""
_whisper_compute_type: str = ""
_whisper_lock = threading.Lock()


def is_model_available() -> bool:
    return MODEL_FILE.is_file() and TOKENS_FILE.is_file()


def get_whisper_info() -> dict[str, Any]:
    return {
        "model": WHISPER_MODEL_NAME,
        "loaded": _whisper_model is not None,
        "device": _whisper_device or None,
        "compute_type": _whisper_compute_type or None,
    }


def get_recognizer() -> Any:
    global _sense_recognizer
    with _sense_lock:
        if _sense_recognizer is not None:
            return _sense_recognizer
        import sherpa_onnx

        _sense_recognizer = sherpa_onnx.OfflineRecognizer.from_sense_voice(
            model=str(MODEL_FILE),
            tokens=str(TOKENS_FILE),
            num_threads=2,
            use_itn=True,
            language="ko",
        )
        return _sense_recognizer


def _register_cuda_dll_dirs() -> None:
    """Register nvidia pip package bin directories on Windows so ctranslate2 finds cuBLAS/cuDNN."""
    if os.name != "nt":
        return
    try:
        import site

        for root in site.getsitepackages():
            nvidia_dir = Path(root) / "nvidia"
            if not nvidia_dir.is_dir():
                continue
            for bin_dir in nvidia_dir.glob("*/bin"):
                if bin_dir.is_dir():
                    try:
                        os.add_dll_directory(str(bin_dir))
                    except OSError:
                        pass
                    if str(bin_dir) not in os.environ.get("PATH", ""):
                        os.environ["PATH"] = str(bin_dir) + os.pathsep + os.environ.get("PATH", "")
    except Exception:
        pass


def get_whisper_model() -> Any:
    global _whisper_model, _whisper_device, _whisper_compute_type
    with _whisper_lock:
        if _whisper_model is not None:
            return _whisper_model
        _register_cuda_dll_dirs()
        from faster_whisper import WhisperModel

        try:
            t0 = time.time()
            _whisper_model = WhisperModel(WHISPER_MODEL_NAME, device="cuda", compute_type="float16")
            _whisper_device = "cuda"
            _whisper_compute_type = "float16"
            print(
                f"[ASR] Loaded faster-whisper {WHISPER_MODEL_NAME} on cuda/float16 in {time.time() - t0:.2f}s",
                flush=True,
            )
            return _whisper_model
        except Exception as exc:
            print(f"[ASR] CUDA load failed ({exc}), falling back to cpu/int8...", flush=True)
            t0 = time.time()
            _whisper_model = WhisperModel(WHISPER_MODEL_NAME, device="cpu", compute_type="int8")
            _whisper_device = "cpu"
            _whisper_compute_type = "int8"
            print(
                f"[ASR] Loaded faster-whisper {WHISPER_MODEL_NAME} on cpu/int8 in {time.time() - t0:.2f}s",
                flush=True,
            )
            return _whisper_model


def _read_wav_mono_float32(wav_path: str) -> tuple[np.ndarray, int]:
    with wave.open(wav_path, "rb") as wf:
        channels = wf.getnchannels()
        sampwidth = wf.getsampwidth()
        sample_rate = wf.getframerate()
        raw = wf.readframes(wf.getnframes())
    if sampwidth == 2:
        data = np.frombuffer(raw, dtype=np.int16).astype(np.float32) / 32768.0
    elif sampwidth == 4:
        data = np.frombuffer(raw, dtype=np.int32).astype(np.float32) / 2147483648.0
    else:
        raise ValueError(f"Unsupported sample width: {sampwidth}")
    if channels > 1:
        data = data.reshape(-1, channels).mean(axis=1)
    return data, sample_rate


def _resample_linear(samples: np.ndarray, src_sr: int, dst_sr: int) -> np.ndarray:
    if src_sr == dst_sr or len(samples) == 0:
        return samples
    dst_len = max(1, int(round(len(samples) * dst_sr / float(src_sr))))
    x_old = np.linspace(0.0, 1.0, len(samples), endpoint=False)
    x_new = np.linspace(0.0, 1.0, dst_len, endpoint=False)
    return np.interp(x_new, x_old, samples).astype(np.float32)


def _calc_stats(samples: np.ndarray, sample_rate: int) -> tuple[float, float, float]:
    if len(samples) == 0:
        return 0.0, 0.0, 0.0
    rms = float(np.sqrt(np.mean(samples * samples)))
    peak = float(np.max(np.abs(samples)))
    dur = len(samples) / float(sample_rate)
    return rms, peak, dur


def preprocess_audio(samples: np.ndarray, sample_rate: int) -> tuple[np.ndarray, dict[str, Any]]:
    """Trim leading/trailing silence (energy VAD with padding) and peak-normalize to -3 dBFS."""
    raw_rms, raw_peak, raw_dur = _calc_stats(samples, sample_rate)
    meta: dict[str, Any] = {
        "raw_rms": round(raw_rms, 6),
        "raw_peak": round(raw_peak, 6),
        "raw_dur": round(raw_dur, 3),
        "skipped": False,
        "skip_reason": None,
    }
    if len(samples) == 0 or raw_peak < SILENCE_PEAK_FLOOR:
        meta.update({"proc_rms": 0.0, "proc_peak": 0.0, "proc_dur": 0.0, "skipped": True, "skip_reason": "silence"})
        return np.array([], dtype=np.float32), meta

    # Frame energy VAD (20ms frames)
    frame_len = max(1, int(sample_rate * 0.02))
    n_frames = len(samples) // frame_len
    if n_frames > 0:
        framed = samples[: n_frames * frame_len].reshape(n_frames, frame_len)
        frame_rms = np.sqrt(np.mean(framed * framed, axis=1))
        noise_floor = float(np.percentile(frame_rms, 20))
        thr = max(noise_floor * 2.5, raw_rms * 0.25, 0.0025)
        active = np.where(frame_rms >= thr)[0]
        if len(active) == 0:
            meta.update({"proc_rms": round(raw_rms, 6), "proc_peak": round(raw_peak, 6), "proc_dur": 0.0, "skipped": True, "skip_reason": "no_speech"})
            return np.array([], dtype=np.float32), meta
        pad_samples = int(sample_rate * (PAD_MS / 1000.0))
        start = max(0, int(active[0]) * frame_len - pad_samples)
        end = min(len(samples), (int(active[-1]) + 1) * frame_len + pad_samples)
        trimmed = samples[start:end].copy()
    else:
        trimmed = samples.copy()

    trim_dur = len(trimmed) / float(sample_rate)
    if trim_dur < MIN_ACTIVE_DURATION_SEC:
        tr_rms, tr_peak, _ = _calc_stats(trimmed, sample_rate)
        meta.update({"proc_rms": round(tr_rms, 6), "proc_peak": round(tr_peak, 6), "proc_dur": round(trim_dur, 3), "skipped": True, "skip_reason": "too_short"})
        return trimmed, meta

    tr_rms, tr_peak, _ = _calc_stats(trimmed, sample_rate)
    gain = min(MAX_GAIN, TARGET_PEAK / max(tr_peak, 1e-6))
    if gain > 1.0:
        norm = np.clip(trimmed * gain, -1.0, 1.0).astype(np.float32)
    else:
        norm = trimmed
    proc_rms, proc_peak, proc_dur = _calc_stats(norm, sample_rate)
    meta.update({
        "proc_rms": round(proc_rms, 6),
        "proc_peak": round(proc_peak, 6),
        "proc_dur": round(proc_dur, 3),
        "gain": round(gain, 2),
    })
    return norm, meta


def _postprocess_text(text: str) -> str:
    text = text.strip()
    for bad in ("양양아", "냥양아", "양냥아"):
        if text.startswith(bad):
            text = "냥냥아" + text[len(bad) :]
            break
    return text


def _transcribe_sensevoice(samples: np.ndarray, sample_rate: int) -> str:
    rec = get_recognizer()
    stream = rec.create_stream()
    stream.accept_waveform(sample_rate, samples)
    rec.decode_stream(stream)
    return _postprocess_text(str(stream.result.text))


def _transcribe_whisper(samples: np.ndarray, sample_rate: int) -> str:
    model = get_whisper_model()
    audio_16k = _resample_linear(samples, sample_rate, 16000)
    segments, _ = model.transcribe(
        audio_16k,
        language="ko",
        initial_prompt=WHISPER_INITIAL_PROMPT,
        vad_filter=False,
        beam_size=5,
        condition_on_previous_text=False,
    )
    text = " ".join(seg.text.strip() for seg in segments if seg.text.strip())
    return _postprocess_text(text)


def transcribe_wav_detailed(
    wav_path: str,
    engine: str | None = None,
    preprocess: bool = True,
) -> dict[str, Any]:
    samples, sample_rate = _read_wav_mono_float32(wav_path)
    t0 = time.time()
    if preprocess:
        proc_samples, meta = preprocess_audio(samples, sample_rate)
        print(
            f"[ASR-PREP] raw(rms={meta['raw_rms']}, peak={meta['raw_peak']}, dur={meta['raw_dur']}s) -> "
            f"proc(rms={meta.get('proc_rms')}, peak={meta.get('proc_peak')}, dur={meta.get('proc_dur')}s, "
            f"gain={meta.get('gain', 1.0)}x, skipped={meta['skipped']}, reason={meta['skip_reason']})",
            flush=True,
        )
        if meta["skipped"]:
            return {"text": "", "engine": "skipped", "elapsed_ms": int((time.time() - t0) * 1000), "meta": meta}
    else:
        raw_rms, raw_peak, raw_dur = _calc_stats(samples, sample_rate)
        proc_samples = samples
        meta = {"raw_rms": round(raw_rms, 6), "raw_peak": round(raw_peak, 6), "raw_dur": round(raw_dur, 3), "skipped": False}

    chosen = (engine or DEFAULT_ENGINE).strip().lower()
    used_engine = chosen
    if chosen == "faster_whisper":
        try:
            text = _transcribe_whisper(proc_samples, sample_rate)
        except Exception as exc:
            print(f"[ASR] faster_whisper error ({exc}), falling back to sensevoice", flush=True)
            used_engine = "sensevoice_fallback"
            text = _transcribe_sensevoice(proc_samples, sample_rate)
    else:
        used_engine = "sensevoice"
        text = _transcribe_sensevoice(proc_samples, sample_rate)

    elapsed_ms = int((time.time() - t0) * 1000)
    return {"text": text, "engine": used_engine, "elapsed_ms": elapsed_ms, "meta": meta}


def transcribe_wav(wav_path: str, engine: str | None = None) -> str:
    return str(transcribe_wav_detailed(wav_path, engine=engine, preprocess=True).get("text", ""))
