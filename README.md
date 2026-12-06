# StoryFrame Studio

StoryFrame Studio is an offline-first Windows video production dashboard for
creating original narrated content for YouTube and Facebook. The web interface
uses Django with a modular-monolith layout.

## Development status

The project, script, narration, media/license, scene, rendering, subtitle,
thumbnail, metadata, manual upload, and backup workflows are available in the
Django interface. Network uploads remain disabled.

## Architecture

The `core\` package contains Django's project configuration
(`settings.py`, root URLs, ASGI, and WSGI); it is not a second application.
It also contains `runtime_config.py` for environment-backed integrations such
as Piper and FFmpeg. The `workspace\` app owns the shared workspace shell,
overview, settings, history, uploads, and database backup operations.

Each domain app under `apps\` owns its models, routes, application handlers,
and services. Rendering and publishing split their multiple services into
focused modules within the owning app. Templates are centralized in the
project-root `templates\` folder, namespaced by domain; shared styles live in
the project-root `static\` folder. Both folders sit alongside `apps\` and
`assets\`.

The Django ORM uses `storyframe.sqlite3` as the single database for domain
records and sessions. The records from the former database have been migrated,
checked against their original table counts, and backed up in `backups\`.

Intro/outro composition is not implemented yet. Piper 1.8 and English/Bengali
voice models have been installed and tested on the current Windows/Python 3.13
setup.

## Requirements

- Windows 11 64-bit
- Python 3.13 or 3.12
- FFmpeg and FFprobe for rendering (installed on this machine)
- Internet access for initial package/model setup or explicitly enabled Pexels;
  core features run offline afterward

## Virtual environment

From the project directory:

```powershell
python -m venv venv
.\venv\Scripts\Activate.ps1
python -m pip install --upgrade pip
python -m pip install -r requirements.txt
```

## Configuration

Configure optional integrations in the local `.env` file. No API keys are
required for core features; Pexels remains disabled unless explicitly enabled.
Credential values are never displayed by the dashboard.

## Start the Django interface

From the StoryFrame root, after activating the virtual environment:

```powershell
python manage.py migrate
python manage.py runserver 127.0.0.1:8000
```

Open `http://127.0.0.1:8000`. Keep the development server bound to localhost;
the included settings are not a production deployment configuration.

Before rendering, install FFmpeg with FFprobe and ensure `ffmpeg -version` and
`ffprobe -version` work in PowerShell. Restart PowerShell and VS Code after
installing so they reload the updated PATH. This project does not install
system software automatically.

Use the sidebar to create projects and manage separate long-form and Short
scripts. Script approval is manual, and imported original text is retained
when editing a draft.

## Offline narration

The Piper engine is installed with the Python requirements. Voice models are
downloaded separately and run locally; keep each model's `.onnx`, matching
`.onnx.json`, and `MODEL_CARD` together under `models\piper\`. Review the
individual model-card terms before use, especially for monetized videos.
If Piper reports missing ONNX Runtime DLLs on Windows, install the official
Microsoft Visual C++ 2015–2022 x64 Redistributable.
Approve a script before generating audio. Generated WAV files stay in the
project's `audio` folder.

The downloaded English voice model is `en_US-joe-medium` (CC0 model card).
The Bangladesh Bengali voice is `bn_BD-google-medium` (CC BY-SA 4.0, with
additional CMU Indic terms for one speaker); preserve its downloaded
`MODEL_CARD` and attribution details. Piper does not grant model rights, and
whether generated audio is derivative is unsettled; review the upstream
licenses before commercial use.

## Media and licenses

Import local images/videos and record their source and license details in
Media & Copyright. Assets with unknown, restricted, unreviewed, or insufficient
commercial/modification permissions are blocked from approved rendering.
Pexels is disabled by default. To opt in, set
`ENABLE_PEXELS_INTEGRATION=true` and provide an optional `PEXELS_API_KEY`;
downloads remain user-triggered and require manual license review. No OpenAI,
ChatGPT, YouTube-download, or unofficial API integration is used. Per-project
asset manifests can be exported as JSON or CSV.

## Scenes

The Scene Editor builds scenes from each approved script. Generate narration
first to let new scenes use the WAV's full duration, distributed across scene
text by length. If scenes already exist, use **Sync scene timing to voice**;
this aligns the total timeline, not word-level timestamps.

The editor provides a visual prompt for each scene, but does not generate image
files or send prompts to an online service. **Preview image prompts** shows the
backend, the shared style prompt/LoRA, and the exact prompt each scene would
send to the build — computed from the narration with the same code the film
build uses, so it is safe to open offline. Use the prompt with your chosen
image tool, then import original or licensed images/videos in Media & Copyright,
review their licenses, and assign them to scenes. Cinematic mode requires a
visual for every scene; still images get a subtle camera push-in. Placeholder
art remains available by turning off that requirement.

## Subtitles, thumbnails, and metadata

Subtitle text is not burned into videos by default. Renderer jobs still save a
sidecar SRT; enable **Burn subtitles into video** only when desired. Thumbnail
backgrounds must be project-assigned assets with reviewed license evidence and
suitable permissions, or the app can create an abstract background.
Long-form and Short metadata are saved separately and must be manually checked
for factual accuracy and source attribution.

## YouTube upload

The upload page records manual review and privacy selections only; it does not
send videos to YouTube. Network upload, OAuth tokens, and API credentials are
not enabled. Upload manually through YouTube Studio after reviewing the video,
licenses, metadata, and attribution. YouTube Data API quota limits apply to a
future integration.

## Database recovery

Create and restore database backups from Settings. Before restoring, the app
validates the backup and preserves the current database in `backups\`. SQLite
backups do not include media, generated videos, Piper models, or `.env`; back
up those files separately. The app never removes those folders during restore.

## One-command project creation in the web app

Projects -> **Create a project** asks only for the title, the topic/category,
the format (long/short) and the voice model. Tick **Build the film** and the
studio writes the script, generates Piper narration, splits the finished audio
into scenes with voice-matched timing, generates one still per scene, reviews
the licenses, assigns every asset, and renders the MP4 in one go. The build runs
in a child process (never blocking the web worker) and its summary is shown on
the page after the redirect. Without the tick, the button only creates the empty
project for the manual Studio workflow.

The four values are the only ones the form asks for. Resolution and preset have
defaults (1080p / High Quality) and are changed on the existing form. The build
timeout is `AUTO_BUILD_TIMEOUT_SECONDS` (default 1800) in `core/settings.py`;
the full log is written to `logs/auto-build.log`.

## One-command film pipeline

`tools/make_project.py` turns five fields into a finished, verified film:

```
title, category/topic, format (long/short), voice model, resolution/preset
```

Everything else is generated: script, scenes, Piper narration, one cinematic
still per scene (procedural illustration, generated by
`tools/generate_stills.py` from a data-driven beat list), license review,
asset assignment to each scene, and an FFmpeg render that is verified on disk
with ffprobe.

```powershell
PYTHONPATH=. .\venv\Scripts\python tools\make_project.py `
    --title "The Vanishing Village" `
    --topic "A village disappears overnight; a journalist investigates." `
    --kind long --voice bn_BD-google-medium `
    --resolution 1080p --preset "High Quality"
