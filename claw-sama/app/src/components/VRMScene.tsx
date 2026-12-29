import { useEffect, useRef, useImperativeHandle, forwardRef, useState, useCallback } from 'react'
import * as THREE from 'three'
import { GLTFLoader } from 'three/addons/loaders/GLTFLoader.js'
import { VRMLoaderPlugin, VRMUtils } from '@pixiv/three-vrm'
import { VRMLookAtQuaternionProxy } from '@pixiv/three-vrm-animation'
import type { VRM } from '@pixiv/three-vrm'
import { EmoteController } from '../emote'
import { LipSync } from '../lip-sync'
import { MotionController } from '../motion-controller'
import { getCurrentWindow } from '@tauri-apps/api/window'
import { invoke } from '@tauri-apps/api/core'
import { listen } from '@tauri-apps/api/event'

export type TouchRegion = 'head' | 'arm' | 'leg' | 'chest' | 'belly' | 'buttocks'

interface VRMSceneProps {
  modelPath: string
  idleAnimationPath?: string
  onTouch?: (region: TouchRegion) => void
  onModelLoaded?: () => void
}

export type TrackingMode = 'mouse' | 'camera'

const CAMERA_API_URL = 'http://127.0.0.1:18789/plugins/claw-sama/camera'

interface GlobalCursorPosition {
  x: number
  y: number
  window_x: number
  window_y: number
  window_w: number
  window_h: number
}
const CAMERA_STORAGE_KEY = 'claw_sama_camera_state_v1'

interface SavedCameraState {
  pivotX: number
  pivotY: number
  pivotZ: number
  orbitRadius: number
  orbitTheta: number
  orbitPhi: number
}

function isValidCameraState(s: any): s is SavedCameraState {
  return (
    s &&
    typeof s.pivotX === 'number' && Number.isFinite(s.pivotX) &&
    typeof s.pivotY === 'number' && Number.isFinite(s.pivotY) &&
    typeof s.pivotZ === 'number' && Number.isFinite(s.pivotZ) &&
    typeof s.orbitRadius === 'number' && Number.isFinite(s.orbitRadius) && s.orbitRadius > 0.2 && s.orbitRadius < 20 &&
    typeof s.orbitTheta === 'number' && Number.isFinite(s.orbitTheta) &&
    typeof s.orbitPhi === 'number' && Number.isFinite(s.orbitPhi) && s.orbitPhi > 0.05 && s.orbitPhi < Math.PI - 0.05
  )
}

export interface VRMSceneHandle {
  setEmotion: (emotion: string, intensity?: number) => void
  setEmotionWithReset: (emotion: string, durationMs: number, intensity?: number) => void
  resetCamera: () => void
  setTrackingMode: (mode: TrackingMode) => void
  setGazeStrength: (v: number) => void
  playAction: (name: string, hold?: boolean, force?: boolean) => void
  captureScreenshot: () => string | null
  panCamera: (dx: number, dy: number) => void
  rotateCamera: (dx: number, dy: number) => void
  playDance: (nameOrPreset: string | import('../motion-controller').DancePreset, muteBgm?: boolean, force?: boolean) => void
  stopDance: () => void
  isDancing: () => boolean
  setBgmVolume: (v: number) => void
  /** Unified reset: camera + resetToIdle + expressions to zero */
  reset: () => void
}

// ── Blink state ───────────────────────────────────────────────────────────────
interface BlinkState {
  isBlinking: boolean
  blinkProgress: number
  timeSinceLastBlink: number
  nextBlinkTime: number
}

function createBlinkState(): BlinkState {
  return {
    isBlinking: false,
    blinkProgress: 0,
    timeSinceLastBlink: 0,
    nextBlinkTime: Math.random() * 4 + 1,
  }
}

function updateBlink(vrm: VRM, delta: number, state: BlinkState) {
  if (!vrm.expressionManager) return

  state.timeSinceLastBlink += delta

  if (!state.isBlinking && state.timeSinceLastBlink >= state.nextBlinkTime) {
    state.isBlinking = true
    state.blinkProgress = 0
  }

  if (state.isBlinking) {
    const BLINK_DURATION = 0.15
    state.blinkProgress += delta / BLINK_DURATION
    const blinkValue = Math.sin(Math.PI * state.blinkProgress)
    vrm.expressionManager.setValue('blink', blinkValue)

    if (state.blinkProgress >= 1) {
      state.isBlinking = false
      state.timeSinceLastBlink = 0
      vrm.expressionManager.setValue('blink', 0)
      state.nextBlinkTime = Math.random() * 5 + 1
    }
  }
}

// ── Relaxed hand pose ─────────────────────────────────────────────────────────
// The idle_loop.vrma often has no finger tracks, so fingers stay in the stiff
// T-pose. This must be applied EVERY FRAME after mixer.update() because the
// AnimationMixer resets bones that have no tracks back to their rest rotation.
//
// VRM normalized bones use Z-axis for finger curl (spread is Y-axis).
// Left hand curls positive Z, right hand curls negative Z.
// We also add slight spread (Y-axis) variation per finger for a natural look,
// and subtle per-frame micro-movement to avoid a "frozen" appearance.

interface HandPoseCache {
  bones: { bone: THREE.Object3D; z: number; y: number }[]
}

function buildHandPoseCache(vrm: VRM): HandPoseCache {
  const humanoid = vrm.humanoid
  const bones: HandPoseCache['bones'] = []
  if (!humanoid) return { bones }

  const fingers = ['Thumb', 'Index', 'Middle', 'Ring', 'Little'] as const
  const segments = ['Proximal', 'Intermediate', 'Distal'] as const
  const sides = ['left', 'right'] as const

  // Base curl values — outer fingers curl more for a natural resting hand
  const curlMap: Record<string, [number, number, number]> = {
    Thumb:  [0.25, 0.15, 0.10],
    Index:  [0.20, 0.30, 0.20],
    Middle: [0.25, 0.35, 0.25],
    Ring:   [0.30, 0.40, 0.30],
    Little: [0.35, 0.45, 0.30],
  }

  // Slight spread (Y-axis) to fan fingers apart naturally
  const spreadMap: Record<string, number> = {
    Thumb:  0.15,
    Index:  0.04,
    Middle: 0.0,
    Ring:   -0.04,
    Little: -0.08,
  }

  for (const side of sides) {
    const sign = side === 'left' ? 1 : -1

    for (const finger of fingers) {
      const curls = curlMap[finger]
      const spread = spreadMap[finger]

      for (let s = 0; s < segments.length; s++) {
        const boneName = `${side}${finger}${segments[s]}` as any
        const bone = humanoid.getNormalizedBoneNode(boneName)
        if (!bone) continue

        const z = sign * curls[s]
        // Only apply spread on the proximal segment
        const y = s === 0 ? sign * spread : 0

        bones.push({ bone, z, y })
      }
    }
  }

  return { bones }
}

