"""Standalone HTTP/SSE Adapter for ClawSamaCompanion (이하 Companion) VRM desktop pet.

Emulates the minimal OpenClaw gateway endpoints under http://127.0.0.1:18789/plugins/claw-sama/*
that the prebuilt `claw-sama.exe` (Tauri v2 + Three.js + @pixiv/three-vrm + wlipsync) expects,
and exposes `/adapter/*` control endpoints for `notify_server.py` to push synthesized TTS audio
with real-time amplitude-based lip-sync and emotion-driven actions.

Endpoints for Claw Sama frontend:
  GET  /plugins/claw-sama/events
  GET  /plugins/claw-sama/audio/<id>
  GET  /plugins/claw-sama/settings
  POST /plugins/claw-sama/settings
  GET  /plugins/claw-sama/model/list
  GET  /plugins/claw-sama/dance/list
  GET  /plugins/claw-sama/history
  GET  /plugins/claw-sama/persona
  POST /plugins/claw-sama/persona
  POST /plugins/claw-sama/persona/screenshot
  POST /plugins/claw-sama/persona/generate
  GET  /plugins/claw-sama/persona/generate/<request_id>
  POST /adapter/persona/result
  POST /plugins/claw-sama/mood/adjust
  GET  /plugins/claw-sama/mood
  POST /plugins/claw-sama/session/memo
  POST /plugins/claw-sama/context/clear
  POST /plugins/claw-sama/touch
  POST /plugins/claw-sama/chat

Endpoints for notify_server.py integration:
  GET  /adapter/health
  POST /adapter/speak
  GET  /adapter/audio_status/<id>
  POST /adapter/clear
"""

from __future__ import annotations

import base64
import collections
import hashlib
import re
import json
import os
import queue
import threading
import time
import urllib.request
import uuid
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any

HOST = "127.0.0.1"
PORT = int(os.environ.get("CLAW_SAMA_ADAPTER_PORT", "18789"))
NOTIFY_URL = os.environ.get("NOTIFY_URL", "http://127.0.0.1:18765").rstrip("/")
BASE_DIR = Path(__file__).resolve().parent
SETTINGS_PATH = BASE_DIR / "claw_sama_settings.json"
CAMERA_STATE_PATH = BASE_DIR / "claw_sama_camera_state.json"
SCREENSHOT_PATH = BASE_DIR / "logs" / "claw_sama_latest_vrm.png"
PERSONA_QUEUE_DIR = BASE_DIR / "persona_queue"
IDENTITY_PATH = BASE_DIR / "IDENTITY.md"
SOUL_PATH = BASE_DIR / "SOUL.md"
APP_DIST_DIR = BASE_DIR / "claw-sama" / "app" / "dist"

DEFAULT_SETTINGS: dict[str, Any] = {
    "modelPath": "/model1.vrm",
    "ttsEnabled": True,
    "showText": True,
    "hideUI": False,
    "hideMood": False,
    "tracking": "mouse",
    "volume": 1.0,
    "uiAlign": "right",
    "screenObserve": False,
    "screenObserveInterval": 60,
    "currentDance": "jile",
    "language": "ko",
    "moodIndex": 70,
    "importantEmotion": "surprised",
    "importantAction": "excited",
    "importantMoodDelta": 2,
    # First-run onboarding: Companion name + how Companion addresses the user.
    # companionName is canonical; characterName is kept in sync (older code).
    "companionName": "",
    "characterName": "",
    "userCallName": "",
    "onboardingCompleted": False,
}

IMPORTANT_ALIASES = {"important", "high", "urgent", "critical"}

# Maps Claw Sama emotions (App.tsx emotionActionMap) to animation action names
EMOTION_ACTION_MAP: dict[str, str] = {
    "think": "scratchHead",
    "question": "point",
    "curious": "scratchHead",
    "happy": "happy",
    "surprised": "excited",
    "angry": "angry",
    "awkward": "playFingers",
    "sad": "shy",
    "love": "shy",
    "flirty": "shy",
    "greeting": "greeting",
    "relaxed": "salute",
    "neutral": "salute",
}

ALL_ACTIONS = {
    "scratchHead", "point", "happy", "excited", "angry",
    "playFingers", "shy", "greeting", "salute",
    "akimbo", "stretch", "angryPump", "idle_loop",
    "jile", "love",
}
DANCE_ACTIONS = {"jile", "love"}

state_lock = threading.Lock()
sse_clients: list[queue.Queue[bytes | None]] = []
audio_registry: dict[str, dict[str, Any]] = {}
audio_order: collections.deque[str] = collections.deque(maxlen=40)
recent_sync_events: collections.deque[dict[str, Any]] = collections.deque(maxlen=80)
recent_action_acks: collections.deque[dict[str, Any]] = collections.deque(maxlen=80)
current_mood = 70


def load_settings() -> dict[str, Any]:
    merged = dict(DEFAULT_SETTINGS)
    if SETTINGS_PATH.is_file():
        try:
            saved = json.loads(SETTINGS_PATH.read_text(encoding="utf-8"))
            if isinstance(saved, dict):
                merged.update(saved)
        except Exception as exc:
            print(f"[ADAPTER] Failed to load settings: {exc}", flush=True)
    return merged


