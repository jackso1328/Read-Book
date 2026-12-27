"""Application configuration and environment loading for LearnReads."""

from __future__ import annotations

import os
from pathlib import Path

from dotenv import load_dotenv

BASE_DIR = Path(__file__).resolve().parent.parent
load_dotenv(BASE_DIR / ".env")

# Storage directories (kept out of git via .gitignore)
DATA_DIR = Path(os.getenv("LEARNREADS_DATA_DIR", str(BASE_DIR / "data")))
UPLOAD_DIR = DATA_DIR / "uploads"
COVER_DIR = DATA_DIR / "covers"
DB_PATH = DATA_DIR / "learnreads.db"
STATIC_DIR = BASE_DIR / "static"

# Ensure required runtime directories exist
for directory in (DATA_DIR, UPLOAD_DIR, COVER_DIR):
    directory.mkdir(parents=True, exist_ok=True)

# Upload & EPUB safety limits
MAX_EPUB_SIZE_BYTES = int(os.getenv("MAX_EPUB_SIZE_MB", "25")) * 1024 * 1024
MAX_ZIP_ENTRIES = 2000
MAX_EXTRACTED_ENTRY_BYTES = 10 * 1024 * 1024  # 10 MB per XHTML/image entry
MAX_TOTAL_EXTRACTED_BYTES = 100 * 1024 * 1024  # 100 MB total safety cap

# Sarvam AI configuration (API key stays strictly on the backend)
SARVAM_CHAT_URL = "https://api.sarvam.ai/v1/chat/completions"
SARVAM_TRANSLATE_URL = "https://api.sarvam.ai/translate"
SARVAM_TTS_URL = "https://api.sarvam.ai/text-to-speech"

SARVAM_CHAT_MODEL = os.getenv("SARVAM_CHAT_MODEL", "sarvam-105b")
SARVAM_TRANSLATE_MODEL = os.getenv("SARVAM_TRANSLATE_MODEL", "sarvam-translate:v1")
SARVAM_TTS_MODEL = os.getenv("SARVAM_TTS_MODEL", "bulbul:v3")
SARVAM_TTS_SPEAKER = os.getenv("SARVAM_TTS_SPEAKER", "shubh")
SARVAM_TIMEOUT_SECONDS = int(os.getenv("SARVAM_TIMEOUT_SECONDS", "45"))

# Supported reading themes
VALID_THEMES = (
    "classic",
    "mystery",
    "romance",
    "nature",
    "adventure",
    "melancholy",
    "whimsy",
    "calm",
)

# Supported highlight semantic categories
VALID_HIGHLIGHT_CATEGORIES = (
    "concept",
    "character",
    "term",
    "phrase",
    "vocabulary",
)

# Supported Sarvam translation languages (BCP-47)
SUPPORTED_LANGUAGES = [
    {"code": "ta-IN", "name": "Tamil", "native": "தமிழ்"},
    {"code": "hi-IN", "name": "Hindi", "native": "हिन्दी"},
    {"code": "te-IN", "name": "Telugu", "native": "తెలుగు"},
    {"code": "kn-IN", "name": "Kannada", "native": "ಕನ್ನಡ"},
    {"code": "ml-IN", "name": "Malayalam", "native": "മലയാളം"},
    {"code": "bn-IN", "name": "Bengali", "native": "বাংলা"},
    {"code": "mr-IN", "name": "Marathi", "native": "मराठी"},
    {"code": "gu-IN", "name": "Gujarati", "native": "ગુજરાતી"},
    {"code": "pa-IN", "name": "Punjabi", "native": "ਪੰਜਾਬੀ"},
    {"code": "od-IN", "name": "Odia", "native": "ଓଡ଼ିଆ"},
    {"code": "en-IN", "name": "English", "native": "English"},
]

SUPPORTED_LANGUAGE_CODES = {lang["code"] for lang in SUPPORTED_LANGUAGES}


def get_sarvam_api_key() -> str:
    """Return the configured Sarvam API key without ever exposing or logging it."""
    return (os.getenv("SARVAM_API_KEY") or "").strip()


def is_sarvam_configured() -> bool:
    """Return True when a non-empty Sarvam API key is present in the environment."""
    return bool(get_sarvam_api_key())