function applyRelaxedHandPose(cache: HandPoseCache, time: number) {
  for (const { bone, z, y } of cache.bones) {
    // Subtle micro-movement: ±0.02 rad oscillation at slightly different
    // frequencies per bone (seeded by the base z value) to avoid uniformity
    const freq = 0.3 + Math.abs(z) * 2
    const micro = Math.sin(time * freq + z * 50) * 0.02
    bone.rotation.z = z + micro
    if (y !== 0) bone.rotation.y = y
  }
}


export const VRMScene = forwardRef<VRMSceneHandle, VRMSceneProps>(function VRMScene({
  modelPath,
  idleAnimationPath = '/idle_loop.vrma',
  onTouch,
  onModelLoaded,
}, ref) {
  const canvasRef = useRef<HTMLCanvasElement>(null)
  const [ripples, setRipples] = useState<{ id: number; x: number; y: number; confirmed: boolean }[]>([])
  const rippleIdRef = useRef(0)

  const spawnRipple = useCallback((x: number, y: number, confirmed: boolean) => {
    const id = ++rippleIdRef.current
    setRipples(prev => [...prev, { id, x, y, confirmed }])
    setTimeout(() => setRipples(prev => prev.filter(r => r.id !== id)), confirmed ? 700 : 500)
  }, [])

  const emoteRef = useRef<EmoteController | null>(null)
  const resetCameraRef = useRef<(() => void) | null>(null)
  const trackingModeRef = useRef<TrackingMode>('mouse')
  // Gaze strength multiplier (settings slider 50-200%, default 140%)
  const gazeStrengthRef = useRef(1.4)
  const motionRef = useRef<MotionController | null>(null)
  const panCameraRef = useRef<((dx: number, dy: number) => void) | null>(null)
  const rotateCameraRef = useRef<((dx: number, dy: number) => void) | null>(null)
  const lipSyncRef = useRef<LipSync>(LipSync.getInstance())
  const onTouchRef = useRef(onTouch)
  onTouchRef.current = onTouch
  const onModelLoadedRef = useRef(onModelLoaded)
  onModelLoadedRef.current = onModelLoaded

  useImperativeHandle(ref, () => ({
    setEmotion(emotion: string, intensity?: number) {
      emoteRef.current?.setEmotion(emotion, intensity)
    },
    setEmotionWithReset(emotion: string, durationMs: number, intensity?: number) {
      emoteRef.current?.setEmotionWithReset(emotion, durationMs, intensity)
    },
    resetCamera() {
      resetCameraRef.current?.()
    },
    setTrackingMode(mode: TrackingMode) {
      trackingModeRef.current = mode
    },
    setGazeStrength(v: number) {
      gazeStrengthRef.current = THREE.MathUtils.clamp(v, 0.5, 2)
    },
    playAction(name: string, hold?: boolean, force?: boolean) {
      motionRef.current?.playAction(name, hold, force)
    },
    captureScreenshot() {
      return canvasRef.current?.toDataURL('image/png') ?? null
    },
    panCamera(dx: number, dy: number) {
      panCameraRef.current?.(dx, dy)
    },
    rotateCamera(dx: number, dy: number) {
      rotateCameraRef.current?.(dx, dy)
    },
    playDance(nameOrPreset: string | import('../motion-controller').DancePreset, muteBgm?: boolean, force?: boolean) {
      motionRef.current?.playDance(nameOrPreset, muteBgm, force)
    },
    stopDance() {
      motionRef.current?.resetToIdle()
    },
    isDancing() {
      return motionRef.current?.isDancing ?? false
    },
    setBgmVolume(v: number) {
      motionRef.current?.setVolume(v)
    },
    reset() {
      resetCameraRef.current?.()
      motionRef.current?.resetToIdle()
      emoteRef.current?.resetAll()
    },
  }))

  useEffect(() => {
    const canvas = canvasRef.current
    if (!canvas) return

    // ── Renderer ──────────────────────────────────────────────────────────────
    const renderer = new THREE.WebGLRenderer({
      canvas,
      alpha: true,
      antialias: true,
      preserveDrawingBuffer: true,
    })
    renderer.setSize(window.innerWidth, window.innerHeight)
    renderer.setPixelRatio(window.devicePixelRatio)
    renderer.setClearColor(0x000000, 0)

    // ── Scene ─────────────────────────────────────────────────────────────────
    const scene = new THREE.Scene()

    // ── Camera ────────────────────────────────────────────────────────────────
    const FOV = 40
    const camera = new THREE.PerspectiveCamera(
      FOV,
      window.innerWidth / window.innerHeight,
      0.1,
      100,
    )
    // Orbit state: camera orbits around the pivot point
    // Will be recalculated after model loads (like airi), then overridden by saved camera state if any
    const pivot = new THREE.Vector3(0, 0, 0)
    let orbitRadius = 2.0
    let orbitTheta = 0       // horizontal angle (radians)
    let orbitPhi = Math.PI / 2 // vertical angle (radians), PI/2 = eye level
    let cameraInitialized = false
    let cameraSaveTimer: ReturnType<typeof setTimeout> | null = null
    let danceActiveForCamera = false
    let savedNormalCamera: SavedCameraState | null = null

    function getCameraStateObj(): SavedCameraState {
      return {
        pivotX: Number(pivot.x.toFixed(5)),
        pivotY: Number(pivot.y.toFixed(5)),
        pivotZ: Number(pivot.z.toFixed(5)),
        orbitRadius: Number(orbitRadius.toFixed(5)),
        orbitTheta: Number(orbitTheta.toFixed(5)),
        orbitPhi: Number(orbitPhi.toFixed(5)),
      }
    }

    function applyCameraStateObj(s: SavedCameraState) {
      pivot.set(s.pivotX, s.pivotY, s.pivotZ)
      orbitRadius = THREE.MathUtils.clamp(s.orbitRadius, 0.8, 5.0)
      orbitTheta = s.orbitTheta
      orbitPhi = THREE.MathUtils.clamp(s.orbitPhi, 0.1, Math.PI - 0.1)
      updateCameraOrbit()
    }

    function persistCameraNow(state?: SavedCameraState) {
      if (!cameraInitialized || danceActiveForCamera) return
      const payload = state ?? getCameraStateObj()
      savedNormalCamera = payload
      try {
        localStorage.setItem(CAMERA_STORAGE_KEY, JSON.stringify(payload))
      } catch { /* ignore */ }
      fetch(CAMERA_API_URL, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify(payload),
      }).catch(() => {})
    }

    function scheduleCameraSave() {
      if (!cameraInitialized || danceActiveForCamera) return
      if (cameraSaveTimer) clearTimeout(cameraSaveTimer)
      cameraSaveTimer = setTimeout(() => {
        cameraSaveTimer = null
        persistCameraNow()
      }, 200)
    }

    function updateCameraOrbit() {
      camera.position.set(
        pivot.x + orbitRadius * Math.sin(orbitPhi) * Math.sin(orbitTheta),
        pivot.y + orbitRadius * Math.cos(orbitPhi),
        pivot.z + orbitRadius * Math.sin(orbitPhi) * Math.cos(orbitTheta),
      )
      camera.lookAt(pivot)
    }
    updateCameraOrbit()

    // Expose camera state helpers for inspection/verification/reset
    ;(window as any).__clawCamera = {
      get: () => getCameraStateObj(),
      set: (s: Partial<SavedCameraState>, persist = true) => {
        const merged: SavedCameraState = {
          ...getCameraStateObj(),
          ...s,
        }
        if (isValidCameraState(merged)) {
          applyCameraStateObj(merged)
          if (persist) persistCameraNow(merged)
        }
        return getCameraStateObj()
      },
      reset: () => resetCameraRef.current?.(),
    }

    // ── Lights ────────────────────────────────────────────────────────────────
    scene.add(new THREE.AmbientLight(0xffffff, 0.6))
    const dirLight = new THREE.DirectionalLight(0xffffff, 1.2)
    dirLight.position.set(1, 2, 3)
    scene.add(dirLight)
    const fillLight = new THREE.DirectionalLight(0xffffff, 0.4)
    fillLight.position.set(-2, 1, -1)
    scene.add(fillLight)

    // ── Loader ───────────────────────────────────────────────────────────────
    const loader = new GLTFLoader()
    loader.register((parser) => new VRMLoaderPlugin(parser))

    // ── State ─────────────────────────────────────────────────────────────────
    let vrm: VRM | null = null
    let motion: MotionController | null = null
    let emote: EmoteController | null = null
    let handPose: HandPoseCache | null = null
    const blinkState = createBlinkState()
    const saccades = new EyeSaccadeController()
    const lookAtTarget = { x: 0, y: 0, z: -100 }

    // ── Load VRM model, then load idle animation ─────────────────────────────
    loader.load(
      modelPath,
      async (gltf) => {
        const loadedVrm = gltf.userData.vrm as VRM
        if (!loadedVrm) {
          console.error('No VRM data found in GLTF')
          return
        }

        VRMUtils.removeUnnecessaryVertices(loadedVrm.scene)
        VRMUtils.combineSkeletons(loadedVrm.scene)
        loadedVrm.scene.traverse((obj) => {
          obj.frustumCulled = false
        })

        // Add lookAt quaternion proxy (from airi — needed for lookAt to work)
        if (loadedVrm.lookAt) {
          const lookAtQuatProxy = new VRMLookAtQuaternionProxy(loadedVrm.lookAt)
          lookAtQuatProxy.name = 'lookAtQuaternionProxy'
          loadedVrm.scene.add(lookAtQuatProxy)
        }

        // Normalize VRM 0.x to match 1.0 convention, then face camera
        VRMUtils.rotateVRM0(loadedVrm)

        scene.add(loadedVrm.scene)
        vrm = loadedVrm

        // ── Compute camera from model bounds (airi style) ───────────────────
        const box = new THREE.Box3().setFromObject(loadedVrm.scene)
        const modelSize = new THREE.Vector3()
        const modelCenter = new THREE.Vector3()
        box.getSize(modelSize)
        box.getCenter(modelCenter)
        modelCenter.y += modelSize.y / 3.2 // pivot at neck height

        const radians = (FOV / 2 * Math.PI) / 180
        const offsetX = modelSize.x / 16
        const offsetY = modelSize.y / 10
        const offsetZ = (modelSize.y / 4.2) / Math.tan(radians)

        pivot.copy(modelCenter)
        orbitRadius = offsetZ
        orbitTheta = Math.atan2(offsetX, offsetZ)
        orbitPhi = Math.PI / 2 - Math.atan2(offsetY, offsetZ)
        updateCameraOrbit()

        // Store initial state for reset
        const initPivot = pivot.clone()
        const initRadius = orbitRadius
        const initTheta = orbitTheta
        const initPhi = orbitPhi
        cameraInitialized = true

        // Restore persisted character camera state (zoom/size + offset/pivot + angle)
        try {
          const resp = await fetch(CAMERA_API_URL)
          if (resp.ok) {
            const json = await resp.json()
            if (isValidCameraState(json?.camera)) {
              savedNormalCamera = json.camera
              applyCameraStateObj(json.camera)
            }
          }
        } catch { /* fallback to localStorage */ }
        if (!savedNormalCamera) {
          try {
            const raw = localStorage.getItem(CAMERA_STORAGE_KEY)
            if (raw) {
              const parsed = JSON.parse(raw)
              if (isValidCameraState(parsed)) {
                savedNormalCamera = parsed
                applyCameraStateObj(parsed)
              }
            }
          } catch { /* ignore */ }
        }
        if (!savedNormalCamera) {
          savedNormalCamera = getCameraStateObj()
        }

        resetCameraRef.current = () => {
          pivot.copy(initPivot)
          orbitRadius = initRadius
          orbitTheta = initTheta
          orbitPhi = initPhi
          updateCameraOrbit()
          persistCameraNow()
        }

        panCameraRef.current = (dx: number, dy: number) => {
          const right = new THREE.Vector3()
          const up = new THREE.Vector3()
          camera.getWorldDirection(new THREE.Vector3())
          right.setFromMatrixColumn(camera.matrixWorld, 0) // camera right
          up.setFromMatrixColumn(camera.matrixWorld, 1)    // camera up
          pivot.addScaledVector(right, -dx * 0.003)
          pivot.addScaledVector(up, dy * 0.003)
          updateCameraOrbit()
          scheduleCameraSave()
        }

        rotateCameraRef.current = (dx: number, dy: number) => {
          orbitTheta -= dx * 0.005
          orbitPhi = THREE.MathUtils.clamp(
            orbitPhi - dy * 0.005,
            0.1,
            Math.PI - 0.1,
          )
          updateCameraOrbit()
          scheduleCameraSave()
        }

        // Build hand pose cache (applied every frame in animate loop)
        handPose = buildHandPoseCache(loadedVrm)

        // Initialize emote controller
        emote = new EmoteController(loadedVrm)
        emoteRef.current = emote

        // ── Initialize MotionController ──────────────────────────────────────
        motion = new MotionController(loadedVrm)
        motionRef.current = motion

        // Dance camera: auto-fit from hips position, centered on upper body
        const danceRadius = (modelSize.y / 1.6) / Math.tan((FOV / 2 * Math.PI) / 180)

        motion.onDanceStart = () => {
          if (!danceActiveForCamera && cameraInitialized) {
            savedNormalCamera = getCameraStateObj()
          }
          danceActiveForCamera = true
          const hipsNode = loadedVrm.humanoid?.getNormalizedBoneNode('hips')
          if (hipsNode) {
            const hipsWorld = new THREE.Vector3()
            hipsNode.getWorldPosition(hipsWorld)
            // Pivot at hips height (upper body center)
            pivot.set(hipsWorld.x, hipsWorld.y, hipsWorld.z)
          } else {
            pivot.copy(modelCenter)
          }
          orbitRadius = danceRadius
          orbitTheta = 0
          orbitPhi = Math.PI / 2
          updateCameraOrbit()
        }
        motion.onDanceStop = () => {
          danceActiveForCamera = false
          if (savedNormalCamera && isValidCameraState(savedNormalCamera)) {
            applyCameraStateObj(savedNormalCamera)
          } else {
            pivot.copy(initPivot)
            orbitRadius = initRadius
            orbitTheta = initTheta
            orbitPhi = initPhi
            updateCameraOrbit()
          }
        }

        // Load idle animation (non-blocking for fast startup)
        motion.loadIdle(idleAnimationPath).catch((err) =>
          console.warn('Failed to load idle animation:', err),
        )

        // Reset spring bones after everything is set up
        loadedVrm.springBoneManager?.reset()

        // Notify parent that model is ready (for auto-screenshot etc.)
        // Delay slightly so the first frame is rendered
        setTimeout(() => onModelLoadedRef.current?.(), 500)
      },
      () => {},
      (err) => {
        console.error('Failed to load VRM:', err)
      },
    )

    // ── Mouse tracking ────────────────────────────────────────────────────────
    const mouse = new THREE.Vector2(0, 0)

    const _raycaster = new THREE.Raycaster()
    const _mouseVec = new THREE.Vector2()

    let lastGazeSource = 'none'
    let lastGazeAt = 0
    let lastCursorMoveAt = 0

    let lastRawNdc = { x: 0, y: 0 }
    let lastGazeDebugAt = 0

    function updateLookAtFromNdc(ndcX: number, ndcY: number, source: string) {
      // Idle detection must use the RAW cursor position, not the clamped
      // mouse value. The window sits at the bottom-right, so moving the
      // cursor far left saturates mouse.x at -2.4 only ~160px left of the
      // window; after that the clamped value stops changing even though
      // the cursor keeps moving, lastCursorMoveAt went stale, and 4s later
      // the head eased back to front while the cursor was still far left
      // (user report: up/down/right follow, left does not). Rightward
      // travel is short and never saturates before the screen edge, which
      // is why only the left side looked broken.
      if (Math.abs(ndcX - lastRawNdc.x) > 0.001 || Math.abs(ndcY - lastRawNdc.y) > 0.001) {
        lastCursorMoveAt = Date.now()
      }
      lastRawNdc = { x: ndcX, y: ndcY }
      // Direction fix (2026-12-29, revised): only the Y axis is inverted.
      // The VRM 0.x scene is rotated 180deg about Y by rotateVRM0; conjugating
      // by that rotation flips X/Z-axis rotations (head pitch) but not Y-axis
      // rotation (head yaw), and the eye lookAt target is a world-space point
      // from the camera ray. So cursor-right must stay mouse.x > 0 for both
      // eyes and head yaw (inverting X made the head turn left when the cursor
      // went right), while mouse.y stays inverted so head pitch/eyes follow
      // up/down correctly (verified by user: up/down fixed, left/right broke
      // when both axes were inverted).
      // Right-side gain: the window is anchored bottom-right, so cursor travel
      // right of the window center is capped at the screen edge (ndcX <= ~1)
      // while left travel is unbounded and saturates. Boost positive ndcX so
      // the right edge of the screen still reaches full head yaw instead of
      // stopping short; left side keeps 1x so it does not saturate early.
      // Scale cursor travel by gaze strength so eyes reach their range sooner
      const scale = 0.7 + 0.35 * gazeStrengthRef.current
      const xGain = ndcX > 0 ? 1.6 : 1
      const nextX = THREE.MathUtils.clamp(ndcX * scale * xGain, -2.4, 2.4)
      const nextY = THREE.MathUtils.clamp(-ndcY * scale, -2.4, 2.4)
      mouse.x = nextX
      mouse.y = nextY
      // Throttled gaze debug beacon (adapter access log): only when the
      // cursor is far outside the window horizontally, so the left/right
      // saturation behaviour can be verified from
      // companion\logs\claw_sama_adapter.persona.log without log spam.
      if (Math.abs(ndcX) > 1.2 && Date.now() - lastGazeDebugAt > 5000) {
        lastGazeDebugAt = Date.now()
        const q = new URLSearchParams({
          rawX: ndcX.toFixed(3),
          rawY: ndcY.toFixed(3),
          mouseX: mouse.x.toFixed(3),
          mouseY: mouse.y.toFixed(3),
          headYawDeg: THREE.MathUtils.radToDeg(headYaw).toFixed(1),
          baseHeadYawDeg: lastBaseHeadYawDeg.toFixed(1),
          baseNeckYawDeg: lastBaseNeckYawDeg.toFixed(1),
          lookYawDeg: (vrm?.lookAt?.yaw ?? 0).toFixed(1),
          lookPitchDeg: (vrm?.lookAt?.pitch ?? 0).toFixed(1),
          targetX: lookAtTarget.x.toFixed(3),
          targetY: lookAtTarget.y.toFixed(3),
          targetZ: lookAtTarget.z.toFixed(3),
          headQuatY: (vrm?.humanoid?.getNormalizedBoneNode('head')?.quaternion.y ?? 0).toFixed(3),
          headQuatW: (vrm?.humanoid?.getNormalizedBoneNode('head')?.quaternion.w ?? 0).toFixed(3),
          neckQuatY: (vrm?.humanoid?.getNormalizedBoneNode('neck')?.quaternion.y ?? 0).toFixed(3),
          neckQuatW: (vrm?.humanoid?.getNormalizedBoneNode('neck')?.quaternion.w ?? 0).toFixed(3),
          rawHeadQuatY: (vrm?.humanoid?.getRawBoneNode('head')?.quaternion.y ?? 0).toFixed(3),
          rawHeadQuatW: (vrm?.humanoid?.getRawBoneNode('head')?.quaternion.w ?? 0).toFixed(3),
          idleMs: String(Date.now() - lastCursorMoveAt),
          source,
        })
        fetch(`http://127.0.0.1:18789/plugins/claw-sama/gaze-debug?${q}`).catch(() => {})
      }
      if (trackingModeRef.current !== 'mouse') return

      // Compute lookAt target like airi's lookAtMouse.
      // mouse.y is inverted for head pitch (cursor below window =>
      // mouse.y > 0 => targetPitch < 0 => face down), but the raycaster
      // takes standard NDC where +y is up. Feeding mouse.y directly put
      // the eye target above the head when the cursor was below the
      // window (beacon: rawY=-2.075, targetY=1.668), so the eyes looked
      // up/away while the head turned. Flip Y for the eye ray only.
      _mouseVec.set(mouse.x, -mouse.y)
      _raycaster.setFromCamera(_mouseVec, camera)
      const camDir = new THREE.Vector3()
      camera.getWorldDirection(camDir)
      const plane = new THREE.Plane()
      plane.setFromNormalAndCoplanarPoint(
        camDir,
        camera.position.clone().add(camDir.multiplyScalar(1)),
      )
      const intersection = new THREE.Vector3()
      if (_raycaster.ray.intersectPlane(plane, intersection)) {
        lookAtTarget.x = intersection.x
        lookAtTarget.y = intersection.y
        lookAtTarget.z = intersection.z
        lastGazeSource = source
        lastGazeAt = Date.now()
        if (vrm) {
          saccades.instantUpdate(vrm, lookAtTarget)
        }
      }
    }

    function onMouseMove(e: MouseEvent) {
      updateLookAtFromNdc(
        (e.clientX / window.innerWidth) * 2 - 1,
        -(e.clientY / window.innerHeight) * 2 + 1,
        'dom-mousemove',
      )
    }
    // Listen on both window and document to handle transparent window cases
    window.addEventListener('mousemove', onMouseMove)
    document.addEventListener('mousemove', onMouseMove)

    // Global cursor tracking: the companion window is transparent and
    // click-through (setIgnoreCursorEvents) whenever the cursor is not over
    // the model/UI, and DOM mousemove never fires outside the 450x600
    // window at all. Without this, eye tracking only worked while hovering
    // the model itself. The Rust side already emits global cursor-position
    // events for pass-through hit-testing; feed the same events to gaze.
    let unlistenGlobalCursor: (() => void) | null = null
    if ('__TAURI_INTERNALS__' in window) {
      invoke('start_cursor_monitor').catch(() => {})
      listen<GlobalCursorPosition>('cursor-position', (event) => {
        const { x, y, window_x, window_y, window_w, window_h } = event.payload
        if (!window_w || !window_h) return
        const relX = (x - window_x) / window_w
        const relY = (y - window_y) / window_h
        updateLookAtFromNdc(relX * 2 - 1, -(relY * 2 - 1), 'global-cursor')
      }).then((fn) => { unlistenGlobalCursor = fn }).catch(() => {})
    }

    // Debug/inspection hook: verify gaze target + which input fed it last
    ;(window as any).__clawGaze = {
      get: () => ({
        mode: trackingModeRef.current,
        target: { ...lookAtTarget },
        mouse: { x: mouse.x, y: mouse.y },
        rawNdc: { ...lastRawNdc },
        source: lastGazeSource,
        lastAt: lastGazeAt,
        hasLookAt: !!vrm?.lookAt,
        strength: gazeStrengthRef.current,
        headYawDeg: THREE.MathUtils.radToDeg(headYaw),
        baseHeadYawDeg: lastBaseHeadYawDeg,
        baseNeckYawDeg: lastBaseNeckYawDeg,
        headPitchDeg: THREE.MathUtils.radToDeg(headPitch),
        lookYawDeg: vrm?.lookAt?.yaw ?? 0,
        lookPitchDeg: vrm?.lookAt?.pitch ?? 0,
        idleMs: Date.now() - lastCursorMoveAt,
      }),
    }

    // ── Head follow ───────────────────────────────────────────────────────────
    // Eyes alone looked too subtle, so the head (65%) and neck (35%) also
    // turn smoothly toward the cursor. Applied on top of the animation pose
    // each frame (after motion.update, before humanoid.update copies the
    // normalized rig to the raw rig), and damped to 20% while dancing so it
    // does not fight dance choreography.
    let headYaw = 0
    let headPitch = 0
    // Measured animation-pose (base) yaw of head/neck before our offset,
    // for the debug beacon. See applyHeadOffset symmetry compensation.
    let lastBaseHeadYawDeg = 0
    let lastBaseNeckYawDeg = 0
    const _headEuler = new THREE.Euler(0, 0, 0, 'YXZ')
    const _headQuat = new THREE.Quaternion()
    const _undoQuat = new THREE.Quaternion()
    // Offset applied to each bone last frame. The idle clip has no head/neck
    // tracks, so the mixer does NOT reset those bones each frame — multiplying
    // the full offset every frame accumulated and the neck spun through the
    // body. Undo last frame's offset first, then apply the current one, so
    // the result is always an absolute offset from the animation pose.
    const prevNeckOffset = new THREE.Quaternion()
    const prevHeadOffset = new THREE.Quaternion()
    // Full bone quaternion after our offset last frame, used to detect
    // whether the animation mixer rewrote the bone this frame.
    // idle_loop.vrma DOES have a neck track (neck_1 mapped to neck), so the
    // mixer resets the normalized neck to the idle pose every frame; the
    // old unconditional undo(prevOffset) then cancelled the neck offset in
    // steady state (net = idlePose * undo(offset) * offset = idlePose), so
    // only the head 65% share turned. Combined with the idle base pose
    // leaning viewer-left (neck/root yaw), rightward turns looked like
    // they did not happen while leftward turns were strong. The idle clip
    // head bone is mapped to an ENDSITE node with no channel, so the mixer
    // does NOT reset the head and the undo is required there to avoid the
    // old accumulation spin. Detect per bone instead of assuming.
    const prevAppliedNeckQuat = new THREE.Quaternion()
    const prevAppliedHeadQuat = new THREE.Quaternion()
    const _offsetQuat = new THREE.Quaternion()

    const _baseQuat = new THREE.Quaternion()
    const _baseEuler = new THREE.Euler(0, 0, 0, 'YXZ')
    // Returns the measured base-pose yaw (deg) for the debug beacon.
    function applyHeadOffset(
      bone: THREE.Object3D,
      pitchShare: number,
      yawShare: number,
      authority: number,
      prevOffset: THREE.Quaternion,
      prevApplied: THREE.Quaternion,
    ): number {
      // Bone untouched since last frame (mixer has no track for it):
      // undo last frame's offset first so the result is an absolute
      // offset from the animation pose, never accumulating.
      // Bone rewritten by the mixer: current quaternion already is the
      // fresh animation pose, apply the offset on top as-is.
      if (bone.quaternion.angleTo(prevApplied) < 0.0001) {
        bone.quaternion.multiply(_undoQuat.copy(prevOffset).invert())
      }
      // Symmetry compensation (2026-12-29): the idle base pose is not
      // centred. Beacon medians at gazeStrength 2.0 (headYaw +/-30deg):
      // right saturation head -0.3deg + neck +16.4deg = +16.2deg total,
      // left saturation head -38.5deg + neck -4.4deg = -42.9deg total.
      // Amplitude is ~29.6deg both ways but the centre sits at -13.4deg,
      // so rightward turns looked ~40-50% of leftward ones. Measure the
      // base-pose yaw of each bone every frame and subtract it (scaled
      // by gaze authority: full in idle, 20% while dancing so choreo
      // head motion is mostly preserved), making the absolute yaw equal
      // the desired share instead of base + share.
      _baseQuat.copy(bone.quaternion)
      _baseEuler.setFromQuaternion(_baseQuat, 'YXZ')
      const baseYaw = _baseEuler.y
      _headEuler.set(pitchShare, yawShare - baseYaw * authority, 0)
      _offsetQuat.setFromEuler(_headEuler)
      bone.quaternion.multiply(_offsetQuat)
      prevOffset.copy(_offsetQuat)
      prevApplied.copy(bone.quaternion)
      return THREE.MathUtils.radToDeg(baseYaw)
    }
    let headFollowFor: VRM | null = null
    // Base lookAt range-map outputs, captured once per loaded model so the
    // strength slider can scale eye travel without compounding.
    let lookAtBaseRanges: { inner: number; outer: number; down: number; up: number } | null = null
    let lookAtBaseFor: VRM | null = null
    let appliedGazeStrength = -1

    function applyGazeStrengthToLookAt() {
      const applier: any = vrm?.lookAt?.applier
      if (!applier) return
      if (lookAtBaseFor !== vrm) {
        lookAtBaseFor = vrm
        lookAtBaseRanges = {
          inner: applier.rangeMapHorizontalInner.outputScale,
          outer: applier.rangeMapHorizontalOuter.outputScale,
          down: applier.rangeMapVerticalDown.outputScale,
          up: applier.rangeMapVerticalUp.outputScale,
        }
        appliedGazeStrength = -1
      }
      const s = gazeStrengthRef.current
      if (!lookAtBaseRanges || s === appliedGazeStrength) return
      appliedGazeStrength = s
      // Scale eye travel by strength, capped to avoid unnatural eye roll
      applier.rangeMapHorizontalInner.outputScale = Math.min(lookAtBaseRanges.inner * s, 35)
      applier.rangeMapHorizontalOuter.outputScale = Math.min(lookAtBaseRanges.outer * s, 35)
      applier.rangeMapVerticalDown.outputScale = Math.min(lookAtBaseRanges.down * s, 25)
      applier.rangeMapVerticalUp.outputScale = Math.min(lookAtBaseRanges.up * s, 25)
    }

    function updateHeadFollow(delta: number) {
      if (!vrm?.humanoid) return
      if (headFollowFor !== vrm) {
        headFollowFor = vrm
        headYaw = 0
        headPitch = 0
        prevNeckOffset.identity()
        prevHeadOffset.identity()
        prevAppliedNeckQuat.identity()
        prevAppliedHeadQuat.identity()
      }
      const s = gazeStrengthRef.current
      // Cursor position is state, not an event: while the cursor is held
      // away from the window centre the head must keep looking that way.
      // The old 4s idle return fired on the left side because mouse.x
      // saturates early there (see updateLookAtFromNdc), so holding the
      // cursor far left made the head drift back to front. Only ease back
      // when the cursor is idle AND near the centre (already ~front).
      const cursorIdle = Date.now() - lastCursorMoveAt > 4000
      const cursorNearCentre = Math.abs(mouse.x) < 0.35 && Math.abs(mouse.y) < 0.35
      const active = trackingModeRef.current === 'mouse' && !(cursorIdle && cursorNearCentre)
      const danceDamp = motion?.isDancing ? 0.2 : 1
      // Map gaze strength 0.5-2.0 linearly to max head yaw 10-30deg.
      // Default strength 1.4 -> yaw 22deg, pitch 13.2deg (0.6x yaw).
      const strengthT = (THREE.MathUtils.clamp(s, 0.5, 2) - 0.5) / 1.5
      const maxYawDeg = 10 + 20 * strengthT
      const maxYaw = THREE.MathUtils.degToRad(maxYawDeg)
      const maxPitch = THREE.MathUtils.degToRad(maxYawDeg * 0.6)
      const targetYaw = active
        ? (THREE.MathUtils.clamp(mouse.x, -1.6, 1.6) / 1.6) * maxYaw * danceDamp
        : 0
      const targetPitch = active
        ? -(THREE.MathUtils.clamp(mouse.y, -1.6, 1.6) / 1.6) * maxPitch * danceDamp
        : 0
      const k = 1 - Math.exp(-delta * 6)
      headYaw += (targetYaw - headYaw) * k
      headPitch += (targetPitch - headPitch) * k
      const head = vrm.humanoid.getNormalizedBoneNode('head')
      const neck = vrm.humanoid.getNormalizedBoneNode('neck')
      if (neck) {
        lastBaseNeckYawDeg = applyHeadOffset(
          neck, headPitch * 0.35, headYaw * 0.35, danceDamp,
          prevNeckOffset, prevAppliedNeckQuat,
        )
      }
      if (head) {
        lastBaseHeadYawDeg = applyHeadOffset(
          head, headPitch * 0.65, headYaw * 0.65, danceDamp,
          prevHeadOffset, prevAppliedHeadQuat,
        )
      }
    }

    // ── Scroll zoom ──────────────────────────────────────────────────────────
    const MIN_RADIUS = 0.8
    const MAX_RADIUS = 5.0
    const ZOOM_SPEED = 0.002

    function onWheel(e: WheelEvent) {
      e.preventDefault()
      orbitRadius = THREE.MathUtils.clamp(
        orbitRadius + e.deltaY * ZOOM_SPEED,
        MIN_RADIUS,
        MAX_RADIUS,
      )
      updateCameraOrbit()
      scheduleCameraSave()
    }
    canvas.addEventListener('wheel', onWheel, { passive: false })

    // ── Drag controls ──────────────────────────────────────────────────────
    // Left drag: move window (startDragging)
    // Middle drag: dolly (zoom)
    // Right drag: rotate around model
    let dragMode: 'rotate' | 'dolly' | 'pan' | null = null
    let prevX = 0
    let prevY = 0
    const ROTATE_SPEED = 0.005
    const PAN_SPEED = 0.003
    const DOLLY_SPEED = 0.01

    // ── Touch interaction: detect body region from raycast hit ────────────
    const touchRaycaster = new THREE.Raycaster()
    const touchMouseVec = new THREE.Vector2()
    let lastTapTime = 0
    let lastTapRegion: TouchRegion | null = null
    let lastTouchFireTime = 0
    const DOUBLE_TAP_WINDOW = 500 // ms
    const TOUCH_COOLDOWN = 5_000 // ms

    // Bone-to-region mapping for proximity-based touch detection
    const boneRegionMap: [string, TouchRegion][] = [
      // Head
      ['head', 'head'], ['neck', 'head'],
      ['leftEye', 'head'], ['rightEye', 'head'], ['jaw', 'head'],
      // Arms
      ['leftShoulder', 'arm'], ['leftUpperArm', 'arm'], ['leftLowerArm', 'arm'], ['leftHand', 'arm'],
      ['rightShoulder', 'arm'], ['rightUpperArm', 'arm'], ['rightLowerArm', 'arm'], ['rightHand', 'arm'],
      // Legs
      ['leftUpperLeg', 'leg'], ['leftLowerLeg', 'leg'], ['leftFoot', 'leg'], ['leftToes', 'leg'],
      ['rightUpperLeg', 'leg'], ['rightLowerLeg', 'leg'], ['rightFoot', 'leg'], ['rightToes', 'leg'],
      // Torso
      ['chest', 'chest'], ['upperChest', 'chest'],
      ['spine', 'belly'],
      ['hips', 'buttocks'],
    ]
    const _bonePos = new THREE.Vector3()

    function detectTouchRegion(e: PointerEvent): TouchRegion | null {
      if (!vrm?.humanoid) return null

      touchMouseVec.set(
        (e.clientX / window.innerWidth) * 2 - 1,
        -(e.clientY / window.innerHeight) * 2 + 1,
      )
      touchRaycaster.setFromCamera(touchMouseVec, camera)

      const intersects = touchRaycaster.intersectObject(vrm.scene, true)
      if (intersects.length === 0) return null

      const hitPoint = intersects[0].point

      // Find closest bone to hit point
      let closestRegion: TouchRegion = 'belly'
      let closestDist = Infinity

      for (const [boneName, region] of boneRegionMap) {
        const bone = vrm.humanoid.getNormalizedBoneNode(boneName as any)
        if (!bone) continue
        bone.getWorldPosition(_bonePos)
        const dist = hitPoint.distanceToSquared(_bonePos)
        if (dist < closestDist) {
          closestDist = dist
          closestRegion = region
        }
      }

      return closestRegion
    }

    // ── Left-click: distinguish click (touch) vs drag (move window) ────
    let leftDownPos: { x: number; y: number; time: number; region: TouchRegion | null } | null = null
    const CLICK_MOVE_THRESHOLD = 5  // px
    const CLICK_TIME_THRESHOLD = 300 // ms

    function startElectronDrag(startEv: PointerEvent) {
      const ew = (window as any).electronWindow
      if (!ew?.moveBy) return
      let lastX = startEv.screenX
      let lastY = startEv.screenY
      ;(window as any).__clawDragging = true
      const onMove = (ev: MouseEvent) => {
        ew.moveBy(ev.screenX - lastX, ev.screenY - lastY)
        lastX = ev.screenX
        lastY = ev.screenY
      }
      const onUp = () => {
        ;(window as any).__clawDragging = false
        window.removeEventListener('mousemove', onMove)
        window.removeEventListener('mouseup', onUp)
      }
      window.addEventListener('mousemove', onMove)
      window.addEventListener('mouseup', onUp)
    }

    function onPointerDown(e: PointerEvent) {
      if (e.button === 0) {
        const region = detectTouchRegion(e)
        if (region) {
          // Might be a touch — wait for pointerup to confirm it's not a drag
          leftDownPos = { x: e.clientX, y: e.clientY, time: Date.now(), region }
          return
        }
        // Not on model — move window immediately
        if ('__TAURI_INTERNALS__' in window) {
          getCurrentWindow().startDragging()
        } else if ('electronWindow' in window) {
          startElectronDrag(e)
        }
        return
      } else if (e.button === 1) {
        dragMode = 'dolly'
        e.preventDefault()
      } else if (e.button === 2) {
        dragMode = 'rotate'
      } else {
        return
      }
      prevX = e.clientX
      prevY = e.clientY
      canvas!.setPointerCapture(e.pointerId)
    }

    function onPointerMove(e: PointerEvent) {
      // If left button held on model and moved beyond threshold → it's a drag, not a touch
      if (leftDownPos && e.buttons & 1) {
        const dx = Math.abs(e.clientX - leftDownPos.x)
        const dy = Math.abs(e.clientY - leftDownPos.y)
        if (dx > CLICK_MOVE_THRESHOLD || dy > CLICK_MOVE_THRESHOLD) {
          leftDownPos = null
          if ('__TAURI_INTERNALS__' in window) {
            getCurrentWindow().startDragging()
          } else if ('electronWindow' in window) {
            startElectronDrag(e)
          }
          return
        }
      }
      if (!dragMode) return
      const dx = e.clientX - prevX
      const dy = e.clientY - prevY
      prevX = e.clientX
      prevY = e.clientY

      if (dragMode === 'rotate') {
        orbitTheta -= dx * ROTATE_SPEED
        orbitPhi = THREE.MathUtils.clamp(
          orbitPhi - dy * ROTATE_SPEED,
          0.1,
          Math.PI - 0.1,
        )
      } else if (dragMode === 'dolly') {
        orbitRadius = THREE.MathUtils.clamp(
          orbitRadius + dy * DOLLY_SPEED,
          MIN_RADIUS,
          MAX_RADIUS,
        )
      } else if (dragMode === 'pan') {
        pivot.x -= dx * PAN_SPEED
        pivot.y += dy * PAN_SPEED
      }
      updateCameraOrbit()
      scheduleCameraSave()
    }

    function onPointerUp(e: PointerEvent) {
      // Confirm touch: short press with no movement on model
      if (leftDownPos && e.button === 0) {
        const elapsed = Date.now() - leftDownPos.time
        const dx = Math.abs(e.clientX - leftDownPos.x)
        const dy = Math.abs(e.clientY - leftDownPos.y)
        if (elapsed < CLICK_TIME_THRESHOLD && dx <= CLICK_MOVE_THRESHOLD && dy <= CLICK_MOVE_THRESHOLD) {
          const now = Date.now()
          const region = leftDownPos.region!
          if (now - lastTapTime < DOUBLE_TAP_WINDOW && lastTapRegion === region && now - lastTouchFireTime > TOUCH_COOLDOWN) {
            // Double-tap confirmed
            lastTouchFireTime = now
            spawnRipple(e.clientX, e.clientY, true)
            onTouchRef.current?.(region)
            lastTapTime = 0
            lastTapRegion = null
          } else {
            // First tap — wait for second
            spawnRipple(e.clientX, e.clientY, false)
            lastTapTime = now
            lastTapRegion = region
          }
        }
        leftDownPos = null
        return
      }
      if (dragMode) {
        dragMode = null
        canvas!.releasePointerCapture(e.pointerId)
      }
    }

    function onContextMenu(e: Event) {
      e.preventDefault()
    }

    canvas.addEventListener('pointerdown', onPointerDown)
    canvas.addEventListener('pointermove', onPointerMove)
    canvas.addEventListener('pointerup', onPointerUp)
    canvas.addEventListener('contextmenu', onContextMenu)

    // ── Resize ────────────────────────────────────────────────────────────────
    function onResize() {
      camera.aspect = window.innerWidth / window.innerHeight
      camera.updateProjectionMatrix()
      renderer.setSize(window.innerWidth, window.innerHeight)
    }
    window.addEventListener('resize', onResize)

    // ── Hit-test for window pass-through ──────────────────────────────────────
    // Offscreen render target: render scene, read 1 pixel alpha at cursor.
    // Updated in the render loop — no extra render pass, just piggybacks.
    const hitTarget = new THREE.WebGLRenderTarget(1, 1, { depthBuffer: false })
    let pendingHitTest: { x: number; y: number; resolve: (hit: boolean) => void } | null = null
    const hitPixel = new Uint8Array(4)

    // Async hit-test: queues a request, resolved after next frame render
    ;(window as any).__clawHitTest = (clientX: number, clientY: number): Promise<boolean> => {
      return new Promise((resolve) => {
        pendingHitTest = { x: clientX, y: clientY, resolve }
      })
    }

    // ── Animation loop ────────────────────────────────────────────────────────
    const clock = new THREE.Clock()
    let animFrameId: number

    function animate() {
      animFrameId = requestAnimationFrame(animate)
      const delta = clock.getDelta()

      if (vrm) {
        // 1. Animation mixer
        motion?.update(delta)

        // 1.5. Relaxed hand pose — skip during dance (VMD has own hand anim)
        if (handPose && !motion?.isDancing) applyRelaxedHandPose(handPose, clock.elapsedTime)

        // 1.8. Head/neck follow toward cursor (on top of animation pose)
        applyGazeStrengthToLookAt()
        updateHeadFollow(delta)

        // 2. Humanoid update
        vrm.humanoid?.update()

        // 3. Camera tracking mode: look at camera position
        if (trackingModeRef.current === 'camera') {
          lookAtTarget.x = camera.position.x
          lookAtTarget.y = camera.position.y
          lookAtTarget.z = camera.position.z
          saccades.instantUpdate(vrm, lookAtTarget)
        }

        // 4. LookAt update
        vrm.lookAt?.update(delta)

        // 5. Eye saccades (airi style)
        saccades.update(vrm, lookAtTarget, delta)

        // 5. Blinking
        updateBlink(vrm, delta, blinkState)

        // 6. Emote transitions
        emote?.update(delta)

        // 7. Lip sync
        lipSyncRef.current.update(vrm, delta)

        // 8. Expression manager (apply blink etc.)
        vrm.expressionManager?.update()

        // 8. Spring bone physics
        vrm.springBoneManager?.update(delta)
      }

      renderer.render(scene, camera)

      // Process pending hit-test after render
      if (pendingHitTest && canvas) {
        const { x, y, resolve } = pendingHitTest
        pendingHitTest = null

        if (!vrm) {
          resolve(true) // Model not loaded — don't pass through
        } else {

        const dpr = renderer.getPixelRatio()
        const bufW = canvas.clientWidth * dpr
        const bufH = canvas.clientHeight * dpr

        if (hitTarget.width !== bufW || hitTarget.height !== bufH) {
          hitTarget.setSize(bufW, bufH)
        }

        // Render to offscreen target
        renderer.setRenderTarget(hitTarget)
        renderer.clear()
        renderer.render(scene, camera)
        // Read 1 pixel at cursor position
        const px = Math.floor(x * dpr)
        const py = Math.floor(bufH - y * dpr) // GL Y-flip
        renderer.readRenderTargetPixels(hitTarget, px, py, 1, 1, hitPixel)
        renderer.setRenderTarget(null)

        resolve(hitPixel[3] > 10)
        } // end else (vrm exists)
      }
    }

    animate()

    // ── Cleanup ───────────────────────────────────────────────────────────────
    return () => {
      cancelAnimationFrame(animFrameId)
      window.removeEventListener('mousemove', onMouseMove)
      document.removeEventListener('mousemove', onMouseMove)
      unlistenGlobalCursor?.()
      delete (window as any).__clawGaze
      canvas.removeEventListener('wheel', onWheel)
      canvas.removeEventListener('pointerdown', onPointerDown)
      canvas.removeEventListener('pointermove', onPointerMove)
      canvas.removeEventListener('pointerup', onPointerUp)
      canvas.removeEventListener('contextmenu', onContextMenu)
      window.removeEventListener('resize', onResize)
      emote?.dispose()
      emoteRef.current = null
      motion?.dispose()
      motionRef.current = null
      hitTarget.dispose()
      if (cameraSaveTimer) {
        clearTimeout(cameraSaveTimer)
        cameraSaveTimer = null
        persistCameraNow()
      }
      delete (window as any).__clawCamera
      delete (window as any).__clawHitTest
      renderer.dispose()
    }
  }, [modelPath, idleAnimationPath])

  return (
    <div style={{ position: 'relative', width: '100%', height: '100%' }}>
      <canvas
        ref={canvasRef}
        style={{
          display: 'block',
          width: '100%',
          height: '100%',
          background: 'transparent',
          cursor: 'grab',
        }}
      />
      {ripples.map(r => (
        <span
          key={r.id}
          className={r.confirmed ? 'touch-ripple confirmed' : 'touch-ripple'}
          style={{ left: r.x, top: r.y }}
        />
      ))}
    </div>
  )
})

