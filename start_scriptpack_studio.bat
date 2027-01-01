@echo off
setlocal EnableExtensions

title ScriptPack Studio Launcher
set "SCRIPT_DIR=%~dp0"
set "HOST=127.0.0.1"
set "PORT=8188"
set "SCHEME=http"
set "BASE_ADDR=%HOST%:%PORT%"
set "TARGET_URL=%SCHEME%://%BASE_ADDR%/scriptpack_studio"
set "HEALTH_URL=%SCHEME%://%BASE_ADDR%/api/system_stats"

REM ======================================================================
REM A/B Verified Fastest Profile: RTX 4070 Laptop (8GB) + 32GB RAM + NVMe
REM Measured Proof (same 294-frame seg, 640x352->1024x576 SelfLift):
REM   - 2 streams + PIN=5GB: stream buf 832MB, 18.3GB free RAM -> 46s low / 88s high
REM   - 4 streams + PIN=7GB: stream buf 1664MB (-832MB VRAM!), 15.8GB RAM -> 51s low / 141s high
REM 1) Default 2 async offload streams (DO NOT use 4 on 8GB VRAM; saves ~832MB VRAM for DiT).
REM 2) MARQUEE_MAX_PIN_GB=5: 10GB hostbuf cap leaves >18GB RAM for Windows mmap page cache.
REM 3) --fast fp16_accumulation: fastest clean Ada FP16 path for INT8/BF16 MiniMaxH3.
REM 4) MARQUEE_TE_PREFETCH=1, MARQUEE_RELEASE_TE_RAM=1, MARQUEE_RELEASE_STAGE_VRAM=1,
REM    MARQUEE_CACHE_REF_VAE=1, MARQUEE_SPARSE_DENSE_NOSYNC=1, CUDA_MODULE_LOADING=LAZY.
REM Optional Speed Knobs (uncomment to enable, requires restart):
REM   - Keep high-res video tokens inside <=47,000 linear band (~10.5s cap):
REM       set "MARQUEE_MAX_GEN_SECONDS=10.5"
REM   - Fast preview VAE decode (saves ~1.5-2 min/seg, single-pass INT8 has
REM     16x16 block artifact risk; keep commented for final renders):
REM       set "MARQUEE_VAE_DECODE_PASSES=1"
REM ======================================================================
if not defined MARQUEE_MAX_PIN_GB set "MARQUEE_MAX_PIN_GB=5"
if not defined MARQUEE_TE_PREFETCH set "MARQUEE_TE_PREFETCH=1"
if not defined MARQUEE_RELEASE_TE_RAM set "MARQUEE_RELEASE_TE_RAM=1"
if not defined MARQUEE_RELEASE_STAGE_VRAM set "MARQUEE_RELEASE_STAGE_VRAM=1"
if not defined MARQUEE_CACHE_REF_VAE set "MARQUEE_CACHE_REF_VAE=1"
if not defined MARQUEE_SPARSE_DENSE_NOSYNC set "MARQUEE_SPARSE_DENSE_NOSYNC=1"
if not defined CUDA_MODULE_LOADING set "CUDA_MODULE_LOADING=LAZY"
if not defined PYTHONUTF8 set "PYTHONUTF8=1"

REM Prefer Windows High Performance power plan if present (non-fatal if absent)
powercfg /setactive 8c5e7fda-e8bf-4a96-9a85-a6e23a8c635c >nul 2>nul

REM Resolve ComfyUI root directory relative to custom_nodes\ComfyUI_ScriptPack_Studio
for %%I in ("%SCRIPT_DIR%..\..") do set "COMFY_DIR=%%~fI"

echo [ScriptPack Studio] Checking backend %BASE_ADDR% ...
powershell -NoProfile -ExecutionPolicy Bypass -Command "try { Invoke-WebRequest -Uri '%HEALTH_URL%' -UseBasicParsing -TimeoutSec 2 | Out-Null; exit 0 } catch { exit 1 }"
if %ERRORLEVEL%==0 goto :ALREADY_RUNNING

if not exist "%COMFY_DIR%\main.py" goto :NO_MAIN_PY

REM Auto-detect Python / Comfy CLI environment (flat goto avoids parentheses-in-path bugs)
set "RUN_MODE="
set "PY_EXE="

if exist "%COMFY_DIR%\.venv\Scripts\python.exe" set "PY_EXE=%COMFY_DIR%\.venv\Scripts\python.exe"
if defined PY_EXE set "RUN_MODE=python"
if defined RUN_MODE goto :ENV_FOUND

