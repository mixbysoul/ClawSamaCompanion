import { useEffect, useRef, useState, useCallback } from 'react'
import { VRMScene } from './components/VRMScene'
import type { VRMSceneHandle, TouchRegion } from './components/VRMScene'
import { TextBubble } from './components/TextBubble'
import type { OnVrmMessage, UiControlPayload } from './components/TextBubble'
import { ChatInput } from './components/ChatInput'
import { ResizeHandles } from './components/ResizeHandles'
import { SettingsPanel } from './components/SettingsPanel'
import { usePassThrough } from './hooks/usePassThrough'
import { dancePresets } from './motion-controller'
import { LipSync } from './lip-sync'
import { bindScene } from './api'
import { getCurrentWindow } from '@tauri-apps/api/window'
import { listen } from '@tauri-apps/api/event'
import { invoke } from '@tauri-apps/api/core'
import { HistoryPanel } from './components/HistoryPanel'
import { MoodIndicator } from './components/MoodIndicator'
import { Menu, Pin, Move, RotateCcw, Rotate3D, EyeOff, Settings, Music, RefreshCw } from 'lucide-react'
import { DEFAULT_LANGUAGE, detectLanguage, normalizeLanguage, tr, type Language, type StringKey } from './i18n'

const DEFAULT_MODEL = '/model1.vrm'
const OPENCLAW_URL = 'http://127.0.0.1:18789'

// Module-level to survive any component remount
let lastTouchMemoTime = 0
const TOUCH_MEMO_COOLDOWN = 3_000
let lastTouchChatTime = 0
const TOUCH_CHAT_COOLDOWN = 60_000

// 情绪 → 动作映射 (action names from motion-controller presets)
const emotionActionMap: Record<string, string> = {
  think: 'scratchHead',
  question: 'point',
  curious: 'scratchHead',
  happy: 'happy',
  surprised: 'excited',
  angry: 'angry',
  awkward: 'playFingers',
  sad: 'shy',
  love: 'shy',
  flirty: 'shy',
  greeting: 'greeting',
  relaxed: 'salute',
  neutral: 'salute',
}


const btnStyle: React.CSSProperties = {
  width: 32,
  height: 32,
  border: 'none',
  borderRadius: 6,
  background: 'rgba(125, 125, 125, 0.28)',
  backdropFilter: 'blur(6px)',
  display: 'flex',
  alignItems: 'center',
  justifyContent: 'center',
  color: 'rgba(255, 255, 255, 0.8)',
  fontSize: 16,
  cursor: 'pointer',
}