// ── Eye saccade interval (from airi) ─────────────────────────────────────────
const EYE_SACCADE_INT_STEP = 400
const EYE_SACCADE_INT_P: number[][] = [
  [0.075, 800], [0.110, 0], [0.125, 0], [0.140, 0], [0.125, 0],
  [0.050, 0],   [0.040, 0], [0.030, 0], [0.020, 0], [1.000, 0],
]
for (let i = 1; i < EYE_SACCADE_INT_P.length; i++) {
  EYE_SACCADE_INT_P[i][0] += EYE_SACCADE_INT_P[i - 1][0]
  EYE_SACCADE_INT_P[i][1] = EYE_SACCADE_INT_P[i - 1][1] + EYE_SACCADE_INT_STEP
}

function randomSaccadeInterval(): number {
  const r = Math.random()
  for (let i = 0; i < EYE_SACCADE_INT_P.length; i++) {
    if (r <= EYE_SACCADE_INT_P[i][0]) {
      return EYE_SACCADE_INT_P[i][1] + Math.random() * EYE_SACCADE_INT_STEP
    }
  }
  return EYE_SACCADE_INT_P[EYE_SACCADE_INT_P.length - 1][1] + Math.random() * EYE_SACCADE_INT_STEP
}

// ── Eye saccade controller (from airi) ───────────────────────────────────────
class EyeSaccadeController {
  private nextSaccadeAfter = -1
  private timeSinceLastSaccade = 0
  private fixationTarget = new THREE.Vector3()