if exist "%COMFY_DIR%\venv\Scripts\python.exe" set "PY_EXE=%COMFY_DIR%\venv\Scripts\python.exe"
if defined PY_EXE set "RUN_MODE=python"
if defined RUN_MODE goto :ENV_FOUND

if exist "%COMFY_DIR%\..\python_embeded\python.exe" set "PY_EXE=%COMFY_DIR%\..\python_embeded\python.exe"
if defined PY_EXE set "RUN_MODE=python"
if defined RUN_MODE goto :ENV_FOUND

if exist "%COMFY_DIR%\python_embeded\python.exe" set "PY_EXE=%COMFY_DIR%\python_embeded\python.exe"
if defined PY_EXE set "RUN_MODE=python"
if defined RUN_MODE goto :ENV_FOUND

if exist "%USERPROFILE%\Documents\ComfyUI\.venv\Scripts\python.exe" set "PY_EXE=%USERPROFILE%\Documents\ComfyUI\.venv\Scripts\python.exe"
if defined PY_EXE set "RUN_MODE=python"
if defined RUN_MODE goto :ENV_FOUND

where comfy >nul 2>nul
if not errorlevel 1 set "RUN_MODE=comfy_cli"
if defined RUN_MODE goto :ENV_FOUND

where python >nul 2>nul
if not errorlevel 1 set "PY_EXE=python"
if defined PY_EXE set "RUN_MODE=python"
if defined RUN_MODE goto :ENV_FOUND

echo [ERROR] No Python environment or comfy CLI found.
echo Install ComfyUI venv or comfy-cli, then run this script again.
pause
exit /b 1

:ALREADY_RUNNING
echo [ScriptPack Studio] ComfyUI is already running. Opening browser...
start "" "%TARGET_URL%"
exit /b 0

:NO_MAIN_PY
echo [ERROR] Could not find main.py at: "%COMFY_DIR%\main.py"
echo Please place this script inside ComfyUI\custom_nodes\ComfyUI_ScriptPack_Studio\
pause
exit /b 1

:ENV_FOUND
REM Match Comfy Desktop directories: D:\output, D:\input, and extra model paths (D:\models)
set "EXTRA_ARGS="
if exist "D:\output" set "EXTRA_ARGS=%EXTRA_ARGS% --output-directory D:\output"
if exist "D:\input" set "EXTRA_ARGS=%EXTRA_ARGS% --input-directory D:\input"

set "MODEL_CFG="
if exist "%APPDATA%\ComfyUI\extra_models_config.yaml" set "MODEL_CFG=%APPDATA%\ComfyUI\extra_models_config.yaml"
if defined MODEL_CFG goto :MODEL_CFG_READY
if exist "%COMFY_DIR%\extra_model_paths.yaml" set "MODEL_CFG=%COMFY_DIR%\extra_model_paths.yaml"
if defined MODEL_CFG goto :MODEL_CFG_READY
if exist "D:\models" goto :BUILD_AUTO_MODEL_CFG
goto :MODEL_CFG_DONE

:BUILD_AUTO_MODEL_CFG
set "MODEL_CFG=%SCRIPT_DIR%extra_models_auto.yaml"
> "%MODEL_CFG%" echo comfyui_d_models:
>> "%MODEL_CFG%" echo     base_path: D:/models/
>> "%MODEL_CFG%" echo     checkpoints: checkpoints/
>> "%MODEL_CFG%" echo     classifiers: classifiers/
>> "%MODEL_CFG%" echo     clip: clip/
>> "%MODEL_CFG%" echo     clip_vision: clip_vision/
>> "%MODEL_CFG%" echo     configs: configs/
>> "%MODEL_CFG%" echo     controlnet: controlnet/
>> "%MODEL_CFG%" echo     diffusers: diffusers/
>> "%MODEL_CFG%" echo     diffusion_models: diffusion_models/
>> "%MODEL_CFG%" echo     embeddings: embeddings/
>> "%MODEL_CFG%" echo     gligen: gligen/
>> "%MODEL_CFG%" echo     hypernetworks: hypernetworks/
>> "%MODEL_CFG%" echo     latent_upscale_models: latent_upscale_models/
>> "%MODEL_CFG%" echo     loras: loras/
>> "%MODEL_CFG%" echo     model_patches: model_patches/
>> "%MODEL_CFG%" echo     audio_encoders: audio_encoders/
>> "%MODEL_CFG%" echo     photomaker: photomaker/
>> "%MODEL_CFG%" echo     style_models: style_models/
>> "%MODEL_CFG%" echo     text_encoders: text_encoders/
>> "%MODEL_CFG%" echo     upscale_models: upscale_models/
>> "%MODEL_CFG%" echo     background_removal: background_removal/
>> "%MODEL_CFG%" echo     frame_interpolation: frame_interpolation/
>> "%MODEL_CFG%" echo     geometry_estimation: geometry_estimation/
>> "%MODEL_CFG%" echo     optical_flow: optical_flow/
>> "%MODEL_CFG%" echo     detection: detection/
>> "%MODEL_CFG%" echo     vae: vae/
>> "%MODEL_CFG%" echo     vae_approx: vae_approx/
>> "%MODEL_CFG%" echo     Microsoft: Microsoft/
>> "%MODEL_CFG%" echo     h3_correctors: h3_correctors/
>> "%MODEL_CFG%" echo     whisper: whisper/
>> "%MODEL_CFG%" echo     unet: unet/

