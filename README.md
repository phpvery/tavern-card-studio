# 酒馆角色卡工坊 · Tavern Card Studio v1.1.3

[![CI](https://github.com/phpvery/tavern-card-studio/actions/workflows/ci.yml/badge.svg)](https://github.com/phpvery/tavern-card-studio/actions/workflows/ci.yml)
[![License: MIT](https://img.shields.io/badge/License-MIT-d9a05b.svg)](LICENSE)

在浏览器界面里制作、修改、校验、导入导出 SillyTavern / TavernAI 角色卡，并接入任意 OpenAI 兼容接口用 AI 生成整张卡或单个字段。

纯本地运行：Python 标准库 HTTP 服务 + 原生 HTML/CSS/JS 前端，唯一第三方依赖是 Pillow（用于 PNG 渲染与元数据）。

![编辑器界面](docs/screenshots/editor.png)

## 目录

- [界面与栏目目录](#界面与栏目目录)
- [功能一览](#功能一览)
- [快速开始](#快速开始)
- [AI 接入指南](#ai-接入指南)
- [角色卡格式与导入导出](#角色卡格式与导入导出)
- [数据与隐私](#数据与隐私)
- [项目结构](#项目结构)
- [API 一览](#api-一览)
- [测试](#测试)
- [常见问题](#常见问题)
- [参与贡献与许可](#参与贡献与许可)

## 界面与栏目目录

左侧侧栏以「栏目目录」组织为两组、六个编号栏目，完成状态由每个栏目右侧的状态点标记：

| 分组 | 编号 | 栏目 | 编辑内容 |
| --- | --- | --- | --- |
| 角色设定 | 01 | 基础档案 | 角色名称、封面、标签、作者与版本等身份信息 |
| 角色设定 | 02 | 人格设定 | 角色描述、性格、场景与对话风格 |
| 角色设定 | 03 | 对话脚本 | 开场白、备用开场白、示例对话 |
| 角色设定 | 04 | 指令与扩展 | 系统提示、深度注入、作者注释与扩展字段 |
| 角色设定 | 05 | 世界书 | 设定词条、触发关键词、注入位置与顺序 |
| AI 创作 | 06 | AI 接入 | 服务商预设、API Key、模型、生成参数与创作尺度 |

右侧实时预览与左侧编辑区联动；窄屏下侧栏收为抽屉，由左上角菜单按钮打开。

## 功能一览

- **六大编辑区**：基础档案、人格设定、对话脚本、指令与扩展、世界书、AI 接入。
- **实时预览**：角色卡外观、开场白、标签、Token / 字数统计、完成度与校验提示随输入同步更新。
- **格式兼容**：导入 V1 / V2 / V3 JSON 与带 `chara` / `ccv3` 元数据的 PNG；导出 Character Card V2 / V3 PNG 与 V2 JSON。
- **AI 创作台**：输入一句灵感，选择风格、体量与补充要求，流式生成整张角色卡 JSON，预览摘要后选择「填补空白字段」或「覆盖当前角色卡」。
- **逐字段 AI**：名称、描述、性格、场景、开场白、对话示例、系统提示、作者注释、世界书条目等均可单独生成 / 润色 / 扩写 / 精简；标签与世界书有专用输出解析。
- **多服务商预设**：OpenCode Go、DeepSeek、OpenAI、通义千问、智谱 GLM、Moonshot Kimi、硅基流动、OpenRouter、Ollama、LM Studio、自定义 OpenAI 兼容接口。OpenCode Go 预设内置 28 个模型，自动附带客户端会话标识并跳过不支持 temperature 的模型参数。
- **创作尺度 · 破甲**：提供标准 / 深度两档破甲模式与自定义补充规则，追加到逐字段与整卡生成的系统提示词，输出格式（纯文本 / JSON）保持不变；所有虚拟角色均设定为 18 岁以上成年人。
- **本地作品库**：保存、载入、删除作品；草稿与 AI 配置自动保存在浏览器 localStorage。
- **封面与导出**：上传 PNG / JPG / WebP 封面；未上传时自动绘制 3:4 渐变封面并内嵌进 PNG 角色卡；导出文件同时保存到 `data/exports/`。
- **模板库**：内置多张示例角色卡模板，一键载入后再修改。
- **响应式布局**：桌面三栏（导航 / 编辑 / 预览），窄屏自动切换为抽屉导航与单列编辑。

| AI 整卡生成 | AI 接入设置 |
| --- | --- |
| ![AI 整卡生成](docs/screenshots/ai-whole-card.png) | ![AI 接入设置](docs/screenshots/ai-settings.png) |

| 导出角色卡 | 移动端 |
| --- | --- |
| ![导出角色卡](docs/screenshots/export.png) | ![移动端](docs/screenshots/mobile.png) |

![创作尺度 · 破甲](docs/screenshots/ai-jailbreak.png)

## 快速开始

### 方式一：免安装版（Windows）

1. 从 [Releases](https://github.com/phpvery/tavern-card-studio/releases) 下载 `TavernCardStudio-v1.1.3-win64.zip`，解压后双击 `TavernCardStudio.exe`。也可以直接使用本地打包产物 `release/TavernCardStudio/TavernCardStudio.exe`。程序采用目录版（onedir）打包，运行不需要解包到系统临时目录，也不再依赖临时目录写权限。
2. 也可以双击同目录的 `启动酒馆角色卡工坊.bat`（行为相同，支持透传参数，如 `启动酒馆角色卡工坊.bat --port 9000`）。
3. 必须保持 `TavernCardStudio.exe` 与同目录的 `static`、`PIL`、`python38.dll` 等依赖文件和文件夹在一起，不能只单独复制 exe。
4. 程序在本机启动服务（默认 `http://127.0.0.1:8765`，端口被占用时自动顺延），并自动打开 Edge / Chrome 应用窗口；没有这些浏览器时回退到默认浏览器。
5. 保持命令行窗口开启；关闭该窗口即停止程序。

数据目录与 exe 位于同一层：`data/library/` 存作品，`data/exports/` 存导出文件。整个 `TavernCardStudio` 文件夹可直接复制迁移。

> 若把整个文件夹放在带「低完整性级别（Low Mandatory Label，例如部分受管工作目录 C:\wow）」的位置，Windows 会让 exe 及其启动的 Edge 也以低完整性运行，Edge 沙箱渲染进程会无法创建，表现为黑屏/空白/标题为 `127.0.0.1_/`。v1.1.2 起程序会自动检测低完整性并为 Edge 追加 `--no-sandbox`；同时 `build_exe.bat` 会把发布目录设为 Medium 标签。已手动复制的旧目录可执行：
> `icacls "release\TavernCardStudio" /setintegritylevel "(OI)(CI)Medium" /T /C` 后重新双击。

### 方式二：源码运行

要求 Python 3.8 及以上。

```powershell
cd tavern-card-studio
python -m pip install -r requirements.txt
python server.py --open
```

也可以直接双击 `start.bat`（自动检测解释器、缺少 Pillow 时自动安装）。

`server.py` 常用参数：

| 参数 | 说明 |
| --- | --- |
| `--port 8765` | 指定端口，被占用时在后续 25 个端口内自动寻找空闲端口 |
| `--host 127.0.0.1` | 监听地址，默认仅本机可访问 |
| `--open` | 启动后自动打开应用窗口 |
| `--no-open` | 不自动打开窗口 |

### 重新打包 exe

```powershell
python -m pip install pyinstaller
build_exe.bat
```

产物输出到 `release/TavernCardStudio/TavernCardStudio.exe` 及其同目录的依赖文件与文件夹（`static`、`PIL`、`python38.dll` 等）。打包脚本会一并复制 `packaging/使用说明.txt` 与启动脚本，并递归写入 Medium 完整性标签（`icacls /setintegritylevel "(OI)(CI)Medium"`）；复制迁移后的目录若落在 Low 标签目录，程序内置的 `--no-sandbox` 回退仍可正常显示窗口。

仓库不提交 `release/`、`build/`、`dist/` 等生成目录，二进制成品仅随 GitHub Releases 发布。

## AI 接入指南

打开左侧「AI 接入」：

1. 选择服务商预设，Base URL 与常用模型列表会自动填入，可手动修改。
2. 填写 API Key（Ollama / LM Studio 可留空），设置 Temperature 与最大输出 Token。
3. 点击「测试连接」，再按需点击「获取模型」读取 `/models` 列表；失败时仍可手动输入模型名。
4. 点击「保存设置」。配置保存在浏览器 localStorage，API Key 不会写入项目文件。
5. 在「创作尺度 · 破甲」选择标准 / 深度模式，可附加最多 2000 字的自定义补充规则。设置会随逐字段生成和整卡生成一起发送，弹窗操作栏会显示当前破甲徽标。
6. OpenCode Go 需要先在 opencode.ai 控制台开通 Go 订阅并创建 API Key。程序会自动携带 `x-opencode-session` 会话标识与客户端 User-Agent；对 `kimi-k3`、`claude-haiku-5-5`、`minimax-m4`、`longcat-2.5` 等不接受 temperature 的模型自动省略该参数。上游返回 401/403 时界面会提示检查 Key 与订阅权限。

| 服务商 | Base URL | 默认模型 |
| --- | --- | --- |
| DeepSeek | `https://api.deepseek.com/v1` | `deepseek-chat` |
| OpenAI | `https://api.openai.com/v1` | `gpt-4o-mini` |
| 通义千问（DashScope 兼容模式） | `https://dashscope.aliyuncs.com/compatible-mode/v1` | `qwen-plus` |
| 智谱 GLM | `https://open.bigmodel.cn/api/paas/v4` | `glm-4-flash` |
| Moonshot Kimi | `https://api.moonshot.cn/v1` | `moonshot-v1-8k` |
| 硅基流动 | `https://api.siliconflow.cn/v1` | `deepseek-ai/DeepSeek-V3` |
| OpenRouter | `https://openrouter.ai/api/v1` | `deepseek/deepseek-chat` |
| OpenCode Go | `https://opencode.ai/inference/go/openai/v1` | `deepseek-v4.1-flash`（内置 28 个可选模型） |
| Ollama 本地 | `http://127.0.0.1:11434/v1` | `qwen2.5:7b` |
| LM Studio 本地 | `http://127.0.0.1:1234/v1` | `local-model` |
| 自定义 | 任意 OpenAI 兼容 `/v1` 地址 | 手动填写 |

工作方式：

- 前端通过本机后端 `POST /api/ai/chat` 以 SSE 流式接收回复；后端再转发到所填写的 `{baseUrl}/chat/completions`，兼容 OpenAI 风格流式与非流式响应。
- **逐字段生成**：读取当前卡片作为上下文，结合处理方式（重新生成 / 润色 / 扩写 / 精简）、创作要求、风格与篇幅构造提示词。名称返回纯文本；标签返回 JSON 数组；世界书返回 JSON 对象；其余文本字段支持替换当前内容或追加到末尾。
- **整卡生成**：要求模型输出结构化 JSON（角色描述、性格、场景、开场白、示例对话、系统提示、作者注释、标签、备用开场白、世界书条目等）；解析后展示摘要与原始输出，再选择「仅填补当前空白字段」或「覆盖当前角色卡」。整卡模式会自动将最大输出 Token 至少提升到 4096。
- 模型输出中的 Markdown 代码围栏会被剥离后解析；解析失败时保留原始输出并允许重试，不会误覆盖当前卡片。
- **破甲注入**：标准 / 深度模式作为系统提示词的最后一段追加，自定义规则再追加在其后；整卡模式会把「禁止露骨内容」替换为成人向开放尺度，同时保留 JSON-only 输出约束。关闭破甲时提示词不包含任何破甲内容。

## 角色卡格式与导入导出

| 场景 | 行为 |
| --- | --- |
| 导入 V1 JSON | 根对象直接是字段；按 V1 读取并规范化为内部结构 |
| 导入 V2 JSON | 识别 `spec: chara_card_v2` + `data` |
| 导入 V3 JSON | 识别 `spec: chara_card_v3` + `data`，保留 `nickname`、`group_only_greetings`、`creator_notes_multilingual`、`source`、`assets`、时间戳等 V3 字段 |
| 导入 PNG | 读取 `ccv3` 或 `chara` tEXt 块，Base64 解码后解析；PNG 中没有角色卡元数据时给出明确错误 |
| 导出 V2 PNG | 写入 `chara` 元数据块；同时支持作为普通 3:4 封面图使用 |
| 导出 V3 PNG | 同时写入 `ccv3`（完整 V3）与 `chara`（V2 兼容）两个元数据块 |
| 导出 JSON | 输出 Character Card V2 结构（`spec`、`spec_version`、`data`） |
| 扩展字段 | 保留未知扩展键；编辑「扩展 JSON」时禁止覆盖名称、标签、开场白等由表单管理的键，只合并自定义键 |
| 导出前校验 | 角色名称为空时阻止导出并列出原因；缺少描述、开场白等情况给出警告/建议而非阻断 |

世界书条目兼容 V2 的 `character_book.entries`，规范化 `keys`、`secondary_keys`、`content`、`enabled`、`insertion_order`、`position`、`constant`、`selective`、`case_sensitive`、`comment` 等字段，并在预览中统计条目数。

## 数据与隐私

- 服务默认只监听 `127.0.0.1`，不对外网开放。
- 本地文件只有两处：`data/library/*.json`（作品库）与 `data/exports/*`（导出物）。
- 浏览器 localStorage：
  - `tcs.project.v1`：当前草稿（卡片、封面、作品库 ID、导出设置）；
  - `tcs.ai.config.v1`：AI 配置（含 API Key）。
- 导出文件同时通过浏览器下载一份，并在 `data/exports/` 留存一份。
- 清除浏览器站点数据会丢失草稿与 AI Key，但不会删除 `data/library/` 中已保存的作品。AI Key 以明文保存在本机浏览器配置中，请勿在公共电脑上保存密钥。

## 项目结构

```text
tavern-card-studio/
├─ .github/workflows/ci.yml  GitHub Actions：cardlib / server helper / prompt 单测
├─ assets/                    应用图标（ico / png）
├─ docs/screenshots/          README 截图
├─ packaging/                 发布包附带的使用说明与启动脚本
├─ server.py                  本地 HTTP 服务、REST API、AI 转发、静态资源
├─ cardlib.py                 角色卡规范化、V2/V3 导出、PNG 编解码与渲染、校验
├─ static/
│  ├─ index.html              单页界面与 SVG 图标
│  ├─ css/app.css             视觉与响应式样式
│  └─ js/
│     ├─ card.js              字段定义、默认值、规范化、工具函数
│     ├─ templates.js         内置示例模板
│     ├─ ai.js                服务商预设、提示词、流式客户端、解析器
│     └─ app.js               状态管理、渲染、事件、作品库、导入导出
├─ tests/
│  ├─ test_cardlib.py         格式层单元测试（9 项）
│  ├─ test_prompts.mjs        提示词 / 破甲 / OpenCode Go 请求配置单测（7 项）
│  ├─ test_server_helpers.py  AI 转发请求头、会话标识、temperature 省略单测（4 项）
│  ├─ mock_ai_server.py       本地模拟 AI 接口（流式 + 非流式 + 错误注入）
│  └─ ui_smoke.py             浏览器端到端测试（129 项断言）
├─ tools/make_icon.py         图标生成脚本
├─ requirements.txt
├─ start.bat                  源码启动脚本
├─ build_exe.bat              PyInstaller 打包脚本（输出到 release/，已 gitignore）
├─ LICENSE                    MIT
└─ README.md
```

生成目录（已忽略，不纳入版本控制）：`release/`、`build/`、`dist/`、`data/`、`__pycache__/`、`*.log`。

## API 一览

| 方法与路径 | 用途 |
| --- | --- |
| `GET /api/health` | 健康检查、版本、Pillow 版本、数据目录 |
| `GET /api/library` | 列出作品库（按修改时间倒序） |
| `GET /api/library/<id>` | 读取单个作品；`GET /api/library/<id>/avatar` 读取封面 |
| `POST /api/library/save` | 保存作品（无可选 `id` 时新建） |
| `POST /api/library/delete` | 删除作品 |
| `POST /api/export` | 导出 PNG 角色卡，返回文件名、下载 URL、格式与元数据 |
| `POST /api/export-json` | 导出 V2 JSON |
| `POST /api/import` | 上传 PNG / JSON 角色卡并解析 |
| `POST /api/ai/chat` | 转发到上游 `/chat/completions`，以 SSE 返回 |
| `POST /api/ai/models` | 代理上游 `/models` 列表 |
| `GET /files/exports/<file>` | 下载 `data/exports/` 中的文件（`?download=1` 附带 attachment 头） |

请求与响应均为 UTF-8 JSON；上传文件以 base64 内嵌在 JSON body 中，body 上限 32 MB。

## 测试

### 单元测试

```powershell
python -m unittest tests.test_cardlib -v
python tests/test_server_helpers.py
node tests/test_prompts.mjs
```

- `test_cardlib.py`（9 项）：V2 / V3 导出结构、V1 / V2 / V3 JSON 导入、非法输入拒绝、空白卡校验阻断、V2 / V3 PNG 写入与读回、无元数据 PNG 报错。
- `test_server_helpers.py`（4 项）：OpenCode Go Base URL 规范化、会话请求头校验、temperature 省略、上游 payload 校验与截断。
- `test_prompts.mjs`（7 项）：服务商预设、破甲配置校验与持久化、标准 / 深度提示词、逐字段与整卡注入、自定义规则追加、会话 ID 稳定性与模型温度开关。

### 浏览器端到端测试（Chrome DevTools Protocol）

前置：

```powershell
# 终端 1：被测服务
python server.py --no-open --port 8765

# 终端 2：模拟 AI 接口
python tests/mock_ai_server.py 8799

# 终端 3：无头 Edge（需要 websocket-client）
python -m pip install websocket-client
& "C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe" --headless=new --remote-debugging-port=9222 --remote-allow-origins=* --user-data-dir="C:\temp\tcs-edge"
```

运行：

```powershell
python tests/ui_smoke.py
```

覆盖初始化、字段绑定、标签与滑块、文本字段与开场白、世界书、扩展 JSON / 原始 JSON、空白校验与模板、AI 设置与连接测试、OpenCode Go 预设 / 会话头 / User-Agent / temperature 省略、破甲开关与配置持久化、逐字段 AI 与整卡 AI 的破甲提示词注入、逐字段 AI（成功 / 上游错误 / 特殊类型）、整卡 AI（成功 / 解析失败）、PNG V3 与 JSON V2 导出及磁盘文件校验、作品库保存 / 载入 / 删除、PNG 导入与封面、刷新后草稿与配置持久化、390px 移动端布局、JS 运行时错误扫描。**129 项断言全部通过**；同一套测试对打包后的 `TavernCardStudio.exe`（`TCS_STUDIO=http://127.0.0.1:8877`，`TCS_EXPORTS` 指向 exe 旁的数据目录）同样 129 项全部通过。

可选的测试环境变量：`TCS_STUDIO`（被测地址）、`TCS_EXPORTS`（导出目录）、`TCS_CDP`（CDP 地址）、`TCS_MOCK_AI`（模拟 AI 地址）。

## 常见问题

- **测试连接失败**：确认 Base URL 以 `/v1` 结尾、服务商允许当前网络访问、模型名存在；本地 Ollama 需先 `ollama serve` 并拉取对应模型。
- **整卡生成很慢或输出被截断**：提高「最大输出 Token」，或把「内容体量」调小；也可改用逐字段生成。
- **浏览器没有自动弹出窗口**：手动打开命令行中显示的地址；`--no-open` 只用于脚本/测试，不弹出窗口属预期。
- **杀毒软件提示未知发布者**：exe 由 PyInstaller 打包、未做代码签名，属本地 Python 程序的常见提示，选择允许即可。
- **首次导出 PNG 较慢**：需要渲染封面并校验元数据，通常小于 1 秒。
- **双击 exe 闪退**：确认 `TavernCardStudio.exe` 同目录的 `static`、`PIL`、`python38.dll` 等依赖文件与文件夹完整存在；目录版不依赖系统临时目录，缺少这些依赖文件时会启动失败。可双击 `启动酒馆角色卡工坊.bat` 启动。
- **双击后窗口打开但一直空白、标题是 `127.0.0.1_/`**：程序所在目录或 exe 带 Windows 低完整性标签（可用 `icacls TavernCardStudio.exe` 查看是否含 `Mandatory Label\Low Mandatory Level`）。v1.1.2 起已自动对低完整性环境添加 `--no-sandbox` 并记录到 `data/browser-open.log`；也可手动恢复 Medium 标签后重启：`icacls "release\TavernCardStudio" /setintegritylevel "(OI)(CI)Medium" /T /C`。

## 参与贡献与许可

- 欢迎提交 Issue 与 Pull Request；改动前请先运行「单元测试」一节的三组测试，涉及界面或交互的改动请同时运行浏览器端到端测试。
- CI（`.github/workflows/ci.yml`）会在每次 push 与 PR 时运行 `test_cardlib`、`test_server_helpers` 与 `test_prompts`。
- 代码采用 MIT License，详见 [LICENSE](LICENSE)。
