# 🎬 ComfyUI ScriptPack Studio

<div align="center">

**一款装进 ComfyUI 的「一键 AI 短剧生产平台」**

剧本导入 → AI 润色 → 定妆出图 → 分镜注入 → 视频出片 → 一键拼集成片，全流程一个网页搞定。

*v1.6.1 · 零额外 Python 依赖 · 任意生图/视频工作流零绑定 · Windows / macOS / Linux*

</div>

---

## ✨ 它能做什么？

把 ComfyUI 从「单张出图工具」升级成**完整的 AI 短剧流水线**：

1. **导入剧本** —— 粘贴或导入完整剧本 / `script_pack.json`，AI 一键润色镜头感、光影与台词
2. **解析分镜** —— 自动切集、切镜，生成分镜画布，逐镜独立管理
3. **全剧定妆** —— 人设 / 道具 / 环境定妆卡一键批量出图，参考图自动注入后续镜头
4. **视频出片** —— 分镜逐镜注入提示词 + 风格锁 + 参考图，批量渲染视频片段
5. **一键成片** —— 全部分镜渲染完毕后自动按顺序拼接整集成片
6. **自动归档** —— 按剧集自动整理到 `output/ScriptPack_Studio/episodes/E01_xxx/` 二级目录

## 📸 功能截图

> 以下截图为工作台实际运行画面（ComfyUI 后端同源驱动，零跨域）。

| | |
| --- | --- |
| ![分镜画布](screenshots/01_overview.png) | ![工作流与模型](screenshots/02_workflows.png) |
| **分镜画布**：逐镜提示词润色、参考图槽位、转场与镜头设计 | **工作流与模型**：任意 API 工作流导入 + 自动节点探测 + 显存遥测 |
| ![全剧定妆库](screenshots/03_makeup.png) | ![执行队列](screenshots/05_queue.png) |
| **全剧定妆库**：人设/道具/环境分栏，单卡与批量一键润色出图 | **执行队列**：四阶段一键全流程、逐镜进度、WebSocket 实时遥测 |

## 🔥 核心特性

### 🧠 AI 润色引擎（本地 / 云端 / 节点三模切换）
- 支持三种引擎自由切换：**本地大模型 API**（Ollama、LM Studio、vLLM / llama.cpp）、**自定义 OpenAI 兼容 API**（DeepSeek、OpenAI、硅基流动、通义千问、OpenRouter 等）、**ComfyUI 本地节点**（`TextGenerateV2`）
- 一键拉取模型列表（兼容 `/v1/models` 与 Ollama `/api/tags`）、实时测连；全部经 ComfyUI 后端代理调用，**零浏览器 CORS 跨域问题**，API Key 仅保存在本机，绝不随代码上传
- 全工作台四处联动：全剧定妆库单卡/批量润色、导入抽屉剧本润色、全剧 Style Lock 电影级风格锁、分镜画布单镜/本集批量润色

### 🔧 通用工作流引擎（零绑定，任意替换）
- **生图工作流**：Flux、SDXL、SD3、Qwen-Image、Krea、AuraFlow、Kolors……任意 ComfyUI API 生图工作流即拖即用
- **视频工作流**：Wan2.2、LTX-Video、HunyuanVideo、CogVideoX、VACE、AnimateDiff、Phantom……兼容文生视频 T2V 与图生视频 I2V / 多参考图
- **自动节点探测**：自动识别正向提示词、模型、LoRA、采样器（Steps/CFG/Seed）、分辨率、`LoadImage` 参考图槽位与输出节点，导入即探测，一键完成
- **防呆校验 + 持久化**：误导入编辑器格式 JSON 自动提示改用 `Export (API)`；自定义工作流持久化保存，刷新 / 重启不丢失，随时替换或删除
- 与 `ComfyUI_Marquee_Director` 同机安装时，自动解锁 **H3 连续剧本包导演台模式**（显存调度、TE 预取、原生成片拼接）

### 💾 跨平台自动保存与多剧集归档
- 每次编辑原子写入浏览器缓存 + `workspace_state.json`（含 `.backup.json` 备份与关页前强制落盘），**永不丢稿**
- 自动按剧集构建二级目录归档：

