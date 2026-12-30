"""Companion Voice Notification Server (GPT-SoVITS / Edge TTS / Windows SAPI5 / VOICEVOX).

Endpoints:
  POST /to-muse/enqueue - Silently queue a structured task for Muse (persona_generate)
  GET  /health  - Server health, GPT-SoVITS/VOICEVOX status, queue status, last & recent events
  POST /notify  - Speak text sequentially (FIFO queue, no overlap):
                  JSON {"text": "...", "engine": "gpt_sovits|default|edge_tts|voicevox", "speaker": 3, "voice": "..."}
                  or plain text (UTF-8)

Usage:
  <Open-LLM-VTuber .venv python.exe> notify_server.py
"""

from __future__ import annotations

import asyncio
import collections
import json
import os
import queue
import random
import shutil
import re
import struct
import subprocess
import tempfile
import threading
import time
import urllib.parse
import urllib.request
import wave
import winsound
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Any

import edge_tts
import companion_tools
import asr_service

HOST = "127.0.0.1"
TAILSCALE_HOST = os.environ.get("TAILSCALE_HOST", "")
PORT = int(os.environ.get("NOTIFY_PORT", "18765"))
TO_MUSE_QUEUE_PATH = os.environ.get(
    "TO_MUSE_QUEUE_PATH",
    os.path.join(os.path.dirname(os.path.abspath(__file__)), "to_muse_queue.json"),
)
to_muse_lock = threading.Lock()


def _load_to_muse_data() -> dict[str, Any]:
    try:
        with open(TO_MUSE_QUEUE_PATH, "r", encoding="utf-8") as f:
            data = json.load(f)
            if isinstance(data, dict) and isinstance(data.get("messages"), list):
                return data
    except Exception:
        pass
    return {"next_id": 1, "messages": []}


def _save_to_muse_data(data: dict[str, Any]) -> None:
    tmp = TO_MUSE_QUEUE_PATH + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False, indent=2)
    os.replace(tmp, TO_MUSE_QUEUE_PATH)


def enqueue_to_muse(text: str, msg_type: str = "relay") -> dict[str, Any]:
    with to_muse_lock:
        data = _load_to_muse_data()
        msg_id = int(data.get("next_id", 1))
        msg = {
            "id": msg_id,
            "type": msg_type,
            "text": text,
            "timestamp": time.strftime("%Y-%m-%dT%H:%M:%S+09:00"),
            "acked": False,
        }
        data["next_id"] = msg_id + 1
        data["messages"].append(msg)
        _save_to_muse_data(data)
    print(f"[TO-MUSE] Enqueued id={msg_id} type={msg_type} text={text!r}", flush=True)
    return msg


def is_to_muse_acked(msg_id: int) -> bool:
    with to_muse_lock:
        data = _load_to_muse_data()
        for m in data.get("messages", []):
            if int(m.get("id", 0)) == int(msg_id):
                return bool(m.get("acked"))
    return True


def get_to_muse_messages(since: int = 0) -> list[dict[str, Any]]:
    with to_muse_lock:
        data = _load_to_muse_data()
        return [
            {
                "id": m["id"],
                "type": m.get("type", "relay"),
                "text": m["text"],
                "timestamp": m["timestamp"],
            }
            for m in data.get("messages", [])
            if not m.get("acked") and int(m.get("id", 0)) > since
        ]


def ack_to_muse_messages(ids: list[int]) -> int:
    id_set = {int(i) for i in ids}
    count = 0
    with to_muse_lock:
        data = _load_to_muse_data()
        for m in data.get("messages", []):
            if int(m.get("id", 0)) in id_set and not m.get("acked"):
                m["acked"] = True
                m["acked_at"] = time.strftime("%Y-%m-%dT%H:%M:%S+09:00")
                count += 1
        if count > 0:
            _save_to_muse_data(data)
    print(f"[TO-MUSE] Acked {count} messages: {sorted(id_set)}", flush=True)
    return count
DEFAULT_VOICE = os.environ.get("NOTIFY_VOICE", "ko-KR-SunHiNeural")
DEFAULT_ENGINE = os.environ.get("NOTIFY_DEFAULT_ENGINE", "edge_tts").lower()

GPT_SOVITS_URL = os.environ.get("GPT_SOVITS_URL", "http://127.0.0.1:9880").rstrip("/")
GPT_SOVITS_REF_AUDIO = os.environ.get(
    "GPT_SOVITS_REF_AUDIO",
    os.path.join(os.path.dirname(os.path.abspath(__file__)), "downloads", "zundamon_ref_normal.wav"),
)
GPT_SOVITS_PROMPT_TEXT = os.environ.get(
    "GPT_SOVITS_PROMPT_TEXT",
    "こんにちは、ずんだもんなのだ！今日も元気に、いろいろなことを一緒に進めていくのだ。",
)
GPT_SOVITS_PROMPT_LANG = os.environ.get("GPT_SOVITS_PROMPT_LANG", "ja")
GPT_SOVITS_TEXT_LANG = os.environ.get("GPT_SOVITS_TEXT_LANG", "ko")

CLAW_SAMA_ADAPTER_URL = os.environ.get("CLAW_SAMA_ADAPTER_URL", "http://127.0.0.1:18789").rstrip("/")
DEFAULT_EMOTIONS = ["greeting", "happy", "relaxed"]
IMPORTANT_PRIORITY_ALIASES = {"important", "high", "urgent", "critical"}
IMPORTANT_DEFAULT_EMOTION = os.environ.get("IMPORTANT_EMOTION", "surprised").lower()
emotion_cycle_idx = 0

VOICEVOX_URL = os.environ.get("VOICEVOX_URL", "http://127.0.0.1:50021").rstrip("/")
VOICEVOX_DEFAULT_SPEAKER = int(os.environ.get("VOICEVOX_SPEAKER", "3"))  # ずんだもん (ノーマル)

OLLAMA_CHAT_URL = os.environ.get("OLLAMA_URL", "http://127.0.0.1:11434/v1/chat/completions")
OLLAMA_MODEL = os.environ.get("OLLAMA_MODEL", "qwen2.5:latest")
CHARACTER_NAME = os.environ.get("CHARACTER_NAME", "냥냥")
SETTINGS_PATH = os.environ.get(
    "CLAW_SAMA_SETTINGS_PATH",
    os.path.join(os.path.dirname(os.path.abspath(__file__)), "claw_sama_settings.json"),
)
DEFAULT_IDLE_ENABLED = True
DEFAULT_IDLE_INTERVAL_SEC = 300  # 5 minutes

HANGUL_RE = re.compile(r"[\uac00-\ud7a3]")

speech_queue: queue.PriorityQueue[tuple[int, int, dict[str, Any]]] = queue.PriorityQueue()
_queue_seq = 0
_queue_seq_lock = threading.Lock()


def enqueue_speech(job: dict[str, Any]) -> None:
    global _queue_seq
    src = job.get("source", "notify")
    rank = 0 if src == "notify" else (1 if src == "chat" else 2)
    with _queue_seq_lock:
        _queue_seq += 1
        seq = _queue_seq
    speech_queue.put((rank, seq, job))


def sanitize_korean_reply(text: str) -> str:
    # Replace common Cyrillic lookalikes accidentally emitted by qwen2.5
    text = text.translate(str.maketrans({"а": "아", "е": "에", "о": "오", "р": "르", "с": "스", "х": "크", "А": "아", "Е": "에", "О": "오"}))
    # Keep Hangul, ASCII letters/digits, spaces, and basic punctuation/units (° % ℃ / + - : , .)
    text = re.sub(r"[^\uac00-\ud7a3A-Za-z0-9\s.,!?~'\"()\-:;°%℃/+]", "", text)
    text = re.sub(r"\s+", " ", text).strip()
    return text
state_lock = threading.Lock()
playback_lock = threading.Lock()
last_event: dict[str, Any] = {}
recent_events: collections.deque[dict[str, Any]] = collections.deque(maxlen=50)
total_played = 0
play_order_counter = 0
req_counter = 0
req_lock = threading.Lock()

# Idle mode & priority yielding state
idle_cancel_event = threading.Event()
idle_trigger_event = threading.Event()
idle_trigger_force = False
agent_generation = 0
last_notify_at = time.time()
last_idle_at = 0.0
idle_in_flight = False
current_playing_source: str | None = None
last_idle_skip_reason: str = ""
last_ollama_error_log_at: float = 0.0
recent_idle_texts: collections.deque[str] = collections.deque(maxlen=10)
idle_total_played = 0
active_sapi_proc: subprocess.Popen[str] | None = None
chat_history: collections.deque[dict[str, str]] = collections.deque(maxlen=12)
chat_in_flight = False
_recent_chat_texts: dict[str, float] = {}
DEFAULT_CHAT_ENABLED = True


def load_settings() -> dict[str, Any]:
    try:
        with open(SETTINGS_PATH, "r", encoding="utf-8") as f:
            data = json.load(f)
            if isinstance(data, dict):
                return data
    except Exception:
        pass
    return {}


