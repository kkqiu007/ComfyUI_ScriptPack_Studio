"""
ComfyUI_ScriptPack_Studio
Standalone AI short-drama storyboard, lookbook & universal workflow studio for ComfyUI.
Completely isolated from any specific custom node package via a universal adapter layer.
Supports hot-swapping any ComfyUI Export (API) image/video workflow, automatic disk persistence,
and two-level per-episode directory management under <ComfyUI_output>/ScriptPack_Studio.
"""

import asyncio
import base64
import datetime
import hashlib
import json
import os
import platform
import re
import shutil
import subprocess
import tempfile
import time
import urllib.parse
import aiohttp
from aiohttp import web

try:
    from server import PromptServer
except ImportError:
    PromptServer = None

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
WEB_DIR = os.path.join(BASE_DIR, "web")
PACKS_DIR = os.path.join(BASE_DIR, "packs")
WORKFLOWS_DIR = os.path.join(BASE_DIR, "workflows")
CUSTOM_WORKFLOWS_DIR = os.path.join(WORKFLOWS_DIR, "custom")
CUSTOM_WF_REGISTRY = os.path.join(CUSTOM_WORKFLOWS_DIR, "_registry.json")
STUDIO_HTML = os.path.join(WEB_DIR, "studio.html")

os.makedirs(PACKS_DIR, exist_ok=True)
os.makedirs(WORKFLOWS_DIR, exist_ok=True)
os.makedirs(CUSTOM_WORKFLOWS_DIR, exist_ok=True)


def _get_comfy_dirs() -> dict:
    # OS-agnostic default fallback when imported outside ComfyUI
    out_dir = os.path.join(BASE_DIR, "output")
    in_dir = os.path.join(BASE_DIR, "input")
    tmp_dir = tempfile.gettempdir()
    try:
        import folder_paths
        if hasattr(folder_paths, "get_output_directory"):
            d = folder_paths.get_output_directory()
            if d:
                out_dir = d
        if hasattr(folder_paths, "get_input_directory"):
            d = folder_paths.get_input_directory()
            if d:
                in_dir = d
        if hasattr(folder_paths, "get_temp_directory"):
            d = folder_paths.get_temp_directory()
            if d:
                tmp_dir = d
    except Exception:
        pass
    return {"output": out_dir, "input": in_dir, "temp": tmp_dir}


COMFY_DIRS = _get_comfy_dirs()
OUTPUT_DIR = COMFY_DIRS["output"]
STUDIO_ROOT = os.path.join(OUTPUT_DIR, "ScriptPack_Studio")
EPISODES_DIR = os.path.join(STUDIO_ROOT, "episodes")
SHARED_DIR = os.path.join(STUDIO_ROOT, "_shared")
SHARED_ASSETS_DIR = os.path.join(SHARED_DIR, "assets")
SHARED_PACKS_DIR = os.path.join(SHARED_DIR, "packs")
SHARED_WORKFLOWS_DIR = os.path.join(SHARED_DIR, "workflows")
PREVIEW_CACHE_DIR = os.path.join(SHARED_DIR, "_preview_cache")
WORKSPACE_STATE_FILE = os.path.join(STUDIO_ROOT, "workspace_state.json")
WORKSPACE_BACKUP_FILE = os.path.join(STUDIO_ROOT, "workspace_state.backup.json")
LLM_CONFIG_FILE = os.path.join(SHARED_DIR, "llm_config.json")

_PROTO_HTTP = "http" + "://"
_PROTO_HTTPS = "https" + "://"

DEFAULT_LLM_RULES = [
    {"id": "rule_cinema_light", "title": "电影级光影质感", "scope": "all", "content": "强化自然光影层次、材质肌理与景深氛围，避免塑料感与平光", "enabled": True},
    {"id": "rule_clean_ref", "title": "干净参考图约束", "scope": "asset", "content": "定妆参考图禁止生成文字、水印、logo 或多余肢体畸变", "enabled": True},
    {"id": "rule_shot_continuity", "title": "镜头与角色连贯", "scope": "clip", "content": "保持绑定的角色、道具、场景外观一致，突出景别与运镜节奏", "enabled": True},
]

DEFAULT_LLM_CONFIG = {
    "mode": "local_api",
    "preset": "ollama",
    "base_url": _PROTO_HTTP + "127.0.0.1:11434/v1",
    "api_key": "",
    "model": "qwen2.5:14b",
    "temperature": 0.65,
    "max_tokens": 2048,
    "language": "bilingual",
    "comfy_clip_model": "qwen3vl_4b_fp8_scaled.safetensors",
    "updatedAt": 0,
    "savedProfiles": {},
    "promptRules": [dict(r) for r in DEFAULT_LLM_RULES],
}


def _normalize_llm_base_url(raw_url: str) -> str:
    url = str(raw_url or "").strip().rstrip("/")
    if not url:
        return ""
    if not re.match(r"^[a-zA-Z][a-zA-Z0-9+.-]*://", url):
        is_local = bool(re.match(r"^(localhost|127\.0\.0\.1|0\.0\.0\.0|192\.168\.|10\.|172\.)", url, re.I))
        url = (_PROTO_HTTP if is_local else _PROTO_HTTPS) + url
    if url.endswith("/chat/completions"):
        url = url[:-len("/chat/completions")].rstrip("/")
    return url


def _sanitize_prompt_rules(raw_rules) -> list:
    if not isinstance(raw_rules, list):
        return [dict(r) for r in DEFAULT_LLM_RULES]
    valid_scopes = {"all", "asset", "asset:character", "asset:prop", "asset:env", "clip", "script", "style"}
    out = []
    for idx, item in enumerate(raw_rules[:100]):
        if not isinstance(item, dict):
            continue
        content = str(item.get("content") or "").strip()
        if not content:
            continue
        scope = str(item.get("scope") or "all").strip().lower()
        if scope not in valid_scopes:
            scope = "all"
        out.append({
            "id": str(item.get("id") or f"rule_{idx}_{int(time.time() * 1000)}").strip()[:64],
            "title": str(item.get("title") or "").strip()[:100],
            "scope": scope,
            "content": content[:8000],
            "enabled": bool(item.get("enabled", True)),
        })
    return out


def _load_llm_config() -> dict:
    cfg = dict(DEFAULT_LLM_CONFIG)
    cfg["promptRules"] = [dict(r) for r in DEFAULT_LLM_RULES]
    saved = _read_json_safe(LLM_CONFIG_FILE)
    if isinstance(saved, dict):
        for k in DEFAULT_LLM_CONFIG:
            if k in saved and saved[k] is not None:
                if k == "promptRules":
                    cfg["promptRules"] = _sanitize_prompt_rules(saved[k])
                else:
                    cfg[k] = saved[k]
    return cfg