  /** Called when lookAt target changes (e.g. mouse moved) */
  instantUpdate(vrm: VRM, target: { x: number; y: number; z: number }) {
    this.fixationTarget.set(target.x, target.y, target.z)
    if (!vrm.lookAt) return
    if (!vrm.lookAt.target) {
      vrm.lookAt.target = new THREE.Object3D()
    }
    vrm.lookAt.target.position.copy(this.fixationTarget)
    vrm.lookAt.update(0.016)
  }

  /** Called every frame */
  update(vrm: VRM, lookAtTarget: { x: number; y: number; z: number }, delta: number) {
    if (!vrm.expressionManager || !vrm.lookAt) return

    if (this.timeSinceLastSaccade >= this.nextSaccadeAfter) {
      // Add random offset to the current lookAt target
      this.fixationTarget.set(
        lookAtTarget.x + THREE.MathUtils.randFloat(-0.04, 0.04),
        lookAtTarget.y + THREE.MathUtils.randFloat(-0.04, 0.04),
        lookAtTarget.z,
      )
      this.timeSinceLastSaccade = 0
      this.nextSaccadeAfter = randomSaccadeInterval() / 1000
    }

    if (!vrm.lookAt.target) {
      vrm.lookAt.target = new THREE.Object3D()
    }
    vrm.lookAt.target.position.lerp(this.fixationTarget, 1)
    vrm.lookAt.update(delta)

    this.timeSinceLastSaccade += delta
  }
}