def save_settings_patch(patch: dict[str, Any]) -> dict[str, Any]:
    data = load_settings()
    data.update(patch)
    tmp_path = SETTINGS_PATH + ".tmp"
    with open(tmp_path, "w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False, indent=2)
    os.replace(tmp_path, SETTINGS_PATH)
    return data


DEFAULT_USER_CALL_NAME = os.environ.get("USER_CALL_NAME", "SoUL 대표님")


def get_names(s: dict[str, Any] | None = None) -> tuple[str, str]:
    """(Companion name, user call name) from settings.

    companionName (synced with legacy characterName) is what the Companion
    calls itself; userCallName is how it addresses the user. Both are set
    at first-run onboarding and editable in Settings > Persona > Name
    settings. Empty values fall back to the historical defaults so an
    install that has not finished onboarding behaves as before.
    """
    if s is None:
        s = load_settings()
    name = str(s.get("companionName") or s.get("characterName") or CHARACTER_NAME).strip() or CHARACTER_NAME
    call = str(s.get("userCallName") or DEFAULT_USER_CALL_NAME).strip() or DEFAULT_USER_CALL_NAME
    return name, call


def get_local_config() -> dict[str, Any]:
    """Local / OpenAI-compatible model routing (settings: localProvider,
    localEndpoint, localApiKey, localModel). Ollama, LM Studio, llama.cpp,
    vLLM, Jan, KoboldCpp, text-generation-webui and cloud OpenAI-compatible
    APIs all share POST {endpoint}/chat/completions."""
    s = load_settings()
    endpoint = str(s.get("localEndpoint") or "").strip().rstrip("/")
    if not endpoint:
        endpoint = OLLAMA_CHAT_URL.rsplit("/chat/completions", 1)[0]
    if endpoint.endswith("/chat/completions"):
        chat_url = endpoint
        base = endpoint.rsplit("/chat/completions", 1)[0]
    else:
        if not endpoint.endswith("/v1"):
            endpoint = endpoint + "/v1"
        base = endpoint
        chat_url = endpoint + "/chat/completions"
    model = str(s.get("localModel") or s.get("chatModel") or s.get("idleModel") or OLLAMA_MODEL).strip() or OLLAMA_MODEL
    api_key = str(s.get("localApiKey") or os.environ.get("LOCAL_API_KEY") or "").strip()
    return {
        "provider": str(s.get("localProvider") or "ollama").strip().lower(),
        "base": base,
        "chat_url": chat_url,
        "model": model,
        "api_key": api_key,
    }


def local_chat_completion(messages: list[dict[str, str]], temperature: float = 0.6,
                          max_tokens: int = 180, timeout: int = 60) -> str:
    cfg = get_local_config()
    payload = {"model": cfg["model"], "messages": messages,
               "temperature": temperature, "max_tokens": max_tokens}
    headers = {"Content-Type": "application/json; charset=utf-8"}
    if cfg["api_key"]:
        headers["Authorization"] = f"Bearer {cfg['api_key']}"
    req = urllib.request.Request(
        cfg["chat_url"],
        data=json.dumps(payload, ensure_ascii=False).encode("utf-8"),
        headers=headers, method="POST",
    )
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        result = json.loads(resp.read().decode("utf-8"))
    return result["choices"][0]["message"]["content"].strip()


TTS_ENGINES = ("gpt_sovits", "voicevox", "qwen", "edge_tts", "windows")


def get_tts_config() -> dict[str, Any]:
    """TTS selection from settings (ttsProvider etc.), env defaults otherwise."""
    s = load_settings()
    provider = str(s.get("ttsProvider") or "").strip().lower()
    engine_map = {"gpt_sovits": "gpt_sovits", "voicevox": "voicevox", "qwen": "qwen",
                  "edge": "edge_tts", "edge_tts": "edge_tts", "windows": "windows"}
    engine = engine_map.get(provider, "")
    if engine not in TTS_ENGINES:
        engine = DEFAULT_ENGINE if DEFAULT_ENGINE in TTS_ENGINES else "gpt_sovits"
    if engine == "qwen":
        voice = str(s.get("qwenVoice") or s.get("ttsVoice") or "Cherry").strip()
        if "Neural" in voice:
            voice = "Cherry"
    else:
        voice = str(s.get("edgeVoice") or s.get("ttsVoice") or DEFAULT_VOICE).strip()
        if "Neural" not in voice:
            voice = DEFAULT_VOICE
    try:
        speaker = int(s.get("voicevoxSpeaker", VOICEVOX_DEFAULT_SPEAKER) or VOICEVOX_DEFAULT_SPEAKER)
    except (TypeError, ValueError):
        speaker = VOICEVOX_DEFAULT_SPEAKER
    return {
        "engine": engine,
        "voice": voice,
        "speaker": speaker,
        "gpt_url": str(s.get("gptSovitsUrl") or GPT_SOVITS_URL).strip().rstrip("/"),
        "ref_audio_path": str(s.get("gptRefAudio") or GPT_SOVITS_REF_AUDIO).strip(),
        "prompt_text": str(s.get("gptPromptText") or GPT_SOVITS_PROMPT_TEXT),
        "prompt_lang": str(s.get("gptPromptLang") or GPT_SOVITS_PROMPT_LANG).strip(),
        "text_lang": str(s.get("gptTextLang") or GPT_SOVITS_TEXT_LANG).strip(),
        "qwen_key": str(s.get("qwenKey") or os.environ.get("DASHSCOPE_API_KEY") or "").strip(),
        "qwen_model": str(s.get("qwenModel") or "qwen3-tts-flash").strip(),
    }


def get_default_engine() -> str:
    return get_tts_config()["engine"]


def get_idle_config() -> dict[str, Any]:
    s = load_settings()
    enabled = bool(s.get("idleEnabled", DEFAULT_IDLE_ENABLED))
    try:
        interval_sec = max(10, int(s.get("idleIntervalSec", DEFAULT_IDLE_INTERVAL_SEC)))
    except (TypeError, ValueError):
        interval_sec = DEFAULT_IDLE_INTERVAL_SEC
    model = get_local_config()["model"]
    char_name, user_call = get_names(s)
    return {
        "enabled": enabled,
        "interval_sec": interval_sec,
        "model": model,
        "character_name": char_name,
        "user_call_name": user_call,
    }


def check_ollama_online() -> bool:
    try:
        cfg = get_local_config()
        headers = {}
        if cfg["api_key"]:
            headers["Authorization"] = f"Bearer {cfg['api_key']}"
        req = urllib.request.Request(f"{cfg['base']}/models", headers=headers, method="GET")
        with urllib.request.urlopen(req, timeout=2) as resp:
            return resp.status == 200
    except Exception:
        return False


# --- Idle lines: curated Korean pool (2026-12-30) ---
# Ollama free generation looped on one topic ("member education plan") and mixed
# in Chinese/emoji, so idle lines now rotate through a fixed pool instead.
# Shuffle-bag: every line is used once before any repeat; no back-to-back repeat.
_IDLE_POOL_COMMON = [
    "{user}, 물 한 잔 마시고 잠깐 쉬어가요.",
    "{user}, 어깨 한번 쭉 펴고 스트레칭해요.",
    "{user}, 오늘도 차분하게 잘 가고 있어요.",
    "{user}, 눈 잠깐 감고 깊게 숨 쉬어봐요.",
    "{user}, 좋아하는 음악 한 곡 틀어볼까요?",
    "{user}, 자세 바로 하고 허리 펴봐요.",
    "{user}, 커피 한 모금 어때요, 너무 늦지 않게요.",
    "{user}, 창밖 한번 보고 기분 환기해요.",
    "{user}, 오늘 채널 반응도 슬쩍 확인해봐요.",
    "{user}, 무리하지 말고 속도 조절해요.",
    "{user}, 손목 살살 돌려서 풀어줘요.",
    "{user}, 지금 이 페이스면 충분해요.",
    "{user}, 잠깐 일어나서 한 바퀴 걸어봐요.",
    "{user}, 목이 마르면 물부터 챙겨요.",
    "{user}, 오늘 할 일 하나씩 지워나가요.",
    "{user}, 좋은 아이디어는 쉬는 중에 와요.",
    "{user}, 화면에서 눈 떼고 멀리 봐요.",
    "{user}, 응원하고 있어요, 천천히 가요.",
    "{user}, 간식 하나 먹고 힘내요.",
    "{user}, 오늘 날씨에 맞는 옷 챙겼어요?",
    "{user}, 플레이리스트 하나 골라볼까요?",
    "{user}, 집중 잘 되고 있어요, 이대로 가요.",
    "{user}, 잠깐 멍 때리는 것도 일이에요.",
    "{user}, 허리 아프기 전에 자세 바꿔요.",
    "{user}, 오늘도 멋진 하루 만들고 있어요.",
    "{user}, 물 마시는 거 잊지 마세요.",
    "{user}, 숨 한번 고르고 다시 시작해요.",
    "{user}, 작은 성과도 꼭 챙겨서 기뻐해요.",
    "{user}, 좋아하는 곡 볼륨 살짝 올려봐요.",
    "{user}, 오늘 컨디션 어때요, 무리 없어요?",
    "{user}, 잠깐 쉬면 다음 집중이 더 잘돼요.",
    "{user}, 제가 옆에서 계속 지켜볼게요.",
    "{user}, 오늘 기분 좋은 일 하나 떠올려봐요.",
    "{user}, 발목 살살 돌려서 풀어줘요.",
    "{user}, 좋아하는 간식 냉장고에 있어요?",
    "{user}, 잠깐 창문 열고 환기해봐요.",
    "{user}, 오늘도 제가 응원단장이에요.",
    "{user}, 리듬 타면서 가볍게 몸 흔들어봐요.",
]
_IDLE_POOL_MORNING = [
    "{user}, 좋은 아침이에요, 오늘도 가볍게 시작해요.",
    "{user}, 아침 공기 마시고 정신 차려봐요.",
    "{user}, 오늘 첫 곡은 뭐로 틀까요?",
    "{user}, 아침 식사는 챙겼어요?",
]
_IDLE_POOL_AFTERNOON = [
    "{user}, 오후도 힘내요, 졸리면 잠깐 걸어요.",
    "{user}, 점심 맛있게 먹었어요?",
    "{user}, 오후 햇살 좋을 때 창가 봐요.",
    "{user}, 나른하면 물 한 잔이 약이에요.",
]
_IDLE_POOL_EVENING = [
    "{user}, 저녁이에요, 오늘 하루 수고했어요.",
    "{user}, 저녁 식사는 뭐 드실 거예요?",
    "{user}, 하루 마무리 전에 가볍게 정리해요.",
    "{user}, 밤 작업은 무리하지 않게 해요.",
]
_IDLE_POOL_NIGHT = [
    "{user}, 늦은 시간이에요, 슬슬 쉬는 게 어때요?",
    "{user}, 밤에는 눈이 더 피곤해요, 조심해요.",
    "{user}, 자기 전에 물 한 잔 마셔요.",
    "{user}, 오늘은 이쯤에서 마무리해도 좋아요.",
]
_IDLE_BANNED = ("멤버", "교육", "훈련", "팀원", "개인화", "고객 만족", "계획으로 가보")
_idle_bag: list[str] = []
_idle_bag_lock = threading.Lock()
_idle_last_text = ""


def _idle_pool_for_now() -> list[str]:
    hour = time.localtime().tm_hour
    if 5 <= hour < 11:
        extra = _IDLE_POOL_MORNING
    elif 11 <= hour < 17:
        extra = _IDLE_POOL_AFTERNOON
    elif 17 <= hour < 23:
        extra = _IDLE_POOL_EVENING
    else:
        extra = _IDLE_POOL_NIGHT
    return list(_IDLE_POOL_COMMON) + list(extra)


def _valid_idle_text(text: str) -> bool:
    if not (15 <= len(text) <= 60):
        return False
    if any(w in text for w in _IDLE_BANNED):
        return False
    # Korean only apart from the latin in the call name: reject CJK/kana/emoji.
    if re.search(r"[\u4e00-\u9fff\u3040-\u30ff\U0001f300-\U0001faff\u2600-\u27bf]", text):
        return False
    return bool(HANGUL_RE.search(text))


def generate_idle_sentence_ollama(model: str, char_name: str, recent: list[str], user_call: str = DEFAULT_USER_CALL_NAME) -> str:
    # Name kept for call-site compatibility; no longer calls Ollama (2026-12-30).
    global _idle_last_text
    recent_set = set(recent or [])
    with _idle_bag_lock:
        for _ in range(3):
            if not _idle_bag:
                bag = _idle_pool_for_now()
                random.shuffle(bag)
                # Avoid the same line right after a refill boundary.
                if bag and bag[-1].format(user=user_call) == _idle_last_text and len(bag) > 1:
                    bag[-1], bag[0] = bag[0], bag[-1]
                _idle_bag.extend(bag)
            while _idle_bag:
                text = _idle_bag.pop().format(user=user_call)
                if text == _idle_last_text or text in recent_set:
                    continue
                if not _valid_idle_text(text):
                    continue
                _idle_last_text = text
                return text
    raise RuntimeError("idle pool exhausted")



def get_chat_config() -> dict[str, Any]:
    s = load_settings()
    enabled = bool(s.get("chatEnabled", DEFAULT_CHAT_ENABLED))
    model = get_local_config()["model"]
    char_name, user_call = get_names(s)
    main_brain = str(s.get("mainBrain") or "muse").strip().lower()
    if main_brain == "ollama":
        main_brain = "local"
    if main_brain not in ("muse", "gemini", "claude", "grok", "local"):
        main_brain = "muse"
    muse_ack_speech = bool(s.get("museAckSpeech", True))
    try:
        muse_fallback_sec = max(10, int(s.get("museFallbackSec", 90)))
    except (TypeError, ValueError):
        muse_fallback_sec = 90
    return {
        "enabled": enabled,
        "model": model,
        "character_name": char_name,
        "user_call_name": user_call,
        "main_brain": main_brain,
        "muse_ack_speech": muse_ack_speech,
        "muse_fallback_sec": muse_fallback_sec,
        "agent_timeout_sec": _agent_timeout_sec(s),
        "grok_api_key": str(s.get("grokApiKey") or os.environ.get("XAI_API_KEY") or "").strip(),
        "grok_model": str(s.get("grokModel") or "grok-4").strip() or "grok-4",
    }


def _agent_timeout_sec(s: dict[str, Any]) -> int:
    try:
        return max(15, int(s.get("agentTimeoutSec", 120)))
    except (TypeError, ValueError):
        return 120


def _schedule_muse_fallback(msg_id: int, user_text: str, cfg: dict[str, Any], hist_snapshot: list[dict[str, str]], gen: int) -> None:
    def _wait_and_fallback() -> None:
        global req_counter
        time.sleep(cfg["muse_fallback_sec"])
        if is_to_muse_acked(msg_id):
            return
        with state_lock:
            if agent_generation != gen:
                return
        print(f"[CHAT] Muse timeout ({cfg['muse_fallback_sec']}s) for msg_id={msg_id}; running Ollama fallback", flush=True)
        try:
            fb = generate_chat_reply_ollama(user_text, cfg["model"], cfg["character_name"], hist_snapshot, cfg.get("user_call_name") or DEFAULT_USER_CALL_NAME)
            reply = f"{cfg.get('user_call_name') or DEFAULT_USER_CALL_NAME}, 뮤즈 연결이 지연돼서 로컬로 먼저 답할게요. {fb}"
        except Exception as exc:
            print(f"[CHAT] Ollama fallback error: {exc}", flush=True)
            return
        with req_lock:
            req_counter += 1
            req_id = req_counter
            queued_at = time.time()
        enqueue_speech(
            {
                "id": req_id,
                "queued_at": queued_at,
                "text": reply,
                "voice": DEFAULT_VOICE,
                "engine": DEFAULT_ENGINE,
                "speaker": VOICEVOX_DEFAULT_SPEAKER,
                "ref_audio_path": GPT_SOVITS_REF_AUDIO,
                "prompt_text": GPT_SOVITS_PROMPT_TEXT,
                "prompt_lang": GPT_SOVITS_PROMPT_LANG,
                "text_lang": GPT_SOVITS_TEXT_LANG,
                "speed_factor": 1.0,
                "priority": "normal",
                "emotion": "relaxed",
                "action": "greeting",
                "mute_bgm": False,
                "stop_after": False,
                "source": "chat",
            }
        )

    threading.Thread(target=_wait_and_fallback, daemon=True).start()


def generate_chat_reply_ollama(user_text: str, model: str, char_name: str, history: list[dict[str, str]], user_call: str = DEFAULT_USER_CALL_NAME) -> str:
    system_prompt = (
        f"너는 {user_call}을(를) 보좌하는 귀엽고 든든한 AI 데스크톱 Companion '{char_name}'이야. "
        f"반드시 '{user_call}'이라는 호칭을 포함하고, 친근하고 자연스러운 한국어로 1~3문장 이내로 짧게 대답해줘. "
        "러시아어/중국어/일본어 문자는 절대 섞지 말고, 따옴표/이모지/마크다운 없이 말할 문장만 출력해."
    )
    messages: list[dict[str, str]] = [{"role": "system", "content": system_prompt}]
    messages.extend(history[-10:])
    messages.append({"role": "user", "content": user_text})
    reply = local_chat_completion(messages, temperature=0.6, max_tokens=180, timeout=60)
    reply = sanitize_korean_reply(reply.replace("\n", " ").strip().strip('"').strip("'").strip("「」"))
    if not reply:
        raise RuntimeError("Ollama returned empty chat reply")
    return reply



AGENT_LABELS = {"gemini": "제미나이", "claude": "클로드", "grok": "그록"}


def _agent_system_prompt(char_name: str, user_call: str = DEFAULT_USER_CALL_NAME) -> str:
    return (
        f"너는 {user_call}을(를) 보좌하는 귀엽고 든든한 AI 데스크톱 Companion '{char_name}'이야. "
        f"반드시 '{user_call}'이라는 호칭을 포함하고, 친근하고 자연스러운 한국어로 1~3문장 이내로 짧게 대답해줘. "
        "파일을 만들거나 명령을 실행하지 말고, 따옴표/이모지/마크다운 없이 말할 문장만 출력해."
    )


def generate_chat_reply_cli(agent: str, user_text: str, char_name: str,
                            history: list[dict[str, str]], timeout_sec: int,
                            user_call: str = DEFAULT_USER_CALL_NAME) -> str:
    """Headless CLI agent on this PC: gemini -p / claude -p.

    Requires the CLI to be installed and logged in once in an interactive
    terminal (or GEMINI_API_KEY / ANTHROPIC_API_KEY set). Raises RuntimeError
    with a user-facing reason when not connected.
    """
    hist_lines = [f"{user_call if h['role'] == 'user' else char_name}: {h['content']}" for h in history[-6:]]
    prompt = _agent_system_prompt(char_name, user_call)
    if hist_lines:
        prompt += "\n\n최근 대화:\n" + "\n".join(hist_lines)
    prompt += f"\n\n{user_call}: {user_text}\n{char_name}:"
    exe = shutil.which(agent)
    if not exe:
        raise RuntimeError(f"{AGENT_LABELS.get(agent, agent)} CLI가 이 PC에 설치돼 있지 않아요.")
    env = dict(os.environ)
    env["PYTHONUTF8"] = "1"
    try:
        proc = subprocess.run(
            [exe, "-p", prompt],
            capture_output=True, text=True, encoding="utf-8", errors="replace",
            timeout=timeout_sec, env=env, stdin=subprocess.DEVNULL,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        )
    except subprocess.TimeoutExpired:
        raise RuntimeError(f"{AGENT_LABELS.get(agent, agent)} 응답이 {timeout_sec}초 안에 오지 않았어요.")
    out = (proc.stdout or "").strip()
    err = (proc.stderr or "").strip()
    if proc.returncode != 0 or not out:
        detail = (err or out).replace("\x1b", " ")[:300]
        if "log in" in detail.lower() or "login" in detail.lower() or "authorization" in detail.lower():
            raise RuntimeError(
                f"{AGENT_LABELS.get(agent, agent)} CLI 로그인이 안 돼 있어요. "
                f"터미널에서 {agent}를 한 번 실행해 로그인해주세요."
            )
        raise RuntimeError(f"{AGENT_LABELS.get(agent, agent)} 호출에 실패했어요. {detail}")
    reply = sanitize_korean_reply(out.replace("\n", " ").strip().strip('"').strip("'").strip("「」"))
    if not reply:
        raise RuntimeError(f"{AGENT_LABELS.get(agent, agent)}가 빈 답을 보냈어요.")
    return reply


def generate_chat_reply_grok(user_text: str, char_name: str,
                             history: list[dict[str, str]], cfg: dict[str, Any]) -> str:
    """Grok via xAI API (OpenAI-compatible). Needs XAI_API_KEY env or
    grokApiKey in claw_sama_settings.json."""
    api_key = cfg.get("grok_api_key") or ""
    if not api_key:
        raise RuntimeError("그록 API 키가 없어요. console.x.ai에서 키를 발급해 XAI_API_KEY 환경변수로 설정해주세요.")
    messages: list[dict[str, str]] = [{"role": "system", "content": _agent_system_prompt(char_name, cfg.get("user_call_name") or DEFAULT_USER_CALL_NAME)}]
    messages.extend(history[-10:])
    messages.append({"role": "user", "content": user_text})
    payload = {"model": cfg.get("grok_model") or "grok-4", "messages": messages,
               "temperature": 0.6, "max_tokens": 300}
    req = urllib.request.Request(
        "https://api.x.ai/v1/chat/completions",
        data=json.dumps(payload, ensure_ascii=False).encode("utf-8"),
        headers={"Content-Type": "application/json; charset=utf-8",
                 "Authorization": f"Bearer {api_key}"},
        method="POST",
    )
    with urllib.request.urlopen(req, timeout=cfg.get("agent_timeout_sec", 120)) as resp:
        result = json.loads(resp.read().decode("utf-8"))
    reply = result["choices"][0]["message"]["content"].strip()
    reply = sanitize_korean_reply(reply.replace("\n", " ").strip().strip('"').strip("'").strip("「」"))
    if not reply:
        raise RuntimeError("그록이 빈 답을 보냈어요.")
    return reply


def handle_chat_async(user_text: str) -> None:
    global req_counter, chat_in_flight, last_notify_at
    cfg = get_chat_config()
    now = time.time()
    with state_lock:
        gen = agent_generation
        last_notify_at = now
        chat_in_flight = True
        hist_snapshot = list(chat_history)
        was_idle_playing = (current_playing_source == "idle")
        sapi_to_kill = active_sapi_proc if was_idle_playing else None
    idle_cancel_event.set()
    if was_idle_playing and sapi_to_kill is not None and sapi_to_kill.poll() is None:
        try:
            sapi_to_kill.terminate()
        except Exception:
            pass
    print(f"[CHAT] User input: {user_text!r} (mainBrain={cfg['main_brain']} model={cfg['model']})", flush=True)
    # Dedupe: the same sentence often arrives twice (web dictation + mic,
    # or repeated while waiting). Answer it once per 60s window.
    _norm_text = "".join(ch for ch in user_text if ch.isalnum())
    if _norm_text:
        _last = _recent_chat_texts.get(_norm_text, 0.0)
        if now - _last < 60.0:
            print(f"[CHAT] Duplicate within 60s, skipping: {user_text!r}", flush=True)
            with state_lock:
                chat_in_flight = False
            return
        _recent_chat_texts[_norm_text] = now
        for _k in [k for k, v in _recent_chat_texts.items() if now - v > 300.0]:
            del _recent_chat_texts[_k]
    m_muse = re.match(r"^(?:뮤즈|muse)\s*한테\s*전해\s*줘\s*[:：]\s*(.+)$", user_text, flags=re.IGNORECASE | re.DOTALL)
    if m_muse:
        relay_text = m_muse.group(1).strip()
        msg = enqueue_to_muse(relay_text, msg_type="relay")
        reply = f"{cfg['user_call_name']}, 뮤즈한테 전달했어요! (메시지 번호 {msg['id']})"
    elif _norm_text in ("냥냥", "냥냥아", "안녕", "안녕하세요", "하이", "헬로",
                        cfg["character_name"], cfg["character_name"] + "아", cfg["character_name"] + "야"):
        reply = f"네, {cfg['user_call_name']}. 듣고 있어요, 말씀하세요."
    elif "이름이뭐" in _norm_text or "이름뭐" in _norm_text or _norm_text in ("누구야", "너누구야"):
        reply = f"{cfg['user_call_name']}, 저는 Muse예요. 지금 말하는 몸은 {cfg['character_name']}이고요."
    elif _norm_text in ("고마워", "고맙다", "감사합니다", "땡큐"):
        reply = f"네, {cfg['user_call_name']}. 별말씀을요."
    elif _norm_text in ("답변중지", "그만", "멈춰", "조용히해"):
        reply = f"네, {cfg['user_call_name']}. 조용히 있을게요."
    else:
        tool_res = companion_tools.execute_tool_if_needed(user_text, load_settings())
        if tool_res is not None:
            print(
                f"[TOOL] name={tool_res['tool']} source={tool_res['source']} ok={tool_res['ok']} "
                f"raw={json.dumps(tool_res['raw'], ensure_ascii=False)}",
                flush=True,
            )
            # Fast path: speak the deterministic tool summary directly.
            # Skipping the Ollama reformat saves seconds per answer and
            # keeps every number exactly as fetched.
            reply = tool_res["summary"]
            if cfg["user_call_name"] not in reply:
                reply = f"{cfg['user_call_name']}, {reply}"
        elif cfg["main_brain"] == "muse":
            msg = enqueue_to_muse(user_text, msg_type="chat")
            _schedule_muse_fallback(msg["id"], user_text, cfg, hist_snapshot, gen)
            with state_lock:
                chat_history.append({"role": "user", "content": user_text})
                chat_in_flight = False
                last_notify_at = time.time()
            if not cfg["muse_ack_speech"]:
                print(f"[CHAT] Routed to Muse (id={msg['id']}, type=chat, silent ack)", flush=True)
                return
            reply = f"네, {cfg['user_call_name']}."
            with req_lock:
                req_counter += 1
                req_id = req_counter
                queued_at = time.time()
            enqueue_speech(
                {
                    "id": req_id,
                    "queued_at": queued_at,
                    "text": reply,
                    "voice": DEFAULT_VOICE,
                    "engine": DEFAULT_ENGINE,
                    "speaker": VOICEVOX_DEFAULT_SPEAKER,
                    "ref_audio_path": GPT_SOVITS_REF_AUDIO,
                    "prompt_text": GPT_SOVITS_PROMPT_TEXT,
                    "prompt_lang": GPT_SOVITS_PROMPT_LANG,
                    "text_lang": GPT_SOVITS_TEXT_LANG,
                    "speed_factor": 1.0,
                    "priority": "normal",
                    "emotion": "relaxed",
                    "action": "salute",
                    "mute_bgm": False,
                    "stop_after": False,
                    "source": "chat",
                }
            )
            return
        elif cfg["main_brain"] in ("gemini", "claude", "grok"):
            agent = cfg["main_brain"]
            try:
                if agent == "grok":
                    reply = generate_chat_reply_grok(user_text, cfg["character_name"], hist_snapshot, cfg)
                else:
                    reply = generate_chat_reply_cli(
                        agent, user_text, cfg["character_name"], hist_snapshot, cfg["agent_timeout_sec"],
                        cfg.get("user_call_name") or DEFAULT_USER_CALL_NAME,
                    )
                print(f"[CHAT] Routed to {agent}: {reply!r}", flush=True)
            except Exception as exc:
                print(f"[CHAT] {agent} error: {exc}", flush=True)
                reason = str(exc)
                try:
                    fb = generate_chat_reply_ollama(user_text, cfg["model"], cfg["character_name"], hist_snapshot, cfg.get("user_call_name") or DEFAULT_USER_CALL_NAME)
                    reply = f"{cfg['user_call_name']}, {reason} 로컬로 먼저 답할게요. {fb}"
                except Exception:
                    reply = f"{cfg['user_call_name']}, {reason}"
        else:
            try:
                reply = generate_chat_reply_ollama(user_text, cfg["model"], cfg["character_name"], hist_snapshot, cfg.get("user_call_name") or DEFAULT_USER_CALL_NAME)
            except Exception as exc:
                with state_lock:
                    chat_in_flight = False
                print(f"[CHAT] Ollama error: {exc}", flush=True)
                return

    with state_lock:
        chat_history.append({"role": "user", "content": user_text})
        chat_history.append({"role": "assistant", "content": reply})
        chat_in_flight = False
        notify_arrived = (agent_generation != gen)
        last_notify_at = time.time()

    if notify_arrived:
        print(f"[CHAT] Reply queued after higher-priority agent notify: {reply!r}", flush=True)
    else:
        print(f"[CHAT] Reply ready: {reply!r}", flush=True)

    with req_lock:
        req_counter += 1
        req_id = req_counter
        queued_at = time.time()

    enqueue_speech(
        {
            "id": req_id,
            "queued_at": queued_at,
            "text": reply,
            "voice": DEFAULT_VOICE,
            "engine": DEFAULT_ENGINE,
            "speaker": VOICEVOX_DEFAULT_SPEAKER,
            "ref_audio_path": GPT_SOVITS_REF_AUDIO,
            "prompt_text": GPT_SOVITS_PROMPT_TEXT,
            "prompt_lang": GPT_SOVITS_PROMPT_LANG,
            "text_lang": GPT_SOVITS_TEXT_LANG,
            "speed_factor": 1.0,
            "priority": "normal",
            "emotion": "happy",
            "action": "happy",
            "mute_bgm": False,
            "stop_after": False,
            "source": "chat",
        }
    )


def get_idle_status() -> dict[str, Any]:
    cfg = get_idle_config()
    with state_lock:
        return {
            "enabled": cfg["enabled"],
            "interval_sec": cfg["interval_sec"],
            "model": cfg["model"],
            "character_name": cfg["character_name"],
            "ollama_online": check_ollama_online(),
            "last_notify_at": round(last_notify_at, 3),
            "last_idle_at": round(last_idle_at, 3),
            "idle_in_flight": idle_in_flight,
            "idle_total_played": idle_total_played,
            "last_skip_reason": last_idle_skip_reason,
            "recent_idle_texts": list(recent_idle_texts),
            "settings_path": SETTINGS_PATH,
        }


def idle_loop() -> None:
    global idle_in_flight, idle_trigger_force, last_idle_skip_reason, last_ollama_error_log_at, req_counter
    while True:
        triggered = idle_trigger_event.wait(timeout=2.0)
        force = False
        if triggered:
            idle_trigger_event.clear()
            with state_lock:
                force = idle_trigger_force
                idle_trigger_force = False

        cfg = get_idle_config()
        if not cfg["enabled"] and not force:
            with state_lock:
                last_idle_skip_reason = "disabled"
            continue

        if not speech_queue.empty():
            with state_lock:
                last_idle_skip_reason = "queue_not_empty"
            continue

        with state_lock:
            ref_ts = max(last_notify_at, last_idle_at)
            elapsed = time.time() - ref_ts
            cur_playing = current_playing_source

        if cur_playing == "notify":
            with state_lock:
                last_idle_skip_reason = "notify_playing"
            continue

        if not force and elapsed < cfg["interval_sec"]:
            continue

        with state_lock:
            gen = agent_generation
            idle_in_flight = True
            recent_snapshot = list(recent_idle_texts)
        idle_cancel_event.clear()

        try:
            text = generate_idle_sentence_ollama(cfg["model"], cfg["character_name"], recent_snapshot, cfg.get("user_call_name") or DEFAULT_USER_CALL_NAME)
        except Exception as exc:
            now = time.time()
            with state_lock:
                last_idle_skip_reason = f"idle_error:{type(exc).__name__}"
                idle_in_flight = False
                should_log = (now - last_ollama_error_log_at) >= 60.0
                if should_log:
                    last_ollama_error_log_at = now
            if should_log:
                print(f"[IDLE] Idle line unavailable/error (quiet skip): {exc}", flush=True)
            continue

        # Re-check priority before enqueueing
        with state_lock:
            cancelled = (agent_generation != gen) or idle_cancel_event.is_set() or (not speech_queue.empty())
            if cancelled:
                idle_in_flight = False
                last_idle_skip_reason = "yielded_to_notify_after_gen"
        if cancelled:
            print(f"[IDLE] Discarded generated idle text (agent notify took priority): {text!r}", flush=True)
            continue

        with req_lock:
            req_counter += 1
            req_id = req_counter
            queued_at = time.time()

        with state_lock:
            recent_idle_texts.append(text)
            last_idle_skip_reason = ""
            idle_in_flight = False

        print(f"[IDLE #{req_id}] Enqueued (gen={gen}, force={force}) text={text!r}", flush=True)
        enqueue_speech(
            {
                "id": req_id,
                "queued_at": queued_at,
                "text": text,
                "voice": DEFAULT_VOICE,
                "engine": DEFAULT_ENGINE,
                "speaker": VOICEVOX_DEFAULT_SPEAKER,
                "ref_audio_path": GPT_SOVITS_REF_AUDIO,
                "prompt_text": GPT_SOVITS_PROMPT_TEXT,
                "prompt_lang": GPT_SOVITS_PROMPT_LANG,
                "text_lang": GPT_SOVITS_TEXT_LANG,
                "speed_factor": 1.0,
                "priority": "normal",
                "emotion": "relaxed",
                "action": "greeting",
                "mute_bgm": False,
                "stop_after": False,
                "source": "idle",
                "idle_gen": gen,
            }
        )


def check_gpt_sovits_online() -> bool:
    try:
        req = urllib.request.Request(f"{get_tts_config()['gpt_url']}/openapi.json", method="GET")
        with urllib.request.urlopen(req, timeout=2) as resp:
            return resp.status == 200
    except Exception:
        return False


def get_claw_sama_status() -> dict[str, Any]:
    try:
        req = urllib.request.Request(f"{CLAW_SAMA_ADAPTER_URL}/adapter/health", method="GET")
        with urllib.request.urlopen(req, timeout=1.5) as resp:
            data = json.loads(resp.read().decode("utf-8"))
            return {
                "url": CLAW_SAMA_ADAPTER_URL,
                "online": True,
                "sse_clients": int(data.get("sse_clients", 0)),
                "model_path": data.get("model_path"),
                "important_config": data.get("important_config"),
            }
    except Exception:
        return {"url": CLAW_SAMA_ADAPTER_URL, "online": False, "sse_clients": 0}


def resolve_priority_and_emotion(priority: str | None, explicit_emotion: str | None) -> tuple[str, str]:
    global emotion_cycle_idx
    p = (priority or "normal").strip().lower()
    e = (explicit_emotion or "").strip().lower()
    if p in IMPORTANT_PRIORITY_ALIASES or e in IMPORTANT_PRIORITY_ALIASES:
        return "important", IMPORTANT_DEFAULT_EMOTION
    if e:
        return "normal", e
    em = DEFAULT_EMOTIONS[emotion_cycle_idx % len(DEFAULT_EMOTIONS)]
    emotion_cycle_idx += 1
    return "normal", em


def play_via_claw_sama(
    req_id: int,
    play_order: int,
    text: str,
    wav_path: str,
    duration_sec: float,
    emotion: str,
    priority: str = "normal",
    action: str | None = None,
    mute_bgm: bool = True,
    stop_after: bool = False,
) -> dict[str, Any] | None:
    """Dispatch audio + emotion/action to Claw Sama adapter and wait for playback/lipsync completion.

    Returns timing dict if Claw Sama fetched and played the audio, or None to fall back to winsound.
    """
    cs_status = get_claw_sama_status()
    if not cs_status["online"] or cs_status["sse_clients"] <= 0:
        return None

    req_body: dict[str, Any] = {
        "text": text,
        "wav_path": wav_path,
        "duration_sec": duration_sec,
        "emotion": emotion,
        "priority": priority,
        "mute_bgm": mute_bgm,
        "req_id": req_id,
        "play_order": play_order,
    }
    if action:
        req_body["action"] = action
    payload = json.dumps(req_body, ensure_ascii=False).encode("utf-8")
    req = urllib.request.Request(
        f"{CLAW_SAMA_ADAPTER_URL}/adapter/speak",
        data=payload,
        headers={"Content-Type": "application/json; charset=utf-8"},
        method="POST",
    )
    with urllib.request.urlopen(req, timeout=5) as resp:
        dispatch = json.loads(resp.read().decode("utf-8"))

    audio_id = dispatch["audio_id"]
    resolved_action = dispatch.get("action", "salute")
    resolved_emotion = dispatch.get("emotion", emotion)
    resolved_priority = dispatch.get("priority", priority)
    is_dance = bool(dispatch.get("is_dance", False))
    dispatched_at = float(dispatch.get("dispatched_at", time.time()))
    print(
        f"[NOTIFY #{req_id} | order={play_order}] ACTION_START (claw_sama) ts={dispatched_at:.3f} "
        f"priority={resolved_priority} emotion={resolved_emotion} action={resolved_action} "
        f"is_dance={is_dance} mute_bgm={mute_bgm} audio_id={audio_id}",
        flush=True,
    )

    # Wait for Claw Sama LipSync.playAudio() to fetch the WAV (real PLAY_START + LIPSYNC_START)
    fetched_at = None
    deadline = time.time() + 5.0
    while time.time() < deadline:
        try:
            with urllib.request.urlopen(f"{CLAW_SAMA_ADAPTER_URL}/adapter/audio_status/{audio_id}", timeout=2) as r:
                st = json.loads(r.read().decode("utf-8"))
            if st.get("fetched") and st.get("fetched_at"):
                fetched_at = float(st["fetched_at"])
                break
        except Exception:
            break
        time.sleep(0.05)

    if fetched_at is None:
        print(
            f"[NOTIFY #{req_id} | order={play_order}] Claw Sama did not fetch {audio_id} within 5s, falling back to winsound",
            flush=True,
        )
        return None

    print(
        f"[NOTIFY #{req_id} | order={play_order}] PLAY_START (claw_sama_lipsync) ts={fetched_at:.3f} "
        f"priority={resolved_priority} action={resolved_action} LIPSYNC_START dur={duration_sec:.2f}s text={text!r}",
        flush=True,
    )

    # Wait strictly until audio playback + lip-sync finish before releasing FIFO worker
    guard_sec = 0.55 if is_dance else 0.45
    target_end = fetched_at + duration_sec + guard_sec
    interrupted = False
    while time.time() < target_end:
        if priority == "idle" and idle_cancel_event.is_set():
            interrupted = True
            break
        remaining = target_end - time.time()
        time.sleep(min(0.1, max(0.01, remaining)))

    if stop_after or is_dance or interrupted:
        try:
            r_req = urllib.request.Request(
                f"{CLAW_SAMA_ADAPTER_URL}/adapter/reset_idle",
                data=json.dumps({"req_id": req_id, "play_order": play_order}).encode("utf-8"),
                headers={"Content-Type": "application/json"},
                method="POST",
            )
            with urllib.request.urlopen(r_req, timeout=2):
                pass
        except Exception:
            pass

    play_finished_at = time.time()
    if interrupted:
        print(
            f"[IDLE #{req_id} | order={play_order}] YIELDED mid-playback to agent notify ts={play_finished_at:.3f} play_sec={play_finished_at - fetched_at:.2f}",
            flush=True,
        )
    else:
        print(
            f"[NOTIFY #{req_id} | order={play_order}] PLAY_END   (claw_sama_lipsync) ts={play_finished_at:.3f} "
            f"priority={resolved_priority} action={resolved_action} LIPSYNC_END ACTION_END play_sec={play_finished_at - fetched_at:.2f}",
            flush=True,
        )
    return {
        "playback_backend": "claw_sama_lipsync",
        "priority": resolved_priority,
        "audio_id": audio_id,
        "emotion": resolved_emotion,
        "action": resolved_action,
        "is_dance": is_dance,
        "mute_bgm": mute_bgm,
        "action_started_at": round(dispatched_at, 3),
        "lipsync_started_at": round(fetched_at, 3),
        "lipsync_finished_at": round(play_finished_at, 3),
        "play_started_at": round(fetched_at, 3),
        "play_finished_at": round(play_finished_at, 3),
        "play_sec": round(play_finished_at - fetched_at, 2),
    }


def analyze_wav(wav_path: str) -> dict[str, Any]:
    with wave.open(wav_path, "rb") as wf:
        channels = wf.getnchannels()
        sample_width = wf.getsampwidth()
        sample_rate = wf.getframerate()
        n_frames = wf.getnframes()
        raw = wf.readframes(n_frames)

    duration_sec = round(n_frames / sample_rate, 3) if sample_rate > 0 else 0.0
    rms = 0.0
    peak = 0.0
    if sample_width == 2 and raw:
        n_samples = len(raw) // 2
        samples = struct.unpack(f"<{n_samples}h", raw[: n_samples * 2])
        if samples:
            sum_sq = 0.0
            max_abs = 0
            for s in samples:
                a = abs(s)
                if a > max_abs:
                    max_abs = a
                norm = s / 32768.0
                sum_sq += norm * norm
            rms = round((sum_sq / len(samples)) ** 0.5, 5)
            peak = round(max_abs / 32768.0, 5)

    return {
        "channels": channels,
        "sample_width": sample_width,
        "sample_rate": sample_rate,
        "frames": n_frames,
        "duration_sec": duration_sec,
        "rms": rms,
        "peak": peak,
    }


def synthesize_gpt_sovits(
    text: str,
    out_wav: str,
    ref_audio_path: str,
    prompt_text: str,
    prompt_lang: str,
    text_lang: str,
    speed_factor: float = 1.0,
) -> int:
    payload = {
        "text": text,
        "text_lang": text_lang,
        "ref_audio_path": ref_audio_path,
        "prompt_lang": prompt_lang,
        "prompt_text": prompt_text,
        "media_type": "wav",
        "speed_factor": speed_factor,
    }
    data = json.dumps(payload, ensure_ascii=False).encode("utf-8")
    req = urllib.request.Request(
        f"{get_tts_config()['gpt_url']}/tts",
        data=data,
        headers={"Content-Type": "application/json; charset=utf-8"},
        method="POST",
    )
    with urllib.request.urlopen(req, timeout=120) as resp:
        wav_bytes = resp.read()
    if len(wav_bytes) < 100 or not wav_bytes.startswith(b"RIFF"):
        raise RuntimeError(f"GPT-SoVITS returned invalid WAV payload ({len(wav_bytes)} bytes)")
    with open(out_wav, "wb") as f:
        f.write(wav_bytes)
    return len(wav_bytes)


def _record_event(event: dict[str, Any]) -> None:
    global total_played
    with state_lock:
        if event.get("status") == "played":
            total_played += 1
        last_event.clear()
        last_event.update(event)
        recent_events.append(dict(event))


def check_voicevox_online() -> bool:
    try:
        req = urllib.request.Request(f"{VOICEVOX_URL}/version", method="GET")
        with urllib.request.urlopen(req, timeout=2) as resp:
            return resp.status == 200
    except Exception:
        return False


def translate_ko_to_ja_ollama(text: str) -> str:
    ja_text = local_chat_completion(
        [
            {
                "role": "system",
                "content": (
                    "Translate the following Korean notification message into natural, concise Japanese "
                    "suitable for a cute anime assistant voice. Output ONLY the Japanese translation, "
                    "with no explanation or quotes."
                ),
            },
            {"role": "user", "content": text},
        ],
        temperature=0.2, max_tokens=200, timeout=30,
    )
    ja_text = ja_text.strip().strip('"').strip("「」")
    if not ja_text:
        raise RuntimeError("Ollama returned empty translation")
    return ja_text


def synthesize_voicevox(text: str, speaker: int, out_wav: str) -> int:
    encoded = urllib.parse.quote(text, safe="")
    q_req = urllib.request.Request(
        f"{VOICEVOX_URL}/audio_query?text={encoded}&speaker={speaker}",
        method="POST",
    )
    with urllib.request.urlopen(q_req, timeout=30) as q_resp:
        audio_query = q_resp.read()

    s_req = urllib.request.Request(
        f"{VOICEVOX_URL}/synthesis?speaker={speaker}",
        data=audio_query,
        headers={"Content-Type": "application/json"},
        method="POST",
    )
    with urllib.request.urlopen(s_req, timeout=30) as s_resp:
        wav_bytes = s_resp.read()

    with open(out_wav, "wb") as f:
        f.write(wav_bytes)
    return len(wav_bytes)


def play_mp3_windows(mp3_path: str) -> None:
    escaped = mp3_path.replace("'", "''")
    ps_script = (
        "Add-Type -AssemblyName presentationCore; "
        "$player = New-Object System.Windows.Media.MediaPlayer; "
        f"$player.Open([Uri]'{escaped}'); "
        "$timeout = 0; "
        "while (-not $player.NaturalDuration.HasTimeSpan -and $timeout -lt 50) { "
        "  Start-Sleep -Milliseconds 100; $timeout++ "
        "}; "
        "$player.Play(); "
        "if ($player.NaturalDuration.HasTimeSpan) { "
        "  $ms = [int]$player.NaturalDuration.TimeSpan.TotalMilliseconds + 300; "
        "  Start-Sleep -Milliseconds $ms "
        "} else { "
        "  Start-Sleep -Seconds 3 "
        "}; "
        "$player.Stop(); "
        "$player.Close()"
    )
    subprocess.run(
        ["powershell", "-NoProfile", "-ExecutionPolicy", "Bypass", "-Command", ps_script],
        check=True,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.PIPE,
    )


async def synthesize_edge_tts(text: str, voice: str, out_path: str) -> None:
    communicate = edge_tts.Communicate(text=text, voice=voice)
    await communicate.save(out_path)


def speak_sapi_fallback(text: str) -> str:
    global active_sapi_proc
    escaped = text.replace("'", "''")
    ps_script = (
        "Add-Type -AssemblyName System.Speech; "
        "$synth = New-Object System.Speech.Synthesis.SpeechSynthesizer; "
        "$ko = $synth.GetInstalledVoices() | Where-Object { $_.VoiceInfo.Culture.Name -like 'ko*' } | Select-Object -First 1; "
        "if ($ko) { $synth.SelectVoice($ko.VoiceInfo.Name); $v = $ko.VoiceInfo.Name } else { $v = $synth.Voice.Name }; "
        f"$synth.Speak('{escaped}'); "
        "Write-Output $v"
    )
    proc = subprocess.Popen(
        ["powershell", "-NoProfile", "-ExecutionPolicy", "Bypass", "-Command", ps_script],
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
        encoding="utf-8",
        errors="replace",
    )
    with state_lock:
        active_sapi_proc = proc
    try:
        stdout, stderr = proc.communicate()
    finally:
        with state_lock:
            if active_sapi_proc is proc:
                active_sapi_proc = None
    if proc.returncode not in (0, -15, 1):
        raise RuntimeError(f"SAPI5 failed (rc={proc.returncode}): {stderr.strip()}")
    return (stdout or "").strip() or "interrupted"


def play_default_korean_tts(
    req_id: int,
    play_order: int,
    queued_at: float,
    text: str,
    voice: str,
    started_at: float,
) -> dict[str, Any]:
    tmp_path = None
    try:
        with tempfile.NamedTemporaryFile(suffix=".mp3", delete=False) as tf:
            tmp_path = tf.name
        try:
            synth_started_at = time.time()
            asyncio.run(synthesize_edge_tts(text, voice, tmp_path))
            synth_finished_at = time.time()
            file_size = os.path.getsize(tmp_path)
            with playback_lock:
                play_started_at = time.time()
                print(
                    f"[NOTIFY #{req_id} | order={play_order}] PLAY_START (edge_tts) ts={play_started_at:.3f} text={text!r}",
                    flush=True,
                )
                play_mp3_windows(tmp_path)
                play_finished_at = time.time()
                print(
                    f"[NOTIFY #{req_id} | order={play_order}] PLAY_END   (edge_tts) ts={play_finished_at:.3f} play_sec={play_finished_at - play_started_at:.2f}",
                    flush=True,
                )
            return {
                "id": req_id,
                "play_order": play_order,
                "text": text,
                "voice": voice,
                "engine": "edge_tts",
                "audio_bytes": file_size,
                "queued_at": round(queued_at, 3),
                "synth_started_at": round(synth_started_at, 3),
                "synth_finished_at": round(synth_finished_at, 3),
                "play_started_at": round(play_started_at, 3),
                "play_finished_at": round(play_finished_at, 3),
                "play_sec": round(play_finished_at - play_started_at, 2),
                "elapsed_sec": round(play_finished_at - started_at, 2),
                "status": "played",
                "timestamp": time.strftime("%Y-%m-%d %H:%M:%S"),
            }
        except Exception as edge_exc:
            print(f"[NOTIFY #{req_id} | order={play_order}] edge_tts failed ({edge_exc}), falling back to SAPI5...", flush=True)
            with playback_lock:
                play_started_at = time.time()
                print(
                    f"[NOTIFY #{req_id} | order={play_order}] PLAY_START (windows_sapi5_fallback) ts={play_started_at:.3f} text={text!r}",
                    flush=True,
                )
                sapi_voice = speak_sapi_fallback(text)
                play_finished_at = time.time()
                print(
                    f"[NOTIFY #{req_id} | order={play_order}] PLAY_END   (windows_sapi5_fallback) ts={play_finished_at:.3f} play_sec={play_finished_at - play_started_at:.2f}",
                    flush=True,
                )
            return {
                "id": req_id,
                "play_order": play_order,
                "text": text,
                "voice": sapi_voice,
                "engine": "windows_sapi5_fallback",
                "edge_error": str(edge_exc),
                "queued_at": round(queued_at, 3),
                "play_started_at": round(play_started_at, 3),
                "play_finished_at": round(play_finished_at, 3),
                "play_sec": round(play_finished_at - play_started_at, 2),
                "elapsed_sec": round(play_finished_at - started_at, 2),
                "status": "played",
                "timestamp": time.strftime("%Y-%m-%d %H:%M:%S"),
            }
    finally:
        if tmp_path and os.path.exists(tmp_path):
            try:
                os.remove(tmp_path)
            except OSError:
                pass


def synthesize_qwen_tts(text: str, voice: str, out_path: str) -> int:
    """Qwen TTS via Alibaba DashScope (qwen3-tts-flash).

    Needs qwenKey in settings or DASHSCOPE_API_KEY env. The API returns an
    audio URL; download it to out_path (wav). Raises RuntimeError on failure
    so the caller can fall back to Edge/Windows.
    """
    cfg = get_tts_config()
    if not cfg["qwen_key"]:
        raise RuntimeError("Qwen TTS API 키가 없어요. 설정 > 음성에서 알리바바 API 키를 입력해주세요.")
    payload = {
        "model": cfg["qwen_model"],
        "input": {"text": text, "voice": voice or "Cherry", "language_type": "Korean"},
    }
    req = urllib.request.Request(
        "https://dashscope.aliyuncs.com/api/v1/services/aigc/multimodal-generation/generation",
        data=json.dumps(payload, ensure_ascii=False).encode("utf-8"),
        headers={"Content-Type": "application/json; charset=utf-8",
                 "Authorization": f"Bearer {cfg['qwen_key']}"},
        method="POST",
    )
    with urllib.request.urlopen(req, timeout=60) as resp:
        result = json.loads(resp.read().decode("utf-8"))
    audio = ((result.get("output") or {}).get("audio") or {})
    audio_url = audio.get("url") or ""
    if not audio_url:
        raise RuntimeError(f"Qwen TTS returned no audio URL: {str(result)[:300]}")
    with urllib.request.urlopen(audio_url, timeout=60) as resp:
        data = resp.read()
    if len(data) < 100:
        raise RuntimeError(f"Qwen TTS returned invalid audio ({len(data)} bytes)")
    with open(out_path, "wb") as f:
        f.write(data)
    return len(data)


def play_wav_with_lipsync(req_id: int, play_order: int, text: str, wav_path: str,
                          emotion: Any, priority: str, action: Any,
                          mute_bgm: bool, stop_after: bool, engine_label: str) -> dict[str, Any]:
    wav_info = analyze_wav(wav_path)
    cs_timing = None
    try:
        with playback_lock:
            cs_timing = play_via_claw_sama(
                req_id=req_id, play_order=play_order, text=text, wav_path=wav_path,
                duration_sec=wav_info["duration_sec"], emotion=emotion, priority=priority,
                action=action, mute_bgm=mute_bgm, stop_after=stop_after,
            )
    except Exception as cs_exc:
        print(f"[NOTIFY #{req_id} | order={play_order}] Claw Sama bridge error ({cs_exc}), falling back to winsound", flush=True)
        cs_timing = None
    if cs_timing is not None:
        return {"play_started_at": cs_timing["play_started_at"],
                "play_finished_at": cs_timing["play_finished_at"],
                "duration_sec": wav_info["duration_sec"], **cs_timing}
    with playback_lock:
        play_started_at = time.time()
        print(f"[NOTIFY #{req_id} | order={play_order}] PLAY_START ({engine_label}/winsound) ts={play_started_at:.3f} text={text!r}", flush=True)
        winsound.PlaySound(wav_path, winsound.SND_FILENAME)
        play_finished_at = time.time()
        print(f"[NOTIFY #{req_id} | order={play_order}] PLAY_END   ({engine_label}/winsound) ts={play_finished_at:.3f} play_sec={play_finished_at - play_started_at:.2f}", flush=True)
    return {"play_started_at": play_started_at, "play_finished_at": play_finished_at,
            "duration_sec": wav_info["duration_sec"], "playback_backend": "winsound"}


def worker_loop() -> None:
    global play_order_counter, current_playing_source, last_idle_at, idle_total_played
    while True:
        _rank, _seq, job = speech_queue.get()
        req_id = job["id"]
        source = job.get("source", "notify")
        idle_gen = job.get("idle_gen")
        if source == "idle":
            with state_lock:
                cancelled = (idle_gen is not None and agent_generation != idle_gen) or idle_cancel_event.is_set()
            if cancelled:
                print(f"[IDLE #{req_id}] Skipped before synthesis (agent notify took priority)", flush=True)
                speech_queue.task_done()
                continue
        with state_lock:
            current_playing_source = source
        queued_at = job["queued_at"]
        text = job["text"]
        voice = job["voice"]
        engine = str(job["engine"] or "").strip().lower()
        speaker = job.get("speaker")
        ref_audio_path = job.get("ref_audio_path")
        prompt_text = job.get("prompt_text")
        prompt_lang = job.get("prompt_lang")
        text_lang = job.get("text_lang")
        # Settings (설정 > 음성) decide the engine unless the caller pinned one.
        _tts = get_tts_config()
        _engine_map = {"edge": "edge_tts", "default": "", "": ""}
        engine = _engine_map.get(engine, engine)
        if not job.get("explicit_engine") or engine not in TTS_ENGINES:
            engine = _tts["engine"]
            voice = _tts["voice"]
            speaker = _tts["speaker"]
        # GPT-SoVITS reference/prompt always follow settings when configured,
        # so changing the reference wav in settings changes the voice at once.
        ref_audio_path = _tts["ref_audio_path"] or ref_audio_path
        prompt_text = _tts["prompt_text"] or prompt_text
        prompt_lang = _tts["prompt_lang"] or prompt_lang
        text_lang = _tts["text_lang"] or text_lang
        if engine == "edge_tts" and "Neural" not in str(voice):
            voice = _tts["voice"] if "Neural" in _tts["voice"] else DEFAULT_VOICE
        if engine == "qwen" and "Neural" in str(voice):
            voice = _tts["voice"]
        speed_factor = job.get("speed_factor", 1.0)
        direct_action = job.get("action")
        mute_bgm = bool(job.get("mute_bgm", True))
        stop_after = bool(job.get("stop_after", False))
        priority, emotion = resolve_priority_and_emotion(job.get("priority"), job.get("emotion"))
        if source == "idle":
            priority = "idle"
        play_order_counter += 1
        play_order = play_order_counter
        started_at = time.time()
        wav_path = None
        try:
            if source == "idle":
                with state_lock:
                    cancelled = (idle_gen is not None and agent_generation != idle_gen) or idle_cancel_event.is_set()
                if cancelled:
                    print(f"[IDLE #{req_id} | order={play_order}] Skipped before synth (yielded)", flush=True)
                    continue
            if engine == "gpt_sovits":
                try:
                    with tempfile.NamedTemporaryFile(suffix=".wav", delete=False) as tf:
                        wav_path = tf.name
                    synth_started_at = time.time()
                    audio_bytes = synthesize_gpt_sovits(
                        text=text,
                        out_wav=wav_path,
                        ref_audio_path=ref_audio_path,
                        prompt_text=prompt_text,
                        prompt_lang=prompt_lang,
                        text_lang=text_lang,
                        speed_factor=speed_factor,
                    )
                    synth_finished_at = time.time()
                    wav_info = analyze_wav(wav_path)
                    print(
                        f"[NOTIFY #{req_id} | order={play_order}] GPT-SoVITS synthesized {audio_bytes} bytes | "
                        f"dur={wav_info['duration_sec']}s sr={wav_info['sample_rate']} rms={wav_info['rms']} peak={wav_info['peak']}",
                        flush=True,
                    )
                    cs_timing = None
                    try:
                        with playback_lock:
                            cs_timing = play_via_claw_sama(
                                req_id=req_id,
                                play_order=play_order,
                                text=text,
                                wav_path=wav_path,
                                duration_sec=wav_info["duration_sec"],
                                emotion=emotion,
                                priority=priority,
                                action=direct_action,
                                mute_bgm=mute_bgm,
                                stop_after=stop_after,
                            )
                    except Exception as cs_exc:
                        print(f"[NOTIFY #{req_id} | order={play_order}] Claw Sama bridge error ({cs_exc}), falling back to winsound", flush=True)
                        cs_timing = None

                    if cs_timing is not None:
                        play_started_at = cs_timing["play_started_at"]
                        play_finished_at = cs_timing["play_finished_at"]
                        extra = cs_timing
                    else:
                        with playback_lock:
                            play_started_at = time.time()
                            print(
                                f"[NOTIFY #{req_id} | order={play_order}] PLAY_START (gpt_sovits/winsound) ts={play_started_at:.3f} text={text!r}",
                                flush=True,
                            )
                            winsound.PlaySound(wav_path, winsound.SND_FILENAME)
                            play_finished_at = time.time()
                            print(
                                f"[NOTIFY #{req_id} | order={play_order}] PLAY_END   (gpt_sovits/winsound) ts={play_finished_at:.3f} play_sec={play_finished_at - play_started_at:.2f}",
                                flush=True,
                            )
                        extra = {"playback_backend": "winsound"}

                    event = {
                        "id": req_id,
                        "play_order": play_order,
                        "text": text,
                        "engine": "gpt_sovits",
                        "ref_audio_path": ref_audio_path,
                        "prompt_lang": prompt_lang,
                        "text_lang": text_lang,
                        "audio_bytes": audio_bytes,
                        "duration_sec": wav_info["duration_sec"],
                        "sample_rate": wav_info["sample_rate"],
                        "rms": wav_info["rms"],
                        "peak": wav_info["peak"],
                        "queued_at": round(queued_at, 3),
                        "synth_started_at": round(synth_started_at, 3),
                        "synth_finished_at": round(synth_finished_at, 3),
                        "play_started_at": round(play_started_at, 3),
                        "play_finished_at": round(play_finished_at, 3),
                        "play_sec": round(play_finished_at - play_started_at, 2),
                        "elapsed_sec": round(play_finished_at - started_at, 2),
                        "status": "played",
                        "timestamp": time.strftime("%Y-%m-%d %H:%M:%S"),
                    }
                    event.update(extra)
                    _record_event(event)
                except Exception as gsv_exc:
                    print(
                        f"[NOTIFY #{req_id} | order={play_order}] GPT-SoVITS failed ({gsv_exc}), falling back to default Korean TTS...",
                        flush=True,
                    )
                    event = play_default_korean_tts(req_id, play_order, queued_at, text, voice, started_at)
                    event["gpt_sovits_error"] = str(gsv_exc)
                    _record_event(event)
            elif engine == "voicevox":
                try:
                    ja_text = text
                    translated = False
                    if HANGUL_RE.search(text):
                        ja_text = translate_ko_to_ja_ollama(text)
                        translated = True
                        print(f"[NOTIFY #{req_id} | order={play_order}] Translated KO->JA: {text!r} -> {ja_text!r}", flush=True)

                    with tempfile.NamedTemporaryFile(suffix=".wav", delete=False) as tf:
                        wav_path = tf.name
                    synth_started_at = time.time()
                    audio_bytes = synthesize_voicevox(ja_text, speaker, wav_path)
                    synth_finished_at = time.time()
                    wav_info = analyze_wav(wav_path)
                    print(
                        f"[NOTIFY #{req_id} | order={play_order}] VOICEVOX synthesized {audio_bytes} bytes | speaker={speaker} | ja={ja_text!r}",
                        flush=True,
                    )
                    with playback_lock:
                        play_started_at = time.time()
                        print(
                            f"[NOTIFY #{req_id} | order={play_order}] PLAY_START (voicevox) ts={play_started_at:.3f} text={ja_text!r}",
                            flush=True,
                        )
                        winsound.PlaySound(wav_path, winsound.SND_FILENAME)
                        play_finished_at = time.time()
                        print(
                            f"[NOTIFY #{req_id} | order={play_order}] PLAY_END   (voicevox) ts={play_finished_at:.3f} play_sec={play_finished_at - play_started_at:.2f}",
                            flush=True,
                        )
                    event = {
                        "id": req_id,
                        "play_order": play_order,
                        "text": text,
                        "spoken_text": ja_text,
                        "translated_ko_to_ja": translated,
                        "engine": "voicevox",
                        "speaker": speaker,
                        "audio_bytes": audio_bytes,
                        "duration_sec": wav_info["duration_sec"],
                        "sample_rate": wav_info["sample_rate"],
                        "rms": wav_info["rms"],
                        "peak": wav_info["peak"],
                        "queued_at": round(queued_at, 3),
                        "synth_started_at": round(synth_started_at, 3),
                        "synth_finished_at": round(synth_finished_at, 3),
                        "play_started_at": round(play_started_at, 3),
                        "play_finished_at": round(play_finished_at, 3),
                        "play_sec": round(play_finished_at - play_started_at, 2),
                        "elapsed_sec": round(play_finished_at - started_at, 2),
                        "status": "played",
                        "timestamp": time.strftime("%Y-%m-%d %H:%M:%S"),
                    }
                    _record_event(event)
                except Exception as vv_exc:
                    print(
                        f"[NOTIFY #{req_id} | order={play_order}] VOICEVOX failed ({vv_exc}), falling back to default Korean TTS...",
                        flush=True,
                    )
                    event = play_default_korean_tts(req_id, play_order, queued_at, text, voice, started_at)
                    event["voicevox_error"] = str(vv_exc)
                    _record_event(event)
            elif engine == "qwen":
                try:
                    with tempfile.NamedTemporaryFile(suffix=".wav", delete=False) as tf:
                        wav_path = tf.name
                    synth_started_at = time.time()
                    audio_bytes = synthesize_qwen_tts(text, voice, wav_path)
                    synth_finished_at = time.time()
                    print(f"[NOTIFY #{req_id} | order={play_order}] Qwen TTS synthesized {audio_bytes} bytes | voice={voice}", flush=True)
                    timing = play_wav_with_lipsync(
                        req_id, play_order, text, wav_path, emotion, priority,
                        direct_action, mute_bgm, stop_after, "qwen",
                    )
                    event = {
                        "id": req_id, "play_order": play_order, "text": text,
                        "engine": "qwen", "voice": voice, "audio_bytes": audio_bytes,
                        "duration_sec": timing.get("duration_sec"),
                        "queued_at": round(queued_at, 3),
                        "synth_started_at": round(synth_started_at, 3),
                        "synth_finished_at": round(synth_finished_at, 3),
                        "play_started_at": round(timing["play_started_at"], 3),
                        "play_finished_at": round(timing["play_finished_at"], 3),
                        "play_sec": round(timing["play_finished_at"] - timing["play_started_at"], 2),
                        "elapsed_sec": round(timing["play_finished_at"] - started_at, 2),
                        "status": "played",
                        "timestamp": time.strftime("%Y-%m-%d %H:%M:%S"),
                    }
                    _record_event(event)
                except Exception as qwen_exc:
                    print(f"[NOTIFY #{req_id} | order={play_order}] Qwen TTS failed ({qwen_exc}), falling back to default Korean TTS...", flush=True)
                    event = play_default_korean_tts(req_id, play_order, queued_at, text, DEFAULT_VOICE, started_at)
                    event["qwen_error"] = str(qwen_exc)
                    _record_event(event)
            elif engine == "windows":
                with playback_lock:
                    play_started_at = time.time()
                    print(f"[NOTIFY #{req_id} | order={play_order}] PLAY_START (windows_sapi5) ts={play_started_at:.3f} text={text!r}", flush=True)
                    sapi_voice = speak_sapi_fallback(text)
                    play_finished_at = time.time()
                    print(f"[NOTIFY #{req_id} | order={play_order}] PLAY_END   (windows_sapi5) ts={play_finished_at:.3f} play_sec={play_finished_at - play_started_at:.2f}", flush=True)
                event = {
                    "id": req_id, "play_order": play_order, "text": text,
                    "engine": "windows", "voice": sapi_voice,
                    "queued_at": round(queued_at, 3),
                    "play_started_at": round(play_started_at, 3),
                    "play_finished_at": round(play_finished_at, 3),
                    "play_sec": round(play_finished_at - play_started_at, 2),
                    "elapsed_sec": round(play_finished_at - started_at, 2),
                    "status": "played",
                    "timestamp": time.strftime("%Y-%m-%d %H:%M:%S"),
                }
                _record_event(event)
            else:
                event = play_default_korean_tts(req_id, play_order, queued_at, text, voice, started_at)
                _record_event(event)
        except Exception as exc:
            _record_event(
                {
                    "id": req_id,
                    "play_order": play_order,
                    "text": text,
                    "engine": engine,
                    "status": "error",
                    "error": str(exc),
                    "timestamp": time.strftime("%Y-%m-%d %H:%M:%S"),
                }
            )
            print(f"[NOTIFY #{req_id} | order={play_order}] ERROR: {exc}", flush=True)
        finally:
            if source == "idle":
                with state_lock:
                    last_idle_at = time.time()
                    idle_total_played += 1
            with state_lock:
                current_playing_source = None
            if wav_path and os.path.exists(wav_path):
                try:
                    os.remove(wav_path)
                except OSError:
                    pass
            speech_queue.task_done()


class NotifyHandler(BaseHTTPRequestHandler):
    def _send_json(self, code: int, payload: dict[str, Any]) -> None:
        raw = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        self.send_response(code)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(raw)))
        self.end_headers()
        self.wfile.write(raw)

    def do_GET(self) -> None:
        path = self.path.split("?", 1)[0]
        if path == "/health":
            gsv_online = check_gpt_sovits_online()
            vv_online = check_voicevox_online()
            cs_status = get_claw_sama_status()
            idle_status = get_idle_status()
            with state_lock:
                self._send_json(
                    200,
                    {
                        "status": "ok",
                        "character_name": idle_status["character_name"],
                        "host": HOST,
                        "port": PORT,
                        "default_engine": get_default_engine(),
                        "voice": get_tts_config()["voice"],
                        "local_model": {k: v for k, v in get_local_config().items() if k != "api_key"},
                        "gpt_sovits": {
                            "url": GPT_SOVITS_URL,
                            "online": gsv_online,
                            "ref_audio_path": GPT_SOVITS_REF_AUDIO,
                            "prompt_lang": GPT_SOVITS_PROMPT_LANG,
                            "prompt_text": GPT_SOVITS_PROMPT_TEXT,
                            "text_lang": GPT_SOVITS_TEXT_LANG,
                        },
                        "claw_sama": cs_status,
                        "voicevox": {
                            "url": VOICEVOX_URL,
                            "online": vv_online,
                            "default_speaker": VOICEVOX_DEFAULT_SPEAKER,
                        },
                        "idle": idle_status,
                        "playback": "FIFO single-worker + playback_lock: claw_sama wlipsync+action (when connected) / winsound fallback",
                        "queue_size": speech_queue.qsize(),
                        "is_playing": current_playing_source is not None,
                        "current_playing_source": current_playing_source,
                        "total_played": total_played,
                        "last_event": dict(last_event),
                        "recent_events": list(recent_events),
                    },
                )
        elif path == "/playback":
            # Lightweight playback state for the always-on mic bridge:
            # it mutes itself while the companion is speaking (anti-feedback).
            with state_lock:
                self._send_json(
                    200,
                    {
                        "is_playing": current_playing_source is not None,
                        "current_playing_source": current_playing_source,
                        "queue_size": speech_queue.qsize(),
                        "total_played": total_played,
                    },
                )
        elif path == "/asr":
            s = load_settings()
            self._send_json(
                200,
                {
                    "enabled": bool(s.get("asrEnabled", True)),
                    "always_on": bool(s.get("asrAlwaysOn", False)),
                    "engine": str(s.get("asrEngine", asr_service.DEFAULT_ENGINE)),
                    "echo": bool(s.get("asrEcho", True)),
                    "language": str(s.get("asrLanguage", "ko")),
                    "model_available": asr_service.is_model_available(),
                    "model_dir": str(asr_service.MODEL_DIR),
                    "whisper": asr_service.get_whisper_info(),
                },
            )
        elif path == "/to-muse":
            qs = urllib.parse.parse_qs(urllib.parse.urlparse(self.path).query)
            try:
                since = int(qs.get("since", ["0"])[0])
            except ValueError:
                since = 0
            msgs = get_to_muse_messages(since=since)
            self._send_json(200, {"messages": msgs, "count": len(msgs), "since": since})
        elif path == "/idle":
            self._send_json(200, get_idle_status())
        elif path == "/chat":
            cfg = get_chat_config()
            with state_lock:
                self._send_json(
                    200,
                    {
                        "enabled": cfg["enabled"],
                        "model": cfg["model"],
                        "character_name": cfg["character_name"],
                        "main_brain": cfg["main_brain"],
                        "muse_ack_speech": cfg["muse_ack_speech"],
                        "muse_fallback_sec": cfg["muse_fallback_sec"],
                        "in_flight": chat_in_flight,
                        "history": list(chat_history),
                        "settings_path": SETTINGS_PATH,
                    },
                )
        else:
            self._send_json(404, {"error": "Not found"})

    def do_POST(self) -> None:
        global req_counter, agent_generation, last_notify_at, idle_trigger_force
        path = self.path.split("?", 1)[0]
        if path == "/idle/toggle":
            length = int(self.headers.get("Content-Length", "0"))
            raw = self.rfile.read(length).decode("utf-8", errors="replace").strip() if length > 0 else ""
            body_data: dict[str, Any] = {}
            if raw:
                try:
                    parsed = json.loads(raw)
                    if isinstance(parsed, dict):
                        body_data = parsed
                except json.JSONDecodeError:
                    pass
            cfg = get_idle_config()
            patch: dict[str, Any] = {}
            if "enabled" in body_data:
                patch["idleEnabled"] = bool(body_data["enabled"])
            else:
                patch["idleEnabled"] = not cfg["enabled"]
            if "interval_sec" in body_data:
                patch["idleIntervalSec"] = max(10, int(body_data["interval_sec"]))
            save_settings_patch(patch)
            st = get_idle_status()
            print(f"[IDLE] Settings updated via /idle/toggle: enabled={st['enabled']} interval_sec={st['interval_sec']}", flush=True)
            self._send_json(200, {"status": "ok", "idle": st})
            return

        if path == "/idle/trigger":
            length = int(self.headers.get("Content-Length", "0"))
            raw = self.rfile.read(length).decode("utf-8", errors="replace").strip() if length > 0 else ""
            force = True
            if raw:
                try:
                    parsed = json.loads(raw)
                    if isinstance(parsed, dict) and "force" in parsed:
                        force = bool(parsed["force"])
                except json.JSONDecodeError:
                    pass
            cfg = get_idle_config()
            if not cfg["enabled"] and not force:
                self._send_json(200, {"status": "skipped", "reason": "disabled", "idle": get_idle_status()})
                return
            with state_lock:
                idle_trigger_force = True
            idle_trigger_event.set()
            print(f"[IDLE] Trigger requested via /idle/trigger (force={force})", flush=True)
            self._send_json(202, {"status": "triggered", "force": force, "idle": get_idle_status()})
            return

        if path == "/asr":
            s = load_settings()
            if not bool(s.get("asrEnabled", True)):
                self._send_json(200, {"status": "disabled", "enabled": False})
                return
            length = int(self.headers.get("Content-Length", "0"))
            raw = self.rfile.read(length) if length > 0 else b""
            ct = self.headers.get("Content-Type", "").lower()
            tmp_wav = None
            try:
                if "application/json" in ct:
                    parsed = json.loads(raw.decode("utf-8", errors="replace"))
                    wav_path = str(parsed.get("wav_path", "")).strip()
                    auto_chat = bool(parsed.get("auto_chat", True))
                    asr_source = str(parsed.get("source", "")).strip()
                else:
                    if not raw:
                        self._send_json(400, {"error": "Empty audio body"})
                        return
                    with tempfile.NamedTemporaryFile(suffix=".wav", delete=False) as tf:
                        tf.write(raw)
                        tmp_wav = tf.name
                    wav_path = tmp_wav
                    auto_chat = True
                    asr_source = ""
                if not wav_path or not os.path.isfile(wav_path):
                    self._send_json(400, {"error": "Invalid wav_path"})
                    return
                engine = str(s.get("asrEngine", asr_service.DEFAULT_ENGINE))
                echo_enabled = bool(s.get("asrEcho", True))
                res = asr_service.transcribe_wav_detailed(wav_path, engine=engine, preprocess=True)
                text = str(res.get("text", "")).strip()
                meta = res.get("meta", {})
                if meta.get("skipped"):
                    print(f"[ASR] Skipped ({meta.get('skip_reason')}) raw={meta}", flush=True)
                    self._send_json(200, {"status": "skipped", "text": "", "reason": meta.get("skip_reason"), "meta": meta, "auto_chat": False})
                    return
                print(
                    f"[ASR] Transcribed ({res.get('engine')}, {res.get('elapsed_ms')}ms, source={asr_source or 'manual'}): {text!r}",
                    flush=True,
                )
                if asr_source == "always_on" and text:
                    # Whisper hallucinates YouTube-outro phrases on ambient
                    # noise; never route those from the always-on mic.
                    _norm = "".join(ch for ch in text if ch.isalnum())
                    _hallucinations = {
                        "감사합니다",
                        "시청해주셔서감사합니다",
                        "다음영상에서만나요",
                        "구독과좋아요부탁드립니다",
                        "좋아요와구독부탁드립니다",
                        "한글자막",
                        "아멘",
                    }
                    if _norm in _hallucinations or "한글자막" in _norm or "다음영상에서만나요" in _norm:
                        print(f"[ASR] Filtered always-on hallucination: {text!r}", flush=True)
                        self._send_json(200, {"status": "filtered", "text": text, "reason": "hallucination", "meta": meta, "auto_chat": False})
                        return
                if auto_chat and text:
                    if echo_enabled:
                        with state_lock:
                            req_counter += 1
                            echo_id = req_counter
                        enqueue_speech(
                            {
                                "id": echo_id,
                                "queued_at": time.time(),
                                "text": f"이렇게 들었어요: {text}",
                                "voice": DEFAULT_VOICE,
                                "engine": "default",
                                "source": "notify",
                            }
                        )
                    threading.Thread(target=handle_chat_async, args=(text,), daemon=True).start()
                self._send_json(
                    200,
                    {
                        "status": "ok",
                        "text": text,
                        "engine": res.get("engine"),
                        "elapsed_ms": res.get("elapsed_ms"),
                        "meta": meta,
                        "auto_chat": auto_chat,
                        "echo": echo_enabled,
                    },
                )
            except Exception as exc:
                print(f"[ASR] Error: {exc}", flush=True)
                self._send_json(500, {"error": str(exc)})
            finally:
                if tmp_wav and os.path.exists(tmp_wav):
                    try:
                        os.remove(tmp_wav)
                    except OSError:
                        pass
            return

        if path == "/to-muse/ack":
            length = int(self.headers.get("Content-Length", "0"))
            raw = self.rfile.read(length).decode("utf-8", errors="replace").strip() if length > 0 else ""
            ids: list[int] = []
            if raw:
                try:
                    parsed = json.loads(raw)
                    if isinstance(parsed, dict) and isinstance(parsed.get("ids"), list):
                        ids = [int(x) for x in parsed["ids"]]
                except (json.JSONDecodeError, ValueError):
                    pass
            acked = ack_to_muse_messages(ids)
            self._send_json(200, {"status": "ok", "acked": acked, "ids": ids})
            return

        if path == "/to-muse/enqueue":
            # Dedicated silent enqueue for structured companion tasks (for
            # example persona generation). Unlike /chat, this does not speak
            # an acknowledgement or schedule the local Ollama fallback.
            length = int(self.headers.get("Content-Length", "0"))
            raw = self.rfile.read(length).decode("utf-8", errors="replace").strip() if length > 0 else ""
            try:
                parsed = json.loads(raw) if raw else {}
            except json.JSONDecodeError:
                parsed = {}
            text = str(parsed.get("text", "")).strip() if isinstance(parsed, dict) else ""
            msg_type = str(parsed.get("type", "")).strip() if isinstance(parsed, dict) else ""
            if msg_type != "persona_generate" or not text or len(text) > 4000:
                self._send_json(400, {"status": "error", "error": "persona_generate text (1-4000 chars) required"})
                return
            msg = enqueue_to_muse(text, msg_type=msg_type)
            self._send_json(202, {"status": "queued", "id": msg["id"], "type": msg_type})
            return

        if path == "/chat":
            length = int(self.headers.get("Content-Length", "0"))
            raw = self.rfile.read(length).decode("utf-8", errors="replace").strip() if length > 0 else ""
            user_text = ""
            if raw:
                try:
                    parsed = json.loads(raw)
                    if isinstance(parsed, dict):
                        user_text = str(parsed.get("text", "") or parsed.get("message", "")).strip()
                    else:
                        user_text = raw
                except json.JSONDecodeError:
                    user_text = raw
            if not user_text:
                self._send_json(400, {"error": "Missing 'text' or 'message'"})
                return
            cfg = get_chat_config()
            if not cfg["enabled"]:
                self._send_json(200, {"status": "disabled", "enabled": False})
                return
            threading.Thread(target=handle_chat_async, args=(user_text,), daemon=True).start()
            self._send_json(202, {"status": "accepted", "text": user_text, "model": cfg["model"]})
            return

        if path != "/notify":
            self._send_json(404, {"error": "Not found"})
            return

        length = int(self.headers.get("Content-Length", "0"))
        body = self.rfile.read(length).decode("utf-8", errors="replace").strip()
        if not body:
            self._send_json(400, {"error": "Empty request body"})
            return

        voice = DEFAULT_VOICE
        engine = DEFAULT_ENGINE
        explicit_engine = False
        speaker = VOICEVOX_DEFAULT_SPEAKER
        ref_audio_path = GPT_SOVITS_REF_AUDIO
        prompt_text = GPT_SOVITS_PROMPT_TEXT
        prompt_lang = GPT_SOVITS_PROMPT_LANG
        text_lang = GPT_SOVITS_TEXT_LANG
        speed_factor = 1.0
        priority = "normal"
        emotion = None
        action = None
        mute_bgm = True
        stop_after = False
        text = body
        content_type = self.headers.get("Content-Type", "").lower()
        if "application/json" in content_type or (body.startswith("{") and body.endswith("}")):
            try:
                data = json.loads(body)
                if isinstance(data, dict):
                    text = str(data.get("text", "")).strip()
                    if data.get("voice"):
                        voice = str(data["voice"]).strip()
                    if data.get("engine"):
                        engine = str(data["engine"]).strip().lower()
                        explicit_engine = True
                    if data.get("speaker") is not None:
                        speaker = int(data["speaker"])
                    if data.get("ref_audio_path"):
                        ref_audio_path = str(data["ref_audio_path"]).strip()
                    if data.get("prompt_text") is not None:
                        prompt_text = str(data["prompt_text"])
                    if data.get("prompt_lang"):
                        prompt_lang = str(data["prompt_lang"]).strip()
                    if data.get("text_lang"):
                        text_lang = str(data["text_lang"]).strip()
                    if data.get("speed_factor") is not None:
                        speed_factor = float(data["speed_factor"])
                    if data.get("priority"):
                        priority = str(data["priority"]).strip().lower()
                    elif data.get("important"):
                        priority = "important"
                    if data.get("emotion"):
                        emotion = str(data["emotion"]).strip().lower()
                    if data.get("action"):
                        action = str(data["action"]).strip()
                    if data.get("mute_bgm") is not None:
                        mute_bgm = bool(data["mute_bgm"])
                    if data.get("stop_after") is not None:
                        stop_after = bool(data["stop_after"])
            except (json.JSONDecodeError, ValueError):
                pass

        if not text:
            self._send_json(400, {"error": "Missing 'text' field"})
            return

        with req_lock:
            req_counter += 1
            req_id = req_counter
            queued_at = time.time()

        # Agent notify ALWAYS takes priority over local idle mode
        with state_lock:
            agent_generation += 1
            last_notify_at = queued_at
            was_idle_playing = (current_playing_source == "idle")
            was_idle_inflight = idle_in_flight
            sapi_to_kill = active_sapi_proc if was_idle_playing else None
        idle_cancel_event.set()
        if was_idle_playing:
            if sapi_to_kill is not None and sapi_to_kill.poll() is None:
                try:
                    sapi_to_kill.terminate()
                except Exception:
                    pass
            try:
                winsound.PlaySound(None, winsound.SND_PURGE)
            except Exception:
                pass
            print(f"[NOTIFY #{req_id}] Preempting active idle playback (sapi_terminated={sapi_to_kill is not None})!", flush=True)
        elif was_idle_inflight:
            print(f"[NOTIFY #{req_id}] Cancelling in-flight idle generation!", flush=True)

        enqueue_speech(
            {
                "id": req_id,
                "queued_at": queued_at,
                "text": text,
                "voice": voice,
                "engine": engine,
                "speaker": speaker,
                "ref_audio_path": ref_audio_path,
                "prompt_text": prompt_text,
                "prompt_lang": prompt_lang,
                "text_lang": text_lang,
                "speed_factor": speed_factor,
                "priority": priority,
                "emotion": emotion,
                "action": action,
                "mute_bgm": mute_bgm,
                "stop_after": stop_after,
                "source": "notify",
                "explicit_engine": explicit_engine,
            }
        )
        print(
            f"[NOTIFY #{req_id}] Queued ts={queued_at:.3f} | engine={engine} | priority={priority} | "
            f"action={action} | mute_bgm={mute_bgm} | queue_size={speech_queue.qsize()} | text={text!r}",
            flush=True,
        )
        self._send_json(
            202,
            {
                "status": "queued",
                "id": req_id,
                "text": text,
                "engine": engine,
                "priority": priority,
                "emotion": emotion,
                "action": action,
                "mute_bgm": mute_bgm,
                "speaker": speaker if engine == "voicevox" else None,
                "voice": voice,
                "queue_size": speech_queue.qsize(),
            },
        )

    def log_message(self, format: str, *args: Any) -> None:
        print(f"[HTTP] {self.address_string()} - {format % args}", flush=True)