:MODEL_CFG_READY
set "EXTRA_ARGS=%EXTRA_ARGS% --extra-model-paths-config "%MODEL_CFG%""

:MODEL_CFG_DONE
REM Core performance flags A/B verified fastest on RTX 4070 8GB + 32GB RAM:
REM   --cuda-device 0            : lock single GPU directly
REM   --fast fp16_accumulation   : clean Ada FP16 accumulation without extra dispatch overhead
REM   --mmap-torch-files         : NVMe -> OS page-cache zero-copy weight streaming
REM   --preview-method none      : skip per-step latent preview decode overhead
REM   --disable-auto-launch      : headless backend, no extra ComfyUI node-graph tab
REM   (Default 2 async offload streams kept intentionally to avoid 1664MB VRAM stream-buffer bloat)
set "PERF_ARGS=--cuda-device 0 --fast fp16_accumulation --mmap-torch-files --preview-method none --disable-auto-launch"

echo [ScriptPack Studio] ComfyUI Root        : "%COMFY_DIR%"
echo [ScriptPack Studio] MARQUEE_MAX_PIN_GB  : %MARQUEE_MAX_PIN_GB% GB
echo [ScriptPack Studio] Perf Flags          : %PERF_ARGS%
if defined MODEL_CFG echo [ScriptPack Studio] Extra Models Config : "%MODEL_CFG%"
if defined EXTRA_ARGS echo [ScriptPack Studio] Directory Args      : %EXTRA_ARGS%

if "%RUN_MODE%"=="comfy_cli" goto :LAUNCH_COMFY_CLI
echo [ScriptPack Studio] Launch Mode         : Python CLI (AboveNormal priority)
echo [ScriptPack Studio] Python              : "%PY_EXE%"
start "ComfyUI Backend - ScriptPack Studio" /min /abovenormal /D "%COMFY_DIR%" "%PY_EXE%" -s main.py --listen %HOST% --port %PORT% %PERF_ARGS% %EXTRA_ARGS%
goto :START_WAIT

:LAUNCH_COMFY_CLI
echo [ScriptPack Studio] Launch Mode         : comfy CLI (AboveNormal priority)
start "ComfyUI Backend - ScriptPack Studio" /min /abovenormal /D "%COMFY_DIR%" comfy launch -- --listen %HOST% --port %PORT% %PERF_ARGS% %EXTRA_ARGS%

:START_WAIT
echo [ScriptPack Studio] Waiting for ComfyUI backend to be ready (up to 120s)...
set /a WAIT_COUNT=0

:WAIT_LOOP
set /a WAIT_COUNT+=1
powershell -NoProfile -ExecutionPolicy Bypass -Command "try { Invoke-WebRequest -Uri '%HEALTH_URL%' -UseBasicParsing -TimeoutSec 2 | Out-Null; exit 0 } catch { exit 1 }"
if %ERRORLEVEL%==0 goto :BACKEND_READY
if %WAIT_COUNT% GEQ 120 goto :WAIT_TIMEOUT
timeout /t 1 >nul
goto :WAIT_LOOP

:BACKEND_READY
echo [ScriptPack Studio] Backend ready! Opening ScriptPack Studio...
start "" "%TARGET_URL%"
echo [ScriptPack Studio] Tip: Close the minimized "ComfyUI Backend - ScriptPack Studio" window to stop ComfyUI and free VRAM.
timeout /t 3 >nul
exit /b 0

:WAIT_TIMEOUT
echo [ERROR] Timed out waiting for backend on %BASE_ADDR%.
echo Check the "ComfyUI Backend - ScriptPack Studio" window for error details.
pause
exit /b 1