export default function App() {
  const sceneRef = useRef<VRMSceneHandle>(null)
  const [pinned, setPinned] = useState(true)
  const [tracking, setTracking] = useState<'mouse' | 'camera'>('mouse')
  const [gazeStrength, setGazeStrength] = useState(1.4)
  const [showText, setShowText] = useState(true)
  const [collapsed, setCollapsed] = useState(false)

  const [ttsEnabled, setTtsEnabled] = useState(true)
  const [modelPath, setModelPath] = useState(DEFAULT_MODEL)
  const [settingsOpen, setSettingsOpen] = useState(false)
  const [historyOpen, setHistoryOpen] = useState(false)
  const [hideUI, setHideUI] = useState(false)
  const [volume, setVolume] = useState(0.5)
  const [uiAlign, setUiAlign] = useState<'left' | 'right'>('right')
  const [dancing, setDancing] = useState(false)
  const [currentDance, setCurrentDance] = useState('jile')
  const [customDancePreset, setCustomDancePreset] = useState<import('./motion-controller').DancePreset | undefined>(undefined)
  const [hideMood, setHideMood] = useState(false)
  const [screenObserve, setScreenObserve] = useState(false)
  const [screenObserveInterval, setScreenObserveInterval] = useState(60)
  const [language, setLanguage] = useState<Language>(DEFAULT_LANGUAGE)
  const t = (key: StringKey) => tr(language, key)
  // First-run onboarding (ClawSamaCompanion): Companion name + user call name.
  const [onboardingOpen, setOnboardingOpen] = useState(false)
  const [onboardingCompanionName, setOnboardingCompanionName] = useState('')
  const [onboardingUserCallName, setOnboardingUserCallName] = useState('')
  usePassThrough(!settingsOpen && !historyOpen && !onboardingOpen)

  // Load persisted settings on mount
  useEffect(() => {
    fetch(`${OPENCLAW_URL}/plugins/claw-sama/settings`)
      .then((r) => r.json())
      .then((s) => {
        if (s.modelPath) setModelPath(s.modelPath)
        if (s.ttsEnabled !== undefined) setTtsEnabled(s.ttsEnabled)
        if (s.showText !== undefined) setShowText(s.showText)
        if (s.hideUI !== undefined) setHideUI(s.hideUI)
        if (s.tracking) { setTracking(s.tracking); sceneRef.current?.setTrackingMode(s.tracking) }
        if (typeof s.gazeStrength === 'number') { setGazeStrength(s.gazeStrength); sceneRef.current?.setGazeStrength(s.gazeStrength) }
        if (s.volume !== undefined) { setVolume(s.volume); LipSync.getInstance().setVolume(s.volume); sceneRef.current?.setBgmVolume(s.volume) }
        if (s.uiAlign) setUiAlign(s.uiAlign)
        if (s.hideMood !== undefined) setHideMood(s.hideMood)
        if (s.screenObserve !== undefined) setScreenObserve(s.screenObserve)
        if (s.screenObserveInterval !== undefined) setScreenObserveInterval(s.screenObserveInterval)
        if (s.currentDance) setCurrentDance(s.currentDance)
        if (s.onboardingCompleted !== true) {
          setOnboardingCompanionName(String(s.companionName || s.characterName || '냥냥'))
          setOnboardingUserCallName(String(s.userCallName || 'SoUL 대표님'))
          setOnboardingOpen(true)
        }
        if (s.customDancePreset) setCustomDancePreset(s.customDancePreset)
        if (s.language) {
          setLanguage(normalizeLanguage(s.language))
        } else {
          // No saved language — persist the detected system language (default: Korean)
          const detected = detectLanguage()
          fetch(`${OPENCLAW_URL}/plugins/claw-sama/settings`, {
            method: 'POST',
            headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify({ language: detected }),
          }).catch(() => {})
        }
      })
      .catch(() => {})
  }, [])

  const saveSettings = (patch: Record<string, unknown>) => {
    fetch(`${OPENCLAW_URL}/plugins/claw-sama/settings`, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(patch),
    }).catch(() => {})
  }

  // Keep the native tray menu in the same language as the settings panel.
  useEffect(() => {
    if (!('__TAURI_INTERNALS__' in window)) return
    invoke('set_tray_language', {
      showHide: tr(language, 'trayShowHide'),
      settings: tr(language, 'settings'),
      quit: tr(language, 'trayQuit'),
    }).catch(() => {})
  }, [language])

  useEffect(() => {
    if (!('__TAURI_INTERNALS__' in window)) return
    const unlisten = listen('open-settings', () => setSettingsOpen(true))
    return () => { unlisten.then((f) => f()) }
  }, [])

  useEffect(() => {
    bindScene(sceneRef.current)
    return () => bindScene(null)
  })

  const handleVolumeChange = useCallback((v: number) => {
    setVolume(v)
    LipSync.getInstance().setVolume(v)
    sceneRef.current?.setBgmVolume(v)
    saveSettings({ volume: v })
  }, [])

  const handleTrackingChange = useCallback((mode: 'mouse' | 'camera') => {
    sceneRef.current?.setTrackingMode(mode)
    setTracking(mode)
    saveSettings({ tracking: mode })
  }, [])

  const handleGazeStrengthChange = useCallback((v: number) => {
    sceneRef.current?.setGazeStrength(v)
    setGazeStrength(v)
    saveSettings({ gazeStrength: v })
  }, [])

  const handleVrmMessage: OnVrmMessage = useCallback((msg) => {
    if (!sceneRef.current) return

    const sendAck = (kind: string, name: string) => {
      fetch(`${OPENCLAW_URL}/plugins/claw-sama/action_ack`, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({
          kind,
          name,
          req_id: msg.reqId,
          play_order: msg.playOrder,
          client_ts: Date.now() / 1000,
          mute_bgm: msg.muteBgm ?? false,
        }),
      }).catch(() => {})
    }

    if (msg.resetToIdle) {
      sceneRef.current.stopDance()
      if (msg.emotion) sceneRef.current.setEmotionWithReset(msg.emotion, msg.emotionDuration ?? 3000, msg.emotionIntensity)
      else sceneRef.current.setEmotion('neutral')
      sendAck('idle', 'idle_loop')
      return
    }

    if (msg.dance) {
      if (msg.emotion) sceneRef.current.setEmotionWithReset(msg.emotion, msg.emotionDuration ?? 10000, msg.emotionIntensity)
      sceneRef.current.playDance(msg.dance, msg.muteBgm ?? true, true)
      sendAck('dance', msg.dance)
      return
    }

    if (msg.action) {
      if (msg.emotion) sceneRef.current.setEmotionWithReset(msg.emotion, msg.emotionDuration ?? 8000, msg.emotionIntensity)
      if (msg.action === 'idle_loop' || msg.action === 'idle') {
        sceneRef.current.stopDance()
        sendAck('idle', 'idle_loop')
      } else if (msg.action in dancePresets) {
        sceneRef.current.playDance(msg.action, msg.muteBgm ?? true, true)
        sendAck('dance', msg.action)
      } else {
        sceneRef.current.playAction(msg.action, false, msg.actionForce ?? true)
        sendAck('action', msg.action)
      }
      return
    }

    if (msg.emotion) {
      const action = emotionActionMap[msg.emotion]
      if (msg.text) {
        // 回复消息：表情和动作同时触发（文字出现1s后由TextBubble延迟调用）
        sceneRef.current.setEmotionWithReset(msg.emotion, msg.emotionDuration ?? 5000, msg.emotionIntensity)
        if (action) sceneRef.current.playAction(action)
      } else {
        // 思考阶段：hold 动作，10s 后自动 reset
        sceneRef.current.setEmotionWithReset(msg.emotion, msg.emotionDuration ?? 10000, msg.emotionIntensity)
        if (action) sceneRef.current.playAction(action, true)
      }
    }
  }, [])

  // ── Idle fidget: random emotion + action every ~60s when idle ──────────────
  const lastActivityRef = useRef(Date.now())
  // Reset idle timer whenever a VRM message arrives
  const originalHandleVrmMessage = handleVrmMessage
  const handleVrmMessageWithActivity: OnVrmMessage = useCallback((msg) => {
    lastActivityRef.current = Date.now()
    originalHandleVrmMessage(msg)
  }, [originalHandleVrmMessage])

  useEffect(() => {
    const allEmotions = [
      'happy', 'sad', 'angry', 'surprised', 'think', 'awkward',
      'question', 'curious', 'neutral', 'love', 'flirty', 'greeting', 'relaxed',
    ]
    const allActions = [
      'akimbo', 'playFingers', 'scratchHead', 'stretch',
      'happy', 'angry', 'greeting', 'excited', 'shy',
      'point', 'salute', 'angryPump',
    ]
    const IDLE_THRESHOLD_MS = 30_000
    const FIDGET_CHECK_MS = 15_000 // check every 15s, randomness inside

    const timer = setInterval(() => {
      const idleMs = Date.now() - lastActivityRef.current
      if (idleMs < IDLE_THRESHOLD_MS) return
      // 50% chance each check to avoid being too predictable
      if (Math.random() > 0.5) return

      const emotion = allEmotions[Math.floor(Math.random() * allEmotions.length)]
      const action = allActions[Math.floor(Math.random() * allActions.length)]
      const intensity = 0.4 + Math.random() * 0.4 // 0.4–0.8
      sceneRef.current?.setEmotionWithReset(emotion, 3000 + Math.random() * 2000, intensity)
      sceneRef.current?.playAction(action)
      lastActivityRef.current = Date.now() // reset so we don't spam
    }, FIDGET_CHECK_MS)

    return () => clearInterval(timer)
  }, [])

  // ── Dancing mood boost: +1 every 30s ─────────
  useEffect(() => {
    if (!dancing) return
    const timer = setInterval(() => {
      fetch(`${OPENCLAW_URL}/plugins/claw-sama/mood/adjust`, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ delta: 1, max: 90 }),
      }).catch(() => {})
    }, 30_000)
    return () => clearInterval(timer)
  }, [dancing])

  // ── Screen observation: capture desktop & send to LLM periodically ─────────
  useEffect(() => {
    if (!screenObserve) return
    const intervalMs = screenObserveInterval * 1000

    const doObserve = () => {
      fetch(`${OPENCLAW_URL}/plugins/claw-sama/screen/observe`, { method: 'POST' })
        .catch(() => {})
    }

    const timer = setInterval(doObserve, intervalMs)
    // Also fire once immediately on enable
    doObserve()

    return () => clearInterval(timer)
  }, [screenObserve, screenObserveInterval])

  // Capture VRM screenshot and upload to server (debounced to avoid duplicates)
  const screenshotTimer = useRef<ReturnType<typeof setTimeout> | null>(null)
  const uploadVrmScreenshot = useCallback(() => {
    if (screenshotTimer.current) clearTimeout(screenshotTimer.current)
    screenshotTimer.current = setTimeout(() => {
      screenshotTimer.current = null
      const dataUrl = sceneRef.current?.captureScreenshot()
      if (!dataUrl) return
      fetch(`${OPENCLAW_URL}/plugins/claw-sama/persona/screenshot`, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ image: dataUrl }),
      }).catch(() => {})
    }, 500)
  }, [])

  const clearContext = async () => {
    try {
      await fetch(`${OPENCLAW_URL}/plugins/claw-sama/context/clear`, { method: 'POST' })
    } catch { /* ignore */ }
  }

  // 全局快捷键: Tab 展开/折叠菜单
  useEffect(() => {
    const onKeyDown = (e: KeyboardEvent) => {
      if (e.target instanceof HTMLInputElement || e.target instanceof HTMLTextAreaElement) return
      if (e.key === 'Tab') {
        e.preventDefault()
        setCollapsed((v) => !v)
      }
      if (e.key === 'F4') {
        e.preventDefault()
        setSettingsOpen((v) => !v)
      }
      if (e.key === 'F8') {
        e.preventDefault()
        setHideUI((prev) => {
          const next = !prev
          saveSettings({ hideUI: next })
          return next
        })
      }
      if (e.key === 'F5') {
        e.preventDefault()
        window.location.reload()
      }
    }
    window.addEventListener('keydown', onKeyDown)
    return () => window.removeEventListener('keydown', onKeyDown)
  }, [])

  // ── Touch interaction: immediate reaction + verbal response ──────────
  // Each region has multiple possible reactions, randomly selected (from lobe-vidol female defaults)
  const touchReactions: Record<TouchRegion, { emotion: string; action?: string }[]> = {
    head: [
      { emotion: 'relaxed', action: 'happy' },
      { emotion: 'relaxed', action: 'shy' },
      { emotion: 'relaxed', action: 'happy' },
      { emotion: 'relaxed', action: 'shy' },
      { emotion: 'angry', action: 'angryPump' },
      { emotion: 'relaxed', action: 'excited' },
    ],
    arm: [
      { emotion: 'surprised', action: 'excited' },
      { emotion: 'happy', action: 'happy' },
      { emotion: 'relaxed', action: 'greeting' },
      { emotion: 'relaxed', action: 'salute' },
      { emotion: 'relaxed', action: 'akimbo' },
    ],
    chest: [
      { emotion: 'angry', action: 'angryPump' },
      { emotion: 'angry', action: 'angry' },
      { emotion: 'angry', action: 'point' },
    ],
    belly: [
      { emotion: 'angry', action: 'angryPump' },
      { emotion: 'angry', action: 'angry' },
      { emotion: 'awkward', action: 'playFingers' },
      { emotion: 'angry', action: 'akimbo' },
    ],
    buttocks: [
      { emotion: 'angry', action: 'angryPump' },
      { emotion: 'angry', action: 'point' },
      { emotion: 'sad', action: 'shy' },
    ],
    leg: [
      { emotion: 'sad', action: 'shy' },
      { emotion: 'angry', action: 'angry' },
      { emotion: 'angry', action: 'point' },
      { emotion: 'angry', action: 'angryPump' },
      { emotion: 'awkward', action: 'playFingers' },
    ],
  }

  const regionLabels: Record<TouchRegion, string> = {
    ko: { head: '머리', arm: '팔', chest: '가슴', belly: '배', buttocks: '엉덩이', leg: '다리' },
    en: { head: 'head', arm: 'arm', chest: 'chest', belly: 'belly', buttocks: 'buttocks', leg: 'leg' },
    ja: { head: '頭', arm: '腕', chest: '胸', belly: 'お腹', buttocks: 'お尻', leg: '脚' },
    zh: { head: '头', arm: '手臂', chest: '胸', belly: '肚子', buttocks: '屁股', leg: '腿' },
  }[language]

  const handleTouch = useCallback((region: TouchRegion) => {
    const reactions = touchReactions[region]
    if (!reactions?.length) return
    const visual = reactions[Math.floor(Math.random() * reactions.length)]

    // Immediate visual feedback (always)
    lastActivityRef.current = Date.now()
    sceneRef.current?.setEmotionWithReset(visual.emotion, 3000, 0.8)
    if (visual.action) sceneRef.current?.playAction(visual.action)

    const now = Date.now()
    const prompt = {
      ko: `[사용자가 당신의 ${regionLabels[region]}을(를) 만졌어요]`,
      en: `[The user touched your ${regionLabels[region]}]`,
      ja: `[ユーザーがあなたの${regionLabels[region]}を触りました]`,
      zh: `[用户摸了摸你的${regionLabels[region]}]`,
    }[language]

    // Always write to session history (3s cooldown)
    if (now - lastTouchMemoTime > TOUCH_MEMO_COOLDOWN) {
      lastTouchMemoTime = now
      fetch(`${OPENCLAW_URL}/plugins/claw-sama/session/memo`, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ text: prompt }),
      }).catch(() => {})
    }

    // Send to backend for verbal response (60s cooldown, 50% chance)
    if (now - lastTouchChatTime > TOUCH_CHAT_COOLDOWN && Math.random() < 0.5) {
      lastTouchChatTime = now
      fetch(`${OPENCLAW_URL}/plugins/claw-sama/touch`, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ region, prompt }),
      }).catch(() => {})
    }
  }, [language])

  const handleUiControl = useCallback((ctrl: UiControlPayload) => {
    if (ctrl.hideUI !== undefined) {
      setHideUI(ctrl.hideUI)
    }
    if (ctrl.settingsOpen !== undefined) {
      setSettingsOpen(ctrl.settingsOpen)
    }
    if (ctrl.toggleSettings) {
      setSettingsOpen((v) => !v)
    }
    if (ctrl.resetCamera) {
      sceneRef.current?.resetCamera()
    }
  }, [])

  const isElectron = typeof window !== 'undefined' && 'electronWindow' in window
  const isNative = ('__TAURI_INTERNALS__' in window) || isElectron

  const togglePin = async () => {
    if ('__TAURI_INTERNALS__' in window) {
      const win = getCurrentWindow()
      const next = !pinned
      await win.setAlwaysOnTop(next)
      setPinned(next)
    } else if (isElectron) {
      const next = !pinned
      await (window as any).electronWindow?.setAlwaysOnTop?.(next)
      setPinned(next)
    }
  }

  return (
    <div
      style={{
        width: '100vw',
        height: '100vh',
        background: isNative ? 'transparent' : 'linear-gradient(180deg, #1b2234 0%, #2a334d 100%)',
        overflow: 'hidden',
        position: 'relative',
      }}
    >
      <ResizeHandles />
      <VRMScene ref={sceneRef} modelPath={modelPath} onTouch={handleTouch} onModelLoaded={uploadVrmScreenshot} />
      {!hideMood && <MoodIndicator uiAlign={uiAlign} />}
      <TextBubble onMessage={handleVrmMessageWithActivity} onUiControl={handleUiControl} enabled={showText} ttsEnabled={ttsEnabled} />
      {!hideUI && <ChatInput uiAlign={uiAlign} onHistoryOpen={() => setHistoryOpen(true)} onNewSession={clearContext} language={language} />}
      <HistoryPanel
        visible={historyOpen}
        onClose={() => setHistoryOpen(false)}
        language={language}
      />
      {onboardingOpen && (
        <div
          data-no-passthrough
          style={{
            position: 'absolute', inset: 0, zIndex: 900,
            display: 'flex', alignItems: 'center', justifyContent: 'center',
            background: 'rgba(10, 12, 20, 0.55)',
          }}
        >
          <div
            data-no-passthrough
            style={{
              width: 380, maxWidth: 'calc(100vw - 24px)',
              background: 'rgba(28, 30, 42, 0.97)', color: '#fff',
              border: '1px solid rgba(255,255,255,0.15)', borderRadius: 14,
              padding: 20, boxShadow: '0 12px 40px rgba(0,0,0,0.45)',
              fontFamily: 'system-ui, sans-serif',
            }}
          >
            <div style={{ fontSize: 17, fontWeight: 700, marginBottom: 8 }}>{t('onboardingTitle')}</div>
            <div style={{ fontSize: 12.5, lineHeight: 1.55, color: 'rgba(255,255,255,0.72)', marginBottom: 16 }}>
              {t('onboardingDesc')}
            </div>
            <div style={{ fontSize: 12, marginBottom: 4 }}>{t('companionName')}</div>
            <input
              value={onboardingCompanionName}
              onChange={(e) => setOnboardingCompanionName(e.target.value)}
              placeholder={t('companionNamePlaceholder')}
              style={{
                width: '100%', boxSizing: 'border-box', padding: '9px 10px',
                borderRadius: 8, border: '1px solid rgba(255,255,255,0.18)',
                background: 'rgba(255,255,255,0.08)', color: '#fff', fontSize: 14, outline: 'none',
              }}
            />
            <div style={{ fontSize: 12, marginTop: 12, marginBottom: 4 }}>{t('userCallName')}</div>
            <input
              value={onboardingUserCallName}
              onChange={(e) => setOnboardingUserCallName(e.target.value)}
              placeholder={t('userCallNamePlaceholder')}
              style={{
                width: '100%', boxSizing: 'border-box', padding: '9px 10px',
                borderRadius: 8, border: '1px solid rgba(255,255,255,0.18)',
                background: 'rgba(255,255,255,0.08)', color: '#fff', fontSize: 14, outline: 'none',
              }}
            />
            <button
              disabled={!onboardingCompanionName.trim() || !onboardingUserCallName.trim()}
              onClick={() => {
                const name = onboardingCompanionName.trim()
                const call = onboardingUserCallName.trim()
                if (!name || !call) return
                saveSettings({
                  companionName: name, characterName: name,
                  userCallName: call, onboardingCompleted: true,
                })
                setOnboardingOpen(false)
              }}
              style={{
                width: '100%', marginTop: 18, padding: '10px 0', border: 'none', borderRadius: 9,
                background: 'rgba(100, 160, 255, 0.75)', color: '#fff', fontSize: 14, fontWeight: 600,
                cursor: 'pointer',
                opacity: (!onboardingCompanionName.trim() || !onboardingUserCallName.trim()) ? 0.4 : 1,
              }}
            >
              {t('onboardingStart')}
            </button>
          </div>
        </div>
      )}
      <SettingsPanel
        visible={settingsOpen}
        onClose={() => setSettingsOpen(false)}
        currentModel={modelPath}
        onModelChange={(m) => { setModelPath(m); setDancing(false); saveSettings({ modelPath: m }) }}
        hideUI={hideUI}
        onHideUIChange={(v) => { setHideUI(v); saveSettings({ hideUI: v }) }}
        showText={showText}
        onShowTextChange={(v) => { setShowText(v); saveSettings({ showText: v }) }}
        ttsEnabled={ttsEnabled}
        onTtsEnabledChange={(v) => { setTtsEnabled(v); saveSettings({ ttsEnabled: v }) }}
        tracking={tracking}
        onTrackingChange={handleTrackingChange}
        gazeStrength={gazeStrength}
        onGazeStrengthChange={handleGazeStrengthChange}
        volume={volume}
        onVolumeChange={handleVolumeChange}
        uiAlign={uiAlign}
        onUiAlignChange={(v) => { setUiAlign(v); saveSettings({ uiAlign: v }) }}
        hideMood={hideMood}
        onHideMoodChange={(v) => { setHideMood(v); saveSettings({ hideMood: v }) }}
        screenObserve={screenObserve}
        onScreenObserveChange={(v) => { setScreenObserve(v); saveSettings({ screenObserve: v }) }}
        screenObserveInterval={screenObserveInterval}
        onScreenObserveIntervalChange={(v) => { setScreenObserveInterval(v); saveSettings({ screenObserveInterval: v }) }}
        captureVrmScreenshot={() => sceneRef.current?.captureScreenshot() ?? null}
        language={language}
        onLanguageChange={(v) => { setLanguage(v); saveSettings({ language: v }) }}
        currentDance={currentDance}
        onDanceChange={(id, preset) => {
          setCurrentDance(id)
          setCustomDancePreset(preset)
          saveSettings({ currentDance: id, customDancePreset: preset })
        }}
      />
      {hideUI && (
        <div
          data-no-passthrough
          style={{
            position: 'absolute',
            top: 8,
            ...(uiAlign === 'left' ? { left: 8 } : { right: 8 }),
            display: 'flex',
            gap: 4,
            opacity: 0.45,
            transition: 'opacity 0.2s',
            zIndex: 500,
          }}
          onMouseEnter={(e) => { e.currentTarget.style.opacity = '1' }}
          onMouseLeave={(e) => { e.currentTarget.style.opacity = '0.45' }}
        >
          <button
            onClick={() => { setHideUI(false); saveSettings({ hideUI: false }) }}
            style={{ ...btnStyle, width: 28, height: 28 }}
            title={t('showUi')}
          >
            <Menu size={14} />
          </button>
          <button
            onClick={() => setSettingsOpen(true)}
            style={{ ...btnStyle, width: 28, height: 28 }}
            title={t('settingsShortcut')}
          >
            <Settings size={14} />
          </button>
        </div>
      )}
      {!hideUI && <div
        style={{
          position: 'absolute',
          top: 8,
          ...(uiAlign === 'left' ? { left: 8 } : { right: 8 }),
          display: 'flex',
          flexDirection: 'column',
          gap: 4,
        }}
      >
        <button
          onClick={() => setCollapsed((v) => !v)}
          style={btnStyle}
          title={collapsed ? t('expandMenu') : t('collapseMenu')}
        >
          <Menu size={16} />
        </button>
        {!collapsed && <>
          <button
            onClick={() => setSettingsOpen(true)}
            style={btnStyle}
            title={t('settingsShortcut')}
          >
            <Settings size={16} />
          </button>
          <button
            onClick={() => window.location.reload()}
            style={btnStyle}
            title={t('refresh')}
          >
            <RefreshCw size={16} />
          </button>
          <button
            onClick={() => {
              if ('__TAURI_INTERNALS__' in window) getCurrentWindow().hide()
              else if (isElectron) (window as any).electronWindow?.hide?.()
            }}
            style={btnStyle}
            title={t('hideWindow')}
          >
            <EyeOff size={16} />
          </button>
          <button
            onClick={togglePin}
            style={{ ...btnStyle, opacity: pinned ? 1 : 0.5 }}
            title={pinned ? t('unpin') : t('pinToTop')}
          >
            <Pin size={16} />
          </button>
          <button
            onMouseDown={(e) => {
              e.preventDefault()
              ;(window as any).__clawDragging = true
              let lastX = e.clientX
              let lastY = e.clientY
              const onMove = (ev: MouseEvent) => {
                sceneRef.current?.panCamera(ev.clientX - lastX, ev.clientY - lastY)
                lastX = ev.clientX
                lastY = ev.clientY
              }
              const onUp = () => {
                ;(window as any).__clawDragging = false
                window.removeEventListener('mousemove', onMove)
                window.removeEventListener('mouseup', onUp)
              }
              window.addEventListener('mousemove', onMove)
              window.addEventListener('mouseup', onUp)
            }}
            style={{ ...btnStyle, cursor: 'grab' }}
            title={t('dragMove')}
          >
            <Move size={16} />
          </button>
          <button
            onMouseDown={(e) => {
              e.preventDefault()
              ;(window as any).__clawDragging = true
              let lastX = e.clientX
              let lastY = e.clientY
              const onMove = (ev: MouseEvent) => {
                sceneRef.current?.rotateCamera(ev.clientX - lastX, ev.clientY - lastY)
                lastX = ev.clientX
                lastY = ev.clientY
              }
              const onUp = () => {
                ;(window as any).__clawDragging = false
                window.removeEventListener('mousemove', onMove)
                window.removeEventListener('mouseup', onUp)
              }
              window.addEventListener('mousemove', onMove)
              window.addEventListener('mouseup', onUp)
            }}
            style={{ ...btnStyle, cursor: 'grab' }}
            title={t('dragRotate')}
          >
            <Rotate3D size={16} />
          </button>
          <button
            onClick={() => {
              if (dancing) {
                sceneRef.current?.reset()
                setDancing(false)
              } else {
                const label = currentDance.startsWith('custom:') && customDancePreset
                  ? customDancePreset.label
                  : dancePresets[currentDance]?.label ?? currentDance
                if (currentDance.startsWith('custom:') && customDancePreset) {
                  sceneRef.current?.playDance(customDancePreset)
                } else {
                  sceneRef.current?.playDance(currentDance)
                }
                setDancing(true)
                // Record dance event in session history (no LLM reply)
                fetch(`${OPENCLAW_URL}/plugins/claw-sama/session/memo`, {
                  method: 'POST',
                  headers: { 'Content-Type': 'application/json' },
                  body: JSON.stringify({ text: `[用户邀请你跳了一支舞:${label}]` }),
                }).catch(() => {})
              }
            }}
            style={{
              ...btnStyle,
              ...(dancing ? { background: 'rgba(34, 197, 94, 0.6)' } : {}),
            }}
            title={dancing ? t('stopDance') : t('dance')}
          >
            <Music size={16} />
          </button>
        </>}
      </div>}
    </div>
  )
}
