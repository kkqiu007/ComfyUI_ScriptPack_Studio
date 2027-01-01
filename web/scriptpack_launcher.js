import { app } from "../../scripts/app.js";

const STUDIO_URL = "/scriptpack_studio";
const openStudio = () => window.open(STUDIO_URL, "_blank", "noopener");

app.registerExtension({
  name: "ScriptPack.Studio.Launcher",

  commands: [
    {
      id: "ScriptPack.OpenStudio",
      label: "打开 ScriptPack Studio 短剧工作台",
      icon: "pi pi-video",
      function: openStudio,
    },
  ],

  menuCommands: [
    {
      path: ["Extensions"],
      commands: ["ScriptPack.OpenStudio"],
    },
  ],

  async setup() {
    // 1. Register Official ComfyUI Sidebar Tab (Vue Frontend v1.x / ComfyUI 0.34+)
    try {
      if (app.extensionManager && typeof app.extensionManager.registerSidebarTab === "function") {
        app.extensionManager.registerSidebarTab({
          id: "scriptpack-studio-tab",
          icon: "pi pi-video",
          title: "ScriptPack",
          tooltip: "ScriptPack Studio · 短剧分镜与定妆工作台",
          type: "custom",
          render: (el) => {
            el.innerHTML = "";
            const wrap = document.createElement("div");
            wrap.style.cssText = "padding:16px;display:flex;flex-direction:column;gap:12px;color:#F5F4F0;font-family:-apple-system,BlinkMacSystemFont,'PingFang SC',sans-serif;";
            wrap.innerHTML = `
              <div style="font-size:15px;font-weight:600;color:#DFC48C;">🎬 ScriptPack Studio</div>
              <div style="font-size:12px;line-height:1.5;opacity:0.78;">AI 短剧分镜画布 · 全剧定妆库 · H3 / Krea2 / Qwen2.1 自动匹配工作台</div>
              <button id="sp-sidebar-open-btn" type="button" style="padding:10px 14px;border-radius:9999px;border:1px solid rgba(223,196,140,0.45);background:linear-gradient(135deg,#244E45,#3F8F7D);color:#F7F6F2;font-size:13px;font-weight:600;cursor:pointer;">
                打开全屏工作台 ↗
              </button>
              <a href="/scriptpack_studio" target="_blank" rel="noopener" style="font-size:11px;color:#84C9B8;text-decoration:underline;word-break:break-all;">
                ${window.location.origin}/scriptpack_studio
              </a>
              <div id="sp-sidebar-status" style="font-size:11px;opacity:0.72;padding:8px 10px;border-radius:10px;background:rgba(255,255,255,0.06);">正在检测本机工作流与模型...</div>
            `;
            el.appendChild(wrap);
            wrap.querySelector("#sp-sidebar-open-btn")?.addEventListener("click", openStudio);
            fetch("/scriptpack_studio/api/status", { credentials: "same-origin" })
              .then(r => r.ok ? r.json() : null)
              .then(info => {
                const st = wrap.querySelector("#sp-sidebar-status");
                if (!st || !info) return;
                const mCount = (info.local_models && info.local_models.all_models) ? info.local_models.all_models.length : 0;
                const wCount = Array.isArray(info.bundled_workflows) ? info.bundled_workflows.length : 0;
                st.textContent = `已连通 ComfyUI · 检出 ${mCount} 个本机模型 · 自动匹配 ${wCount} 套工作流`;
              })
              .catch(() => {});
          },
        });
      }
    } catch (e) {
      console.warn("[ScriptPack Studio] Sidebar tab registration skipped:", e);
    }

    // 2. Always-visible Floating Pill Button (bottom-right, never hidden by legacy menu shims)
    if (!document.getElementById("scriptpack-studio-launch-btn")) {
      const btn = document.createElement("button");
      btn.id = "scriptpack-studio-launch-btn";
      btn.type = "button";
      btn.textContent = "🎬 ScriptPack Studio";
      btn.title = "打开 ScriptPack Studio 短剧分镜与定妆工作台 (/scriptpack_studio)";
      btn.style.cssText = [
        "position:fixed",
        "right:18px",
        "bottom:18px",
        "z-index:99999",
        "display:inline-flex",
        "align-items:center",
        "gap:6px",
        "padding:8px 15px",
        "border-radius:9999px",
        "border:1px solid rgba(223,196,140,0.55)",
        "background:linear-gradient(135deg,#1D3E37,#3F8F7D)",
        "color:#F7F6F2",
        "font-size:12px",
        "font-weight:600",
        "cursor:pointer",
        "white-space:nowrap",
        "box-shadow:0 8px 24px rgba(0,0,0,0.42)",
        "backdrop-filter:blur(12px)"
      ].join(";");
      btn.addEventListener("click", openStudio);
      document.body.appendChild(btn);
    }
  },
});
