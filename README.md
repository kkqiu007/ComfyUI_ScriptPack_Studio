# ComfyUI ScriptPack Studio

一款开箱即用、与特定自定义节点完全解耦的 **ComfyUI 短剧 / 分镜 / 资产工作台** 插件（v1.5.0）。支持**任意 ComfyUI 生图与视频 `Export (API)` 工作流**自由导入、自动节点探测、热切换与持久化保存，内置**本地 / 自定义大模型 AI 润色模块**，并自动按剧集构建多二级目录归档。

## 核心特性

- **AI 润色模型模块（本地模型 / 自定义 API / ComfyUI 节点自由切换）**
  - 在 **「工作流与模型 → AI 润色模型」** 中自由切换 **本地大模型 API**（Ollama、LM Studio、vLLM / llama.cpp）、**自定义 OpenAI 兼容 API**（DeepSeek、OpenAI、硅基流动、通义千问、OpenRouter 或任意兼容地址）或 **ComfyUI 本地节点**（`TextGenerateV2`）。
  - 支持一键拉取可用模型列表（兼容 `/v1/models` 与 Ollama `/api/tags`）、实时测试连接、全部通过 ComfyUI 后端代理调用（零浏览器 CORS 跨域问题），API Key 仅保存在本机 `<ComfyUI_output>/ScriptPack_Studio/_shared/llm_config.json`，不会随插件代码上传 GitHub。
  - 全工作台四处无缝联动：**全剧定妆库**单卡与批量一键润色提示词、**导入与剧本抽屉**一键润色剧本正文、**全剧 Style Lock** 电影级风格锁润色、**分镜画布**单镜与本集批量一键润色提示词。
- **通用工作流引擎（零绑定任意替换）**
  - **生图工作流**：支持 Flux、SDXL、SD3、Qwen-Image、Krea、AuraFlow、Kolors 等任意 ComfyUI API 生图工作流；自动探测正向提示词、模型、LoRA、采样器（Steps/CFG/Seed）、分辨率、参考图 `LoadImage` 与 `SaveImage` 节点。
  - **视频工作流**：支持 Wan2.2、LTX-Video、HunyuanVideo、CogVideoX、VACE、AnimateDiff、Phantom 等任意 ComfyUI API 视频工作流（兼容文生视频 T2V 与图生视频 I2V / 多参考图），逐镜自动注入分镜提示词、风格锁、参考图并提取视频/动图输出；若本机同时安装了 `ComfyUI_Marquee_Director`，则自动解锁 H3 连续剧本包模式。
  - **防呆校验与持久化**：导入普通编辑器格式 JSON（含 `nodes`/`links`）时会自动提示改用 `Export (API)`；保存的自定义工作流持久化写入 `workflows/custom/`，刷新页面或重启 ComfyUI 后不丢失，并支持随时替换或删除。
- **跨平台自动保存与多二级剧集归档**
  - 每次编辑均通过原子写入双写至浏览器缓存与 `<ComfyUI_output>/ScriptPack_Studio/workspace_state.json`（含 `.backup.json` 备份与关闭页面前强制落盘）。
  - 自动按剧集整理二级目录：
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
  - 跨平台支持 Windows、macOS、Linux（自动读取 ComfyUI 的 `folder_paths` 目录与实际运行端口，无任何硬编码路径或端口）。

## 安装与使用（3 步开箱）

1. **安装插件**
   将本仓库克隆或解压至你的 ComfyUI 插件目录：
   ```bash
   cd ComfyUI/custom_nodes
   git clone <your-repo-url> ComfyUI_ScriptPack_Studio
   ```
   无需安装额外 Python 依赖（仅依赖 ComfyUI 内置的 `aiohttp`、`folder_paths` 与 `PromptServer`）。

2. **重启 ComfyUI**
   重启后控制台出现 `[ComfyUI_ScriptPack_Studio] Loaded v1.4.0` 即表示加载成功。

3. **打开工作台**
   - 在浏览器打开你的 ComfyUI 地址后追加路径 `/scriptpack_studio`（例如 `127.0.0.1:8188/scriptpack_studio` 或你自定义的端口）；
   - 或在 ComfyUI 主界面顶部/侧边菜单点击 **「🎬 ScriptPack Studio」** 一键进入。

## 如何添加 / 替换自己的工作流

1. 在 ComfyUI 主界面打开任意生图或视频工作流，点击菜单 **File → Export (API)** 导出 `.json` 文件（注意：不是普通的 `Save` / `Export`）。
2. 进入工作台左侧 **「工作流与模型」**，拖入或选择该 API JSON 文件，点击 **「自动探测节点」**。
3. 系统会自动识别提示词、模型、LoRA、随机种子、分辨率、参考图 `LoadImage` 与输出节点（如有需要也可手动微调下拉映射）。
4. 填写名称并点击保存，即可立即在 **「全剧定妆库」**（生图）或 **「执行队列 / 分镜画布」**（视频）中切换并直接运行；也可以随时在面板中删除或替换已保存的自定义工作流。
5. （可选）也可直接将 API JSON 放入插件目录 `workflows/` 或 `workflows/custom/` 下，重启或刷新页面即自动识别。

## 后端 API 一览

| 接口 | 说明 |
| --- | --- |
| `GET /scriptpack_studio` | 单页工作台入口（同源零跨域） |
| `GET /scriptpack_studio/api/status` | 返回本机模型/LoRA 列表、已安装节点能力、输出目录与工作流清单 |
| `GET /scriptpack_studio/api/workflows` | 列出内置 `workflows/` 与自定义 `workflows/custom/` 工作流 |
| `POST /scriptpack_studio/api/workflows` | 校验并持久化保存/替换自定义 API 工作流 |
| `DELETE /scriptpack_studio/api/workflows/{filename}` | 删除指定自定义工作流 |
| `GET / POST /scriptpack_studio/api/workspace` | 读取或原子写入 `workspace_state.json` 及剧集归档 |
| `POST /scriptpack_studio/api/episodes/{ep_id}/collect` | 一键归档指定或全部剧集的参考图、分镜与成片 |
| `POST /scriptpack_studio/api/workspace/open_folder` | 在系统文件管理器中打开输出或剧集目录 |
| `GET / POST /scriptpack_studio/api/packs` | 读取或导出 `script_pack.json` 至本地 `packs/` 目录 |
