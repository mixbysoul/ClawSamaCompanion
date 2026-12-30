# ClawSamaCompanion by SoUL ver 1.0

한국어 · [English](#english) · [中文](#中文) · [日本語](#日本語)

---

## 한국어

### 소개

**ClawSamaCompanion (이하 Companion)**은 데스크톱에 상주하는 3D VRM 아바타 AI 컴패니언입니다. 캐릭터·음성·시선 추적은 이 PC에서 돌고, 생각(두뇌)은 원하는 AI 에이전트에 연결합니다. 백엔드와 UI를 단일 런처로 통합해, 실행 파일 하나만 켜면 전부 뜹니다.

### 기능

- **통합 런처**: `ClawSamaCompanion.exe` 하나가 UI, adapter(18789), notify(18765), GPT-SoVITS(9880), VOICEVOX(50021), mic bridge(18766)를 자식으로 실행. 트레이 아이콘 1개, 종료는 트레이 메뉴 "전체 종료".
- **에이전트 선택 (두뇌)**: 설정(F4) > 에이전트 탭에서 Muse / Gemini / Claude / Grok / 로컬 모델 선택. 다음 대화부터 즉시 적용, 실패 시 이유를 말하고 로컬 모델로 폴백.
- **로컬 모델 리스트**: Ollama, LM Studio, llama.cpp, vLLM, Jan, KoboldCpp, text-generation-webui, OpenAI 호환 API. 엔드포인트 + API 키 입력창, "서버에서 모델 목록 불러오기" 버튼.
- **TTS 선택**: GPT-SoVITS / VOICEVOX / Qwen TTS / Edge TTS / Windows 기본 음성. 실패 시 Edge → Windows 순 폴백.
- **이름 온보딩**: 최초 실행 시 Companion 이름과 사용자 호칭 설정. 추후 변경은 설정 > 페르소나 탭 맨 위 "이름 설정" 메뉴.
- **언어팩**: 한국어 기본, 영어/일본어/중국어 전환. 트레이 메뉴도 언어 설정을 따라감.
- **시선 추적**: 전역 커서를 따라 눈과 머리가 움직임. 강도 50~200% 조절 (머리 최대 10~30°).
- **페르소나**: IDENTITY.md / SOUL.md 편집, 스크린샷 기반 자동생성 (검토 후 직접 저장).
- **idle 한마디**: 5분마다 큐레이션된 한국어 문장 풀(54개, 시간대 반영)을 셔플백 로테이션으로 재생. 한 바퀴 돌기 전 재사용 없음. (2026-12-30: 로컬 모델 자유생성이 같은 주제를 반복하고 중국어가 섞여 교체)

### 설치 순서 / 준비물

> **★★★ 가장 중요: SSH 서버 연결 주의사항 ★★★**
>
> Muse 등 AI 에이전트와 SSH로 연결하면, 그 에이전트가 이 PC에 원격 접속해 명령을 실행할 수 있습니다. 사실상 PC 제어 권한을 맡기는 것이므로 아래를 반드시 지키세요.
> - SSH는 인터넷에 직접 열지 말고 **Tailscale 같은 사설망 안에서만** 허용하세요. 공유기 포트 포워딩으로 SSH 포트(22번 등)를 공개하지 마세요.
> - 비밀번호 로그인보다 **공개키 인증**을 쓰고, 가능하면 비밀번호 로그인은 끄세요. 개인키는 누구에게도 보내지 말고, 모르는 기기·계정의 접속은 승인하지 마세요.
> - 에이전트에게는 최소 권한만 주고, 삭제·설치·외부 전송은 실행 전 본인 확인을 거치게 하세요. 이해하지 못한 명령은 승인하지 마세요.
> - 쓰지 않을 때는 SSH 원격 로그인과 Tailscale을 끄세요. 낯선 로그인·새 예약 작업·새 SSH 키가 보이면 즉시 연결을 끊고 점검하세요.
> - 잘 모르겠다면 SSH를 켜지 말고 로컬 모델이나 다른 연결 방식부터 사용하세요.
>
> **(선택) 네트워크 보안 스킬**: 원하시면 Muse 에이전트에게 설치를 요청할 수 있습니다. 예: *"네트워크 보안 스킬(blue-team-defense, network-security)을 설치하고 SSH/Tailscale 설정을 점검해줘. 설정을 바꾸기 전에는 먼저 물어봐."* `blue-team-defense`는 시스템 강화·이상 변화 모니터링, `network-security`는 트래픽 분석·방화벽 점검용입니다. 자동 설치되지 않으며, 설치·변경은 본인 요청과 확인을 거쳐 진행하세요. 스킬 설치가 안전을 보장하지는 않습니다.

**원클릭 설치 (권장)**: `ClawSamaCompanion-Setup-1.0.0.exe` 실행 → 동의 문구 확인 → 설치 → 바로 실행됩니다. 기본 두뇌는 Muse, 기본 음성은 키 없이 되는 Edge TTS입니다. 최초 실행 시 이름·호칭 온보딩 후 Muse 연결(Tailscale)만 확인하면 끝입니다. Gemini/Claude/Grok/로컬 모델과 GPT-SoVITS·VOICEVOX·Qwen TTS는 고급 설정으로, 필요할 때 아래 순서대로 추가하세요. 화면 관찰·마이크는 기본 꺼짐입니다. 인스톨러는 이 저장소의 [Releases](https://github.com/mixbysoul/ClawSamaCompanion/releases) 페이지에서 다운로드할 수 있습니다.

1. **공통**: Companion 실행 → 최초 온보딩에서 이름·호칭 설정 → 설정(F4)에서 언어 확인.
2. **Muse (기본)**: Tailscale 설치·로그인, Muse 실행 중이면 끝. 별도 키 불필요.
3. **Gemini**: Node.js → `npm i -g @google/gemini-cli` → 터미널에서 `gemini` 실행해 구글 로그인 1회 → 에이전트 탭에서 Gemini 선택.
4. **Claude**: Node.js → `npm i -g @anthropic-ai/claude-code` → `claude` 실행해 `/login` 1회 → Claude 선택.
5. **Grok**: console.x.ai에서 API 키 발급 → 환경변수 `XAI_API_KEY` 등록 → Companion 재시작 → Grok 선택.
6. **로컬 모델**: 원하는 런타임(Ollama 등)에서 모델 로드·서버 실행 → 에이전트 탭 하단 "로컬 모델"에서 런타임 선택, 엔드포인트 확인, 모델 목록 불러오기.
7. **TTS**: 음성 탭에서 엔진 선택. GPT-SoVITS는 런처가 자동 실행. 목소리를 바꾸려면 참조 wav 3~10초와 그 대사(프롬프트 텍스트)를 입력하고 미리듣기.

### 왜 이렇게 해야 하나

- **껍데기와 두뇌 분리**: 캐릭터·음성은 로컬, 생각만 외부 에이전트. 두뇌를 바꿔도 몸은 그대로라 상황에 맞게 골라 쓸 수 있음.
- **CLI 헤드리스 방식**: Gemini/Claude는 계정 로그인만으로 구독·무료 쿼터를 활용 가능. 로그인은 본인이 1회 직접 (계정 보안).
- **Grok만 API**: 쓸 만한 공식 CLI가 없어 xAI API가 유일한 연결 방법.
- **로컬 모델 OpenAI 호환 통일**: 런타임마다 전용 API를 만들면 유지보수가 폭발. 엔드포인트+모델+키 3개로 전부 연결.
- **실패 시 폴백**: 쿼터 소진·로그인 만료·네트워크 문제에도 침묵하지 않고 이유를 말하며 로컬로 답변.
- **키는 환경변수에**: 설정 파일에 넣으면 백업·공유 시 함께 새어 나갈 수 있음.

### 사용법

- 실행: 로그인 시 자동 시작, 또는 `ClawSamaCompanion.exe` 실행.
- 설정: F4 또는 트레이 메뉴 "설정". 탭 구성은 일반/에이전트/음성/모델/페르소나/댄스.
- 대화: 텍스트 입력 또는 음성. 호칭과 이름은 페르소나 탭에서 변경.
- 종료: 트레이 메뉴 "전체 종료" — 자식 프로세스 전부 정리됨.

### 출처 / 라이선스

> **배포자 책임 없음**: 배포자(SoUL)는 어떠한 책임도 지지 않습니다. 본 소프트웨어는 "있는 그대로" 제공되며 어떠한 보증도 없습니다. 데이터 손실, 보안 사고(SSH 연결 포함), 계정·비용, 생성물 사용 등 설치·사용으로 발생하는 모든 결과는 사용자 본인의 책임입니다. 설치 시 동의 화면에서 "동의합니다"를 선택해야만 설치가 진행되며, 이는 위 책임 조항에 동의한다는 뜻입니다. 전문은 설치 프로그램의 동의 문구(EULA)를 확인하세요.

Companion은 아래 오픈소스 프로젝트를 기반으로 개발했습니다.

- [claw-sama](https://github.com/luckybugqqq/claw-sama) by luckybugqqq — MIT License, Copyright (c) 2026 luckybugqqq
- [OpenClaw](https://github.com/OpenClaw/OpenClaw) — MIT License, Copyright (c) 2026 OpenClaw Foundation

원본 저작권 고지와 라이선스 전문은 동봉된 LICENSE 파일에 그대로 유지합니다. 내장 VRM 모델·애니메이션·BGM 에셋은 코드 라이선스와 별도 조건일 수 있습니다.

**SoUL 추가/변경 사항**: 단일 런처 통합(트레이 1개), 한국어 기본 언어팩과 트레이 언어 연동, 에이전트 선택, 로컬 모델 연동, TTS 선택과 GPT-SoVITS 변형 안내, 이름 온보딩/페르소나 메뉴, 시선 추적 개선, 설정 창 확대, idle 한마디 문장 풀 로테이션(2026-12-30).

위 추가/변경분에 대한 저작권은 아래 저작자에게 있으며, MIT License로 배포합니다.

- Copyright (c) 2026 SoUL (soulnation@gmail.com)
- Instagram: [@mixbysoul](https://www.instagram.com/mixbysoul/)
- YouTube: [SoulSweetHoney](https://www.youtube.com/@soulsweethoney) / [mixbysoul](https://www.youtube.com/mixbysoul)
- Spotify: [SoulSweetHoney](https://open.spotify.com/artist/7AaGhtbakxo6OVJOvwQ1oY) / [mixbysoul](https://open.spotify.com/artist/37Ijsuntk0BXRewNx9id3K)
- Threads: [@mixbysoul](https://www.threads.com/@mixbysoul)

---

## English

### Introduction

**ClawSamaCompanion (hereinafter "Companion")** is a 3D VRM avatar AI companion that lives on your desktop. The character, voice, and gaze tracking run on this PC, while the thinking (the brain) connects to whichever AI agent you choose. Backend and UI are merged into a single launcher — run one executable and everything starts.

### Features

- **Unified launcher**: `ClawSamaCompanion.exe` starts the UI, adapter (18789), notify (18765), GPT-SoVITS (9880), VOICEVOX (50021), and mic bridge (18766) as child processes. One tray icon; quit via tray menu "Exit All".
- **Agent selection (brain)**: Settings (F4) > Agent tab — Muse / Gemini / Claude / Grok / local model. Applies from the next message; on failure it explains why and falls back to the local model.
- **Local model list**: Ollama, LM Studio, llama.cpp, vLLM, Jan, KoboldCpp, text-generation-webui, OpenAI-compatible APIs. Endpoint + API key fields and a "Load model list from server" button.
- **TTS selection**: GPT-SoVITS / VOICEVOX / Qwen TTS / Edge TTS / Windows default voice. Falls back Edge → Windows on failure.
- **Name onboarding**: On first run, set the Companion's name and what it calls you. Change later in Settings > Persona tab, "Name Settings" at the top.
- **Language pack**: Korean by default, switchable to English/Japanese/Chinese. The tray menu follows the language setting.
- **Gaze tracking**: Eyes and head follow the global cursor. Strength 50–200% (head max 10–30°).
- **Persona**: Edit IDENTITY.md / SOUL.md, screenshot-based auto-generation (review, then save yourself).

### Installation / Requirements

> **★★★ MOST IMPORTANT: SSH SERVER CONNECTION WARNING ★★★**
>
> Connecting to an AI agent such as Muse over SSH lets that agent remotely access this PC and run commands. That is effectively handing it control of your PC, so follow these rules:
> - Never expose SSH directly to the internet. Allow it **only inside a private network such as Tailscale**, and do not publish the SSH port (e.g. port 22) through router port forwarding.
> - Use **public-key authentication** instead of password login, and disable password login if possible. Never send your private key to anyone, and never approve unknown devices or accounts.
> - Give the agent only minimum permissions, and require your confirmation before deleting, installing, or sending data externally. Do not approve commands you do not understand.
> - Turn off SSH remote login and Tailscale when not in use. If you see unfamiliar logins, new scheduled tasks, or new SSH keys, disconnect immediately and investigate.
> - If you are unsure, do not enable SSH; start with a local model or another connection method.
>
> **(Optional) Network security skills**: If you wish, ask your Muse agent to install them. For example: *"Install the network security skills (blue-team-defense, network-security) and check my SSH/Tailscale setup. Ask me before changing any settings."* `blue-team-defense` covers system hardening and change monitoring; `network-security` covers traffic analysis and firewall review. They are not installed automatically, and installation or changes should proceed only at your request and with your confirmation. Installing a skill does not guarantee safety.

**One-click install (recommended)**: run `ClawSamaCompanion-Setup-1.0.0.exe` → review the agreement → install → it launches immediately. Default brain is Muse; default voice is keyless Edge TTS. On first launch, set names in onboarding and confirm the Muse connection (Tailscale). Gemini/Claude/Grok/local models and GPT-SoVITS/VOICEVOX/Qwen TTS are advanced options to add later as below. Screen observation and microphone are off by default. Download the installer from this repository's [Releases](https://github.com/mixbysoul/ClawSamaCompanion/releases) page.

1. **Common**: Run Companion → set names in the first-run onboarding → check language in Settings (F4).
2. **Muse (default)**: Install and sign in to Tailscale, keep Muse running. No key needed.
3. **Gemini**: Node.js → `npm i -g @google/gemini-cli` → run `gemini` once to sign in with Google → select Gemini in the Agent tab.
4. **Claude**: Node.js → `npm i -g @anthropic-ai/claude-code` → run `claude` and `/login` once → select Claude.
5. **Grok**: Issue an API key at console.x.ai → set environment variable `XAI_API_KEY` → restart Companion → select Grok.
6. **Local model**: Load a model and start the server in your runtime (e.g. Ollama) → in "Local Model" at the bottom of the Agent tab, pick the runtime, check the endpoint, load the model list.
7. **TTS**: Pick an engine in the Voice tab. GPT-SoVITS starts automatically with the launcher. To change the voice, enter a 3–10s reference wav and its exact transcript (prompt text), then preview.

### Why It Works This Way

- **Shell/brain separation**: Character and voice stay local; only thinking goes to an external agent. Swap brains without changing the body.
- **Headless CLI**: Gemini/Claude work with just an account sign-in, using your subscription/free quota. Sign-in is done once, by you (account security).
- **Grok via API only**: No usable official CLI, so the xAI API is the only route.
- **OpenAI-compatible local models**: Per-runtime APIs would explode maintenance. Endpoint + model + key connects everything.
- **Fallback on failure**: Quota exhaustion, expired login, or network issues never leave it silent — it explains and answers locally.
- **Keys in environment variables**: Keys in config files leak through backups and sharing.

### Usage

- Run: auto-starts on login, or run `ClawSamaCompanion.exe`.
- Settings: F4 or tray menu "Settings". Tabs: General / Agent / Voice / Model / Persona / Dance.
- Chat: text input or voice. Change names in the Persona tab.
- Quit: tray menu "Exit All" — all child processes are cleaned up.

### Credits / License

> **No liability of the distributor**: The distributor (SoUL) bears no liability whatsoever. This software is provided "as is" without any warranty. All consequences of installation and use — including data loss, security incidents (including SSH connections), account/cost issues, and use of generated output — are solely your responsibility. Installation proceeds only if you select "I agree" on the agreement screen, which means you agree to this liability clause. See the installer agreement (EULA) for the full text.

Companion is built on the following open-source projects.

- [claw-sama](https://github.com/luckybugqqq/claw-sama) by luckybugqqq — MIT License, Copyright (c) 2026 luckybugqqq
- [OpenClaw](https://github.com/OpenClaw/OpenClaw) — MIT License, Copyright (c) 2026 OpenClaw Foundation

Original copyright notices and license texts are kept intact in the bundled LICENSE file. Bundled VRM models, animations, and BGM assets may carry separate terms from the code license.

**Added/changed by SoUL**: single-launcher integration (one tray), Korean-default language pack with tray language sync, agent selection, local model integration, TTS selection with GPT-SoVITS voice-change guide, name onboarding/persona menu, improved gaze tracking, wider settings window.

Copyright in the additions/changes above belongs to the author below and is distributed under the MIT License.

- Copyright (c) 2026 SoUL (soulnation@gmail.com)
- Instagram: [@mixbysoul](https://www.instagram.com/mixbysoul/)
- YouTube: [SoulSweetHoney](https://www.youtube.com/@soulsweethoney) / [mixbysoul](https://www.youtube.com/mixbysoul)
- Spotify: [SoulSweetHoney](https://open.spotify.com/artist/7AaGhtbakxo6OVJOvwQ1oY) / [mixbysoul](https://open.spotify.com/artist/37Ijsuntk0BXRewNx9id3K)
- Threads: [@mixbysoul](https://www.threads.com/@mixbysoul)

---

## 中文

### 介绍

**ClawSamaCompanion（以下简称 Companion）** 是一个常驻桌面的 3D VRM 形象 AI 伙伴。角色、语音、视线跟踪在本机运行，思考（大脑）则连接到你选择的 AI 智能体。后端与 UI 已合并为单一启动器——运行一个可执行文件即可全部启动。

### 功能

- **统一启动器**：`ClawSamaCompanion.exe` 以子进程方式启动 UI、adapter（18789）、notify（18765）、GPT-SoVITS（9880）、VOICEVOX（50021）、mic bridge（18766）。托盘图标只有一个，通过托盘菜单「全部退出」结束。
- **智能体选择（大脑）**：设置（F4）> 智能体标签页——Muse / Gemini / Claude / Grok / 本地模型。下一条对话起立即生效；失败时会说明原因并回退到本地模型。
- **本地模型列表**：Ollama、LM Studio、llama.cpp、vLLM、Jan、KoboldCpp、text-generation-webui、OpenAI 兼容 API。提供端点 + API 密钥输入框和「从服务器加载模型列表」按钮。
- **TTS 选择**：GPT-SoVITS / VOICEVOX / Qwen TTS / Edge TTS / Windows 默认语音。失败时按 Edge → Windows 顺序回退。
- **名称引导**：首次运行时设置 Companion 的名字和对你的称呼。之后在设置 > 人设标签页顶部的「名称设置」中修改。
- **语言包**：默认韩语，可切换英语/日语/中文。托盘菜单随语言设置变化。
- **视线跟踪**：眼睛和头部跟随全局光标。强度 50~200%（头部最大 10~30°）。
- **人设**：编辑 IDENTITY.md / SOUL.md，基于截图自动生成（确认后再自行保存）。

### 安装顺序 / 准备事项

> **★★★ 最重要：SSH 服务器连接注意事项 ★★★**
>
> 通过 SSH 连接 Muse 等 AI 智能体，意味着该智能体可以远程访问这台电脑并执行命令，实际上等于把电脑控制权交给它。请务必遵守以下规则：
> - 不要把 SSH 直接暴露到互联网，只允许在 **Tailscale 等私有网络内**访问，不要通过路由器端口转发公开 SSH 端口（如 22 端口）。
> - 使用**公钥认证**代替密码登录，尽可能关闭密码登录。私钥不要发给任何人，不要批准未知设备或账号的连接。
> - 只给智能体最小权限，删除、安装、向外发送数据前必须先经本人确认。不要批准自己不理解的命令。
> - 不用时关闭 SSH 远程登录和 Tailscale。如发现陌生登录、新计划任务或新 SSH 密钥，立即断开连接并检查。
> - 如果不确定，就不要开启 SSH，先使用本地模型或其他连接方式。
>
> **（可选）网络安全技能**：如有需要，可以请 Muse 智能体安装。例如：*“安装网络安全技能（blue-team-defense、network-security），并检查我的 SSH/Tailscale 设置。修改设置前先问我。”* `blue-team-defense` 用于系统加固与异常变化监控，`network-security` 用于流量分析与防火墙检查。它们不会自动安装，安装与修改都应在本人请求和确认后进行。安装技能并不保证安全。

**一键安装（推荐）**：运行 `ClawSamaCompanion-Setup-1.0.0.exe` → 确认同意条款 → 安装 → 立即启动。默认大脑为 Muse，默认语音为免密钥 Edge TTS。首次启动在引导中设定名字与称呼，确认 Muse 连接（Tailscale）即可。Gemini/Claude/Grok/本地模型与 GPT-SoVITS·VOICEVOX·Qwen TTS 为高级设置，按下面顺序按需添加。屏幕观察与麦克风默认关闭。 安装程序可从本仓库的 [Releases](https://github.com/mixbysoul/ClawSamaCompanion/releases) 页面下载。

1. **通用**：运行 Companion → 在首次引导中设置名称 → 在设置（F4）确认语言。
2. **Muse（默认）**：安装并登录 Tailscale，保持 Muse 运行即可，无需密钥。
3. **Gemini**：Node.js → `npm i -g @google/gemini-cli` → 运行一次 `gemini` 登录 Google 账号 → 在智能体标签页选择 Gemini。
4. **Claude**：Node.js → `npm i -g @anthropic-ai/claude-code` → 运行 `claude` 并 `/login` 一次 → 选择 Claude。
5. **Grok**：在 console.x.ai 申请 API 密钥 → 设置环境变量 `XAI_API_KEY` → 重启 Companion → 选择 Grok。
6. **本地模型**：在所用运行时（如 Ollama）加载模型并启动服务器 → 在智能体标签页底部的「本地模型」选择运行时、确认端点、加载模型列表。
7. **TTS**：在语音标签页选择引擎。GPT-SoVITS 随启动器自动运行。更换声音时，填入 3~10 秒参考 wav 及其准确台词（提示文本），然后试听。

### 为什么这样设计

- **外壳与大脑分离**：角色和语音留在本机，只有思考交给外部智能体。换大脑不换身体，可按场景选择。
- **CLI 无头方式**：Gemini/Claude 只需账号登录即可使用订阅/免费额度。登录由本人亲自完成一次（账号安全）。
- **Grok 只能用 API**：没有可用的官方 CLI，xAI API 是唯一连接方式。
- **本地模型统一 OpenAI 兼容**：为每个运行时单独做 API 会让维护成本爆炸。端点+模型+密钥即可全部连接。
- **失败时回退**：额度耗尽、登录过期、网络问题时也不会沉默，会说明原因并用本地模型回答。
- **密钥放环境变量**：写进配置文件会在备份/分享时一并泄露。

### 使用方法

- 运行：登录时自动启动，或运行 `ClawSamaCompanion.exe`。
- 设置：F4 或托盘菜单「设置」。标签页：通用/智能体/语音/形象/人设/舞蹈。
- 对话：文字输入或语音。名称在人设标签页修改。
- 退出：托盘菜单「全部退出」——子进程全部清理。

### 来源 / 许可

> **发布者不承担任何责任**：发布者（SoUL）不承担任何责任。本软件按"现状"提供，不提供任何保证。因安装和使用产生的一切后果——包括数据丢失、安全事故（包括 SSH 连接）、账户/费用问题以及生成内容的使用——均由用户本人承担全部责任。只有在安装同意画面选择"同意"才能继续安装，选择即表示同意本责任条款。全文请查看安装程序的同意文书（EULA）。

Companion 基于以下开源项目开发。

- [claw-sama](https://github.com/luckybugqqq/claw-sama) by luckybugqqq — MIT License, Copyright (c) 2026 luckybugqqq
- [OpenClaw](https://github.com/OpenClaw/OpenClaw) — MIT License, Copyright (c) 2026 OpenClaw Foundation

原始版权声明与许可全文保留在随附的 LICENSE 文件中。内置 VRM 模型、动画、BGM 素材可能适用与代码许可不同的条款。

**SoUL 新增/修改**：单一启动器整合（托盘一个）、韩语默认语言包与托盘语言联动、智能体选择、本地模型接入、TTS 选择与 GPT-SoVITS 变声指南、名称引导/人设菜单、视线跟踪改进、设置窗口加宽。

上述新增/修改部分的著作权归以下作者所有，并以 MIT License 发布。

- Copyright (c) 2026 SoUL (soulnation@gmail.com)
- Instagram：[@mixbysoul](https://www.instagram.com/mixbysoul/)
- YouTube：[SoulSweetHoney](https://www.youtube.com/@soulsweethoney) / [mixbysoul](https://www.youtube.com/mixbysoul)
- Spotify：[SoulSweetHoney](https://open.spotify.com/artist/7AaGhtbakxo6OVJOvwQ1oY) / [mixbysoul](https://open.spotify.com/artist/37Ijsuntk0BXRewNx9id3K)
- Threads：[@mixbysoul](https://www.threads.com/@mixbysoul)

---

## 日本語

### 紹介

**ClawSamaCompanion（以下 Companion）** は、デスクトップに常駐する3D VRMアバターのAIコンパニオンです。キャラクター・音声・視線追跡はこのPCで動作し、思考（頭脳）は選択したAIエージェントに接続します。バックエンドとUIを単一ランチャーに統合し、実行ファイル1つで全て起動します。

### 機能

- **統合ランチャー**：`ClawSamaCompanion.exe` が UI、adapter（18789）、notify（18765）、GPT-SoVITS（9880）、VOICEVOX（50021）、mic bridge（18766）を子プロセスとして起動。トレイアイコンは1つ、終了はトレイメニュー「すべて終了」。
- **エージェント選択（頭脳）**：設定（F4）> エージェントタブで Muse / Gemini / Claude / Grok / ローカルモデルを選択。次の会話から即時適用、失敗時は理由を伝えてローカルモデルにフォールバック。
- **ローカルモデル一覧**：Ollama、LM Studio、llama.cpp、vLLM、Jan、KoboldCpp、text-generation-webui、OpenAI互換API。エンドポイント＋APIキー入力欄と「サーバーからモデル一覧を取得」ボタン。
- **TTS選択**：GPT-SoVITS / VOICEVOX / Qwen TTS / Edge TTS / Windows標準音声。失敗時は Edge → Windows の順にフォールバック。
- **名前オンボーディング**：初回起動時に Companion の名前とユーザーへの呼び方を設定。変更は設定 > ペルソナタブ最上部の「名前設定」メニューから。
- **言語パック**：韓国語がデフォルト、英語/日本語/中国語に切替可能。トレイメニューも言語設定に連動。
- **視線追跡**：グローバルカーソルに目と頭が追従。強さ50〜200%（頭部最大10〜30°）。
- **ペルソナ**：IDENTITY.md / SOUL.md の編集、スクリーンショットからの自動生成（確認後に自分で保存）。

### インストール手順 / 準備物

> **★★★ 最重要：SSHサーバー接続の注意事項 ★★★**
>
> Muse などのAIエージェントとSSHで接続すると、そのエージェントがこのPCにリモート接続してコマンドを実行できるようになります。実質的にPCの制御権を渡すことになるため、以下を必ず守ってください。
> - SSHをインターネットに直接公開せず、**Tailscaleなどのプライベートネットワーク内でのみ**許可してください。ルーターのポートフォワーディングでSSHポート（22番など）を公開しないでください。
> - パスワードログインではなく**公開鍵認証**を使い、可能ならパスワードログインを無効化してください。秘密鍵を誰にも送らず、知らない端末・アカウントの接続を承認しないでください。
> - エージェントには最小限の権限だけを与え、削除・インストール・外部送信は実行前に本人の確認を必須にしてください。理解できないコマンドを承認しないでください。
> - 使わないときはSSHリモートログインとTailscaleを切ってください。見覚えのないログイン・新しいスケジュールタスク・新しいSSH鍵が見えたら、すぐに切断して点検してください。
> - よく分からない場合はSSHを有効化せず、ローカルモデルや別の接続方法から始めてください。
>
> **（任意）ネットワークセキュリティスキル**：希望する場合は、Museエージェントにインストールを依頼できます。例：*「ネットワークセキュリティスキル（blue-team-defense、network-security）をインストールして、SSH/Tailscale設定を点検して。設定を変更する前に必ず聞いて。」* `blue-team-defense` はシステム強化・異常変化の監視、`network-security` はトラフィック分析・ファイアウォール点検用です。自動ではインストールされず、インストールや変更は本人の依頼と確認を経て進めてください。スキルのインストールが安全を保証するわけではありません。

**ワンクリックインストール（推奨）**：`ClawSamaCompanion-Setup-1.0.0.exe` を実行 → 同意文を確認 → インストール → すぐ起動します。既定の頭脳は Muse、既定の音声はキー不要の Edge TTS です。初回起動時に名前・呼び方のオンボーディング後、Muse 接続（Tailscale）を確認すれば完了です。Gemini/Claude/Grok/ローカルモデルと GPT-SoVITS・VOICEVOX・Qwen TTS は高度な設定として、必要なときに以下を追加してください。画面観察・マイクは既定でオフです。 インストーラーはこのリポジトリの [Releases](https://github.com/mixbysoul/ClawSamaCompanion/releases) ページからダウンロードできます。

1. **共通**：Companion を起動 → 初回オンボーディングで名前を設定 → 設定（F4）で言語を確認。
2. **Muse（デフォルト）**：Tailscale をインストール・ログインし、Muse を起動しておくだけ。キー不要。
3. **Gemini**：Node.js → `npm i -g @google/gemini-cli` → `gemini` を1回実行してGoogleログイン → エージェントタブで Gemini を選択。
4. **Claude**：Node.js → `npm i -g @anthropic-ai/claude-code` → `claude` で `/login` を1回 → Claude を選択。
5. **Grok**：console.x.ai でAPIキーを発行 → 環境変数 `XAI_API_KEY` を設定 → Companion 再起動 → Grok を選択。
6. **ローカルモデル**：使うランタイム（Ollamaなど）でモデルをロードしサーバー起動 → エージェントタブ下部の「ローカルモデル」でランタイム選択、エンドポイント確認、モデル一覧取得。
7. **TTS**：音声タブでエンジン選択。GPT-SoVITS はランチャーが自動起動。声を変える場合は参照wav 3〜10秒とその正確な台詞（プロンプトテキスト）を入力して試聴。

### なぜこの方式なのか

- **殻と頭脳の分離**：キャラクターと音声はローカル、思考だけ外部エージェント。頭脳を替えても体はそのまま、状況に合わせて選べる。
- **CLIヘッドレス方式**：Gemini/Claude はアカウントログインだけでサブスク・無料クォータを活用可能。ログインは本人が1回直接（アカウントセキュリティ）。
- **GrokだけAPI**：使える公式CLIがなく、xAI APIが唯一の接続方法。
- **ローカルモデルはOpenAI互換に統一**：ランタイムごとに専用APIを作ると保守が破綻。エンドポイント＋モデル＋キーの3つで全て接続。
- **失敗時フォールバック**：クォータ枯渇・ログイン期限切れ・ネットワーク問題でも沈黙せず、理由を伝えてローカルで回答。
- **キーは環境変数に**：設定ファイルに入れるとバックアップ・共有時に一緒に漏れる。

### 使い方

- 起動：ログイン時に自動開始、または `ClawSamaCompanion.exe` を実行。
- 設定：F4 またはトレイメニュー「設定」。タブは一般/エージェント/音声/モデル/ペルソナ/ダンス。
- 会話：テキスト入力または音声。名前はペルソナタブで変更。
- 終了：トレイメニュー「すべて終了」— 子プロセスが全て整理される。

### 出典 / ライセンス

> **配布者は一切の責任を負いません**：配布者（SoUL）は一切の責任を負いません。本ソフトウェアは「現状のまま」提供され、いかなる保証もありません。データ損失、セキュリティ事故（SSH 接続を含む）、アカウント・費用の問題、生成物の使用など、インストール・使用により生じるすべての結果はユーザー本人の責任です。インストールは同意画面で「同意します」を選択した場合のみ進行し、選択は本責任条項への同意を意味します。全文はインストーラーの同意文（EULA）をご確認ください。

Companion は以下のオープンソースプロジェクトを基に開発しました。

- [claw-sama](https://github.com/luckybugqqq/claw-sama) by luckybugqqq — MIT License, Copyright (c) 2026 luckybugqqq
- [OpenClaw](https://github.com/OpenClaw/OpenClaw) — MIT License, Copyright (c) 2026 OpenClaw Foundation

元の著作権表示とライセンス全文は同梱の LICENSE ファイルにそのまま保持します。同梱のVRMモデル・アニメーション・BGM素材はコードのライセンスと別条件の場合があります。

**SoUL による追加/変更**：単一ランチャー統合（トレイ1つ）、韓国語デフォルト言語パックとトレイ言語連動、エージェント選択、ローカルモデル連携、TTS選択とGPT-SoVITS声変更ガイド、名前オンボーディング/ペルソナメニュー、視線追跡の改善、設定ウィンドウの拡大。

上記の追加/変更部分の著作権は以下の作者に帰属し、MIT License で配布します。

- Copyright (c) 2026 SoUL (soulnation@gmail.com)
- Instagram：[@mixbysoul](https://www.instagram.com/mixbysoul/)
- YouTube：[SoulSweetHoney](https://www.youtube.com/@soulsweethoney) / [mixbysoul](https://www.youtube.com/mixbysoul)
- Spotify：[SoulSweetHoney](https://open.spotify.com/artist/7AaGhtbakxo6OVJOvwQ1oY) / [mixbysoul](https://open.spotify.com/artist/37Ijsuntk0BXRewNx9id3K)
- Threads：[@mixbysoul](https://www.threads.com/@mixbysoul)