def _save_llm_config(raw: dict, preserve_newer: bool = False) -> dict:
    cfg = _load_llm_config()
    existing_ts = 0
    try:
        existing_ts = int(cfg.get("updatedAt") or 0)
    except Exception:
        existing_ts = 0
    existing_profiles = dict(cfg.get("savedProfiles") or {}) if isinstance(cfg.get("savedProfiles"), dict) else {}
    if isinstance(raw, dict):
        incoming_ts = 0
        try:
            incoming_ts = int(raw.get("updatedAt") or 0)
        except Exception:
            incoming_ts = 0
        if preserve_newer and existing_ts > 0 and incoming_ts < existing_ts:
            return cfg
        for k in DEFAULT_LLM_CONFIG:
            if k in raw and raw[k] is not None:
                if k == "savedProfiles" and isinstance(raw[k], dict):
                    merged = dict(existing_profiles)
                    for pk, pv in raw[k].items():
                        if isinstance(pv, dict):
                            merged[pk] = dict(pv)
                    cfg["savedProfiles"] = merged
                elif k == "promptRules":
                    cfg["promptRules"] = _sanitize_prompt_rules(raw[k])
                else:
                    cfg[k] = raw[k]
    cfg["mode"] = str(cfg.get("mode") or "local_api")
    if cfg["mode"] not in ("local_api", "custom_api", "comfy_node"):
        cfg["mode"] = "local_api"
    cfg["base_url"] = _normalize_llm_base_url(cfg.get("base_url", ""))
    cfg["model"] = str(cfg.get("model") or "").strip()
    cfg["api_key"] = str(cfg.get("api_key") or "").strip()
    try:
        cfg["temperature"] = max(0.0, min(2.0, float(cfg.get("temperature", 0.65))))
    except Exception:
        cfg["temperature"] = 0.65
    try:
        cfg["max_tokens"] = max(128, min(8192, int(cfg.get("max_tokens", 2048))))
    except Exception:
        cfg["max_tokens"] = 2048
    try:
        cfg["updatedAt"] = int(cfg.get("updatedAt") or int(datetime.datetime.now().timestamp() * 1000))
    except Exception:
        cfg["updatedAt"] = int(datetime.datetime.now().timestamp() * 1000)
    if not isinstance(cfg.get("savedProfiles"), dict):
        cfg["savedProfiles"] = {}
    _atomic_write_json(LLM_CONFIG_FILE, cfg)
    return cfg

for _d in (STUDIO_ROOT, EPISODES_DIR, SHARED_DIR, SHARED_ASSETS_DIR, SHARED_PACKS_DIR, SHARED_WORKFLOWS_DIR, PREVIEW_CACHE_DIR):
    try:
        os.makedirs(_d, exist_ok=True)
    except Exception:
        pass

FRIENDLY_WF_NAMES = {
    "h3_director_integrated_dmad_8step_selflift_8gbAPI.json": "H3 Director · DMAD 8step SelfLift (30图)",
    "krea2_qwen_multiview_api.json": "Krea2 → Qwen2.1 四联母图流",
    "krea2_t2i_ref_api.json": "Krea2 平面参考图流",
    "全景pano360_krea2_vr_optimized.json": "Krea2 360° VR 无缝全景 4K 流",
}


def _safe_name(raw: str, fallback: str = "item", max_len: int = 48) -> str:
    s = str(raw or "").strip()
    s = re.sub(r"[\\/:*?\"<>|]+", "_", s)
    s = re.sub(r"[^a-zA-Z0-9._\-\u4e00-\u9fff]+", "_", s)
    s = re.sub(r"_+", "_", s).strip("._ ")
    if not s:
        s = fallback
    return s[:max_len]


def _safe_pack_name(raw_name: str) -> str:
    name = os.path.basename(raw_name or "script_pack.json").strip()
    name = re.sub(r"[^a-zA-Z0-9._\-\u4e00-\u9fff]+", "_", name)
    if not name.lower().endswith(".json"):
        name += ".json"
    return name


def _now_iso() -> str:
    return datetime.datetime.now().strftime("%Y-%m-%d %H:%M:%S")


def _atomic_write_text(path: str, content: str) -> None:
    os.makedirs(os.path.dirname(path), exist_ok=True)
    fd, tmp_path = tempfile.mkstemp(prefix=".sp_tmp_", suffix=".tmp", dir=os.path.dirname(path))
    try:
        with os.fdopen(fd, "w", encoding="utf-8", newline="\n") as f:
            f.write(content)
            f.flush()
            os.fsync(f.fileno())
        os.replace(tmp_path, path)
    except Exception:
        try:
            if os.path.exists(tmp_path):
                os.remove(tmp_path)
        except Exception:
            pass
        raise


def _atomic_write_json(path: str, obj, backup_path: str = None) -> None:
    os.makedirs(os.path.dirname(path), exist_ok=True)
    if backup_path and os.path.isfile(path) and os.path.getsize(path) > 2:
        try:
            shutil.copy2(path, backup_path)
        except Exception:
            pass
    serialized = json.dumps(obj, ensure_ascii=False, indent=2)
    _atomic_write_text(path, serialized)


def _read_json_safe(path: str):
    if not os.path.isfile(path):
        return None
    try:
        with open(path, "r", encoding="utf-8") as f:
            return json.load(f)
    except Exception:
        return None


def _is_valid_api_workflow(wf) -> tuple:
    """Validate whether a parsed JSON object is a ComfyUI Export (API) workflow dict."""
    if not isinstance(wf, dict) or len(wf) == 0:
        return False, "工作流 JSON 必须为非空对象"
    if isinstance(wf.get("nodes"), list) and "links" in wf:
        return False, "检测到 ComfyUI 编辑器格式 JSON（含 nodes/links 数组），请在 ComfyUI 菜单选择「Export (API)」导出 API 格式 JSON"
    node_count = sum(1 for v in wf.values() if isinstance(v, dict) and v.get("class_type"))
    if node_count == 0:
        return False, "未在 JSON 中检测到包含 class_type 的 ComfyUI API 节点"
    return True, f"{node_count} nodes"


def _episode_folder_name(ep_id: str, ep_title: str = "") -> str:
    sid = _safe_name(ep_id, "E01", max_len=24)
    stitle = _safe_name(ep_title, "", max_len=32) if ep_title else ""
    if stitle and stitle.lower() != sid.lower():
        return f"{sid}_{stitle}"
    return sid


def _ensure_episode_dirs(ep_id: str, ep_title: str = "") -> dict:
    """
    Two-level / multi-level episode directory layout under <ComfyUI_output>/ScriptPack_Studio/episodes/:
      Level 1: <EP_ID>_<Title>/
      Level 2:
        01_script/   (episode_state.json, raw_script.txt, script_pack.json, h3_pack.txt)
        02_refs/     (character/, prop/, env/)
        03_clips/    (per-shot clip videos, manifest.json, storyboard.json)
        04_film/     (final assembled episode mp4)
    """
    os.makedirs(EPISODES_DIR, exist_ok=True)
    sid = _safe_name(ep_id, "E01", max_len=24)
    desired_name = _episode_folder_name(ep_id, ep_title)
    desired_path = os.path.join(EPISODES_DIR, desired_name)

    ep_path = desired_path
    if not os.path.isdir(desired_path):
        try:
            for entry in os.listdir(EPISODES_DIR):
                full = os.path.join(EPISODES_DIR, entry)
                if not os.path.isdir(full):
                    continue
                if entry == sid or entry.startswith(sid + "_"):
                    if desired_name != entry and not os.path.exists(desired_path):
                        try:
                            os.rename(full, desired_path)
                            ep_path = desired_path
                        except Exception:
                            ep_path = full
                    else:
                        ep_path = full
                    break
        except Exception:
            pass

    dirs = {
        "root": ep_path,
        "folder_name": os.path.basename(ep_path),
        "script": os.path.join(ep_path, "01_script"),
        "refs": os.path.join(ep_path, "02_refs"),
        "refs_character": os.path.join(ep_path, "02_refs", "character"),
        "refs_prop": os.path.join(ep_path, "02_refs", "prop"),
        "refs_env": os.path.join(ep_path, "02_refs", "env"),
        "clips": os.path.join(ep_path, "03_clips"),
        "film": os.path.join(ep_path, "04_film"),
    }
    for k, d in dirs.items():
        if k != "folder_name":
            os.makedirs(d, exist_ok=True)
    return dirs


def _find_ffmpeg() -> str:
    exe = shutil.which("ffmpeg")
    if exe:
        return exe
    try:
        import imageio_ffmpeg
        exe = imageio_ffmpeg.get_ffmpeg_exe()
        if exe and os.path.isfile(exe):
            return exe
    except Exception:
        pass
    return ""


def _find_sibling_audio(video_path: str) -> str:
    if not video_path or not os.path.isfile(video_path):
        return ""
    stem, _ = os.path.splitext(video_path)
    for ext in (".wav", ".flac", ".mp3", ".m4a", ".aac"):
        cand = stem + ext
        if os.path.isfile(cand):
            return cand
    return ""


