import { useState, useEffect, useRef, useCallback } from 'react'
import { X, Play, Loader, Sparkles, Trash2, Upload, Music } from 'lucide-react'
import { getCurrentWindow } from '@tauri-apps/api/window'
import { invoke } from '@tauri-apps/api/core'
import { dancePresets, type DancePreset } from '../motion-controller'
import { LANGUAGE_OPTIONS, tr, type Language, type StringKey } from '../i18n'

interface DanceItem {
  id: string
  label: string
  vmdUrl: string
  bgmUrl?: string
  builtin?: boolean
}

interface SettingsPanelProps {
  visible: boolean
  onClose: () => void
  currentModel: string
  onModelChange: (path: string) => void
  hideUI: boolean
  onHideUIChange: (v: boolean) => void
  showText: boolean
  onShowTextChange: (v: boolean) => void
  ttsEnabled: boolean
  onTtsEnabledChange: (v: boolean) => void
  tracking: 'mouse' | 'camera'
  onTrackingChange: (v: 'mouse' | 'camera') => void
  gazeStrength: number
  onGazeStrengthChange: (v: number) => void
  volume: number
  onVolumeChange: (v: number) => void
  uiAlign: 'left' | 'right'
  onUiAlignChange: (v: 'left' | 'right') => void
  hideMood: boolean
  onHideMoodChange: (v: boolean) => void
  screenObserve: boolean
  onScreenObserveChange: (v: boolean) => void
  screenObserveInterval: number
  onScreenObserveIntervalChange: (v: number) => void
  /** Return a data URL screenshot of the current VRM canvas */
  captureVrmScreenshot?: () => string | null
  language: Language
  onLanguageChange: (v: Language) => void
  currentDance: string
  onDanceChange: (id: string, preset?: DancePreset) => void
}

type Tab = 'general' | 'agent' | 'voice' | 'model' | 'persona' | 'dance'

type AgentId = 'muse' | 'gemini' | 'claude' | 'grok' | 'local'
const AGENT_OPTIONS: { id: AgentId; nameKey: StringKey; descKey: StringKey }[] = [
  { id: 'muse', nameKey: 'agentMuse', descKey: 'agentMuseDesc' },
  { id: 'gemini', nameKey: 'agentGemini', descKey: 'agentGeminiDesc' },
  { id: 'claude', nameKey: 'agentClaude', descKey: 'agentClaudeDesc' },
  { id: 'grok', nameKey: 'agentGrok', descKey: 'agentGrokDesc' },
  { id: 'local', nameKey: 'agentOllama', descKey: 'agentOllamaDesc' },
]

const OPENCLAW_URL = 'http://127.0.0.1:18789'
const BUILTIN_MODELS = ['/model1.vrm', '/model2.vrm', '/model3.vrm', '/model4.vrm', '/model5.vrm']

const EDGE_VOICES = [
  { id: 'ko-KR-SunHiNeural', label: 'SunHi (한국어 여)' },
  { id: 'ko-KR-InJoonNeural', label: 'InJoon (한국어 남)' },
  { id: 'ko-KR-HyunsuNeural', label: 'Hyunsu (한국어 남)' },
  { id: 'zh-CN-XiaoxiaoNeural', label: '晓晓 (女)' },
  { id: 'zh-CN-XiaoyiNeural', label: '晓依 (女)' },
  { id: 'zh-CN-YunxiNeural', label: '云希 (男)' },
  { id: 'zh-CN-YunjianNeural', label: '云健 (男)' },
  { id: 'zh-CN-XiaohanNeural', label: '晓涵 (女)' },
  { id: 'zh-CN-XiaomoNeural', label: '晓墨 (女)' },
  { id: 'zh-CN-XiaoxuanNeural', label: '晓萱 (女)' },
  { id: 'zh-CN-YunyangNeural', label: '云扬 (男)' },
  { id: 'zh-TW-HsiaoChenNeural', label: '曉臻 (女)' },
  { id: 'ja-JP-NanamiNeural', label: 'Nanami (女)' },
  { id: 'en-US-MichelleNeural', label: 'Michelle (F)' },
  { id: 'en-US-GuyNeural', label: 'Guy (M)' },
]

const QWEN_VOICES = [
  { id: 'Cherry', label: '芊悦 - 阳光亲切 (女)' },
  { id: 'Serena', label: '苏瑶 - 温柔 (女)' },
  { id: 'Ethan', label: '晨煦 - 阳光温暖 (男)' },
  { id: 'Chelsie', label: '千雪 - 二次元 (女)' },
  { id: 'Momo', label: '茉兔 - 撒娇搞怪 (女)' },
  { id: 'Vivian', label: '十三 - 可爱小暴躁 (女)' },
  { id: 'Moon', label: '月白 - 率性帅气 (男)' },
  { id: 'Maia', label: '四月 - 知性温柔 (女)' },
  { id: 'Kai', label: '凯 - 耳朵SPA (男)' },
  { id: 'Nofish', label: '不吃鱼 - 设计师 (男)' },
  { id: 'Bella', label: '萌宝 - 小萝莉 (女)' },
  { id: 'Mia', label: '乖小妹 - 温顺乖巧 (女)' },
  { id: 'Mochi', label: '沙小弥 - 童真小大人 (男)' },
  { id: 'Bunny', label: '萌小姬 - 萌属性 (女)' },
  { id: 'Nini', label: '邻家妹妹 - 软糯甜蜜 (女)' },
  { id: 'Stella', label: '少女阿月 - 迷糊少女 (女)' },
  { id: 'Pip', label: '顽屁小孩 - 调皮捣蛋 (男)' },
  { id: 'Neil', label: '阿闻 - 新闻主持 (男)' },
  { id: 'Eldric Sage', label: '沧明子 - 沉稳老者 (男)' },
  { id: 'Vincent', label: '田叔 - 沙哑烟嗓 (男)' },
  { id: 'Bellona', label: '燕铮莺 - 有声书 (女)' },
  { id: 'Seren', label: '小婉 - 温柔助眠 (女)' },
]

const QWEN_MODELS = [
  { id: 'qwen3-tts-flash', label: 'Qwen3 TTS Flash' },
  { id: 'qwen3-tts-instruct-flash', label: 'Qwen3 TTS Instruct Flash' },
]

// Local runtimes / OpenAI-compatible APIs. All of these expose
// POST /v1/chat/completions, so one routing path covers every entry.
// endpoint = default base URL (editable), models = common presets shown
// before/without fetching the live list from the server.
const LOCAL_PROVIDERS = [
  { id: 'ollama', label: 'Ollama', endpoint: 'http://127.0.0.1:11434/v1',
    models: ['qwen2.5:latest', 'qwen3:8b', 'qwen3:14b', 'llama3.1:8b', 'gemma3:12b', 'exaone3.5:7.8b', 'deepseek-r1:8b'] },
  { id: 'lmstudio', label: 'LM Studio', endpoint: 'http://127.0.0.1:1234/v1',
    models: ['qwen2.5-7b-instruct', 'qwen3-8b', 'llama-3.1-8b-instruct', 'gemma-3-12b-it'] },
  { id: 'llamacpp', label: 'llama.cpp (llama-server)', endpoint: 'http://127.0.0.1:8080/v1',
    models: ['qwen2.5-7b-instruct', 'llama-3.1-8b-instruct'] },
  { id: 'vllm', label: 'vLLM', endpoint: 'http://127.0.0.1:8000/v1',
    models: ['Qwen/Qwen2.5-7B-Instruct', 'Qwen/Qwen3-8B', 'meta-llama/Llama-3.1-8B-Instruct'] },
  { id: 'jan', label: 'Jan', endpoint: 'http://127.0.0.1:1337/v1',
    models: ['qwen2.5-7b-instruct', 'llama3.1-8b-instruct'] },
  { id: 'koboldcpp', label: 'KoboldCpp', endpoint: 'http://127.0.0.1:5001/v1',
    models: ['koboldcpp'] },
  { id: 'textgen', label: 'text-generation-webui', endpoint: 'http://127.0.0.1:5000/v1',
    models: ['qwen2.5-7b-instruct'] },
  { id: 'custom', label: 'OpenAI 호환 API (클라우드 포함)', endpoint: 'https://api.openai.com/v1',
    models: ['gpt-4o-mini', 'deepseek-chat', 'qwen-plus'] },
]

