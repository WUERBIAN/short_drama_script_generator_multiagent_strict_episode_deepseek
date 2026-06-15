"""系统配置：统一管理路径、DeepSeek 参数和默认生成参数。"""
from __future__ import annotations

import os
from pathlib import Path

try:
    from dotenv import load_dotenv
    load_dotenv()
except Exception:
    pass

# app/config/settings.py -> app/config -> app -> project_root
BASE_DIR = Path(__file__).resolve().parents[2]
DATA_DIR = BASE_DIR / "data"
SCRIPTS_DIR = DATA_DIR / "scripts"
LOGS_DIR = DATA_DIR / "logs"
AI_SCRIPTS_DIR = DATA_DIR / "ai_scripts"
VIDEO_PROJECTS_DIR = DATA_DIR / "video_projects"
VIDEO_EXPORTS_DIR = DATA_DIR / "video_exports"
VERSIONS_FILE = DATA_DIR / "script_versions.json"

for directory in (
    DATA_DIR,
    SCRIPTS_DIR,
    LOGS_DIR,
    AI_SCRIPTS_DIR,
    VIDEO_PROJECTS_DIR,
    VIDEO_EXPORTS_DIR,
):
    directory.mkdir(parents=True, exist_ok=True)

DEEPSEEK_API_KEY = os.getenv("DEEPSEEK_API_KEY", "").strip()
DEEPSEEK_BASE_URL = os.getenv("DEEPSEEK_BASE_URL", "https://api.deepseek.com").strip()
DEEPSEEK_MODEL = os.getenv("DEEPSEEK_MODEL", "deepseek-v4-pro").strip()

MAX_TOKENS = int(os.getenv("MAX_TOKENS", "20000"))
TEMPERATURE = float(os.getenv("TEMPERATURE", "0.7"))
REQUEST_TIMEOUT = int(os.getenv("REQUEST_TIMEOUT", "180"))
AI_VIDEO_SCENE_BATCH_SIZE = max(1, int(os.getenv("AI_VIDEO_SCENE_BATCH_SIZE", "2")))
AI_VIDEO_SHOT_BATCH_SIZE = max(1, int(os.getenv("AI_VIDEO_SHOT_BATCH_SIZE", "4")))
AI_VIDEO_BATCH_MAX_TOKENS = max(2000, int(os.getenv("AI_VIDEO_BATCH_MAX_TOKENS", "7000")))

VIDEO_API_KEY = os.getenv("VIDEO_API_KEY", "").strip()
VIDEO_API_PROVIDER = os.getenv("VIDEO_API_PROVIDER", "jimeng").strip().lower()
VIDEO_API_URL = os.getenv("VIDEO_API_URL", "").strip()
VIDEO_API_STATUS_URL = os.getenv("VIDEO_API_STATUS_URL", "").strip()
VIDEO_API_MODEL = os.getenv("VIDEO_API_MODEL", "").strip()
JIMENG_ACCESS_KEY_ID = os.getenv("JIMENG_ACCESS_KEY_ID", "").strip()
JIMENG_SECRET_ACCESS_KEY = os.getenv("JIMENG_SECRET_ACCESS_KEY", "").strip()
VIDEO_API_POLL_INTERVAL = float(os.getenv("VIDEO_API_POLL_INTERVAL", "5"))
VIDEO_API_TIMEOUT = int(os.getenv("VIDEO_API_TIMEOUT", "900"))
VIDEO_API_REQUEST_TEMPLATE = os.getenv(
    "VIDEO_API_REQUEST_TEMPLATE",
    '{"model":"{model}","prompt":"{prompt}","negative_prompt":"{negative_prompt}",'
    '"duration":"{duration}","aspect_ratio":"{aspect_ratio}"}',
).strip()
FFMPEG_PATH = os.getenv("FFMPEG_PATH", "ffmpeg").strip()
FFPROBE_PATH = os.getenv("FFPROBE_PATH", "ffprobe").strip()

SCRIPT_SUFFIXES = (".txt", ".md")
LOG_SUFFIXES = (".txt", ".log")