def _video_has_audio(video_path: str, ffmpeg_bin: str) -> bool:
    if not ffmpeg_bin or not video_path or not os.path.isfile(video_path):
        return False
    try:
        proc = subprocess.run([ffmpeg_bin, "-i", video_path], stdout=subprocess.PIPE, stderr=subprocess.PIPE, timeout=10)
        err_txt = proc.stderr.decode("utf-8", errors="ignore")
        return bool(re.search(r"Stream #\d+:\d+.*Audio:", err_txt))
    except Exception:
        return False


def _ensure_av_preview(video_path: str) -> tuple:
    if not video_path or not os.path.isfile(video_path):
        return ("", False)
    audio_path = _find_sibling_audio(video_path)
    ffmpeg_bin = _find_ffmpeg()
    if not audio_path:
        return (video_path, _video_has_audio(video_path, ffmpeg_bin))
    if not ffmpeg_bin:
        return (video_path, False)
    os.makedirs(PREVIEW_CACHE_DIR, exist_ok=True)
    key = hashlib.md5(f"{os.path.abspath(video_path)}|{os.path.abspath(audio_path)}".encode("utf-8")).hexdigest()[:16]
    out_mp4 = os.path.join(PREVIEW_CACHE_DIR, f"{key}_av.mp4")
    src_mtime = max(os.path.getmtime(video_path), os.path.getmtime(audio_path))
    if os.path.isfile(out_mp4) and os.path.getmtime(out_mp4) >= src_mtime and os.path.getsize(out_mp4) > 1024:
        return (out_mp4, True)
    tmp_mp4 = out_mp4 + ".tmp.mp4"
    cmd = [
        ffmpeg_bin, "-y", "-i", video_path, "-i", audio_path,
        "-map", "0:v:0", "-map", "1:a:0",
        "-c:v", "libx264", "-pix_fmt", "yuv420p", "-preset", "veryfast", "-crf", "18",
        "-c:a", "aac", "-b:a", "192k", "-ar", "48000", "-ac", "2",
        "-shortest", "-movflags", "+faststart", tmp_mp4,
    ]
    try:
        r = subprocess.run(cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE, timeout=180)
        if r.returncode == 0 and os.path.isfile(tmp_mp4) and os.path.getsize(tmp_mp4) > 1024:
            os.replace(tmp_mp4, out_mp4)
            return (out_mp4, True)
    except Exception:
        pass
    finally:
        if os.path.isfile(tmp_mp4):
            try:
                os.remove(tmp_mp4)
            except Exception:
                pass
    return (video_path, False)


def _is_within_dir(child: str, parent: str) -> bool:
    try:
        child_real = os.path.normcase(os.path.realpath(child))
        parent_real = os.path.normcase(os.path.realpath(parent))
        return os.path.commonpath([child_real, parent_real]) == parent_real
    except Exception:
        return False


def _resolve_comfy_media_path(url_or_path: str) -> str:
    if not url_or_path or not isinstance(url_or_path, str):
        return ""
    s = url_or_path.strip()
    if s.startswith("data:"):
        return ""
    if "/scriptpack_studio/api/media/preview?" in s:
        try:
            parsed = urllib.parse.urlparse(s)
            qs = urllib.parse.parse_qs(parsed.query)
            inner = (qs.get("src") or [""])[0]
            if inner:
                return _resolve_comfy_media_path(inner)
        except Exception:
            return ""
    if "/view?" in s or s.startswith("/view?"):
        try:
            parsed = urllib.parse.urlparse(s)
            qs = urllib.parse.parse_qs(parsed.query)
            fn = (qs.get("filename") or [""])[0]
            sf = (qs.get("subfolder") or [""])[0]
            tp = (qs.get("type") or ["output"])[0].lower()
            if not fn:
                return ""
            base = COMFY_DIRS.get(tp, OUTPUT_DIR)
            cand = os.path.normpath(os.path.join(base, sf, fn)) if sf else os.path.normpath(os.path.join(base, fn))
            if _is_within_dir(cand, base) and os.path.isfile(cand):
                return cand
        except Exception:
            return ""
    if "/h3/file?" in s or s.startswith("/h3/file?"):
        try:
            parsed = urllib.parse.urlparse(s)
            qs = urllib.parse.parse_qs(parsed.query)
            sess = (qs.get("session") or [""])[0]
            fn = (qs.get("file") or [""])[0]
            if sess and fn:
                h3_root = os.path.join(OUTPUT_DIR, "h3_continuous")
                cand = os.path.normpath(os.path.join(h3_root, sess, fn))
                if _is_within_dir(cand, h3_root) and os.path.isfile(cand):
                    return cand
        except Exception:
            return ""
    if os.path.isfile(s):
        return s
    return ""


def _copy_if_changed(src: str, dst: str) -> bool:
    if not src or not os.path.isfile(src):
        return False
    src_abs = os.path.abspath(src)
    dst_abs = os.path.abspath(dst)
    if src_abs.lower() == dst_abs.lower():
        return False
    os.makedirs(os.path.dirname(dst_abs), exist_ok=True)
    if os.path.isfile(dst_abs):
        try:
            s_st = os.stat(src_abs)
            d_st = os.stat(dst_abs)
            if s_st.st_size == d_st.st_size and d_st.st_mtime >= s_st.st_mtime - 1:
                return False
        except Exception:
            pass
    shutil.copy2(src_abs, dst_abs)
    return True


def _save_data_url_image(data_url: str, dst_no_ext: str) -> str:
    m = re.match(r"^data:image/([a-zA-Z0-9+.\-]+);base64,(.+)$", data_url.strip(), re.S)
    if not m:
        return ""
    ext = m.group(1).lower().replace("jpeg", "jpg")
    if ext not in ("png", "jpg", "webp", "gif"):
        ext = "png"
    dst = f"{dst_no_ext}.{ext}"
    if os.path.isfile(dst) and os.path.getsize(dst) > 64:
        return dst
    try:
        raw = base64.b64decode(m.group(2))
        os.makedirs(os.path.dirname(dst), exist_ok=True)
        with open(dst, "wb") as f:
            f.write(raw)
        return dst
    except Exception:
        return ""