def save_settings(patch: dict[str, Any]) -> dict[str, Any]:
    patch = dict(patch)
    # Keep companionName/characterName in sync whichever one was patched.
    name = str(patch.get("companionName") or patch.get("characterName") or "").strip()
    if name:
        patch["companionName"] = name
        patch["characterName"] = name
    if "userCallName" in patch:
        patch["userCallName"] = str(patch.get("userCallName") or "").strip()
    current = load_settings()
    current.update(patch)
    SETTINGS_PATH.write_text(
        json.dumps(current, ensure_ascii=False, indent=2),
        encoding="utf-8",
    )
    return current


TTS_PROVIDERS = ("gpt_sovits", "voicevox", "qwen", "edge", "windows")

def voice_settings_payload() -> dict[str, Any]:
    s = load_settings()
    provider = str(s.get("ttsProvider") or "gpt_sovits").strip().lower()
    if provider not in TTS_PROVIDERS:
        provider = "gpt_sovits"
    if provider == "qwen":
        voice = str(s.get("qwenVoice") or "Cherry")
    else:
        voice = str(s.get("edgeVoice") or s.get("ttsVoice") or "ko-KR-SunHiNeural")
    return {
        "provider": provider,
        "voice": voice,
        "qwenKey": str(s.get("qwenKey") or ""),
        "qwenModel": str(s.get("qwenModel") or "qwen3-tts-flash"),
        "voicevoxSpeaker": int(s.get("voicevoxSpeaker", 3) or 3),
        "gptUrl": str(s.get("gptSovitsUrl") or "http://127.0.0.1:9880"),
        "gptRefAudio": str(s.get("gptRefAudio") or os.path.join(os.path.dirname(os.path.abspath(__file__)), "downloads", "zundamon_ref_normal.wav")),
        "gptPromptText": str(s.get("gptPromptText") or "こんにちは、ずんだもんなのだ！今日も元気に、いろいろなことを一緒に進めていくのだ。"),
        "gptPromptLang": str(s.get("gptPromptLang") or "ja"),
        "gptTextLang": str(s.get("gptTextLang") or "ko"),
    }

def save_voice_settings(body: dict[str, Any]) -> dict[str, Any]:
    patch: dict[str, Any] = {}
    if body.get("provider"):
        provider = str(body["provider"]).strip().lower()
        if provider in TTS_PROVIDERS:
            patch["ttsProvider"] = provider
    if body.get("voice"):
        v = str(body["voice"]).strip()
        patch["ttsVoice"] = v
        provider_now = patch.get("ttsProvider") or str(load_settings().get("ttsProvider") or "")
        if provider_now == "qwen" or "Neural" not in v:
            patch["qwenVoice"] = v
        if "Neural" in v:
            patch["edgeVoice"] = v
    for src, dst in (("qwenKey", "qwenKey"), ("qwenModel", "qwenModel"),
                     ("gptUrl", "gptSovitsUrl"), ("gptRefAudio", "gptRefAudio"),
                     ("gptPromptText", "gptPromptText"), ("gptPromptLang", "gptPromptLang"),
                     ("gptTextLang", "gptTextLang")):
        if src in body and body[src] is not None:
            patch[dst] = str(body[src]).strip() if src != "gptPromptText" else str(body[src])
    if body.get("voicevoxSpeaker") is not None and str(body["voicevoxSpeaker"]).strip() != "":
        try:
            patch["voicevoxSpeaker"] = int(body["voicevoxSpeaker"])
        except (TypeError, ValueError):
            pass
    if patch:
        save_settings(patch)
        print(f"[ADAPTER] Voice settings updated: {sorted(patch)}", flush=True)
    return voice_settings_payload()

def fetch_local_models(endpoint: str, api_key: str) -> list[str]:
    """List models from an OpenAI-compatible local server (server-side, no CORS).

    Tries GET {endpoint}/models (OpenAI shape: data[].id). For Ollama the
    /v1/models route also works. Raises RuntimeError with a short reason.
    """
    base = (endpoint or "").strip().rstrip("/")
    if not base:
        raise RuntimeError("endpoint is empty")
    if not base.endswith("/v1"):
        base = base + "/v1"
    headers = {"Accept": "application/json"}
    if api_key:
        headers["Authorization"] = f"Bearer {api_key}"
    req = urllib.request.Request(base + "/models", headers=headers, method="GET")
    try:
        with urllib.request.urlopen(req, timeout=8) as resp:
            data = json.loads(resp.read().decode("utf-8", errors="replace"))
    except Exception as exc:
        raise RuntimeError(f"model list fetch failed: {exc}") from exc
    models: list[str] = []
    for item in data.get("data", []) if isinstance(data, dict) else []:
        mid = item.get("id") if isinstance(item, dict) else None
        if mid:
            models.append(str(mid))
    return models

def load_camera_state() -> dict[str, Any] | None:
    if not CAMERA_STATE_PATH.is_file():
        return None
    try:
        data = json.loads(CAMERA_STATE_PATH.read_text(encoding="utf-8"))
        if isinstance(data, dict) and all(k in data for k in ("pivotX", "pivotY", "pivotZ", "orbitRadius", "orbitTheta", "orbitPhi")):
            return data
    except Exception as exc:
        print(f"[ADAPTER] Failed to load camera state: {exc}", flush=True)
    return None


