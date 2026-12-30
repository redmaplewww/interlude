# 幕间（Interlude）独立 Windows 桌面应用开发规范（`AGENTS.md`）

> **项目定位**：完全独立、零 Perch 桌宠依赖的 Windows 原生桌面软件（原「顺手背词 / WordPause」，2026-12-23 正式独立并定名「幕间」）。
> 在 **AGY（Antigravity）、ZCode、Codex、WorkBuddy、OpenCode、Claude Code、Claude** 等 AI Agent 思考等待间隙，自动贴着对话输入框弹出不抢焦点的轻量词卡、领域导学微卡、脑力微训练与放松小憩窗口，并内置本地完整学习工作台。

## 1. 核心架构与单进程真源

- **主入口**：`bridge.py` —— 单进程统筹本地 HTTP 工作台服务（默认 `http://127.0.0.1:4173`）、后台 Agent 监听线程、Windows 命名互斥锁（`Local\WordPause.PopupOwner`）与 PySide6 桌面循环。
- **桌面浮窗与托盘**：`desktop.py`（`WS_EX_NOACTIVATE` 不抢焦点 `462px/434px` 浮窗、系统托盘、`topic_widget.py`、`civil_widget.py`、`game_widget.py`、`rest_picker.py`、`growth_widget.py`）。
- **Agent 监听与输入框定位**：`watchers.py`、`adapters.py`、`agent_catalog.py`、`agent_windows.py`、`composer.py`、`runtime_events.py`。
- **学习与训练引擎**：`study.py`、`topic_store.py` 与 `topic_spec.py`（领域导学 2.0 + 外部 Agent 知识包规范 2.1：FSRS-6 变式调度、复习预测与薄弱概念诊断、术语词典、模块通关测验、自建与 Markdown/JSON 导学包工坊；单一真源 `topic_spec.py` + `TOPIC_AGENT_SPEC.md` 提供外部 Agent 直连填充契约 `GET /topic-spec`、`POST /topic-validate` 双级一致性体检、`POST /topic-import` 严格门禁与保留 FSRS 进度的幂等同步、`POST /topic-reload` 本地 `topics/*.json` 免重启热加载，不内置任何 LLM，2026-12-25 获批）、`civil_store.py`（考公刷题 2.0：行测五模块与一拖多资料分析套题、限时组卷模考、FSRS 错题遮蔽自测与全题笔记、真题文本粘贴拆题入库、正确率×均时诊断，2026-12-25 获批升级）、`memory_schedule.py`、`fsrs/`、`playlist.py`、`training.py`、`course.py`（训练计划支持按每日目标达标依次接力：`wordsAfter → civilAfter → topicAfter → relaxAfter`）、`block_plan.py`、`daily_plan.py`、`difficulty.py`、`scoring.py`、`growth.py`、`voice.py`。
- **本地网页工作台**：`index.html`、`app.js`、`style.css`、`topics.*`、`civil.*`、`games.*`、`plans.*`、`growth.*`、`relax.js`、`round.js`（界面遵循去开发噪音原则：禁止在学习工作区与浮窗外露开源仓库胶囊、`MIT/Apache` 协议徽章或 `A/B卷` 等内部字段术语，开源参考说明统一收口于 `sources.txt`；考公与导学导入/保存接口请求体上限为 `10 MB`）。
- **内置词库、领域知识包与许可**：`words.tsv`、`books.zip`、`playlist_lexicon.json`、`topic_packs.json`（内置《Agent 开发》6 模块 24 节、《RAG 与检索引擎》4 模块 16 节、《提示与上下文工程》4 模块 16 节共 56 节带正误实战示例的双题微课，支持 `<root>/topics/*.json`、`<data-dir>/topics/*.json` 与工作台自定义方向扩展）、`civil_questions.json`（内置 200+ 道行测五大模块高频考点题与一拖多资料分析统计表套题）及 `playlist-dictionary-*.LICENSE`（**严禁删除许可文件**；日语词书 N5–N1 为 CC BY-NC 4.0，仅限非商业用途）。

## 2. 数据目录与零污染铁律

- **真实用户数据目录**：沿用 `%LOCALAPPDATA%\WordPause\`（主库 `study.sqlite`，领域导学库 `topics.sqlite`，考公题库 `civil.sqlite`，语音缓存 `tts-cache\`），各业务库物理隔离，无缝兼容既有学习进度、词书与脑力训练记录。
- **开发与自动化测试零污染红线**：
  - 严禁在自动化测试或网页调试中读写 `%LOCALAPPDATA%\WordPause\` 下的真实 SQLite 数据库！
  - 调试网页端时使用隔离端口与目录：`python -B bridge.py --no-popup --port 14173 --data-dir .\dev-data --open`。
  - 自动化测试必须使用 `:memory:` 或 `tempfile` 临时数据库路径，验证前后真实 `study.sqlite` SHA-256 哈希零变化。

## 3. 常用开发、测试与打包命令

```powershell
# 1) 从源码启动（常驻系统托盘 + 自动监听弹窗 + 打开学习页）
python -B bridge.py --open

# 2) 静默后台启动（无控制台窗口）
powershell -ExecutionPolicy Bypass -File .\start-bridge.ps1 -Open

# 3) 运行全量回归测试（17 套单测，含 test_topics.py）
python -B -m unittest discover -v

# 4) 打包 Windows 单文件可执行程序（输出 .\幕间.exe）
powershell -ExecutionPolicy Bypass -File .\build.ps1
```