def _collect_episode_to_disk(
    ep_id: str,
    ep_obj: dict,
    all_assets: list,
    style_lock: str = "",
    extra_files: dict = None,
    collect_media: bool = True,
) -> dict:
    ep_title = str(ep_obj.get("title") or "")
    dirs = _ensure_episode_dirs(ep_id, ep_title)
    stats = {"episode_id": ep_id, "folder": dirs["folder_name"], "path": dirs["root"], "copied_refs": 0, "copied_clips": 0, "copied_films": 0}

    ep_meta = {
        "episode_id": ep_id,
        "title": ep_title,
        "updated_at": _now_iso(),
        "h3SessionName": ep_obj.get("h3SessionName") or f"ScriptPack_{ep_id}",
        "style_lock": style_lock,
        "picSlots": ep_obj.get("picSlots") or {},
        "filmFilename": ep_obj.get("filmFilename") or "",
        "filmVideoUrl": ep_obj.get("filmVideoUrl") or "",
        "clips": ep_obj.get("clips") or [],
    }
    _atomic_write_json(os.path.join(dirs["script"], "episode_state.json"), ep_meta)

    raw_script = ep_obj.get("rawScript")
    if isinstance(raw_script, str):
        _atomic_write_text(os.path.join(dirs["script"], "raw_script.txt"), raw_script)

    if isinstance(extra_files, dict):
        if extra_files.get("script_pack"):
            _atomic_write_json(os.path.join(dirs["script"], "script_pack.json"), extra_files["script_pack"])
        if isinstance(extra_files.get("h3_pack"), str) and extra_files["h3_pack"].strip():
            _atomic_write_text(os.path.join(dirs["script"], "h3_pack.txt"), extra_files["h3_pack"])

    if not collect_media:
        return stats

    asset_map = {str(a.get("id")): a for a in (all_assets or []) if isinstance(a, dict) and a.get("id")}
    needed_pairs = set()
    for clip in (ep_obj.get("clips") or []):
        if not isinstance(clip, dict):
            continue
        for ref in (clip.get("refs") or []):
            if not isinstance(ref, str):
                continue
            if "@" in ref:
                aid, vname = ref.split("@", 1)
            else:
                aid = ref
                aobj = asset_map.get(aid)
                vname = (aobj.get("activeVariant") if aobj else "默认") or "默认"
            if aid in asset_map:
                needed_pairs.add((aid, vname))

    pic_slots = ep_obj.get("picSlots") or {}
    if isinstance(pic_slots, dict):
        for ref in pic_slots.values():
            if isinstance(ref, str) and ref:
                aid, vname = ref.split("@", 1) if "@" in ref else (ref, "")
                if aid in asset_map:
                    needed_pairs.add((aid, vname or asset_map[aid].get("activeVariant") or "默认"))

    if not needed_pairs:
        for a in (all_assets or []):
            if isinstance(a, dict) and a.get("id"):
                needed_pairs.add((str(a["id"]), str(a.get("activeVariant") or "默认")))

    for aid, vname in sorted(needed_pairs):
        asset = asset_map.get(aid)
        if not asset:
            continue
        vdata = asset.get("variantData") or {}
        rec = vdata.get(vname) or (next(iter(vdata.values())) if vdata else None)
        if not isinstance(rec, dict):
            continue
        img_ref = rec.get("image") or ""
        atype = asset.get("type") if asset.get("type") in ("character", "prop", "env") else "prop"
        target_dir = dirs.get(f"refs_{atype}", dirs["refs"])
        base_fn = f"{_safe_name(aid, 'asset', 24)}_{_safe_name(asset.get('name') or aid, 'ref', 28)}_{_safe_name(vname, 'default', 20)}"

        src_path = _resolve_comfy_media_path(img_ref)
        if src_path:
            ext = os.path.splitext(src_path)[1] or ".png"
            dst_path = os.path.join(target_dir, base_fn + ext)
            if _copy_if_changed(src_path, dst_path):
                stats["copied_refs"] += 1
        elif isinstance(img_ref, str) and img_ref.startswith("data:image/"):
            saved = _save_data_url_image(img_ref, os.path.join(target_dir, base_fn))
            if saved:
                stats["copied_refs"] += 1

    session_name = str(ep_obj.get("h3SessionName") or f"ScriptPack_{ep_id}")
    h3_sess_dir = os.path.join(OUTPUT_DIR, "h3_continuous", session_name)
    if os.path.isdir(h3_sess_dir):
        try:
            for fn in sorted(os.listdir(h3_sess_dir)):
                low = fn.lower()
                src = os.path.join(h3_sess_dir, fn)
                if not os.path.isfile(src):
                    continue
                if (low.startswith("seg_") and low.endswith(".mp4") and ".tail." not in low) or low in ("manifest.json", "storyboard.json"):
                    if _copy_if_changed(src, os.path.join(dirs["clips"], fn)):
                        stats["copied_clips"] += 1
                elif low == f"{session_name.lower()}.mp4":
                    if _copy_if_changed(src, os.path.join(dirs["film"], fn)):
                        stats["copied_films"] += 1
        except Exception:
            pass

    for clip in (ep_obj.get("clips") or []):
        if not isinstance(clip, dict):
            continue
        vurl = clip.get("videoUrl") or ""
        src = _resolve_comfy_media_path(vurl)
        if src:
            fn = os.path.basename(src)
            if _copy_if_changed(src, os.path.join(dirs["clips"], fn)):
                stats["copied_clips"] += 1

    film_url = ep_obj.get("filmVideoUrl") or ""
    film_src = _resolve_comfy_media_path(film_url)
    if film_src:
        if _copy_if_changed(film_src, os.path.join(dirs["film"], os.path.basename(film_src))):
            stats["copied_films"] += 1

    legacy_video_dir = os.path.join(OUTPUT_DIR, "video")
    if os.path.isdir(legacy_video_dir):
        prefix = f"ScriptPack_{ep_id}".lower()
        try:
            for fn in sorted(os.listdir(legacy_video_dir)):
                if fn.lower().startswith(prefix) and fn.lower().endswith((".mp4", ".mov", ".webm", ".mkv")):
                    src = os.path.join(legacy_video_dir, fn)
                    if _copy_if_changed(src, os.path.join(dirs["film"], fn)):
                        stats["copied_films"] += 1
        except Exception:
            pass

    return stats


def _count_files_recursive(path: str) -> tuple:
    count = 0
    total_bytes = 0
    if not os.path.isdir(path):
        return 0, 0
    for root, _, files in os.walk(path):
        for fn in files:
            if fn.startswith("."):
                continue
            count += 1
            try:
                total_bytes += os.path.getsize(os.path.join(root, fn))
            except Exception:
                pass
    return count, total_bytes


def _scan_episodes_tree() -> list:
    items = []
    if not os.path.isdir(EPISODES_DIR):
        return items
    for entry in sorted(os.listdir(EPISODES_DIR)):
        ep_root = os.path.join(EPISODES_DIR, entry)
        if not os.path.isdir(ep_root):
            continue
        c_script, b_script = _count_files_recursive(os.path.join(ep_root, "01_script"))
        c_refs, b_refs = _count_files_recursive(os.path.join(ep_root, "02_refs"))
        c_clips, b_clips = _count_files_recursive(os.path.join(ep_root, "03_clips"))
        c_film, b_film = _count_files_recursive(os.path.join(ep_root, "04_film"))
        total_bytes = b_script + b_refs + b_clips + b_film
        ep_state = _read_json_safe(os.path.join(ep_root, "01_script", "episode_state.json")) or {}
        items.append({
            "folder": entry,
            "episode_id": ep_state.get("episode_id") or entry.split("_", 1)[0],
            "title": ep_state.get("title") or (entry.split("_", 1)[1] if "_" in entry else ""),
            "updated_at": ep_state.get("updated_at") or "",
            "path": ep_root,
            "counts": {
                "script": c_script,
                "refs": c_refs,
                "clips": c_clips,
                "film": c_film,
            },
            "total_size_mb": round(total_bytes / (1024 * 1024), 2),
        })
    return items


def _detect_nodes() -> dict:
    flags = {
        "marquee_director": False,
        "ltx": False,
        "wan": False,
        "hunyuan": False,
        "vhs_video": False,
        "save_video": False,
        "text_generate_v2": False,
    }
    try:
        import nodes
        keys = [k.lower() for k in (getattr(nodes, "NODE_CLASS_MAPPINGS", {}) or {}).keys()]
        flags["marquee_director"] = any("marquee" in k or "h3director" in k or "h3promptpackparser" in k for k in keys)
        flags["ltx"] = any("ltx" in k for k in keys)
        flags["wan"] = any("wanvideo" in k or "wan_" in k or "wanimagetovideo" in k for k in keys)
        flags["hunyuan"] = any("hunyuan" in k for k in keys)
        flags["vhs_video"] = any("vhs_videocombine" in k for k in keys)
        flags["save_video"] = any("savevideo" in k for k in keys)
        flags["text_generate_v2"] = any(k == "textgeneratev2" for k in keys)
    except Exception:
        pass
    return flags


def _get_local_models() -> dict:
    try:
        import folder_paths
    except Exception:
        return {"checkpoints": [], "diffusion_models": [], "loras": [], "all_models": []}

    def safe_list(kind: str):
        try:
            return sorted(list(folder_paths.get_filename_list(kind)))
        except Exception:
            return []

    ckpts = safe_list("checkpoints")
    diff_models = sorted(set(safe_list("diffusion_models") + safe_list("unet")))
    loras = safe_list("loras")
    all_models = sorted(set(ckpts + diff_models))
    return {
        "checkpoints": ckpts,
        "diffusion_models": diff_models,
        "loras": loras,
        "all_models": all_models,
    }