```text
<ComfyUI_output>/ScriptPack_Studio/
├── workspace_state.json
├── _shared/workflows/          # 自定义工作流备份
└── episodes/
    └── E01_剧集标题/
        ├── 01_script/          # script_pack.json 与分镜文本
        ├── 02_refs/            # character / prop / env 定妆参考图
        ├── 03_clips/           # 分镜视频片段
        └── 04_film/            # 拼接成片
```

- 自动读取 ComfyUI 的 `folder_paths` 目录与实际运行端口，**无任何硬编码路径**

### 🖥️ 一键启动器
- 附带 `start_scriptpack_studio.bat`：健康检查 → 启动 ComfyUI → 打开工作台，双击即用（内含 RTX 4070 Laptop 8GB 实测调优的显存/内存参数，可按需修改）

## 🚀 安装与使用（3 步开箱）

**1. 安装插件**（无需任何额外 Python 依赖）

```bash
cd ComfyUI/custom_nodes
git clone https://github.com/kkqiu007/ComfyUI_ScriptPack_Studio.git
```

**2. 重启 ComfyUI**，控制台出现 `[ComfyUI_ScriptPack_Studio] v1.6.1 Loaded!` 即加载成功

**3. 打开工作台**
- 浏览器访问 `http://127.0.0.1:8188/scriptpack_studio`（端口以你的 ComfyUI 实际端口为准）
- 或在 ComfyUI 主界面菜单点击 **「🎬 ScriptPack Studio」** 一键进入

## 📖 如何接入自己的工作流

1. 在 ComfyUI 中打开任意生图 / 视频工作流，菜单 **File → Export (API)** 导出 JSON（注意不是普通 `Save` / `Export`）
2. 进入工作台 **「工作流与模型」**，拖入该 API JSON，点击 **「自动探测节点」**
3. 自动识别提示词 / 模型 / LoRA / 种子 / 分辨率 / 参考图槽位（也可手动微调下拉映射）
4. 填名保存，即刻在 **「全剧定妆库」**（生图）与 **「执行队列 / 分镜画布」**（视频）中热切换运行
5. （可选）也可直接把 API JSON 放进插件 `workflows/` 或 `workflows/custom/` 目录，刷新即识别

## 🛰️ 后端 API 一览

| 接口 | 说明 |
| --- | --- |
| `GET /scriptpack_studio` | 单页工作台入口（同源零跨域） |
| `GET /scriptpack_studio/api/status` | 本机模型/LoRA 列表、节点能力、输出目录与工作流清单 |
| `GET /scriptpack_studio/api/gpu_telemetry` | GPU 显存 / 负载遥测 |
| `GET · POST · DELETE /scriptpack_studio/api/workflows` | 列出 / 校验保存 / 删除自定义 API 工作流 |
| `GET · POST /scriptpack_studio/api/workspace` | 读取或原子写入 `workspace_state.json` 及剧集归档 |
| `GET /scriptpack_studio/api/episodes/tree` | 剧集归档目录树 |
| `POST /scriptpack_studio/api/episodes/{ep_id}/collect` | 一键归档指定 / 全部剧集的参考图、分镜与成片 |
| `GET · POST /scriptpack_studio/api/llm/*` | AI 润色引擎配置、模型列表与对话代理 |
| `GET /scriptpack_studio/api/media/preview` | 参考图 / 片段 / 成片预览 |
| `GET · POST /scriptpack_studio/api/packs` | 读取或导出 `script_pack.json` 至本地 `packs/` 目录 |
| `POST /scriptpack_studio/api/workspace/open_folder` | 在系统文件管理器中打开输出目录 |

## 📦 内置工作流模板

| 文件 | 用途 |
| --- | --- |
| `workflows/h3_director_integrated_dmad_8step_selflift_8gbAPI.json` | H3 导演台 8 步 SelfLift 集成视频流（8GB 显存实测调优） |
| `workflows/krea2_qwen_multiview_api.json` | Krea + Qwen 多视角定妆生图流 |
| `workflows/krea2_t2i_ref_api.json` | Krea 单参考图定妆生图流 |
| `workflows/全景pano360_krea2_vr_optimized.json` | 全景 Pano360 VR 优化生图流 |

## 📄 许可证

仅供学习交流使用。

---

<div align="center">

**如果这个项目帮到了你，欢迎点个 ⭐ Star！**

</div>