def save_camera_state(data: dict[str, Any]) -> dict[str, Any]:
    payload = {
        "pivotX": round(float(data["pivotX"]), 5),
        "pivotY": round(float(data["pivotY"]), 5),
        "pivotZ": round(float(data["pivotZ"]), 5),
        "orbitRadius": round(float(data["orbitRadius"]), 5),
        "orbitTheta": round(float(data["orbitTheta"]), 5),
        "orbitPhi": round(float(data["orbitPhi"]), 5),
        "updated_at": time.strftime("%Y-%m-%dT%H:%M:%S%z"),
    }
    tmp = CAMERA_STATE_PATH.with_suffix(".json.tmp")
    tmp.write_text(json.dumps(payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    os.replace(tmp, CAMERA_STATE_PATH)
    print(
        f"[ADAPTER] Camera state saved: pivot=({payload['pivotX']},{payload['pivotY']},{payload['pivotZ']}) "
        f"radius={payload['orbitRadius']} theta={payload['orbitTheta']} phi={payload['orbitPhi']}",
        flush=True,
    )
    return payload


persona_lock = threading.Lock()
PERSONA_REQUEST_ID_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_-]{0,127}$")


def _now_iso() -> str:
    return time.strftime("%Y-%m-%dT%H:%M:%S%z")


def _atomic_write_bytes(path: Path, data: bytes) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(path.name + f".tmp-{uuid.uuid4().hex[:8]}")
    tmp.write_bytes(data)
    os.replace(tmp, path)


def _atomic_write_text(path: Path, text: str) -> None:
    _atomic_write_bytes(path, text.encode("utf-8"))


def _atomic_write_json(path: Path, payload: dict[str, Any]) -> None:
    _atomic_write_text(path, json.dumps(payload, ensure_ascii=False, indent=2) + "\n")


def _read_json_file(path: Path) -> dict[str, Any] | None:
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        return data if isinstance(data, dict) else None
    except Exception:
        return None


def read_persona_files() -> dict[str, str]:
    def _read(path: Path) -> str:
        try:
            return path.read_text(encoding="utf-8") if path.is_file() else ""
        except Exception as exc:
            print(f"[ADAPTER] Read persona file failed {path}: {exc}", flush=True)
            return ""

    return {"identity": _read(IDENTITY_PATH), "soul": _read(SOUL_PATH)}


def save_persona_files(body: dict[str, Any]) -> dict[str, Any]:
    """Save only fields explicitly present; back up any existing file first."""
    saved: list[str] = []
    backups: list[str] = []
    stamp = time.strftime("%Y%m%d-%H%M%S")
    with persona_lock:
        for key, path in (("identity", IDENTITY_PATH), ("soul", SOUL_PATH)):
            if key not in body:
                continue
            text = str(body.get(key) or "")
            if len(text) > 200_000:
                raise ValueError(f"{key} is too large")
            if path.is_file():
                old = path.read_text(encoding="utf-8", errors="replace")
                if old != text:
                    backup = PERSONA_QUEUE_DIR / "backups" / f"{path.name}.{stamp}.bak"
                    _atomic_write_text(backup, old)
                    backups.append(str(backup))
            _atomic_write_text(path, text if text.endswith("\n") or not text else text + "\n")
            saved.append(str(path))
    return {"ok": True, "saved": saved, "backups": backups, **read_persona_files()}


def _decode_png_data_url(value: Any) -> bytes:
    if not isinstance(value, str) or not value.startswith("data:image/png;base64,"):
        raise ValueError("image must be a PNG data URL")
    encoded = value.split(",", 1)[1]
    if len(encoded) > 28_000_000:
        raise ValueError("screenshot is too large")
    try:
        data = base64.b64decode(encoded, validate=True)
    except Exception as exc:
        raise ValueError("invalid screenshot base64") from exc
    if not data.startswith(b"\x89PNG\r\n\x1a\n"):
        raise ValueError("screenshot is not a PNG")
    return data


def save_latest_screenshot(data: bytes) -> dict[str, Any]:
    screenshot_id = f"shot-{int(time.time() * 1000)}-{uuid.uuid4().hex[:8]}"
    meta = {
        "screenshot_id": screenshot_id,
        "path": str(SCREENSHOT_PATH),
        "sha256": hashlib.sha256(data).hexdigest(),
        "bytes": len(data),
        "saved_at": _now_iso(),
    }
    with persona_lock:
        _atomic_write_bytes(SCREENSHOT_PATH, data)
        _atomic_write_json(PERSONA_QUEUE_DIR / "latest_screenshot.json", meta)
    print(f"[ADAPTER] Persona screenshot saved id={screenshot_id} bytes={len(data)}", flush=True)
    return meta


def _notify_muse_persona_request(request: dict[str, Any]) -> dict[str, Any]:
    _s = load_settings()
    _name = str(_s.get("companionName") or _s.get("characterName") or "냥냥").strip() or "냥냥"
    _call = str(_s.get("userCallName") or "SoUL 대표님").strip() or "SoUL 대표님"
    text = (
        f"[Companion 페르소나 자동생성 요청] {_call}이(가) {_name} 설정 창에서 페르소나 자동 생성을 눌렀습니다. "
        f"request_id={request['request_id']}; screenshot={request['screenshot_path']}; "
        f"request_file={request['request_path']}; result_file={request['result_path']}. "
        "스크린샷과 요청 파일을 확인해 IDENTITY.md용 identity와 SOUL.md용 soul을 생성한 뒤, "
        "메인컴 로컬 POST http://127.0.0.1:18789/adapter/persona/result 에 "
        "{\"request_id\":\"...\",\"status\":\"completed\",\"identity\":\"...\",\"soul\":\"...\"} 형식으로 제출하세요. "
        f"IDENTITY.md/SOUL.md를 직접 덮어쓰지 마세요. 설정 창이 결과를 받아 채우고, 저장은 {_call}이(가) 확인 후 누릅니다."
    )
    try:
        payload = json.dumps({"text": text, "type": "persona_generate"}, ensure_ascii=False).encode("utf-8")
        req = urllib.request.Request(
            f"{NOTIFY_URL}/to-muse/enqueue",
            data=payload,
            headers={"Content-Type": "application/json; charset=utf-8"},
            method="POST",
        )
        with urllib.request.urlopen(req, timeout=5) as resp:
            data = json.loads(resp.read().decode("utf-8"))
        return {"notified": True, "message_id": data.get("id")}
    except Exception as exc:
        print(f"[ADAPTER] Notify Muse persona request failed: {exc}", flush=True)
        return {"notified": False, "error": str(exc)}


def create_persona_request(body: dict[str, Any]) -> dict[str, Any]:
    if body.get("image"):
        data = _decode_png_data_url(body.get("image"))
        screenshot_meta = save_latest_screenshot(data)
    else:
        if not SCREENSHOT_PATH.is_file():
            raise ValueError("no model screenshot has been saved yet")
        data = SCREENSHOT_PATH.read_bytes()
        if not data.startswith(b"\x89PNG\r\n\x1a\n"):
            raise ValueError("saved screenshot is not a PNG")
        screenshot_meta = _read_json_file(PERSONA_QUEUE_DIR / "latest_screenshot.json") or {}

    request_id = f"persona-{time.strftime('%Y%m%d-%H%M%S')}-{uuid.uuid4().hex[:8]}"
    screenshot_path = PERSONA_QUEUE_DIR / "screenshots" / f"{request_id}.png"
    request_path = PERSONA_QUEUE_DIR / "requests" / f"{request_id}.json"
    result_path = PERSONA_QUEUE_DIR / "results" / f"{request_id}.json"
    current = read_persona_files()
    request: dict[str, Any] = {
        "request_id": request_id,
        "status": "queued",
        "created_at": _now_iso(),
        "language": str(body.get("language") or load_settings().get("language") or "ko"),
        "test": bool(body.get("test")),
        "screenshot_id": screenshot_meta.get("screenshot_id"),
        "screenshot_path": str(screenshot_path),
        "screenshot_sha256": hashlib.sha256(data).hexdigest(),
        "screenshot_bytes": len(data),
        "request_path": str(request_path),
        "result_path": str(result_path),
        "current_identity": str(body.get("identity", current["identity"]))[:100_000],
        "current_soul": str(body.get("soul", current["soul"]))[:100_000],
        "identity_path": str(IDENTITY_PATH),
        "soul_path": str(SOUL_PATH),
        "instructions": (
            "Muse: inspect screenshot_path, generate identity and soul in the requested language, "
            "then POST /adapter/persona/result or write result_path. Do not overwrite IDENTITY.md/SOUL.md directly."
        ),
    }
    with persona_lock:
        _atomic_write_bytes(screenshot_path, data)
        _atomic_write_json(request_path, request)
        _atomic_write_json(PERSONA_QUEUE_DIR / "latest_request.json", request)

    notify_result: dict[str, Any] = {"notified": False, "skipped": True}
    if body.get("notify_muse", True) is not False and not request["test"]:
        notify_result = _notify_muse_persona_request(request)
        request["muse_notification"] = notify_result
        with persona_lock:
            _atomic_write_json(request_path, request)
            _atomic_write_json(PERSONA_QUEUE_DIR / "latest_request.json", request)
    print(f"[ADAPTER] Persona request queued id={request_id} notified={notify_result.get('notified')}", flush=True)
    return {"ok": True, **request, "muse_notification": notify_result}


def get_persona_request(request_id: str) -> dict[str, Any] | None:
    if not PERSONA_REQUEST_ID_RE.match(request_id):
        return None
    request_path = PERSONA_QUEUE_DIR / "requests" / f"{request_id}.json"
    result_path = PERSONA_QUEUE_DIR / "results" / f"{request_id}.json"
    request = _read_json_file(request_path)
    if request is None:
        return None
    result = _read_json_file(result_path)
    payload = {"ok": True, **request}
    if result:
        payload.update(result)
        payload["ok"] = True
        payload["request_id"] = request_id
        if not payload.get("status"):
            payload["status"] = "completed" if (result.get("identity") or result.get("soul")) else "failed"
    return payload


def submit_persona_result(body: dict[str, Any]) -> dict[str, Any]:
    request_id = str(body.get("request_id") or "").strip()
    if not PERSONA_REQUEST_ID_RE.match(request_id):
        raise ValueError("invalid request_id")
    request_path = PERSONA_QUEUE_DIR / "requests" / f"{request_id}.json"
    request = _read_json_file(request_path)
    if request is None:
        raise ValueError("persona request not found")
    status = str(body.get("status") or "completed").strip().lower()
    if status not in ("completed", "failed"):
        raise ValueError("status must be completed or failed")
    identity = str(body.get("identity") or "")
    soul = str(body.get("soul") or "")
    if status == "completed" and not (identity.strip() or soul.strip()):
        raise ValueError("completed result needs identity or soul")
    if len(identity) > 200_000 or len(soul) > 200_000:
        raise ValueError("persona result is too large")
    result = {
        "request_id": request_id,
        "status": status,
        "identity": identity,
        "soul": soul,
        "error": str(body.get("error") or ""),
        "completed_at": _now_iso(),
    }
    result_path = PERSONA_QUEUE_DIR / "results" / f"{request_id}.json"
    with persona_lock:
        _atomic_write_json(result_path, result)
        request["status"] = status
        request["completed_at"] = result["completed_at"]
        _atomic_write_json(request_path, request)
    print(f"[ADAPTER] Persona result submitted id={request_id} status={status}", flush=True)
    return {"ok": True, **result, "result_path": str(result_path)}


def broadcast_sse(payload: dict[str, Any]) -> int:
    frame = f"data: {json.dumps(payload, ensure_ascii=False)}\n\n".encode("utf-8")
    with state_lock:
        clients = list(sse_clients)
    delivered = 0
    for q in clients:
        try:
            q.put_nowait(frame)
            delivered += 1
        except queue.Full:
            pass
    return delivered


def get_sse_client_count() -> int:
    with state_lock:
        return len(sse_clients)


def register_audio(wav_path: str, text: str, duration_sec: float, emotion: str, req_id: int | None, play_order: int | None) -> str:
    audio_bytes = Path(wav_path).read_bytes()
    audio_id = f"tts-{int(time.time() * 1000)}-{uuid.uuid4().hex[:6]}.wav"
    action = EMOTION_ACTION_MAP.get(emotion, "salute")
    entry = {
        "id": audio_id,
        "bytes": audio_bytes,
        "content_type": "audio/wav",
        "text": text,
        "duration_sec": duration_sec,
        "emotion": emotion,
        "action": action,
        "req_id": req_id,
        "play_order": play_order,
        "created_at": time.time(),
        "fetched": False,
        "fetched_at": None,
        "fetch_count": 0,
    }
    with state_lock:
        audio_registry[audio_id] = entry
        audio_order.append(audio_id)
        # Keep registry bounded
        while len(audio_registry) > 30:
            oldest = audio_order.popleft()
            if oldest != audio_id:
                audio_registry.pop(oldest, None)
    return audio_id


def forward_chat_to_notify(text: str) -> None:
    def _send() -> None:
        try:
            data = json.dumps({"text": text}, ensure_ascii=False).encode("utf-8")
            req = urllib.request.Request(
                f"{NOTIFY_URL}/chat",
                data=data,
                headers={"Content-Type": "application/json; charset=utf-8"},
                method="POST",
            )
            with urllib.request.urlopen(req, timeout=10):
                pass
        except Exception as exc:
            print(f"[ADAPTER] Forward chat to /chat failed: {exc}", flush=True)

    threading.Thread(target=_send, daemon=True).start()


class AdapterHandler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"

    def _add_cors_headers(self) -> None:
        self.send_header("Access-Control-Allow-Origin", "*")
        self.send_header("Access-Control-Allow-Methods", "GET, POST, OPTIONS")
        self.send_header("Access-Control-Allow-Headers", "Content-Type, Range")
        self.send_header("Access-Control-Expose-Headers", "Content-Length, Content-Range, Accept-Ranges")

    def _send_json(self, code: int, payload: Any) -> None:
        raw = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        self.send_response(code)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(raw)))
        self._add_cors_headers()
        self.end_headers()
        self.wfile.write(raw)

    def _read_json(self) -> dict[str, Any]:
        length = int(self.headers.get("Content-Length", "0"))
        if length <= 0:
            return {}
        raw = self.rfile.read(length).decode("utf-8", errors="replace")
        try:
            parsed = json.loads(raw)
            return parsed if isinstance(parsed, dict) else {}
        except json.JSONDecodeError:
            return {}

    def do_OPTIONS(self) -> None:
        self.send_response(204)
        self._add_cors_headers()
        self.send_header("Content-Length", "0")
        self.end_headers()

    def do_GET(self) -> None:
        path = self.path.split("?", 1)[0]

        if path == "/plugins/claw-sama/events":
            client_q: queue.Queue[bytes | None] = queue.Queue(maxsize=100)
            with state_lock:
                sse_clients.append(client_q)
                count = len(sse_clients)
            print(f"[ADAPTER] SSE client connected (total={count})", flush=True)
            self.send_response(200)
            self.send_header("Content-Type", "text/event-stream; charset=utf-8")
            self.send_header("Cache-Control", "no-cache")
            self.send_header("Connection", "keep-alive")
            self._add_cors_headers()
            self.end_headers()
            try:
                self.wfile.write(b": connected\n\n")
                self.wfile.flush()
                while True:
                    try:
                        frame = client_q.get(timeout=15)
                        if frame is None:
                            break
                        self.wfile.write(frame)
                        self.wfile.flush()
                    except queue.Empty:
                        self.wfile.write(b": ping\n\n")
                        self.wfile.flush()
            except (BrokenPipeError, ConnectionResetError, ConnectionAbortedError, OSError):
                pass
            finally:
                with state_lock:
                    if client_q in sse_clients:
                        sse_clients.remove(client_q)
                    count = len(sse_clients)
                print(f"[ADAPTER] SSE client disconnected (total={count})", flush=True)
            return

        if path.startswith("/plugins/claw-sama/audio/"):
            audio_id = path.rsplit("/", 1)[-1]
            with state_lock:
                entry = audio_registry.get(audio_id)
                if entry is not None:
                    now = time.time()
                    if not entry["fetched"]:
                        entry["fetched"] = True
                        entry["fetched_at"] = now
                    entry["fetch_count"] += 1
                    data = entry["bytes"]
                    content_type = entry["content_type"]
                    meta = {
                        "id": audio_id,
                        "req_id": entry["req_id"],
                        "play_order": entry["play_order"],
                        "fetched_at": entry["fetched_at"],
                        "duration_sec": entry["duration_sec"],
                        "emotion": entry["emotion"],
                        "action": entry["action"],
                        "text": entry["text"],
                    }
                    recent_sync_events.append(meta)
                else:
                    data = None
                    content_type = "audio/wav"
                    meta = None
            if data is None:
                self._send_json(404, {"error": "audio not found"})
                return
            print(
                f"[ADAPTER | #{meta['req_id']} order={meta['play_order']}] AUDIO_FETCH ts={meta['fetched_at']:.3f} "
                f"id={audio_id} bytes={len(data)} dur={meta['duration_sec']}s action={meta['action']} text={meta['text']!r}",
                flush=True,
            )
            self.send_response(200)
            self.send_header("Content-Type", content_type)
            self.send_header("Content-Length", str(len(data)))
            self.send_header("Accept-Ranges", "bytes")
            self.send_header("Cache-Control", "no-store")
            self._add_cors_headers()
            self.end_headers()
            self.wfile.write(data)
            return

        if path == "/plugins/claw-sama/settings":
            settings = load_settings()
            settings["moodIndex"] = current_mood
            self._send_json(200, settings)
            return

        if path == "/plugins/claw-sama/voice":
            self._send_json(200, voice_settings_payload())
            return

        if path == "/plugins/claw-sama/camera":
            cam = load_camera_state()
            self._send_json(200, {"camera": cam})
            return

        if path == "/plugins/claw-sama/model/list":
            self._send_json(200, {"models": []})
            return

        if path == "/plugins/claw-sama/dance/list":
            self._send_json(200, {"dances": []})
            return

        if path == "/plugins/claw-sama/history":
            self._send_json(200, {"messages": []})
            return

        if path == "/plugins/claw-sama/persona":
            self._send_json(200, read_persona_files())
            return

        if path.startswith("/plugins/claw-sama/persona/generate/"):
            request_id = path.rsplit("/", 1)[-1]
            payload = get_persona_request(request_id)
            if payload is None:
                self._send_json(404, {"ok": False, "error": "persona request not found", "request_id": request_id})
            else:
                self._send_json(200, payload)
            return

        if path == "/plugins/claw-sama/mood":
            self._send_json(200, {"moodIndex": current_mood})
            return

        if path == "/adapter/health":
            settings = load_settings()
            imp_em = str(settings.get("importantEmotion", "surprised")).strip().lower()
            if imp_em not in EMOTION_ACTION_MAP:
                imp_em = "surprised"
            with state_lock:
                sse_count = len(sse_clients)
                last_fetch = dict(recent_sync_events[-1]) if recent_sync_events else {}
                events_list = list(recent_sync_events)
                acks_list = list(recent_action_acks)
            self._send_json(
                200,
                {
                    "status": "ok",
                    "host": HOST,
                    "port": PORT,
                    "sse_clients": sse_count,
                    "settings_path": str(SETTINGS_PATH),
                    "persona_queue_dir": str(PERSONA_QUEUE_DIR),
                    "camera_state_path": str(CAMERA_STATE_PATH),
                    "camera_state": load_camera_state(),
                    "hide_ui": bool(load_settings().get("hideUI", False)),
                    "model_path": settings.get("modelPath", "/model1.vrm"),
                    "supported_actions": sorted(ALL_ACTIONS),
                    "dance_actions": sorted(DANCE_ACTIONS),
                    "important_config": {
                        "emotion": imp_em,
                        "action": EMOTION_ACTION_MAP[imp_em],
                        "mood_delta": int(settings.get("importantMoodDelta", 2)),
                    },
                    "last_audio_fetch": last_fetch,
                    "recent_audio_fetches": events_list,
                    "recent_action_acks": acks_list,
                },
            )
            return

        if path.startswith("/adapter/audio_status/"):
            audio_id = path.rsplit("/", 1)[-1]
            with state_lock:
                entry = audio_registry.get(audio_id)
                if entry is None:
                    found = False
                    payload = None
                else:
                    found = True
                    payload = {
                        "id": audio_id,
                        "fetched": entry["fetched"],
                        "fetched_at": entry["fetched_at"],
                        "fetch_count": entry["fetch_count"],
                        "duration_sec": entry["duration_sec"],
                        "emotion": entry["emotion"],
                        "action": entry["action"],
                    }
            if not found:
                self._send_json(404, {"error": "audio not found"})
                return
            self._send_json(200, payload)
            return

        self._send_json(404, {"error": "not found", "path": path})

    def do_POST(self) -> None:
        global current_mood
        path = self.path.split("?", 1)[0]
        body = self._read_json()

        if path == "/adapter/speak":
            text = str(body.get("text", "")).strip()
            wav_path = str(body.get("wav_path", "")).strip()
            duration_sec = float(body.get("duration_sec", 0.0))
            priority = str(body.get("priority", "normal")).strip().lower()
            raw_emotion = str(body.get("emotion", "")).strip().lower()
            raw_action = str(body.get("action", "")).strip()
            mute_bgm = bool(body.get("mute_bgm", True))
            is_important = priority in IMPORTANT_ALIASES or raw_emotion in IMPORTANT_ALIASES or bool(body.get("important"))
            settings = load_settings()

            if is_important:
                priority = "important"
                imp_em = str(settings.get("importantEmotion", "surprised")).strip().lower()
                emotion = raw_emotion if raw_emotion in EMOTION_ACTION_MAP else (imp_em if imp_em in EMOTION_ACTION_MAP else "surprised")
            else:
                priority = "normal"
                emotion = raw_emotion if raw_emotion in EMOTION_ACTION_MAP else ("neutral" if raw_action == "idle_loop" else "greeting")

            direct_action = raw_action if raw_action in ALL_ACTIONS else None
            action = direct_action if direct_action else EMOTION_ACTION_MAP[emotion]
            is_dance = action in DANCE_ACTIONS
            req_id = body.get("req_id")
            play_order = body.get("play_order")

            if not text or not wav_path or not os.path.isfile(wav_path):
                self._send_json(400, {"error": "missing valid text or wav_path"})
                return

            sse_count = get_sse_client_count()
            if sse_count <= 0:
                self._send_json(503, {"error": "no claw-sama SSE client connected", "sse_clients": 0})
                return

            audio_id = register_audio(wav_path, text, duration_sec, emotion, req_id, play_order)
            with state_lock:
                audio_registry[audio_id]["action"] = action
            audio_url = f"http://{HOST}:{PORT}/plugins/claw-sama/audio/{audio_id}"
            action_ts = time.time()
            emotion_dur_ms = max(4000 if is_important else 2500, int(duration_sec * 1000) + (2000 if is_important else 1200))

            if is_important:
                delta = int(settings.get("importantMoodDelta", 2))
                current_mood = max(0, min(100, current_mood + delta))
                broadcast_sse({"moodDelta": delta, "moodIndex": current_mood})

            # 1) Control SSE event triggers action/dance/idle IMMEDIATELY (zero 1s delay).
            ctrl_payload: dict[str, Any] = {
                "emotionDuration": emotion_dur_ms,
                "emotionIntensity": 1.0,
                "reqId": req_id,
                "playOrder": play_order,
            }
            if raw_emotion in EMOTION_ACTION_MAP or is_important or not direct_action:
                ctrl_payload["emotion"] = emotion
            if direct_action == "idle_loop":
                ctrl_payload["resetToIdle"] = True
                ctrl_payload["action"] = "idle_loop"
            elif is_dance:
                ctrl_payload["dance"] = action
                ctrl_payload["muteBgm"] = mute_bgm
            elif direct_action:
                ctrl_payload["action"] = direct_action
                ctrl_payload["actionForce"] = True
            broadcast_sse(ctrl_payload)

            # 2) Text + audio URL triggers real-time wlipsync audio playback & mouth animation.
            broadcast_sse(
                {
                    "text": text,
                    "audioUrl": audio_url,
                    "audioIndex": 0,
                    "sendFirstTts": True,
                }
            )
            # 3) Mark reply complete so bubble auto-hides cleanly after audio finishes.
            broadcast_sse({"replyDone": True})

            tag = "IMPORTANT_DISPATCH" if is_important else ("DANCE_DISPATCH" if is_dance else "SPEAK_DISPATCH")
            print(
                f"[ADAPTER | #{req_id} order={play_order}] {tag} ts={action_ts:.3f} "
                f"priority={priority} sse_clients={sse_count} emotion={emotion} action={action} "
                f"mute_bgm={mute_bgm if is_dance else 'n/a'} dur={duration_sec:.2f}s audio_id={audio_id} text={text!r}",
                flush=True,
            )
            self._send_json(
                200,
                {
                    "status": "dispatched",
                    "priority": priority,
                    "audio_id": audio_id,
                    "audio_url": audio_url,
                    "sse_clients": sse_count,
                    "emotion": emotion,
                    "action": action,
                    "is_dance": is_dance,
                    "mute_bgm": mute_bgm,
                    "dispatched_at": round(action_ts, 3),
                    "emotion_duration_ms": emotion_dur_ms,
                },
            )
            return

        if path == "/adapter/reset_idle":
            broadcast_sse({"resetToIdle": True, "reqId": body.get("req_id"), "playOrder": body.get("play_order")})
            self._send_json(200, {"status": "ok"})
            return

        if path == "/plugins/claw-sama/action_ack":
            ack = {
                "kind": body.get("kind"),
                "name": body.get("name"),
                "req_id": body.get("req_id"),
                "play_order": body.get("play_order"),
                "mute_bgm": body.get("mute_bgm"),
                "client_ts": body.get("client_ts"),
                "server_ts": round(time.time(), 3),
            }
            with state_lock:
                recent_action_acks.append(ack)
            print(
                f"[ADAPTER | #{ack['req_id']} order={ack['play_order']}] ACTION_ACK ts={ack['server_ts']:.3f} "
                f"kind={ack['kind']} name={ack['name']} mute_bgm={ack['mute_bgm']}",
                flush=True,
            )
            self._send_json(200, {"ok": True})
            return

        if path == "/adapter/clear":
            broadcast_sse({"clearText": True})
            self._send_json(200, {"status": "ok"})
            return

        if path == "/plugins/claw-sama/settings":
            updated = save_settings(body)
            print(f"[ADAPTER] Settings updated: {body}", flush=True)
            if "hideUI" in body:
                broadcast_sse({"uiControl": {"hideUI": bool(updated["hideUI"])}})
            self._send_json(200, updated)
            return

        if path == "/plugins/claw-sama/camera":
            try:
                saved = save_camera_state(body)
                self._send_json(200, {"ok": True, "camera": saved})
            except Exception as exc:
                self._send_json(400, {"ok": False, "error": str(exc)})
            return

        if path == "/adapter/ui":
            # Control UI visibility / settings panel / camera reset over SSE
            ctrl: dict[str, Any] = {}
            if "hideUI" in body:
                updated = save_settings({"hideUI": bool(body["hideUI"])})
                ctrl["hideUI"] = bool(updated["hideUI"])
            if "settingsOpen" in body:
                ctrl["settingsOpen"] = bool(body["settingsOpen"])
            if body.get("toggleSettings"):
                ctrl["toggleSettings"] = True
            if body.get("resetCamera"):
                if CAMERA_STATE_PATH.is_file():
                    try:
                        # Reset by writing null/deleting? Never delete files! Write {"reset": true} marker instead.
                        CAMERA_STATE_PATH.write_text('{"reset": true}\n', encoding="utf-8")
                    except Exception:
                        pass
                ctrl["resetCamera"] = True
            delivered = broadcast_sse({"uiControl": ctrl})
            print(f"[ADAPTER] UI control dispatched: {ctrl} (sse_clients={delivered})", flush=True)
            self._send_json(200, {"ok": True, "uiControl": ctrl, "sse_clients": delivered})
            return

        if path == "/plugins/claw-sama/voice":
            self._send_json(200, save_voice_settings(body))
            return

        if path == "/plugins/claw-sama/local-models":
            endpoint = str(body.get("endpoint") or "").strip()
            api_key = str(body.get("apiKey") or "").strip()
            if not api_key:
                api_key = str(load_settings().get("localApiKey") or "").strip()
            try:
                models = fetch_local_models(endpoint, api_key)
                self._send_json(200, {"ok": True, "models": models})
            except RuntimeError as exc:
                self._send_json(200, {"ok": False, "models": [], "error": str(exc)})
            return

        if path == "/plugins/claw-sama/preview":
            # Speak a sample line through notify_server with the chosen engine.
            provider = str(body.get("provider") or voice_settings_payload()["provider"]).strip().lower()
            engine_map = {"gpt_sovits": "gpt_sovits", "voicevox": "voicevox",
                          "qwen": "qwen", "edge": "edge_tts", "windows": "windows"}
            _s = load_settings()
            _name = str(_s.get("companionName") or _s.get("characterName") or "냥냥").strip() or "냥냥"
            _call = str(_s.get("userCallName") or "SoUL 대표님").strip() or "SoUL 대표님"
            text = str(body.get("text") or f"{_call}, 안녕하세요. {_name}이에요.").strip()
            payload: dict[str, Any] = {"text": text, "engine": engine_map.get(provider, "gpt_sovits")}
            if body.get("voice"):
                payload["voice"] = str(body["voice"])
            try:
                req = urllib.request.Request(
                    NOTIFY_URL + "/notify",
                    data=json.dumps(payload, ensure_ascii=False).encode("utf-8"),
                    headers={"Content-Type": "application/json; charset=utf-8"},
                    method="POST",
                )
                with urllib.request.urlopen(req, timeout=10) as resp:
                    result = json.loads(resp.read().decode("utf-8", errors="replace"))
                self._send_json(200, {"ok": True, "queued": result.get("id")})
            except Exception as exc:
                self._send_json(200, {"ok": False, "error": str(exc)})
            return

        if path == "/plugins/claw-sama/persona/screenshot":
            try:
                meta = save_latest_screenshot(_decode_png_data_url(body.get("image", "")))
                self._send_json(200, {"ok": True, **meta})
            except ValueError as exc:
                self._send_json(400, {"ok": False, "error": str(exc)})
            return

        if path == "/plugins/claw-sama/persona/generate":
            try:
                self._send_json(202, create_persona_request(body))
            except ValueError as exc:
                self._send_json(400, {"ok": False, "error": str(exc)})
            return

        if path == "/adapter/persona/result":
            try:
                self._send_json(200, submit_persona_result(body))
            except ValueError as exc:
                self._send_json(400, {"ok": False, "error": str(exc)})
            return

        if path == "/plugins/claw-sama/persona":
            try:
                self._send_json(200, save_persona_files(body))
            except ValueError as exc:
                self._send_json(400, {"ok": False, "error": str(exc)})
            return

        if path == "/plugins/claw-sama/mood/adjust":
            delta = int(body.get("delta", 0))
            max_v = int(body.get("max", 100))
            current_mood = max(0, min(max_v, current_mood + delta))
            broadcast_sse({"moodDelta": delta, "moodIndex": current_mood})
            self._send_json(200, {"moodIndex": current_mood})
            return

        if path == "/plugins/claw-sama/chat":
            msg = str(body.get("message", "") or body.get("text", "")).strip()
            if msg:
                forward_chat_to_notify(msg)
            self._send_json(200, {"ok": True})
            return

        if path in (
            "/plugins/claw-sama/session/memo",
            "/plugins/claw-sama/context/clear",
            "/plugins/claw-sama/touch",
            "/plugins/claw-sama/screen/observe",
        ):
            self._send_json(200, {"ok": True})
            return

        self._send_json(404, {"error": "not found", "path": path})

    def log_message(self, format: str, *args: Any) -> None:
        # Keep logs focused on SSE/audio/sync events
        if "/adapter/audio_status/" in (args[0] if args else ""):
            return
        print(f"[ADAPTER-HTTP] {self.address_string()} - {format % args}", flush=True)


def main() -> None:
    if not SETTINGS_PATH.is_file():
        save_settings({})
    server = ThreadingHTTPServer((HOST, PORT), AdapterHandler)
    print(
        f"[ADAPTER] Claw Sama standalone adapter listening on http://{HOST}:{PORT} | "
        f"notify={NOTIFY_URL} | settings={SETTINGS_PATH}",
        flush=True,
    )
    server.serve_forever()


if __name__ == "__main__":
    main()