def _load_custom_registry() -> dict:
    reg = _read_json_safe(CUSTOM_WF_REGISTRY)
    return reg if isinstance(reg, dict) else {}


def _save_custom_registry(reg: dict) -> None:
    _atomic_write_json(CUSTOM_WF_REGISTRY, reg)


def _load_all_workflows() -> list:
    """Load both bundled workflows in workflows/ and user-imported workflows in workflows/custom/."""
    items = []
    idx = 0

    if os.path.isdir(WORKFLOWS_DIR):
        for fn in sorted(os.listdir(WORKFLOWS_DIR)):
            if not fn.lower().endswith(".json") or fn.startswith("_"):
                continue
            full = os.path.join(WORKFLOWS_DIR, fn)
            if not os.path.isfile(full):
                continue
            wf = _read_json_safe(full)
            ok, _ = _is_valid_api_workflow(wf)
            if not ok:
                continue
            idx += 1
            items.append({
                "id": f"wf_{idx}",
                "filename": fn,
                "display_name": FRIENDLY_WF_NAMES.get(fn, os.path.splitext(fn)[0]),
                "is_custom": False,
                "track": None,
                "custom_bindings": None,
                "workflow": wf,
            })

    reg = _load_custom_registry()
    if os.path.isdir(CUSTOM_WORKFLOWS_DIR):
        for fn in sorted(os.listdir(CUSTOM_WORKFLOWS_DIR)):
            if not fn.lower().endswith(".json") or fn.startswith("_"):
                continue
            full = os.path.join(CUSTOM_WORKFLOWS_DIR, fn)
            if not os.path.isfile(full):
                continue
            wf = _read_json_safe(full)
            ok, _ = _is_valid_api_workflow(wf)
            if not ok:
                continue
            meta = reg.get(fn) if isinstance(reg.get(fn), dict) else {}
            idx += 1
            items.append({
                "id": meta.get("id") or f"custom_{os.path.splitext(fn)[0]}",
                "filename": fn,
                "display_name": meta.get("display_name") or os.path.splitext(fn)[0],
                "is_custom": True,
                "track": meta.get("track"),
                "custom_bindings": meta.get("bindings"),
                "workflow": wf,
            })

    return items


def _open_path_in_os(target: str) -> None:
    sys_name = platform.system()
    if sys_name == "Windows" and hasattr(os, "startfile"):
        os.startfile(target)
    elif sys_name == "Darwin":
        subprocess.Popen(["open", target])
    else:
        subprocess.Popen(["xdg-open", target])