const TTS_PROVIDERS = [
  { id: 'gpt_sovits', label: 'GPT-SoVITS (로컬 음성 복제)' },
  { id: 'voicevox', label: 'VOICEVOX (일본어)' },
  { id: 'qwen', label: 'Qwen TTS (알리바바 API)' },
  { id: 'edge', label: 'Edge TTS (마이크로소프트)' },
  { id: 'windows', label: 'Windows 기본 음성' },
]

export function SettingsPanel({
  visible, onClose, currentModel, onModelChange,
  hideUI, onHideUIChange,
  showText, onShowTextChange,
  ttsEnabled, onTtsEnabledChange,
  tracking, onTrackingChange,
  gazeStrength, onGazeStrengthChange,
  volume, onVolumeChange,
  uiAlign, onUiAlignChange,
  hideMood, onHideMoodChange,
  screenObserve, onScreenObserveChange,
  screenObserveInterval, onScreenObserveIntervalChange,
  captureVrmScreenshot,
  language, onLanguageChange,
  currentDance, onDanceChange,
}: SettingsPanelProps) {
  const t = (key: StringKey) => tr(language, key)

  const [tab, setTab] = useState<Tab>('general')
  const [models, setModels] = useState<string[]>([])
  const [soulContent, setSoulContent] = useState('')
  const [identityContent, setIdentityContent] = useState('')
  const [personaDirty, setPersonaDirty] = useState(false)
  const [personaSaving, setPersonaSaving] = useState(false)
  const [generating, setGenerating] = useState(false)
  const [personaStatus, setPersonaStatus] = useState('')
  const [currentVoice, setCurrentVoice] = useState('')
  const [currentProvider, setCurrentProvider] = useState<string>('edge')
  const [qwenKey, setQwenKey] = useState('')
  const [qwenModel, setQwenModel] = useState('qwen3-tts-flash')
  const [previewingId, setPreviewingId] = useState<string | null>(null)
  const audioRef = useRef<HTMLAudioElement | null>(null)
  const [customDances, setCustomDances] = useState<DanceItem[]>([])
  const [agent, setAgent] = useState<AgentId>('muse')
  const [localProvider, setLocalProvider] = useState('ollama')
  const [localEndpoint, setLocalEndpoint] = useState('http://127.0.0.1:11434/v1')
  const [localApiKey, setLocalApiKey] = useState('')
  const [localModel, setLocalModel] = useState('qwen2.5:latest')
  const [fetchedModels, setFetchedModels] = useState<string[]>([])
  const [fetchingModels, setFetchingModels] = useState(false)
  const [fetchModelsMsg, setFetchModelsMsg] = useState('')
  const [voicevoxSpeaker, setVoicevoxSpeaker] = useState('3')
  const [gptUrl, setGptUrl] = useState('http://127.0.0.1:9880')
  const [gptRefAudio, setGptRefAudio] = useState('')
  const [gptPromptText, setGptPromptText] = useState('')
  const [gptPromptLang, setGptPromptLang] = useState('ja')
  const [gptTextLang, setGptTextLang] = useState('ko')
  const [companionName, setCompanionName] = useState('')
  const [userCallName, setUserCallName] = useState('')
  const [nameStatus, setNameStatus] = useState('')

  // Load current agent (mainBrain) when panel opens
  useEffect(() => {
    if (!visible) return
    fetch(`${OPENCLAW_URL}/plugins/claw-sama/settings`)
      .then((r) => r.json())
      .then((data) => {
        let v = String(data.mainBrain || 'muse').toLowerCase()
        if (v === 'ollama') v = 'local'
        if (AGENT_OPTIONS.some((o) => o.id === v)) setAgent(v as AgentId)
        if (data.localProvider) setLocalProvider(String(data.localProvider))
        if (data.localEndpoint) setLocalEndpoint(String(data.localEndpoint))
        if (data.localApiKey) setLocalApiKey(String(data.localApiKey))
        if (data.localModel || data.chatModel) setLocalModel(String(data.localModel || data.chatModel))
        setCompanionName(String(data.companionName || data.characterName || ''))
        setUserCallName(String(data.userCallName || ''))
      })
      .catch(() => {})
  }, [visible])

  const onAgentChange = (id: AgentId) => {
    setAgent(id)
    fetch(`${OPENCLAW_URL}/plugins/claw-sama/settings`, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ mainBrain: id }),
    }).catch(() => {})
  }
  const postSettings = (patch: Record<string, unknown>) => {
    fetch(`${OPENCLAW_URL}/plugins/claw-sama/settings`, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(patch),
    }).catch(() => {})
  }

  const saveNames = () => {
    const name = companionName.trim()
    const call = userCallName.trim()
    if (!name || !call) return
    // companionName is canonical; characterName kept in sync for older code.
    postSettings({ companionName: name, characterName: name, userCallName: call, onboardingCompleted: true })
    setNameStatus(t('nameSaved'))
  }

  const onLocalProviderChange = (id: string) => {
    setLocalProvider(id)
    setFetchedModels([])
    setFetchModelsMsg('')
    const preset = LOCAL_PROVIDERS.find((p) => p.id === id)
    const endpoint = preset ? preset.endpoint : localEndpoint
    if (preset) setLocalEndpoint(endpoint)
    postSettings({ localProvider: id, localEndpoint: endpoint })
  }

  const saveLocalModel = (model: string) => {
    const m = model.trim()
    if (!m) return
    // chatModel/idleModel kept in sync: fallback + idle lines use the same model.
    postSettings({ localModel: m, chatModel: m, idleModel: m })
  }

  const fetchLocalModels = () => {
    setFetchingModels(true)
    setFetchModelsMsg('')
    fetch(`${OPENCLAW_URL}/plugins/claw-sama/local-models`, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ endpoint: localEndpoint, apiKey: localApiKey }),
    })
      .then((r) => r.json())
      .then((data) => {
        if (Array.isArray(data.models) && data.models.length > 0) {
          setFetchedModels(data.models)
          setFetchModelsMsg(`${data.models.length} models`)
        } else {
          setFetchModelsMsg(String(data.error || 'no models'))
        }
      })
      .catch((e) => setFetchModelsMsg(String(e)))
      .finally(() => setFetchingModels(false))
  }
  const [importingDance, setImportingDance] = useState(false)


  // Drag state
  const [panelPos, setPanelPos] = useState<{ x: number; y: number }>({ x: 0, y: 0 })
  const dragRef = useRef<{ dragging: boolean; startX: number; startY: number; origX: number; origY: number }>({
    dragging: false, startX: 0, startY: 0, origX: 0, origY: 0,
  })

  const onDragStart = useCallback((e: React.MouseEvent) => {
    dragRef.current = { dragging: true, startX: e.clientX, startY: e.clientY, origX: panelPos.x, origY: panelPos.y }
    const onMove = (ev: MouseEvent) => {
      if (!dragRef.current.dragging) return
      setPanelPos({
        x: dragRef.current.origX + ev.clientX - dragRef.current.startX,
        y: dragRef.current.origY + ev.clientY - dragRef.current.startY,
      })
    }
    const onUp = () => {
      dragRef.current.dragging = false
      window.removeEventListener('mousemove', onMove)
      window.removeEventListener('mouseup', onUp)
    }
    window.addEventListener('mousemove', onMove)
    window.addEventListener('mouseup', onUp)
  }, [panelPos])

  // Reset position when panel opens
  useEffect(() => {
    if (visible) setPanelPos({ x: 0, y: 0 })
  }, [visible])

  // Force disable pass-through when panel is visible
  useEffect(() => {
    if (!visible || !('__TAURI_INTERNALS__' in window)) return
    const win = getCurrentWindow()
    win.setIgnoreCursorEvents(false)
    // Keep forcing it in case of race conditions with cursor monitor
    const interval = setInterval(() => win.setIgnoreCursorEvents(false), 200)
    return () => clearInterval(interval)
  }, [visible])

  useEffect(() => {
    if (!visible) return
    fetch(`${OPENCLAW_URL}/plugins/claw-sama/model/list`)
      .then((r) => r.json())
      .then((data) => { if (data.models) setModels(data.models) })
      .catch(() => setModels([]))
    // Fetch current voice + provider
    fetch(`${OPENCLAW_URL}/plugins/claw-sama/voice`)
      .then((r) => r.json())
      .then((data) => {
        setCurrentVoice(data.voice || '')
        setCurrentProvider(data.provider || 'gpt_sovits')
        if (data.qwenKey) setQwenKey(data.qwenKey)
        if (data.qwenModel) setQwenModel(data.qwenModel)
        if (data.voicevoxSpeaker !== undefined) setVoicevoxSpeaker(String(data.voicevoxSpeaker))
        if (data.gptUrl) setGptUrl(data.gptUrl)
        if (data.gptRefAudio) setGptRefAudio(data.gptRefAudio)
        if (data.gptPromptText) setGptPromptText(data.gptPromptText)
        if (data.gptPromptLang) setGptPromptLang(data.gptPromptLang)
        if (data.gptTextLang) setGptTextLang(data.gptTextLang)
      })
      .catch(() => {})
  }, [visible])

  // Fetch persona files when model tab / persona sub-tab is active
  useEffect(() => {
    if (!visible || tab !== 'persona') return
    fetch(`${OPENCLAW_URL}/plugins/claw-sama/persona`)
      .then((r) => r.json())
      .then((data) => {
        setSoulContent(data.soul || '')
        setIdentityContent(data.identity || '')
        setPersonaDirty(false)
      })
      .catch(() => {})
  }, [visible, tab])

  const fetchCustomDances = useCallback(() => {
    fetch(`${OPENCLAW_URL}/plugins/claw-sama/dance/list`)
      .then((r) => r.json())
      .then((data) => { if (data.dances) setCustomDances(data.dances) })
      .catch(() => setCustomDances([]))
  }, [])

  useEffect(() => {
    if (!visible || tab !== 'dance') return
    fetchCustomDances()
  }, [visible, tab, fetchCustomDances])

  const savePersona = useCallback(() => {
    setPersonaSaving(true)
    fetch(`${OPENCLAW_URL}/plugins/claw-sama/persona`, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ soul: soulContent, identity: identityContent }),
    })
      .then(() => { setPersonaDirty(false) })
      .catch(() => {})
      .finally(() => setPersonaSaving(false))
  }, [soulContent, identityContent])

  const generatePersona = useCallback(async () => {
    if (!captureVrmScreenshot) return
    const dataUrl = captureVrmScreenshot()
    if (!dataUrl) return
    setGenerating(true)
    setPersonaStatus('')
    try {
      // Save screenshot to the adapter first.
      const saveRes = await fetch(`${OPENCLAW_URL}/plugins/claw-sama/persona/screenshot`, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ image: dataUrl }),
      })
      const saveData = await saveRes.json()
      if (!saveData.ok) throw new Error(saveData.error || 'save screenshot failed')

      // Muse is the generator: the adapter queues the screenshot/request,
      // notifies Muse, and this panel polls until Muse submits a result.
      const genRes = await fetch(`${OPENCLAW_URL}/plugins/claw-sama/persona/generate`, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ language, identity: identityContent, soul: soulContent }),
      })
      const genData = await genRes.json()
      if (!genData.ok) throw new Error(genData.error || 'persona request failed')
      if (genData.soul || genData.identity) {
        if (genData.soul) setSoulContent(genData.soul)
        if (genData.identity) setIdentityContent(genData.identity)
        setPersonaDirty(true)
        setPersonaStatus(t('personaCompleted'))
        return
      }
      if (!genData.request_id) throw new Error('persona request id missing')
      setPersonaStatus(t('personaQueued'))

      for (let attempt = 0; attempt < 300; attempt += 1) {
        await new Promise((resolve) => setTimeout(resolve, 2000))
        const statusRes = await fetch(
          `${OPENCLAW_URL}/plugins/claw-sama/persona/generate/${encodeURIComponent(genData.request_id)}`,
        )
        const statusData = await statusRes.json()
        if (statusData.status === 'completed' && (statusData.soul || statusData.identity)) {
          if (statusData.soul) setSoulContent(statusData.soul)
          if (statusData.identity) setIdentityContent(statusData.identity)
          setPersonaDirty(true)
          setPersonaStatus(t('personaCompleted'))
          return
        }
        if (statusData.status === 'failed') throw new Error(statusData.error || 'persona generation failed')
      }
      setPersonaStatus(t('personaTimeout'))
    } catch {
      setPersonaStatus(t('personaFailed'))
    } finally {
      setGenerating(false)
    }
  }, [captureVrmScreenshot, identityContent, language, soulContent])

  const postVoiceSettings = (body: Record<string, string | undefined>) => {
    return fetch(`${OPENCLAW_URL}/plugins/claw-sama/voice`, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(body),
    })
  }

  const saveModelPath = (modelPath: string) => {
    fetch(`${OPENCLAW_URL}/plugins/claw-sama/settings`, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ modelPath }),
    }).catch(() => {})
  }

  const setVoice = (voice: string) => {
    postVoiceSettings({ voice }).then(() => setCurrentVoice(voice)).catch(() => {})
  }

  const setProvider = (provider: string) => {
    postVoiceSettings({ provider }).then(() => setCurrentProvider(provider)).catch(() => {})
  }

  const saveQwenKey = (key: string) => {
    postVoiceSettings({ qwenKey: key }).catch(() => {})
  }

  const saveQwenModel = (model: string) => {
    postVoiceSettings({ qwenModel: model }).then(() => setQwenModel(model)).catch(() => {})
  }

  const stopPreview = useCallback(() => {
    if (audioRef.current) {
      audioRef.current.onended = null
      audioRef.current.onerror = null
      audioRef.current.pause()
      audioRef.current = null
    }
    setPreviewingId(null)
  }, [])

  const preview = (voiceId: string) => {
    // Stop any current preview first
    stopPreview()
    setPreviewingId(voiceId)
    fetch(`${OPENCLAW_URL}/plugins/claw-sama/preview`, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ voice: voiceId, provider: currentProvider, text: `${userCallName.trim() || 'SoUL 대표님'}, 안녕하세요. ${companionName.trim() || '냥냥'}이에요.` }),
    })
      .then((r) => r.json())
      .then((data) => {
        if (data.audioUrl) {
          const audio = new Audio(data.audioUrl)
          audioRef.current = audio
          audio.onended = () => stopPreview()
          audio.onerror = () => stopPreview()
          audio.play().catch(() => stopPreview())
        } else {
          if (data.error) console.warn('TTS preview error:', data.error)
          stopPreview()
        }
      })
      .catch(() => stopPreview())
  }

  if (!visible) return null

  const voices = currentProvider === 'qwen' ? QWEN_VOICES : EDGE_VOICES

  return (
    <div style={overlayStyle} data-no-passthrough onClick={onClose}>
      <div style={{ ...panelStyle, transform: `translate(${panelPos.x}px, ${panelPos.y}px)` }} data-no-passthrough onClick={(e) => e.stopPropagation()}>
        <div style={headerStyle} onMouseDown={onDragStart}>
          <span style={{ fontSize: 16, fontWeight: 600, cursor: 'grab' }}>{t('settings')}</span>
        <span style={{ fontSize: 10, opacity: 0.55, marginLeft: 8 }}>ClawSamaCompanion (이하 Companion) by SoUL ver 1.0</span>
          <button onClick={onClose} style={closeBtnStyle}>
            <X size={16} />
          </button>
        </div>

        {/* Tabs */}
        <div style={tabBarStyle}>
          {(['general', 'agent', 'voice', 'model', 'persona', 'dance'] as const).map((tb) => (
            <button
              key={tb}
              onClick={() => setTab(tb)}
              style={{ ...tabStyle, ...(tab === tb ? activeTabStyle : {}) }}
            >
              {{ general: t('general'), agent: t('agentTab'), voice: t('voiceTab'), model: t('modelTab'), persona: t('persona'), dance: t('dance') }[tb]}
            </button>
          ))}
        </div>

        {/* Tab content */}
        <div style={contentStyle}>
          {tab === 'general' && (
            <div style={{ display: 'flex', flexDirection: 'column', gap: 16 }}>
              <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center' }}>
                <span style={{ fontSize: 14 }}>{t('language')}</span>
                <div style={{ display: 'flex', gap: 4, flexWrap: 'wrap', justifyContent: 'flex-end' }}>
                  {LANGUAGE_OPTIONS.map((opt) => (
                    <button
                      key={opt.id}
                      onClick={() => onLanguageChange(opt.id)}
                      style={{
                        ...smallBtnStyle,
                        background: language === opt.id ? 'rgba(100, 160, 255, 0.4)' : 'rgba(255, 255, 255, 0.08)',
                        borderColor: language === opt.id ? 'rgba(100, 160, 255, 0.6)' : 'rgba(255, 255, 255, 0.15)',
                      }}
                    >
                      {opt.label}
                    </button>
                  ))}
                </div>
              </div>
              <ToggleRow label={t('subtitles')} value={showText} onChange={onShowTextChange} />
              <ToggleRow label={t('tts')} value={ttsEnabled} onChange={onTtsEnabledChange} />
              <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center' }}>
                <span style={{ fontSize: 14 }}>{t('volume')}</span>
                <div style={{ display: 'flex', alignItems: 'center', gap: 8 }}>
                  <input
                    type="range"
                    min={0}
                    max={100}
                    value={Math.round(volume * 100)}
                    onChange={(e) => onVolumeChange(Number(e.target.value) / 100)}
                    style={{ width: 100, accentColor: 'rgba(100, 160, 255, 0.8)' }}
                  />
                  <span style={{ fontSize: 12, color: 'rgba(255,255,255,0.5)', width: 28, textAlign: 'right' }}>{Math.round(volume * 100)}</span>
                </div>
              </div>
              <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center' }}>
                <span style={{ fontSize: 14 }}>{t('eyeTracking')}</span>
                <div style={{ display: 'flex', gap: 4 }}>
                  {(['mouse', 'camera'] as const).map((m) => (
                    <button
                      key={m}
                      onClick={() => onTrackingChange(m)}
                      style={{
                        ...smallBtnStyle,
                        background: tracking === m ? 'rgba(100, 160, 255, 0.4)' : 'rgba(255, 255, 255, 0.08)',
                        borderColor: tracking === m ? 'rgba(100, 160, 255, 0.6)' : 'rgba(255, 255, 255, 0.15)',
                      }}
                    >
                      {m === 'mouse' ? t('mouse') : t('camera')}
                    </button>
                  ))}
                </div>
              </div>
              <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center' }}>
                <span style={{ fontSize: 14 }}>{t('gazeStrength')}</span>
                <div style={{ display: 'flex', alignItems: 'center', gap: 8 }}>
                  <input
                    type="range"
                    min={50}
                    max={200}
                    step={5}
                    value={Math.round(gazeStrength * 100)}
                    onChange={(e) => onGazeStrengthChange(Number(e.target.value) / 100)}
                    style={{ width: 100, accentColor: 'rgba(100, 160, 255, 0.8)' }}
                  />
                  <span style={{ fontSize: 12, color: 'rgba(255,255,255,0.5)', width: 36, textAlign: 'right' }}>{Math.round(gazeStrength * 100)}%</span>
                </div>
              </div>
              <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center' }}>
                <span style={{ fontSize: 14 }}>{t('uiPosition')}</span>
                <div style={{ display: 'flex', gap: 4 }}>
                  {(['left', 'right'] as const).map((a) => (
                    <button
                      key={a}
                      onClick={() => onUiAlignChange(a)}
                      style={{
                        ...smallBtnStyle,
                        background: uiAlign === a ? 'rgba(100, 160, 255, 0.4)' : 'rgba(255, 255, 255, 0.08)',
                        borderColor: uiAlign === a ? 'rgba(100, 160, 255, 0.6)' : 'rgba(255, 255, 255, 0.15)',
                      }}
                    >
                      {a === 'left' ? t('left') : t('right')}
                    </button>
                  ))}
                </div>
              </div>
              <ToggleRow label={t('hideUI')} value={hideUI} onChange={onHideUIChange} />
              <ToggleRow label={t('hideMoodBar')} value={hideMood} onChange={onHideMoodChange} />
              <ToggleRow label={t('screenObserve')} value={screenObserve} onChange={onScreenObserveChange} />
              {screenObserve && (
                <>
                  <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', marginTop: -8 }}>
                    <span style={{ fontSize: 14 }}>{t('interval')}</span>
                    <div style={{ display: 'flex', alignItems: 'center', gap: 8 }}>
                      <input
                        type="range"
                        min={15}
                        max={300}
                        step={15}
                        value={screenObserveInterval}
                        onChange={(e) => onScreenObserveIntervalChange(Number(e.target.value))}
                        style={{ width: 100, accentColor: 'rgba(100, 160, 255, 0.8)' }}
                      />
                      <span style={{ fontSize: 12, color: 'rgba(255,255,255,0.5)', width: 36, textAlign: 'right' }}>{screenObserveInterval}s</span>
                    </div>
                  </div>

                </>
              )}
            </div>
          )}

          {tab === 'agent' && (
            <div style={sectionStyle}>
              <div style={labelStyle}>{t('agentTitle')}</div>
              <div style={{ display: 'flex', flexDirection: 'column', gap: 6 }}>
                {AGENT_OPTIONS.map((opt) => (
                  <button
                    key={opt.id}
                    onClick={() => onAgentChange(opt.id)}
                    style={{
                      ...modelBtnStyle,
                      textAlign: 'left',
                      padding: '8px 10px',
                      background: agent === opt.id ? 'rgba(100, 160, 255, 0.4)' : 'rgba(255, 255, 255, 0.08)',
                      borderColor: agent === opt.id ? 'rgba(100, 160, 255, 0.6)' : 'rgba(255, 255, 255, 0.15)',
                    }}
                  >
                    <div style={{ fontSize: 13, fontWeight: 600 }}>
                      {agent === opt.id ? '● ' : '○ '}{t(opt.nameKey)}
                    </div>
                    <div style={{ fontSize: 11, lineHeight: 1.5, color: 'rgba(255,255,255,0.55)', marginTop: 3 }}>
                      {t(opt.descKey)}
                    </div>
                  </button>
                ))}
              </div>
              <div style={{ fontSize: 11, lineHeight: 1.5, color: 'rgba(255,255,255,0.35)', marginTop: 4 }}>
                {t('agentNote')}
              </div>

              <div style={{ ...labelStyle, marginTop: 14, fontSize: 14, fontWeight: 600, color: 'rgba(255,255,255,0.85)' }}>
                {t('agentLocalTitle')}
              </div>
              <div>
                <div style={labelStyle}>{t('localProvider')}</div>
                <select value={localProvider} onChange={(e) => onLocalProviderChange(e.target.value)} style={selectStyle}>
                  {LOCAL_PROVIDERS.map((pr) => (
                    <option key={pr.id} value={pr.id}>{pr.label}</option>
                  ))}
                </select>
              </div>
              <div>
                <div style={labelStyle}>{t('localEndpoint')}</div>
                <input
                  type="text" value={localEndpoint}
                  onChange={(e) => setLocalEndpoint(e.target.value)}
                  onBlur={() => postSettings({ localEndpoint: localEndpoint.trim() })}
                  onKeyDown={(e) => { if (e.key === 'Enter') postSettings({ localEndpoint: localEndpoint.trim() }) }}
                  placeholder="http://127.0.0.1:11434/v1"
                  style={{ ...inputStyle, width: '100%' }}
                />
              </div>
              <div>
                <div style={labelStyle}>{t('localApiKey')}</div>
                <input
                  type="password" value={localApiKey}
                  onChange={(e) => setLocalApiKey(e.target.value)}
                  onBlur={() => postSettings({ localApiKey })}
                  onKeyDown={(e) => { if (e.key === 'Enter') postSettings({ localApiKey }) }}
                  placeholder="(empty)"
                  style={{ ...inputStyle, width: '100%' }}
                />
                <div style={{ fontSize: 11, lineHeight: 1.5, color: 'rgba(255,255,255,0.35)', marginTop: 4 }}>
                  {t('localApiKeyHint')}
                </div>
              </div>
              <div>
                <div style={labelStyle}>{t('localModelName')}</div>
                <div style={{ display: 'flex', gap: 6 }}>
                  <input
                    type="text" value={localModel} list="claw-local-models"
                    onChange={(e) => setLocalModel(e.target.value)}
                    onBlur={() => saveLocalModel(localModel)}
                    onKeyDown={(e) => { if (e.key === 'Enter') saveLocalModel(localModel) }}
                    placeholder="qwen2.5:latest"
                    style={{ ...inputStyle, flex: 1 }}
                  />
                  <button onClick={fetchLocalModels} disabled={fetchingModels}
                    style={{ ...smallBtnStyle, background: 'rgba(100,160,255,0.25)', borderColor: 'rgba(100,160,255,0.4)', whiteSpace: 'nowrap' }}>
                    {fetchingModels ? t('fetchingModels') : t('fetchModels')}
                  </button>
                </div>
                <datalist id="claw-local-models">
                  {[...fetchedModels, ...(LOCAL_PROVIDERS.find((pr) => pr.id === localProvider)?.models || [])]
                    .filter((m, i, a) => a.indexOf(m) === i)
                    .map((m) => <option key={m} value={m} />)}
                </datalist>
                {fetchedModels.length > 0 && (
                  <select
                    value={fetchedModels.includes(localModel) ? localModel : ''}
                    onChange={(e) => { setLocalModel(e.target.value); saveLocalModel(e.target.value) }}
                    style={{ ...selectStyle, marginTop: 6 }}
                  >
                    {!fetchedModels.includes(localModel) && <option value="" disabled>{t('notSelected')}</option>}
                    {fetchedModels.map((m) => <option key={m} value={m}>{m}</option>)}
                  </select>
                )}
                <div style={{ fontSize: 11, lineHeight: 1.5, color: 'rgba(255,255,255,0.35)', marginTop: 4 }}>
                  {t('localModelHint')}{fetchModelsMsg ? ` (${fetchModelsMsg})` : ''}
                </div>
              </div>
              <div style={{ fontSize: 11, lineHeight: 1.5, color: 'rgba(255,255,255,0.35)' }}>
                {t('localNote')}
              </div>
            </div>
          )}

          {tab === 'voice' && (
            <div style={sectionStyle}>
              <div style={labelStyle}>{t('ttsProvider')}</div>
              <div style={{ display: 'flex', flexDirection: 'column', gap: 4 }}>
                {TTS_PROVIDERS.map((pr) => (
                  <button
                    key={pr.id}
                    onClick={() => setProvider(pr.id)}
                    style={{
                      ...modelBtnStyle,
                      textAlign: 'left',
                      padding: '7px 10px',
                      fontSize: 13,
                      background: pr.id === currentProvider ? 'rgba(100, 160, 255, 0.4)' : 'rgba(255, 255, 255, 0.08)',
                      borderColor: pr.id === currentProvider ? 'rgba(100, 160, 255, 0.6)' : 'rgba(255, 255, 255, 0.15)',
                    }}
                  >
                    {pr.id === currentProvider ? '● ' : '○ '}{pr.label}
                  </button>
                ))}
              </div>
              <div style={{ fontSize: 11, lineHeight: 1.5, color: 'rgba(255,255,255,0.35)' }}>
                {t('ttsNote')}
              </div>

              {currentProvider === 'gpt_sovits' && (
                <div style={{ marginTop: 4, display: 'flex', flexDirection: 'column', gap: 8 }}>
                  <div style={{ fontSize: 11, lineHeight: 1.6, color: 'rgba(255,255,255,0.55)', background: 'rgba(255,255,255,0.05)', borderRadius: 8, padding: '8px 10px' }}>
                    {t('gptSovitsGuide')}
                  </div>
                  <div>
                    <div style={labelStyle}>{t('gptUrl')}</div>
                    <input type="text" value={gptUrl} onChange={(e) => setGptUrl(e.target.value)}
                      onBlur={() => postVoiceSettings({ gptUrl: gptUrl.trim() })}
                      style={{ ...inputStyle, width: '100%' }} placeholder="http://127.0.0.1:9880" />
                  </div>
                  <div>
                    <div style={labelStyle}>{t('gptRefAudio')}</div>
                    <input type="text" value={gptRefAudio} onChange={(e) => setGptRefAudio(e.target.value)}
                      onBlur={() => postVoiceSettings({ gptRefAudio: gptRefAudio.trim() })}
                      style={{ ...inputStyle, width: '100%' }} placeholder="C:\\...\\ref.wav" />
                  </div>
                  <div>
                    <div style={labelStyle}>{t('gptPromptText')}</div>
                    <textarea value={gptPromptText} onChange={(e) => setGptPromptText(e.target.value)}
                      onBlur={() => postVoiceSettings({ gptPromptText })}
                      style={{ ...textareaStyle, minHeight: 44 }} />
                  </div>
                  <div style={{ display: 'flex', gap: 6 }}>
                    <div style={{ flex: 1 }}>
                      <div style={labelStyle}>{t('gptPromptLang')}</div>
                      <select value={gptPromptLang} style={selectStyle}
                        onChange={(e) => { setGptPromptLang(e.target.value); postVoiceSettings({ gptPromptLang: e.target.value }) }}>
                        {['ja', 'ko', 'zh', 'en'].map((l) => <option key={l} value={l}>{l}</option>)}
                      </select>
                    </div>
                    <div style={{ flex: 1 }}>
                      <div style={labelStyle}>{t('gptTextLang')}</div>
                      <select value={gptTextLang} style={selectStyle}
                        onChange={(e) => { setGptTextLang(e.target.value); postVoiceSettings({ gptTextLang: e.target.value }) }}>
                        {['ko', 'ja', 'zh', 'en'].map((l) => <option key={l} value={l}>{l}</option>)}
                      </select>
                    </div>
                  </div>
                  <button onClick={() => preview('')}
                    style={{ ...smallBtnStyle, background: 'rgba(100,160,255,0.25)', borderColor: 'rgba(100,160,255,0.4)', alignSelf: 'flex-start' }}>
                    {t('preview')}
                  </button>
                </div>
              )}

              {currentProvider === 'voicevox' && (
                <div style={{ marginTop: 4, display: 'flex', flexDirection: 'column', gap: 8 }}>
                  <div style={{ fontSize: 11, lineHeight: 1.6, color: 'rgba(255,255,255,0.55)' }}>{t('voicevoxNote')}</div>
                  <div>
                    <div style={labelStyle}>{t('voicevoxSpeaker')}</div>
                    <input type="number" value={voicevoxSpeaker} onChange={(e) => setVoicevoxSpeaker(e.target.value)}
                      onBlur={() => postVoiceSettings({ voicevoxSpeaker })}
                      style={{ ...inputStyle, width: 120 }} />
                  </div>
                  <button onClick={() => preview('')}
                    style={{ ...smallBtnStyle, background: 'rgba(100,160,255,0.25)', borderColor: 'rgba(100,160,255,0.4)', alignSelf: 'flex-start' }}>
                    {t('preview')}
                  </button>
                </div>
              )}

              {currentProvider === 'windows' && (
                <div style={{ marginTop: 4, display: 'flex', flexDirection: 'column', gap: 8 }}>
                  <div style={{ fontSize: 11, lineHeight: 1.6, color: 'rgba(255,255,255,0.55)' }}>{t('windowsTtsNote')}</div>
                  <button onClick={() => preview('')}
                    style={{ ...smallBtnStyle, background: 'rgba(100,160,255,0.25)', borderColor: 'rgba(100,160,255,0.4)', alignSelf: 'flex-start' }}>
                    {t('preview')}
                  </button>
                </div>
              )}

              {currentProvider === 'qwen' && (
                <div style={{ marginTop: 4, display: 'flex', flexDirection: 'column', gap: 8 }}>
                  <div>
                    <div style={labelStyle}>{t('alibabaApiKey')}</div>
                    <input
                      type="password"
                      value={qwenKey}
                      onChange={(e) => setQwenKey(e.target.value)}
                      onBlur={() => saveQwenKey(qwenKey)}
                      onKeyDown={(e) => { if (e.key === 'Enter') saveQwenKey(qwenKey) }}
                      placeholder="sk-..."
                      style={{ ...inputStyle, width: '100%' }}
                    />
                    <div style={{ fontSize: 11, color: 'rgba(255,255,255,0.35)', marginTop: 4 }}>
                      {t('getApiKeyHint')}
                    </div>
                  </div>
                  <div>
                    <div style={labelStyle}>{t('voiceModel')}</div>
                    <select
                      value={qwenModel}
                      onChange={(e) => { setQwenModel(e.target.value); saveQwenModel(e.target.value) }}
                      style={selectStyle}
                    >
                      {QWEN_MODELS.map((m) => (
                        <option key={m.id} value={m.id}>{m.label}</option>
                      ))}
                    </select>
                  </div>
                </div>
              )}

              {(currentProvider === 'qwen' || currentProvider === 'edge') && (
              <div style={{ marginTop: 8 }}>
                <div style={labelStyle}>{currentProvider === 'qwen' ? t('qwenVoice') : t('edgeVoice')}</div>
                <div style={{ display: 'flex', flexDirection: 'column', gap: 4, maxHeight: 200, overflowY: 'auto' }}>
                  {voices.map((v) => (
                    <div
                      key={v.id}
                      onClick={() => setVoice(v.id)}
                      style={{
                        ...modelBtnStyle,
                        display: 'flex',
                        alignItems: 'center',
                        justifyContent: 'space-between',
                        padding: '6px 6px 6px 10px',
                        fontSize: 13,
                        background: v.id === currentVoice ? 'rgba(100, 160, 255, 0.4)' : 'rgba(255, 255, 255, 0.08)',
                        borderColor: v.id === currentVoice ? 'rgba(100, 160, 255, 0.6)' : 'rgba(255, 255, 255, 0.15)',
                      }}
                    >
                      <div>
                        <div>{v.label}</div>
                        <div style={{ fontSize: 11, color: 'rgba(255,255,255,0.4)', marginTop: 1 }}>{v.id}</div>
                      </div>
                      <div
                        onClick={(e) => { e.stopPropagation(); preview(v.id) }}
                        style={{
                          width: 28,
                          height: 28,
                          borderRadius: 6,
                          display: 'flex',
                          alignItems: 'center',
                          justifyContent: 'center',
                          background: previewingId === v.id ? 'rgba(100, 160, 255, 0.3)' : 'rgba(255, 255, 255, 0.08)',
                          cursor: previewingId !== null ? 'default' : 'pointer',
                          flexShrink: 0,
                          opacity: previewingId !== null && previewingId !== v.id ? 0.3 : 0.7,
                          transition: 'background 0.15s',
                        }}
                        title={t('preview')}
                      >
                        {previewingId === v.id ? <Loader size={13} style={{ animation: 'spin 1s linear infinite' }} /> : <Play size={13} />}
                      </div>
                    </div>
                  ))}
                </div>
              </div>
              )}
            </div>
          )}

          {tab === 'model' && (
            <div style={sectionStyle}>
              <div style={labelStyle}>{t('builtinModels')}</div>
              <select
                value={BUILTIN_MODELS.includes(currentModel) ? currentModel : ''}
                onChange={(e) => { onModelChange(e.target.value); saveModelPath(e.target.value) }}
                style={selectStyle}
              >
                {!BUILTIN_MODELS.includes(currentModel) && <option value="" disabled>{t('notSelected')}</option>}
                {BUILTIN_MODELS.map((m) => (
                  <option key={m} value={m}>{m.replace(/^\//, '')}</option>
                ))}
              </select>

              {models.length > 0 && (
                <div style={{ marginTop: 12 }}>
                  <div style={labelStyle}>{t('customModels')}</div>
                  <select
                    value={!BUILTIN_MODELS.includes(currentModel) ? currentModel : ''}
                    onChange={(e) => { onModelChange(e.target.value); saveModelPath(e.target.value) }}
                    style={selectStyle}
                  >
                    {BUILTIN_MODELS.includes(currentModel) && <option value="" disabled>{t('notSelected')}</option>}
                    {models.map((m) => (
                      <option key={m} value={m}>{decodeURIComponent(m.split('/').pop() || m)}</option>
                    ))}
                  </select>
                </div>
              )}

              <div style={{ marginTop: 12 }}>
                <div style={labelStyle}>{t('importCustomModel')}</div>
                <button
                  onClick={async () => {
                    const filePath = await invoke<string | null>('pick_vrm_file')
                    if (!filePath) return
                    try {
                      const res = await fetch(`${OPENCLAW_URL}/plugins/claw-sama/model/import`, {
                        method: 'POST',
                        headers: { 'Content-Type': 'application/json' },
                        body: JSON.stringify({ path: filePath }),
                      })
                      const data = await res.json()
                      if (data.url) {
                        fetch(`${OPENCLAW_URL}/plugins/claw-sama/model/list`)
                          .then((r) => r.json())
                          .then((d) => { if (d.models) setModels(d.models) })
                          .catch(() => {})
                        onModelChange(data.url)
                        saveModelPath(data.url)
                      }
                    } catch (err) {
                      console.warn('Import model failed:', err)
                    }
                  }}
                  style={{ ...applyBtnStyle, width: '100%' }}
                >
                  {t('browseLocalFiles')}
                </button>
                <div style={{ fontSize: 11, color: 'rgba(255,255,255,0.35)', marginTop: 4 }}>
                  {t('selectVrmHint')}
                </div>
              </div>
            </div>
          )}

          {tab === 'persona' && (
            <div style={sectionStyle}>
              <div style={labelStyle}>{t('nameSettings')}</div>
              <div style={{ fontSize: 12, marginBottom: 4 }}>{t('companionName')}</div>
              <input
                value={companionName}
                onChange={(e) => { setCompanionName(e.target.value); setNameStatus('') }}
                placeholder={t('companionNamePlaceholder')}
                style={{ ...inputStyle, width: '100%' }}
              />
              <div style={{ fontSize: 11, color: 'rgba(255,255,255,0.35)', marginTop: 4 }}>
                {t('companionNameHint')}
              </div>
              <div style={{ fontSize: 12, marginTop: 10, marginBottom: 4 }}>{t('userCallName')}</div>
              <input
                value={userCallName}
                onChange={(e) => { setUserCallName(e.target.value); setNameStatus('') }}
                placeholder={t('userCallNamePlaceholder')}
                style={{ ...inputStyle, width: '100%' }}
              />
              <div style={{ fontSize: 11, color: 'rgba(255,255,255,0.35)', marginTop: 4 }}>
                {t('userCallNameHint')}
              </div>
              <button
                onClick={saveNames}
                disabled={!companionName.trim() || !userCallName.trim()}
                style={{ ...applyBtnStyle, width: '100%', marginTop: 8, opacity: (!companionName.trim() || !userCallName.trim()) ? 0.4 : 1 }}
              >
                {t('save')}
              </button>
              {nameStatus && (
                <div style={{ fontSize: 11, color: 'rgba(180,220,255,0.9)', marginTop: 6 }}>
                  {nameStatus}
                </div>
              )}
              <div style={{ ...labelStyle, marginTop: 16 }}>IDENTITY.md</div>
              <textarea
                value={identityContent}
                onChange={(e) => { setIdentityContent(e.target.value); setPersonaDirty(true) }}
                placeholder={t('identityPlaceholder')}
                style={textareaStyle}
                rows={4}
              />

              <div style={{ ...labelStyle, marginTop: 4 }}>SOUL.md</div>
              <textarea
                value={soulContent}
                onChange={(e) => { setSoulContent(e.target.value); setPersonaDirty(true) }}
                placeholder={t('soulPlaceholder')}
                style={textareaStyle}
                rows={6}
              />

              <div style={{ display: 'flex', gap: 4, marginTop: 8 }}>
                <button
                  onClick={generatePersona}
                  disabled={generating || !captureVrmScreenshot}
                  style={{
                    ...applyBtnStyle,
                    flex: 1,
                    display: 'flex',
                    alignItems: 'center',
                    justifyContent: 'center',
                    gap: 4,
                    background: generating ? 'rgba(100, 160, 255, 0.3)' : 'rgba(160, 120, 255, 0.5)',
                  }}
                  title={t('autoGenerateTitle')}
                >
                  {generating
                    ? <Loader size={14} style={{ animation: 'spin 1s linear infinite' }} />
                    : <Sparkles size={14} />}
                  {generating ? t('generating') : t('autoGenerate')}
                </button>
                <button
                  onClick={savePersona}
                  disabled={!personaDirty || personaSaving}
                  style={{
                    ...applyBtnStyle,
                    opacity: personaDirty ? 1 : 0.4,
                  }}
                >
                  {personaSaving ? t('saving') : t('save')}
                </button>
              </div>
              {personaStatus && (
                <div style={{ fontSize: 11, color: 'rgba(180,220,255,0.9)', marginTop: 6 }}>
                  {personaStatus}
                </div>
              )}
              <div style={{ fontSize: 11, color: 'rgba(255,255,255,0.3)', marginTop: 4 }}>
                {t('personaLinkedHint')}
              </div>
            </div>
          )}

          {tab === 'dance' && (
            <div style={sectionStyle}>
              <div style={labelStyle}>{t('builtinDances')}</div>
              <div style={{ display: 'flex', flexDirection: 'column', gap: 4 }}>
                {Object.entries(dancePresets).map(([id, preset]) => (
                  <div
                    key={id}
                    onClick={() => onDanceChange(id)}
                    style={{
                      ...modelBtnStyle,
                      display: 'flex',
                      alignItems: 'center',
                      justifyContent: 'space-between',
                      padding: '8px 12px',
                      fontSize: 13,
                      background: currentDance === id ? 'rgba(100, 160, 255, 0.4)' : 'rgba(255, 255, 255, 0.08)',
                      borderColor: currentDance === id ? 'rgba(100, 160, 255, 0.6)' : 'rgba(255, 255, 255, 0.15)',
                    }}
                  >
                    <div style={{ display: 'flex', alignItems: 'center', gap: 8 }}>
                      <Music size={14} style={{ opacity: 0.6 }} />
                      <span>{preset.label}</span>
                    </div>
                    {preset.bgm && (
                      <span style={{ fontSize: 11, color: 'rgba(255,255,255,0.35)' }}>{t('withBgm')}</span>
                    )}
                  </div>
                ))}
              </div>

              {customDances.length > 0 && (
                <div style={{ marginTop: 12 }}>
                  <div style={labelStyle}>{t('customDances')}</div>
                  <div style={{ display: 'flex', flexDirection: 'column', gap: 4 }}>
                    {customDances.map((dance) => (
                      <div
                        key={dance.id}
                        onClick={() => onDanceChange(`custom:${dance.id}`, {
                          label: dance.label,
                          type: 'vmd',
                          url: dance.vmdUrl,
                          bgm: dance.bgmUrl,
                        })}
                        style={{
                          ...modelBtnStyle,
                          display: 'flex',
                          alignItems: 'center',
                          justifyContent: 'space-between',
                          padding: '8px 10px',
                          fontSize: 13,
                          background: currentDance === `custom:${dance.id}` ? 'rgba(100, 160, 255, 0.4)' : 'rgba(255, 255, 255, 0.08)',
                          borderColor: currentDance === `custom:${dance.id}` ? 'rgba(100, 160, 255, 0.6)' : 'rgba(255, 255, 255, 0.15)',
                        }}
                      >
                        <div style={{ display: 'flex', alignItems: 'center', gap: 8 }}>
                          <Music size={14} style={{ opacity: 0.6 }} />
                          <div>
                            <div>{dance.label}</div>
                            {dance.bgmUrl && (
                              <div style={{ fontSize: 11, color: 'rgba(255,255,255,0.35)', marginTop: 1 }}>{t('withBgm')}</div>
                            )}
                          </div>
                        </div>
                        <div
                          onClick={(e) => {
                            e.stopPropagation()
                            fetch(`${OPENCLAW_URL}/plugins/claw-sama/dance/delete`, {
                              method: 'POST',
                              headers: { 'Content-Type': 'application/json' },
                              body: JSON.stringify({ id: dance.id }),
                            })
                              .then(() => {
                                fetchCustomDances()
                                if (currentDance === `custom:${dance.id}`) onDanceChange('love')
                              })
                              .catch(() => {})
                          }}
                          style={{
                            width: 28,
                            height: 28,
                            borderRadius: 6,
                            display: 'flex',
                            alignItems: 'center',
                            justifyContent: 'center',
                            background: 'rgba(255, 255, 255, 0.08)',
                            cursor: 'pointer',
                            flexShrink: 0,
                            opacity: 0.5,
                          }}
                          title={t('delete')}
                        >
                          <Trash2 size={13} />
                        </div>
                      </div>
                    ))}
                  </div>
                </div>
              )}

              <div style={{ marginTop: 12 }}>
                <div style={labelStyle}>{t('importCustomDance')}</div>
                <button
                  disabled={importingDance}
                  onClick={async () => {
                    setImportingDance(true)
                    try {
                      // Pick VMD file
                      const vmdPath = await invoke<string | null>('pick_dance_file')
                      if (!vmdPath) { setImportingDance(false); return }

                      // Import VMD
                      const vmdRes = await fetch(`${OPENCLAW_URL}/plugins/claw-sama/dance/import`, {
                        method: 'POST',
                        headers: { 'Content-Type': 'application/json' },
                        body: JSON.stringify({ path: vmdPath }),
                      })
                      const vmdData = await vmdRes.json()
                      if (!vmdData.ok) throw new Error(vmdData.error)

                      // Ask for optional BGM
                      const mp3Path = await invoke<string | null>('pick_music_file')
                      if (mp3Path) {
                        await fetch(`${OPENCLAW_URL}/plugins/claw-sama/dance/import`, {
                          method: 'POST',
                          headers: { 'Content-Type': 'application/json' },
                          body: JSON.stringify({ path: mp3Path }),
                        })
                      }

                      fetchCustomDances()
                    } catch (err) {
                      console.warn('Import dance failed:', err)
                    }
                    setImportingDance(false)
                  }}
                  style={{ ...applyBtnStyle, width: '100%', display: 'flex', alignItems: 'center', justifyContent: 'center', gap: 6 }}
                >
                  {importingDance
                    ? <Loader size={14} style={{ animation: 'spin 1s linear infinite' }} />
                    : <Upload size={14} />}
                  {importingDance ? t('importing') : t('selectVmdFile')}
                </button>
                <div style={{ fontSize: 11, color: 'rgba(255,255,255,0.35)', marginTop: 4 }}>
                  {t('selectVmdHint')}
                </div>
              </div>
            </div>
          )}
        </div>
      </div>
    </div>
  )
}

function ToggleRow({ label, value, onChange }: { label: string; value: boolean; onChange: (v: boolean) => void }) {
  return (
    <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center' }}>
      <span style={{ fontSize: 14 }}>{label}</span>
      <button
        onClick={() => onChange(!value)}
        style={{
          ...toggleStyle,
          background: value ? 'rgba(100, 160, 255, 0.6)' : 'rgba(255, 255, 255, 0.15)',
        }}
      >
        <div style={{
          ...toggleKnobStyle,
          transform: value ? 'translateX(18px)' : 'translateX(2px)',
        }} />
      </button>
    </div>
  )
}

const overlayStyle: React.CSSProperties = {
  position: 'fixed',
  top: 0,
  left: 0,
  right: 0,
  bottom: 0,
  background: 'rgba(0, 0, 0, 0.5)',
  zIndex: 500,
  display: 'flex',
  alignItems: 'center',
  justifyContent: 'center',
  pointerEvents: 'auto',
}

const panelStyle: React.CSSProperties = {
  width: 460,
  maxWidth: 'calc(100vw - 24px)',
  maxHeight: 'calc(100vh - 24px)',
  overflowY: 'auto',
  boxSizing: 'border-box',
  background: 'rgba(30, 30, 40, 0.95)',
  backdropFilter: 'blur(12px)',
  borderRadius: 12,
  border: '1px solid rgba(255, 255, 255, 0.15)',
  boxShadow: '0 8px 32px rgba(0, 0, 0, 0.5)',
  padding: 16,
  color: '#fff',
  fontFamily: '"Segoe UI", "Microsoft YaHei", sans-serif',
}

const headerStyle: React.CSSProperties = {
  display: 'flex',
  justifyContent: 'space-between',
  alignItems: 'center',
  marginBottom: 12,
  cursor: 'grab',
  userSelect: 'none',
}

const closeBtnStyle: React.CSSProperties = {
  width: 28,
  height: 28,
  border: 'none',
  borderRadius: 6,
  background: 'rgba(255, 255, 255, 0.1)',
  color: 'rgba(255, 255, 255, 0.7)',
  cursor: 'pointer',
  display: 'flex',
  alignItems: 'center',
  justifyContent: 'center',
}

const tabBarStyle: React.CSSProperties = {
  display: 'flex',
  gap: 2,
  marginBottom: 16,
  background: 'rgba(255, 255, 255, 0.06)',
  borderRadius: 8,
  padding: 2,
}

const tabStyle: React.CSSProperties = {
  flex: 1,
  height: 32,
  border: 'none',
  borderRadius: 6,
  background: 'transparent',
  color: 'rgba(255, 255, 255, 0.6)',
  fontSize: 13,
  fontWeight: 500,
  cursor: 'pointer',
}

const activeTabStyle: React.CSSProperties = {
  background: 'rgba(255, 255, 255, 0.12)',
  color: '#fff',
}

const contentStyle: React.CSSProperties = {
  minHeight: 120,
}

const sectionStyle: React.CSSProperties = {
  display: 'flex',
  flexDirection: 'column',
  gap: 8,
}

const labelStyle: React.CSSProperties = {
  fontSize: 13,
  color: 'rgba(255, 255, 255, 0.6)',
  marginBottom: 2,
}

const toggleStyle: React.CSSProperties = {
  width: 40,
  height: 22,
  borderRadius: 11,
  border: 'none',
  cursor: 'pointer',
  position: 'relative',
  transition: 'background 0.2s',
  padding: 0,
}

const toggleKnobStyle: React.CSSProperties = {
  width: 18,
  height: 18,
  borderRadius: 9,
  background: '#fff',
  transition: 'transform 0.2s',
  position: 'absolute',
  top: 2,
}

const smallBtnStyle: React.CSSProperties = {
  padding: '4px 10px',
  border: '1px solid',
  borderRadius: 6,
  color: '#fff',
  fontSize: 12,
  cursor: 'pointer',
}

const modelBtnStyle: React.CSSProperties = {
  padding: '8px 12px',
  border: '1px solid',
  borderRadius: 8,
  color: '#fff',
  fontSize: 14,
  cursor: 'pointer',
  textAlign: 'left',
}

const inputStyle: React.CSSProperties = {
  flex: 1,
  height: 32,
  boxSizing: 'border-box',
  border: '1px solid rgba(255, 255, 255, 0.2)',
  borderRadius: 6,
  background: 'rgba(0, 0, 0, 0.3)',
  color: '#fff',
  fontSize: 13,
  padding: '0 8px',
  outline: 'none',
  fontFamily: '"Segoe UI", "Microsoft YaHei", sans-serif',
}

const selectStyle: React.CSSProperties = {
  width: '100%',
  height: 32,
  boxSizing: 'border-box',
  border: '1px solid rgba(255, 255, 255, 0.2)',
  borderRadius: 6,
  background: 'rgba(0, 0, 0, 0.3)',
  color: '#fff',
  fontSize: 13,
  padding: '0 8px',
  outline: 'none',
  fontFamily: '"Segoe UI", "Microsoft YaHei", sans-serif',
}

const textareaStyle: React.CSSProperties = {
  width: '100%',
  boxSizing: 'border-box',
  border: '1px solid rgba(255, 255, 255, 0.2)',
  borderRadius: 6,
  background: 'rgba(0, 0, 0, 0.3)',
  color: '#fff',
  fontSize: 12,
  lineHeight: '1.5',
  padding: '6px 8px',
  outline: 'none',
  fontFamily: '"Segoe UI", "Microsoft YaHei", sans-serif',
  resize: 'vertical',
}

const applyBtnStyle: React.CSSProperties = {
  height: 32,
  padding: '0 12px',
  border: 'none',
  borderRadius: 6,
  background: 'rgba(100, 160, 255, 0.5)',
  color: '#fff',
  fontSize: 13,
  cursor: 'pointer',
}