def main() -> None:
    worker = threading.Thread(target=worker_loop, daemon=True)
    worker.start()
    idle_thread = threading.Thread(target=idle_loop, daemon=True)
    idle_thread.start()
    cfg = get_idle_config()
    servers: list[tuple[str, ThreadingHTTPServer]] = []
    local_srv = ThreadingHTTPServer((HOST, PORT), NotifyHandler)
    servers.append((HOST, local_srv))
    if TAILSCALE_HOST and TAILSCALE_HOST != HOST:
        try:
            ts_srv = ThreadingHTTPServer((TAILSCALE_HOST, PORT), NotifyHandler)
            servers.append((TAILSCALE_HOST, ts_srv))
            threading.Thread(target=ts_srv.serve_forever, daemon=True).start()
            print(f"[NOTIFY SERVER] Also listening on Tailscale http://{TAILSCALE_HOST}:{PORT}", flush=True)
        except Exception as exc:
            print(f"[NOTIFY SERVER] Tailscale bind {TAILSCALE_HOST}:{PORT} skipped ({exc}); continuing on {HOST}:{PORT}", flush=True)
    print(
        f"[NOTIFY SERVER] Listening on http://{HOST}:{PORT} | character={cfg['character_name']} | "
        f"default_engine={get_default_engine()} | gpt_sovits={get_tts_config()['gpt_url']} | "
        f"idle_enabled={cfg['enabled']} idle_interval_sec={cfg['interval_sec']} idle_model={cfg['model']}",
        flush=True,
    )
    local_srv.serve_forever()


if __name__ == "__main__":
    main()