```

Add `--no-render` to prepare the project (script, scenes, narration, visuals,
assets) without rendering. Run with no flags to be prompted for the title and
topic. The beat list lives in `tools/generate_stills.py` and can be overridden
with `--beats-file beats.json`; the same code produces any film's visuals, so
no per-scene prompt files are needed.

Language note: every installed Piper voice is English, so the generated narration
is English. The illustration beat list is language-neutral and follows the text,
not the language.

## Optional AI stills with a local ComfyUI server

The default build uses the Pillow painter. To get photographic-looking stills,
run a local [ComfyUI](https://github.com/comfyanonymous/ComfyUI) server with a
small free checkpoint (SD-Turbo, SD 1.5 + LCM-LoRA, or SDXS) and point the
build at it:

```powershell
$env:IMAGE_BACKEND = "comfy"
$env:COMFY_URL = "http://127.0.0.1:8188"
$env:COMFY_CHECKPOINT = "sd_turbo.safetensors"  # optional: first checkpoint otherwise
$env:COMFY_STEPS = "8"   # 4-8 for turbo/LCM checkpoints, 20+ for standard ones
$env:COMFY_CFG = "2.5"   # 1.0-2.5 for turbo, 6-7 for standard ones
$env:COMFY_STYLE_PROMPT = "hand-painted, muted teal shadows"  # every scene
$env:COMFY_LORA = "ink_wash.safetensors"   # a LoRA installed in ComfyUI
$env:COMFY_LORA_STRENGTH = "0.8"
```

A style prompt and a LoRA are how separate scene prompts stay in one visual
world. Both apply to every still. Instead of the environment, put them in the
beats file next to the beats, which is easy to keep with the project:

```json
{
  "style": {"prompt": "hand-painted, muted teal shadows", "lora": "ink_wash.safetensors", "lora_strength": 0.8},
  "beats": [{"kind": "road", "note": "small figure on a mud road into fog"}]
}
```

The plain-list beats format still works; a file without a `style` block uses the
`COMFY_*` environment values. Keys inside the block win over the environment.

Preview the exact prompts before spending time on a render. The command is
offline: it contacts no server and generates nothing.

```powershell
venv\Scripts\python tools\preview_prompts.py --beats-file beats.json
venv\Scripts\python tools\preview_prompts.py --backend comfy   # built-in demo beats
```

It prints the shared style prompt and LoRA, then one numbered prompt per scene,
using the same code path the build uses.

Or per build: `tools/make_project.py --image-backend comfy --comfy-url
http://127.0.0.1:8188`. The web build reads the same environment variables.

What this does not do: it installs no torch, transformers or model weights in
this project. ComfyUI keeps its own environment, `requirements.txt` stays
Pillow-only, and a machine without ComfyUI still builds films. Each still is
rendered at about 1 MP in the film's aspect ratio and upscaled to the target
resolution, so 1080p output is softer than a native 1080p model. If the server
is unreachable, the build logs a warning and paints that film with the Pillow
backend instead of failing. These stills are recorded in Media & Copyright as
locally AI-generated images; check the checkpoint's license before publishing,
because model terms differ from the drawn originals.

Honest limits: the illustrations are procedural stylizations, not photographs. They are painted as layered scenes — sky, distant ridge, mid-ground and foreground elements, one consistent warm key light, mist and grain — so a film reads as one world, but they are still stylized 2D scenes rather than photographic art. Figures are silhouettes with a warm rim light so the character stays consistent. The app cannot generate photorealistic images, 3D humans, or 4K; supply your own licensed images and assign them in Scene Editor for a photographic look. No music, SFX, or speech-to-text is included.
