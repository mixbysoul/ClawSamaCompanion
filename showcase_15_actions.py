"""Sequential 15-action showcase runner for Claw Sama (냥냥) via notify_server.py.

Plays 17 sentences (Intro + 15 actions + Outro) strictly in FIFO order with zero overlap,
real-time WLipSync lip-sync, muted BGM for dances (jile/love), and full ACK verification.
"""

from __future__ import annotations

import json
import os
import sys
import time
import urllib.request

NOTIFY_URL = "http://127.0.0.1:18765/notify"
HEALTH_URL = "http://127.0.0.1:18765/health"
ADAPTER_HEALTH_URL = "http://127.0.0.1:18789/adapter/health"

SHOWCASE_ITEMS: list[dict] = [
    {"label": "인사", "text": "SoUL 대표님, 저는 신입 컴페니언 냥냥입니다. 제가 할 수 있는 모션들을 보고드리겠습니다.", "action": "greeting", "emotion": "greeting"},
    {"label": "1", "text": "1번은 머리 긁기입니다.", "action": "scratchHead", "emotion": "think"},
    {"label": "2", "text": "2번은 가리키기입니다.", "action": "point", "emotion": "question"},
    {"label": "3", "text": "3번은 기쁨입니다.", "action": "happy", "emotion": "happy"},
    {"label": "4", "text": "4번은 흥분 점프입니다.", "action": "excited", "emotion": "surprised"},
    {"label": "5", "text": "5번은 화남입니다.", "action": "angry", "emotion": "angry"},
    {"label": "6", "text": "6번은 손 만지작입니다.", "action": "playFingers", "emotion": "awkward"},
    {"label": "7", "text": "7번은 부끄러움입니다.", "action": "shy", "emotion": "love"},
    {"label": "8", "text": "8번은 손 흔들기입니다.", "action": "greeting", "emotion": "greeting"},
    {"label": "9", "text": "9번은 경례입니다.", "action": "salute", "emotion": "relaxed"},
    {"label": "10", "text": "10번은 허리에 손 얹기입니다.", "action": "akimbo"},
    {"label": "11", "text": "11번은 기지개입니다.", "action": "stretch"},
    {"label": "12", "text": "12번은 주먹 펌프입니다.", "action": "angryPump"},
    {"label": "13", "text": "13번은 대기 루프입니다.", "action": "idle_loop"},
    {"label": "14", "text": "14번은 극락정토 춤입니다.", "action": "jile", "mute_bgm": True, "stop_after": True},
    {"label": "15", "text": "15번은 연애 서큘레이션 춤입니다.", "action": "love", "mute_bgm": True, "stop_after": True},
    {"label": "마무리", "text": "이상 열다섯 가지 모션 보고를 마치겠습니다.", "action": "greeting", "emotion": "greeting"},
]


def get_json(url: str) -> dict:
    with urllib.request.urlopen(url, timeout=5) as r:
        return json.loads(r.read().decode("utf-8"))


def post_notify(payload: dict) -> dict:
    data = json.dumps(payload, ensure_ascii=False).encode("utf-8")
    req = urllib.request.Request(
        NOTIFY_URL,
        data=data,
        headers={"Content-Type": "application/json; charset=utf-8"},
        method="POST",
    )
    with urllib.request.urlopen(req, timeout=10) as r:
        return json.loads(r.read().decode("utf-8"))