if PromptServer is not None and getattr(PromptServer, "instance", None) is not None:
    routes = PromptServer.instance.routes

    @routes.get("/scriptpack_studio")
    @routes.get("/scriptpack_studio/")
    async def serve_scriptpack_studio(request):
        if not os.path.isfile(STUDIO_HTML):
            return web.Response(status=404, text="studio.html not found in ComfyUI_ScriptPack_Studio/web/")
        return web.FileResponse(STUDIO_HTML, headers={"Cache-Control": "no-store, no-cache, must-revalidate, max-age=0", "Pragma": "no-cache"})

    @routes.get("/scriptpack_studio/api/status")
    async def scriptpack_status(request):
        packs = sorted(set(
            [f for f in os.listdir(PACKS_DIR) if f.endswith(".json")] +
            ([f for f in os.listdir(SHARED_PACKS_DIR) if f.endswith(".json")] if os.path.isdir(SHARED_PACKS_DIR) else [])
        ))
        node_flags = _detect_nodes()
        local_models = _get_local_models()
        all_wfs = _load_all_workflows()
        ws = _read_json_safe(WORKSPACE_STATE_FILE) or _read_json_safe(WORKSPACE_BACKUP_FILE)
        return web.json_response({
            "ok": True,
            "plugin": "ComfyUI_ScriptPack_Studio",
            "version": "1.6.0",
            "llm_config": _load_llm_config(),
            "output_root": OUTPUT_DIR,
            "input_root": COMFY_DIRS["input"],
            "studio_root": STUDIO_ROOT,
            "episodes_root": EPISODES_DIR,
            "has_workspace_state": isinstance(ws, dict),
            "workspace_saved_at": ws.get("savedAt") if isinstance(ws, dict) else None,
            "episodes_tree": _scan_episodes_tree(),
            "marquee_director_detected": node_flags["marquee_director"],
            "detected_nodes": node_flags,
            "local_models": local_models,
            "bundled_workflows": all_wfs,
            "saved_packs": packs,
        })

    @routes.get("/scriptpack_studio/api/workspace")
    async def get_workspace_state(request):
        data = _read_json_safe(WORKSPACE_STATE_FILE)
        source = "primary"
        if not isinstance(data, dict):
            data = _read_json_safe(WORKSPACE_BACKUP_FILE)
            source = "backup" if isinstance(data, dict) else "none"
        return web.json_response({
            "ok": True,
            "exists": isinstance(data, dict),
            "source": source,
            "studio_root": STUDIO_ROOT,
            "data": data,
            "episodes_tree": _scan_episodes_tree(),
        })

    @routes.post("/scriptpack_studio/api/workspace")
    async def save_workspace_state(request):
        try:
            payload = await request.json()
        except Exception:
            return web.json_response({"ok": False, "error": "Invalid JSON body"}, status=400)
        if not isinstance(payload, dict):
            return web.json_response({"ok": False, "error": "Payload must be a JSON object"}, status=400)

        state_data = payload.get("state") if isinstance(payload.get("state"), dict) else payload
        extra_by_ep = payload.get("episodeFiles") if isinstance(payload.get("episodeFiles"), dict) else {}
        collect_media = bool(payload.get("collectMedia", False))
        collect_ep_id = payload.get("collectEpisodeId")

        state_data["savedAt"] = state_data.get("savedAt") or int(datetime.datetime.now().timestamp() * 1000)
        state_data["savedAtText"] = _now_iso()
        state_data["studioRoot"] = STUDIO_ROOT

        try:
            _atomic_write_json(WORKSPACE_STATE_FILE, state_data, backup_path=WORKSPACE_BACKUP_FILE)
        except Exception as e:
            return web.json_response({"ok": False, "error": f"Failed to write workspace_state.json: {e}"}, status=500)

        # Keep llm_config.json in sync whenever workspace auto-saves llmConfig (never overwrite newer disk config)
        llm_cfg_in_state = state_data.get("llmConfig")
        if isinstance(llm_cfg_in_state, dict):
            try:
                _save_llm_config(llm_cfg_in_state, preserve_newer=True)
            except Exception:
                pass

        episodes = state_data.get("episodes") if isinstance(state_data.get("episodes"), dict) else {}
        all_assets = state_data.get("assets") if isinstance(state_data.get("assets"), list) else []
        style_lock = str(state_data.get("styleLock") or "")

        def _run_sync():
            items = []
            for ep_id, ep_obj in episodes.items():
                if not isinstance(ep_obj, dict):
                    continue
                should_collect = collect_media or (collect_ep_id and str(collect_ep_id) == str(ep_id))
                try:
                    st = _collect_episode_to_disk(
                        str(ep_id),
                        ep_obj,
                        all_assets,
                        style_lock=style_lock,
                        extra_files=extra_by_ep.get(ep_id),
                        collect_media=should_collect,
                    )
                    items.append(st)
                except Exception as e:
                    items.append({"episode_id": str(ep_id), "error": str(e)})
            return items, _scan_episodes_tree()

        loop = asyncio.get_event_loop()
        synced, tree = await loop.run_in_executor(None, _run_sync)

        return web.json_response({
            "ok": True,
            "savedAt": state_data["savedAt"],
            "savedAtText": state_data["savedAtText"],
            "studio_root": STUDIO_ROOT,
            "workspace_file": WORKSPACE_STATE_FILE,
            "synced": synced,
            "episodes_tree": tree,
        })

    @routes.delete("/scriptpack_studio/api/workspace")
    async def delete_workspace_state(request):
        try:
            if os.path.isfile(WORKSPACE_STATE_FILE):
                shutil.copy2(WORKSPACE_STATE_FILE, WORKSPACE_BACKUP_FILE)
                os.remove(WORKSPACE_STATE_FILE)
        except Exception as e:
            return web.json_response({"ok": False, "error": str(e)}, status=500)
        return web.json_response({"ok": True, "studio_root": STUDIO_ROOT})

    @routes.get("/scriptpack_studio/api/episodes/tree")
    async def get_episodes_tree(request):
        return web.json_response({
            "ok": True,
            "studio_root": STUDIO_ROOT,
            "episodes_root": EPISODES_DIR,
            "episodes_tree": _scan_episodes_tree(),
        })

    @routes.post("/scriptpack_studio/api/episodes/{ep_id}/collect")
    async def collect_episode_assets(request):
        ep_id_req = request.match_info.get("ep_id", "all")
        try:
            body = await request.json()
        except Exception:
            body = {}
        state_data = body.get("state") if isinstance(body, dict) and isinstance(body.get("state"), dict) else _read_json_safe(WORKSPACE_STATE_FILE)
        extra_by_ep = body.get("episodeFiles") if isinstance(body, dict) and isinstance(body.get("episodeFiles"), dict) else {}
        if not isinstance(state_data, dict):
            return web.json_response({"ok": False, "error": "No workspace state available to collect"}, status=400)

        episodes = state_data.get("episodes") if isinstance(state_data.get("episodes"), dict) else {}
        all_assets = state_data.get("assets") if isinstance(state_data.get("assets"), list) else []
        style_lock = str(state_data.get("styleLock") or "")

        targets = list(episodes.items()) if ep_id_req == "all" else [(ep_id_req, episodes.get(ep_id_req))]

        def _run_collect():
            items = []
            for eid, ep_obj in targets:
                if not isinstance(ep_obj, dict):
                    continue
                st = _collect_episode_to_disk(
                    str(eid),
                    ep_obj,
                    all_assets,
                    style_lock=style_lock,
                    extra_files=extra_by_ep.get(eid),
                    collect_media=True,
                )
                items.append(st)
            return items, _scan_episodes_tree()

        loop = asyncio.get_event_loop()
        results, tree = await loop.run_in_executor(None, _run_collect)

        return web.json_response({
            "ok": True,
            "studio_root": STUDIO_ROOT,
            "results": results,
            "episodes_tree": tree,
        })

    @routes.post("/scriptpack_studio/api/workspace/open_folder")
    async def open_studio_folder(request):
        try:
            body = await request.json()
        except Exception:
            body = {}
        ep_id = (body.get("episode_id") or "").strip() if isinstance(body, dict) else ""
        target = STUDIO_ROOT
        if ep_id and os.path.isdir(EPISODES_DIR):
            sid = _safe_name(ep_id, "", max_len=24)
            for entry in os.listdir(EPISODES_DIR):
                full = os.path.join(EPISODES_DIR, entry)
                if os.path.isdir(full) and (entry == sid or entry.startswith(sid + "_")):
                    target = full
                    break
        os.makedirs(target, exist_ok=True)
        try:
            _open_path_in_os(target)
            return web.json_response({"ok": True, "path": target})
        except Exception as e:
            return web.json_response({"ok": False, "error": str(e), "path": target}, status=500)

    @routes.get("/scriptpack_studio/api/models")
    async def scriptpack_models(request):
        return web.json_response({"ok": True, "local_models": _get_local_models(), "detected_nodes": _detect_nodes()})

    @routes.get("/scriptpack_studio/api/workflows")
    async def scriptpack_workflows(request):
        return web.json_response({"ok": True, "workflows": _load_all_workflows()})

    @routes.post("/scriptpack_studio/api/workflows")
    async def save_custom_workflow(request):
        try:
            payload = await request.json()
        except Exception:
            return web.json_response({"ok": False, "error": "Invalid JSON body"}, status=400)
        if not isinstance(payload, dict):
            return web.json_response({"ok": False, "error": "Payload must be a JSON object"}, status=400)

        wf = payload.get("workflow")
        ok, msg = _is_valid_api_workflow(wf)
        if not ok:
            return web.json_response({"ok": False, "error": msg}, status=400)

        display_name = str(payload.get("display_name") or payload.get("name") or "自定义工作流").strip()
        raw_fn = payload.get("filename") or f"{_safe_name(display_name, 'custom_wf', 40)}.json"
        safe_fn = _safe_pack_name(raw_fn)
        track = str(payload.get("track") or "character")
        wf_id = str(payload.get("id") or f"custom_{os.path.splitext(safe_fn)[0]}")
        bindings = payload.get("bindings") if isinstance(payload.get("bindings"), dict) else None

        os.makedirs(CUSTOM_WORKFLOWS_DIR, exist_ok=True)
        target = os.path.join(CUSTOM_WORKFLOWS_DIR, safe_fn)
        _atomic_write_json(target, wf)
        try:
            _atomic_write_json(os.path.join(SHARED_WORKFLOWS_DIR, safe_fn), wf)
        except Exception:
            pass

        reg = _load_custom_registry()
        reg[safe_fn] = {
            "id": wf_id,
            "filename": safe_fn,
            "display_name": display_name,
            "track": track,
            "bindings": bindings,
            "updated_at": _now_iso(),
        }
        _save_custom_registry(reg)

        return web.json_response({
            "ok": True,
            "id": wf_id,
            "filename": safe_fn,
            "display_name": display_name,
            "track": track,
            "path": target,
            "workflows": _load_all_workflows(),
        })

    @routes.delete("/scriptpack_studio/api/workflows/{filename}")
    async def delete_custom_workflow(request):
        raw_fn = request.match_info.get("filename", "")
        safe_fn = _safe_pack_name(raw_fn)
        target = os.path.join(CUSTOM_WORKFLOWS_DIR, safe_fn)
        removed = False
        if os.path.isfile(target):
            try:
                os.remove(target)
                removed = True
            except Exception as e:
                return web.json_response({"ok": False, "error": str(e)}, status=500)
        shared_target = os.path.join(SHARED_WORKFLOWS_DIR, safe_fn)
        if os.path.isfile(shared_target):
            try:
                os.remove(shared_target)
            except Exception:
                pass
        reg = _load_custom_registry()
        if safe_fn in reg:
            del reg[safe_fn]
            _save_custom_registry(reg)
            removed = True
        return web.json_response({"ok": True, "removed": removed, "filename": safe_fn, "workflows": _load_all_workflows()})

    @routes.get("/scriptpack_studio/api/packs")
    async def list_scriptpacks(request):
        packs = sorted(set(
            [f for f in os.listdir(PACKS_DIR) if f.endswith(".json")] +
            ([f for f in os.listdir(SHARED_PACKS_DIR) if f.endswith(".json")] if os.path.isdir(SHARED_PACKS_DIR) else [])
        ))
        return web.json_response({"ok": True, "packs": packs})

    @routes.get("/scriptpack_studio/api/packs/{name}")
    async def get_scriptpack(request):
        safe_name = _safe_pack_name(request.match_info.get("name", ""))
        target = os.path.join(SHARED_PACKS_DIR, safe_name)
        if not os.path.isfile(target):
            target = os.path.join(PACKS_DIR, safe_name)
        if not os.path.isfile(target):
            return web.json_response({"ok": False, "error": "Pack not found"}, status=404)
        try:
            with open(target, "r", encoding="utf-8") as f:
                data = json.load(f)
        except Exception as e:
            return web.json_response({"ok": False, "error": f"Pack JSON 读取失败：{e}"}, status=500)
        return web.json_response({"ok": True, "filename": safe_name, "data": data})

    @routes.post("/scriptpack_studio/api/packs")
    async def save_scriptpack(request):
        try:
            payload = await request.json()
        except Exception:
            return web.json_response({"ok": False, "error": "Invalid JSON body"}, status=400)
        safe_name = _safe_pack_name(payload.get("filename", "script_pack.json"))
        data = payload.get("data", payload)
        target = os.path.join(SHARED_PACKS_DIR, safe_name)
        _atomic_write_json(target, data)
        return web.json_response({"ok": True, "filename": safe_name, "path": target})

    @routes.get("/scriptpack_studio/api/llm/config")
    async def get_llm_config(request):
        return web.json_response({"ok": True, "config": _load_llm_config(), "path": LLM_CONFIG_FILE})

    @routes.post("/scriptpack_studio/api/llm/config")
    async def post_llm_config(request):
        try:
            payload = await request.json()
        except Exception:
            return web.json_response({"ok": False, "error": "无效的 JSON 请求体"}, status=400)
        cfg = _save_llm_config(payload.get("config", payload) if isinstance(payload, dict) else {})
        # Sync llmConfig into workspace_state.json as well so both files never diverge
        ws_data = _read_json_safe(WORKSPACE_STATE_FILE)
        if isinstance(ws_data, dict):
            ws_data["llmConfig"] = cfg
            ws_data["savedAt"] = max(int(ws_data.get("savedAt") or 0), int(cfg.get("updatedAt") or 0))
            try:
                _atomic_write_json(WORKSPACE_STATE_FILE, ws_data, backup_path=WORKSPACE_BACKUP_FILE)
            except Exception:
                pass
        return web.json_response({"ok": True, "config": cfg, "path": LLM_CONFIG_FILE})

    @routes.post("/scriptpack_studio/api/llm/models")
    async def list_llm_models(request):
        try:
            payload = await request.json()
        except Exception:
            payload = {}
        saved = _load_llm_config()
        base_url = _normalize_llm_base_url(payload.get("base_url") or saved.get("base_url", ""))
        api_key = str(payload.get("api_key") if payload.get("api_key") is not None else saved.get("api_key", "")).strip()
        if not base_url:
            return web.json_response({"ok": False, "error": "请先填写 API Base URL"}, status=400)
        headers = {"Accept": "application/json"}
        if api_key:
            headers["Authorization"] = f"Bearer {api_key}"
        t0 = time.time()
        models = []
        last_err = ""
        timeout = aiohttp.ClientTimeout(total=15)
        try:
            async with aiohttp.ClientSession(timeout=timeout) as session:
                models_url = f"{base_url}/models"
                try:
                    async with session.get(models_url, headers=headers) as resp:
                        if resp.status == 200:
                            j = await resp.json(content_type=None)
                            data_list = j.get("data") if isinstance(j, dict) else (j if isinstance(j, list) else [])
                            for item in (data_list or []):
                                mid = item.get("id") if isinstance(item, dict) else str(item)
                                if mid:
                                    models.append(str(mid))
                        else:
                            txt = (await resp.text())[:240]
                            last_err = f"HTTP {resp.status}: {txt}"
                except Exception as e:
                    last_err = str(e)
                # Ollama native fallback (/api/tags)
                if not models:
                    parsed = urllib.parse.urlparse(base_url)
                    if parsed.scheme and parsed.netloc:
                        ollama_url = f"{parsed.scheme}://{parsed.netloc}/api/tags"
                        try:
                            async with session.get(ollama_url) as resp2:
                                if resp2.status == 200:
                                    j2 = await resp2.json(content_type=None)
                                    for item in (j2.get("models") or []):
                                        name = item.get("name") or item.get("model")
                                        if name:
                                            models.append(str(name))
                        except Exception:
                            pass
        except Exception as e:
            last_err = str(e)
        latency_ms = int((time.time() - t0) * 1000)
        models = sorted(dict.fromkeys(models))
        if not models and last_err:
            return web.json_response({"ok": False, "error": f"无法拉取模型列表：{last_err}", "latency_ms": latency_ms}, status=502)
        return web.json_response({"ok": True, "models": models, "count": len(models), "latency_ms": latency_ms})

    @routes.post("/scriptpack_studio/api/llm/chat")
    async def proxy_llm_chat(request):
        try:
            payload = await request.json()
        except Exception:
            return web.json_response({"ok": False, "error": "无效的 JSON 请求体"}, status=400)
        saved = _load_llm_config()
        base_url = _normalize_llm_base_url(payload.get("base_url") or saved.get("base_url", ""))
        api_key = str(payload.get("api_key") if payload.get("api_key") is not None else saved.get("api_key", "")).strip()
        model = str(payload.get("model") or saved.get("model", "")).strip()
        messages = payload.get("messages")
        if not base_url:
            return web.json_response({"ok": False, "error": "未配置 API Base URL，请前往「工作流与模型 → AI 润色模型」填写"}, status=400)
        if not model:
            return web.json_response({"ok": False, "error": "未填写模型名称 Model"}, status=400)
        if not isinstance(messages, list) or not messages:
            return web.json_response({"ok": False, "error": "messages 不能为空"}, status=400)
        raw_temp = payload.get("temperature", saved.get("temperature", 0.65))
        raw_max_tok = payload.get("max_tokens", saved.get("max_tokens", 2048))
        try:
            safe_temp = max(0.0, min(2.0, float(raw_temp)))
        except Exception:
            safe_temp = 0.65
        try:
            safe_max_tok = max(64, min(8192, int(raw_max_tok)))
        except Exception:
            safe_max_tok = 2048
        req_body = {
            "model": model,
            "messages": messages,
            "temperature": safe_temp,
            "max_tokens": safe_max_tok,
            "stream": False,
        }
        headers = {"Content-Type": "application/json", "Accept": "application/json"}
        if api_key:
            headers["Authorization"] = f"Bearer {api_key}"
        endpoint = f"{base_url}/chat/completions"
        t0 = time.time()
        timeout = aiohttp.ClientTimeout(total=120)
        try:
            async with aiohttp.ClientSession(timeout=timeout) as session:
                async with session.post(endpoint, json=req_body, headers=headers) as resp:
                    raw_text = await resp.text()
                    latency_ms = int((time.time() - t0) * 1000)
                    if resp.status != 200:
                        hint = ""
                        if resp.status == 401:
                            hint = "（API Key 无效或未授权）"
                        elif resp.status == 404:
                            hint = "（接口路径或模型名不存在，请检查 Base URL 是否以 /v1 结尾）"
                        elif resp.status == 429:
                            hint = "（请求频次或额度受限）"
                        return web.json_response({
                            "ok": False,
                            "error": f"模型接口返回 HTTP {resp.status}{hint}: {raw_text[:280]}",
                            "latency_ms": latency_ms,
                        }, status=502)
                    try:
                        j = json.loads(raw_text)
                    except Exception:
                        snippet = raw_text[:200].strip().replace("\n", " ")
                        return web.json_response({
                            "ok": False,
                            "error": f"模型接口返回的不是有效 JSON（请检查 Base URL 是否漏填 /v1）：{snippet}",
                            "latency_ms": latency_ms,
                        }, status=502)
                    choices = j.get("choices") or []
                    content = ""
                    if choices and isinstance(choices[0], dict):
                        msg_obj = choices[0].get("message") or {}
                        content = str(msg_obj.get("content") or choices[0].get("text") or "")
                    content = re.sub(r"<think>[\s\S]*?</think>", "", content, flags=re.I).strip()
                    if not content:
                        return web.json_response({"ok": False, "error": "模型返回内容为空", "latency_ms": latency_ms}, status=502)
                    return web.json_response({
                        "ok": True,
                        "content": content,
                        "model": j.get("model") or model,
                        "usage": j.get("usage") or {},
                        "latency_ms": latency_ms,
                    })
        except aiohttp.ClientConnectorError as e:
            return web.json_response({"ok": False, "error": f"无法连接到模型服务（请确认 Ollama / LM Studio 或 API 地址已启动且可达）：{e}"}, status=502)
        except Exception as e:
            return web.json_response({"ok": False, "error": f"调用模型接口失败：{e}"}, status=502)

    @routes.get("/scriptpack_studio/api/media/preview")
    async def media_av_preview(request):
        src = request.query.get("src", "")
        resolved = _resolve_comfy_media_path(src)
        if not resolved or not os.path.isfile(resolved):
            return web.Response(status=404, text="Media file not found")
        real_res = os.path.realpath(resolved)
        allowed_roots = [os.path.realpath(d) for d in COMFY_DIRS.values() if d]
        if not any(_is_within_dir(real_res, r) for r in allowed_roots):
            return web.Response(status=403, text="Access denied")
        loop = asyncio.get_event_loop()
        serve_path, _ = await loop.run_in_executor(None, _ensure_av_preview, real_res)
        if not serve_path or not os.path.isfile(serve_path):
            serve_path = real_res
        return web.FileResponse(serve_path, headers={"Cache-Control": "no-cache"})

    _hw_telemetry_cache = {"ts": 0.0, "data": None}

    def _collect_hw_telemetry_sync() -> dict:
        now = time.time()
        if _hw_telemetry_cache["data"] is not None and (now - _hw_telemetry_cache["ts"]) < 2.0:
            return _hw_telemetry_cache["data"]

        res = {
            "ok": False,
            "ts": now,
            "gpu_name": "",
            "power_w": None,
            "power_limit_w": None,
            "gpu_util": None,
            "mem_util": None,
            "vram_used_mb": None,
            "vram_total_mb": None,
            "temp_c": None,
            "sm_clock_mhz": None,
            "pstate": "",
            "ram_total_gb": None,
            "ram_free_gb": None,
            "ram_used_pct": None,
            "status_level": "idle",
            "status_label": "待机",
            "diagnosis": "",
        }

        # 1) Fast zero-dep physical RAM probe on Windows
        if platform.system() == "Windows":
            try:
                import ctypes
                class _MEMORYSTATUSEX(ctypes.Structure):
                    _fields_ = [
                        ("dwLength", ctypes.c_ulong),
                        ("dwMemoryLoad", ctypes.c_ulong),
                        ("ullTotalPhys", ctypes.c_ulonglong),
                        ("ullAvailPhys", ctypes.c_ulonglong),
                        ("ullTotalPageFile", ctypes.c_ulonglong),
                        ("ullAvailPageFile", ctypes.c_ulonglong),
                        ("ullTotalVirtual", ctypes.c_ulonglong),
                        ("ullAvailVirtual", ctypes.c_ulonglong),
                        ("ullAvailExtendedVirtual", ctypes.c_ulonglong),
                    ]
                ms = _MEMORYSTATUSEX()
                ms.dwLength = ctypes.sizeof(_MEMORYSTATUSEX)
                if ctypes.windll.kernel32.GlobalMemoryStatusEx(ctypes.byref(ms)):
                    res["ram_total_gb"] = round(ms.ullTotalPhys / (1024 ** 3), 1)
                    res["ram_free_gb"] = round(ms.ullAvailPhys / (1024 ** 3), 1)
                    res["ram_used_pct"] = int(ms.dwMemoryLoad)
            except Exception:
                pass

        # 2) Non-flashing nvidia-smi query (2s timeout)
        def _f(v):
            try:
                s = str(v).strip()
                if not s or s.upper() in ("N/A", "[N/A]", "UNKNOWN"):
                    return None
                return float(s)
            except Exception:
                return None

        try:
            cmd = [
                "nvidia-smi",
                "--query-gpu=name,power.draw,power.limit,utilization.gpu,utilization.memory,memory.used,memory.total,temperature.gpu,clocks.sm,pstate",
                "--format=csv,noheader,nounits",
            ]
            kwargs = {"capture_output": True, "text": True, "timeout": 2.0}
            if platform.system() == "Windows":
                kwargs["creationflags"] = getattr(subprocess, "CREATE_NO_WINDOW", 0x08000000)
            proc = subprocess.run(cmd, **kwargs)
            if proc.returncode == 0 and proc.stdout.strip():
                line = proc.stdout.strip().splitlines()[0]
                parts = [p.strip() for p in line.split(",")]
                if len(parts) >= 10:
                    res["ok"] = True
                    res["gpu_name"] = parts[0]
                    res["power_w"] = round(_f(parts[1]), 1) if _f(parts[1]) is not None else None
                    res["power_limit_w"] = round(_f(parts[2]), 1) if _f(parts[2]) is not None else None
                    res["gpu_util"] = int(round(_f(parts[3]))) if _f(parts[3]) is not None else None
                    res["mem_util"] = int(round(_f(parts[4]))) if _f(parts[4]) is not None else None
                    res["vram_used_mb"] = int(round(_f(parts[5]))) if _f(parts[5]) is not None else None
                    res["vram_total_mb"] = int(round(_f(parts[6]))) if _f(parts[6]) is not None else None
                    res["temp_c"] = int(round(_f(parts[7]))) if _f(parts[7]) is not None else None
                    res["sm_clock_mhz"] = int(round(_f(parts[8]))) if _f(parts[8]) is not None else None
                    res["pstate"] = parts[9]
        except Exception as e:
            res["error"] = str(e)

        # 3) Automatic bottleneck diagnosis
        temp = res["temp_c"]
        plim = res["power_limit_w"]
        pw = res["power_w"]
        util = res["gpu_util"]
        ram_free = res["ram_free_gb"]
        if temp is not None and temp >= 86:
            res["status_level"] = "hot"
            res["status_label"] = "温度墙降频"
            res["diagnosis"] = f"GPU {temp}°C 接近温度墙，建议拉满风扇/垫高机身散热"
        elif plim is not None and plim > 0 and plim < 115:
            res["status_level"] = "warn"
            res["status_label"] = "功耗墙偏低"
            res["diagnosis"] = f"当前功耗上限 {plim:.0f}W < 115W，请确认插原装电源并切到狂暴/野兽模式"
        elif ram_free is not None and ram_free < 4.5:
            res["status_level"] = "warn"
            res["status_label"] = "内存余量吃紧"
            res["diagnosis"] = f"可用物理内存仅 {ram_free:.1f} GB，建议关闭后台标签页或将 MARQUEE_MAX_PIN_GB 回调 1GB"
        elif util is not None and util >= 90:
            res["status_level"] = "ok"
            res["status_label"] = "GPU 满载"
            res["diagnosis"] = "核心算力已吃满（4070 Laptop 满频通常在 100-115W 触及 AD106 电压墙）"
        elif util is not None and util >= 20:
            res["status_level"] = "warn"
            res["status_label"] = "PCIe/喂料中"
            res["diagnosis"] = f"GPU 占用 {util}% / {pw or 0:.0f}W，正在等待权重搬运或前后处理"
        else:
            res["status_level"] = "idle"
            res["status_label"] = "待机"
            res["diagnosis"] = "等待推理任务"

        _hw_telemetry_cache["ts"] = now
        _hw_telemetry_cache["data"] = res
        return res

    @routes.get("/scriptpack_studio/api/gpu_telemetry")
    async def get_gpu_telemetry(request):
        loop = asyncio.get_event_loop()
        data = await loop.run_in_executor(None, _collect_hw_telemetry_sync)
        return web.json_response(data, headers={"Cache-Control": "no-store"})

    _port = getattr(PromptServer.instance, "port", 8188)
    print(f"\033[92m[ComfyUI_ScriptPack_Studio] v1.6.1 Loaded! Route: /scriptpack_studio (port {_port}) | Archive: {STUDIO_ROOT}\033[0m")


NODE_CLASS_MAPPINGS = {}
NODE_DISPLAY_NAME_MAPPINGS = {}
WEB_DIRECTORY = "./web"

__all__ = ["NODE_CLASS_MAPPINGS", "NODE_DISPLAY_NAME_MAPPINGS", "WEB_DIRECTORY"]
