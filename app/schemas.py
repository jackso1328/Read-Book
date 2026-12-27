"""Pydantic schemas for request validation and AI structured output."""

from __future__ import annotations

from typing import List, Literal, Optional

from pydantic import BaseModel, Field, field_validator

ThemeName = Literal[
    "classic",
    "mystery",
    "romance",
    "nature",
    "adventure",
    "melancholy",
    "whimsy",
    "calm",
]

HighlightCategory = Literal[
    "concept",
    "character",
    "term",
    "phrase",
    "vocabulary",
]


class HighlightItem(BaseModel):
    text: str = Field(..., min_length=2, max_length=160)
    category: HighlightCategory = "concept"
    explanation: str = Field(..., min_length=2, max_length=320)
    emoji: str = Field(default="✨", max_length=8)


class ChapterAnalysis(BaseModel):
    theme: ThemeName = "classic"
    mood_label: str = Field(default="Reflective", max_length=60)
    mood_reason: str = Field(default="", max_length=280)
    highlights: List[HighlightItem] = Field(default_factory=list, max_length=24)
    source: Literal["sarvam", "fallback", "cache"] = "sarvam"
    fallback_notice: Optional[str] = None


class KeepsakeCard(BaseModel):
    chapter_index: int = Field(..., ge=0)
    chapter_title: str = Field(..., min_length=1, max_length=200)
    summary_lines: List[str] = Field(default_factory=list, max_length=3)
    characters: List[str] = Field(default_factory=list, max_length=12)
    key_events: List[str] = Field(default_factory=list, max_length=6)
    mood: str = Field(default="Reflective", max_length=60)
    theme: ThemeName = "classic"
    memorable_line: Optional[str] = Field(default=None, max_length=400)
    source: Literal["sarvam", "fallback", "cache"] = "sarvam"
    fallback_notice: Optional[str] = None


class RecapRequest(BaseModel):
    up_to_chapter: Optional[int] = Field(default=None, ge=0)
    force_refresh: bool = False


class RecapResponse(BaseModel):
    book_id: str
    book_title: str
    covered_chapters: List[int] = Field(default_factory=list)
    covered_titles: List[str] = Field(default_factory=list)
    recap_text: str
    key_reminders: List[str] = Field(default_factory=list)
    source: Literal["sarvam", "fallback", "cache"] = "sarvam"
    fallback_notice: Optional[str] = None


class ProgressUpdateRequest(BaseModel):
    current_chapter: int = Field(..., ge=0)
    current_paragraph: int = Field(default=0, ge=0)
    scroll_ratio: float = Field(default=0.0, ge=0.0, le=1.0)
    mark_completed: bool = False


class TranslateRequest(BaseModel):
    text: str = Field(..., min_length=1, max_length=1500)
    target_language_code: str = Field(..., min_length=4, max_length=10)
    source_language_code: str = Field(default="en-IN", min_length=4, max_length=10)

    @field_validator("text")
    @classmethod
    def strip_text(cls, value: str) -> str:
        cleaned = value.strip()
        if not cleaned:
            raise ValueError("Text to translate cannot be empty.")
        return cleaned


class TranslateResponse(BaseModel):
    original_text: str
    translated_text: str
    source_language_code: str
    target_language_code: str
    cached: bool = False


class TTSRequest(BaseModel):
    text: str = Field(..., min_length=1, max_length=2400)
    language_code: str = Field(default="en-IN", min_length=4, max_length=10)
    pace: float = Field(default=1.0, ge=0.5, le=2.0)

    @field_validator("text")
    @classmethod
    def strip_text(cls, value: str) -> str:
        cleaned = value.strip()
        if not cleaned:
            raise ValueError("Text for narration cannot be empty.")
        return cleaned


class TTSResponse(BaseModel):
    audio_base64: str
    mime_type: str = "audio/wav"
    language_code: str
    speaker: str


class NoteCreateRequest(BaseModel):
    chapter_index: int = Field(..., ge=0)
    paragraph_index: Optional[int] = Field(default=None, ge=0)
    title: str = Field(default="", max_length=120)
    content: str = Field(..., min_length=1, max_length=4000)
    color: str = Field(default="cream", max_length=24)
    pos_x: Optional[int] = None
    pos_y: Optional[int] = None
    width: Optional[int] = Field(default=None, ge=220, le=700)
    height: Optional[int] = Field(default=None, ge=160, le=700)


class NoteUpdateRequest(BaseModel):
    title: Optional[str] = Field(default=None, max_length=120)
    content: Optional[str] = Field(default=None, min_length=1, max_length=4000)
    color: Optional[str] = Field(default=None, max_length=24)
    chapter_index: Optional[int] = Field(default=None, ge=0)
    paragraph_index: Optional[int] = Field(default=None, ge=0)
    pos_x: Optional[int] = None
    pos_y: Optional[int] = None
    width: Optional[int] = Field(default=None, ge=220, le=700)
    height: Optional[int] = Field(default=None, ge=160, le=700)