def main() -> int:
    # 1. Wait for viewer SSE connection
    print("=== Waiting for enhanced Claw Sama viewer SSE connection ===", flush=True)
    for i in range(40):
        try:
            ah = get_json(ADAPTER_HEALTH_URL)
            if ah.get("sse_clients", 0) >= 1:
                print(f"Adapter ready! sse_clients={ah['sse_clients']} supported_actions={len(ah.get('supported_actions', []))}", flush=True)
                break
        except Exception:
            pass
        time.sleep(0.5)
    else:
        print("ERROR: No SSE client connected on 18789!", flush=True)
        return 1

    # Give VRM model a brief moment to finish initial loading
    time.sleep(3.5)

    start_health = get_json(HEALTH_URL)
    base_total = int(start_health.get("total_played", 0))
    t0 = time.time()

    # 2. Enqueue all 17 sentences sequentially in FIFO order
    print(f"\n=== Enqueueing {len(SHOWCASE_ITEMS)} showcase sentences ===", flush=True)
    queued_ids = []
    for item in SHOWCASE_ITEMS:
        payload = {
            "text": item["text"],
            "action": item["action"],
            "mute_bgm": item.get("mute_bgm", True),
            "stop_after": item.get("stop_after", False),
        }
        if item.get("emotion"):
            payload["emotion"] = item["emotion"]
        resp = post_notify(payload)
        queued_ids.append(resp["id"])
        print(f"  [{item['label']:>3s}] queued id={resp['id']:2d} action={item['action']:<12s} mute_bgm={payload['mute_bgm']} text={item['text']!r}", flush=True)

    # 3. Wait for all 17 to finish playing
    target_total = base_total + len(SHOWCASE_ITEMS)
    deadline = time.time() + 300
    last_seen = base_total
    health = {}
    while time.time() < deadline:
        health = get_json(HEALTH_URL)
        cur = int(health.get("total_played", 0))
        if cur > last_seen:
            ev = health.get("last_event", {})
            print(
                f"  -> DONE #{ev.get('id')} order={ev.get('play_order')} action={ev.get('action')} "
                f"dur={ev.get('duration_sec')}s play_sec={ev.get('play_sec')}s rms={ev.get('rms')} "
                f"backend={ev.get('playback_backend')} progress={cur - base_total}/{len(SHOWCASE_ITEMS)}",
                flush=True,
            )
            last_seen = cur
        if cur >= target_total and int(health.get("queue_size", 0)) == 0:
            break
        time.sleep(0.5)

    total_elapsed = round(time.time() - t0, 2)
    events = [e for e in health.get("recent_events", []) if e.get("id") in queued_ids]
    ah = get_json(ADAPTER_HEALTH_URL)
    acks = [a for a in ah.get("recent_action_acks", []) if a.get("req_id") in queued_ids and a.get("name") != "idle_loop" or (a.get("req_id") in queued_ids)]
    ack_by_req: dict[int, list[dict]] = {}
    for a in acks:
        ack_by_req.setdefault(int(a["req_id"]), []).append(a)

    print(f"\n=== VERIFICATION SUMMARY (elapsed={total_elapsed}s, completed={len(events)}/{len(SHOWCASE_ITEMS)}) ===", flush=True)
    ok = True
    overlaps = 0
    if len(events) != len(SHOWCASE_ITEMS):
        print(f"ERROR: Expected {len(SHOWCASE_ITEMS)} events, got {len(events)}", flush=True)
        ok = False

    summary_rows = []
    for i, e in enumerate(events):
        expected = SHOWCASE_ITEMS[i]
        gap = None
        if i > 0:
            gap = round(e["play_started_at"] - events[i - 1]["play_finished_at"], 3)
            if gap < 0:
                overlaps += 1
                ok = False
        req_acks = ack_by_req.get(int(e["id"]), [])
        matched_ack = next((a for a in req_acks if a.get("name") == expected["action"]), None)
        if not matched_ack:
            ok = False
        if e.get("playback_backend") != "claw_sama_lipsync" or e.get("status") != "played" or e.get("rms", 0) < 0.005:
            ok = False
        if e.get("action") != expected["action"]:
            ok = False
        row = {
            "label": expected["label"],
            "id": e["id"],
            "order": e["play_order"],
            "action": e["action"],
            "ack_kind": matched_ack.get("kind") if matched_ack else None,
            "ack_name": matched_ack.get("name") if matched_ack else None,
            "mute_bgm": e.get("mute_bgm"),
            "dur_s": e.get("duration_sec"),
            "play_s": e.get("play_sec"),
            "rms": e.get("rms"),
            "gap_s": gap,
            "action_start": e.get("action_started_at"),
            "lipsync_start": e.get("lipsync_started_at"),
            "lipsync_end": e.get("lipsync_finished_at"),
            "text": e.get("text"),
        }
        summary_rows.append(row)
        print(
            f"  [{row['label']:>3s}] #{row['id']:2d} order={row['order']:2d} action={row['action']:<12s} "
            f"ack={row['ack_kind']}:{row['ack_name']} mute_bgm={row['mute_bgm']} "
            f"dur={row['dur_s']}s play={row['play_s']}s rms={row['rms']} gap={row['gap_s']}",
            flush=True,
        )

    out_json = os.path.join(os.path.dirname(os.path.abspath(__file__)), "logs", "showcase_15_result.json")
    os.makedirs(os.path.dirname(out_json), exist_ok=True)
    with open(out_json, "w", encoding="utf-8") as f:
        json.dump(
            {
                "total_items": len(SHOWCASE_ITEMS),
                "completed_items": len(events),
                "overlaps": overlaps,
                "total_elapsed_sec": total_elapsed,
                "pass": ok,
                "rows": summary_rows,
            },
            f,
            ensure_ascii=False,
            indent=2,
        )

    print(f"\nOVERLAPS: {overlaps} | TOTAL_ELAPSED: {total_elapsed}s | RESULT_JSON: {out_json}", flush=True)
    if ok:
        print("PASS: All 17 sentences (Intro + 15 actions + Outro) verified with ZERO overlap & full client ACK!", flush=True)
        return 0
    print("FAIL: One or more checks failed!", flush=True)
    return 2


if __name__ == "__main__":
    sys.exit(main())
