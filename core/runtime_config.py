"""Runtime integration configuration loaded from environment variables."""

from __future__ import annotations

import os
import sys
from dataclasses import dataclass
from pathlib import Path

from dotenv import load_dotenv


BASE_DIR = Path(__file__).resolve().parent.parent
ENV_FILE = BASE_DIR / ".env"

load_dotenv(ENV_FILE)


@dataclass(frozen=True)
class AppConfig:
    base_dir: Path
    pexels_api_key: str
    pexels_enabled: bool
    youtube_client_id: str
    youtube_client_secret: str
    piper_executable: str
    ffmpeg_executable: str
    ffprobe_executable: str
    python_version: str


def load_config() -> AppConfig:
    pexels_enabled = os.getenv("ENABLE_PEXELS_INTEGRATION", "").strip().casefold() in {
        "1",
        "true",
        "yes",
        "on",
    }
    return AppConfig(
        base_dir=BASE_DIR,
        pexels_api_key=os.getenv("PEXELS_API_KEY", "").strip(),
        pexels_enabled=pexels_enabled,
        youtube_client_id=os.getenv("YOUTUBE_CLIENT_ID", "").strip(),
        youtube_client_secret=os.getenv("YOUTUBE_CLIENT_SECRET", "").strip(),
        piper_executable=os.getenv("PIPER_EXECUTABLE", "").strip(),
        ffmpeg_executable=os.getenv("FFMPEG_EXECUTABLE", "").strip(),
        ffprobe_executable=os.getenv("FFPROBE_EXECUTABLE", "").strip(),
        python_version=f"{sys.version_info.major}.{sys.version_info.minor}",
    )
