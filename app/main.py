"""FastAPI backend for LearnReads — intelligent, serene ebook reader."""

from __future__ import annotations

import hashlib
import logging
import shutil
import uuid
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Any, Dict, List

from fastapi import FastAPI, File, HTTPException, Query, UploadFile
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles

from app import db, sarvam_client
from app.config import (
    BASE_DIR,
    COVER_DIR,
    MAX_EPUB_SIZE_BYTES,
    STATIC_DIR,
    SUPPORTED_LANGUAGES,
    UPLOAD_DIR,
    is_sarvam_configured,
)
from app.epub_parser import EPUBParseError, parse_epub_file
from app.schemas import (
    KeepsakeCard,
    NoteCreateRequest,
    NoteUpdateRequest,
    ProgressUpdateRequest,
    RecapRequest,
    TTSRequest,
    TTSResponse,
    TranslateRequest,
    TranslateResponse,
)

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
logger = logging.getLogger("learnreads")


def _seed_sample_book_if_present() -> None:
    """If alice.epub exists locally and the library is empty, import it cleanly once."""
    try:
        if db.list_books():
            return
        sample_path = BASE_DIR / "alice.epub"
        if not sample_path.exists():
            return
        _import_epub_path(sample_path, original_filename="alice.epub")
        logger.info("Seeded sample book: alice.epub")
    except Exception as exc:
        logger.warning("Could not seed sample book: %s", exc)


def _import_epub_path(file_path: Path, original_filename: str) -> Dict[str, Any]:
    parsed = parse_epub_file(file_path)
    book_id = uuid.uuid4().hex[:12]

    cover_path_str: str | None = None
    if parsed.cover_bytes:
        cover_file = COVER_DIR / f"{book_id}{parsed.cover_ext}"
        cover_file.write_bytes(parsed.cover_bytes)
        cover_path_str = str(cover_file)

    chapters_payload = [
        {
            "title": ch.title,
            "paragraphs": ch.paragraphs,
            "word_count": ch.word_count,
            "char_count": ch.char_count,
            "source_href": ch.source_href,
        }
        for ch in parsed.chapters
    ]

    return db.save_book(
        book_id=book_id,
        title=parsed.title,
        author=parsed.author,
        language=parsed.language,
        identifier=parsed.identifier,
        filename=original_filename,
        cover_path=cover_path_str,
        chapters=chapters_payload,
    )


@asynccontextmanager
async def lifespan(_: FastAPI):
    db.init_db()
    _seed_sample_book_if_present()
    yield


app = FastAPI(
    title="LearnReads API",
    description="Intelligent ebook reader powered by Sarvam AI",
    version="1.0.0",
    lifespan=lifespan,
)


# ---------------------------------------------------------------------------
# Health & metadata
# ---------------------------------------------------------------------------


@app.get("/api/health")
def health_check() -> Dict[str, Any]:
    return {
        "status": "ok",
        "sarvam_configured": is_sarvam_configured(),
        "supported_languages": SUPPORTED_LANGUAGES,
    }


@app.get("/api/languages")
def list_languages() -> Dict[str, Any]:
    return {"languages": SUPPORTED_LANGUAGES}


# ---------------------------------------------------------------------------
# Books & EPUB upload
# ---------------------------------------------------------------------------


@app.get("/api/books")
def get_books() -> Dict[str, Any]:
    return {"books": db.list_books()}


@app.post("/api/books/upload")
async def upload_epub(file: UploadFile = File(...)) -> Dict[str, Any]:
    filename = Path(file.filename or "book.epub").name
    if not filename.lower().endswith(".epub"):
        raise HTTPException(status_code=400, detail="Only .epub files are supported.")

    temp_name = f"{uuid.uuid4().hex}.epub"
    temp_path = UPLOAD_DIR / temp_name
    size = 0

    try:
        with temp_path.open("wb") as out:
            while True:
                chunk = await file.read(1024 * 64)
                if not chunk:
                    break
                size += len(chunk)
                if size > MAX_EPUB_SIZE_BYTES:
                    raise HTTPException(
                        status_code=413,
                        detail=f"EPUB exceeds the maximum size limit ({MAX_EPUB_SIZE_BYTES // (1024 * 1024)} MB).",
                    )
                out.write(chunk)

        if size == 0:
            raise HTTPException(status_code=400, detail="Uploaded file is empty.")

        book = _import_epub_path(temp_path, original_filename=filename)
        return {"book": book}
    except EPUBParseError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    finally:
        if temp_path.exists():
            temp_path.unlink(missing_ok=True)


@app.get("/api/books/{book_id}")
def get_book(book_id: str) -> Dict[str, Any]:
    book = db.get_book_summary(book_id)
    if not book:
        raise HTTPException(status_code=404, detail="Book not found.")
    book.pop("cover_path", None)
    chapters = db.get_book_chapters_meta(book_id)
    keepsakes = db.list_keepsakes(book_id)
    return {
        "book": book,
        "chapters": chapters,
        "saved_keepsake_indices": [k["chapter_index"] for k in keepsakes],
    }


@app.get("/api/books/{book_id}/cover")
def get_book_cover(book_id: str):
    book = db.get_book_summary(book_id)
    if not book or not book.get("cover_path"):
        raise HTTPException(status_code=404, detail="Cover not available.")
    cover_file = Path(book["cover_path"])
    if not cover_file.exists():
        raise HTTPException(status_code=404, detail="Cover file missing.")
    return FileResponse(cover_file)


@app.delete("/api/books/{book_id}")
def remove_book(book_id: str) -> Dict[str, Any]:
    cover_path = db.delete_book(book_id)
    if cover_path is None and not db.get_book_summary(book_id):
        # Verify whether book existed or simply had no cover
        return {"deleted": True, "book_id": book_id}
    if cover_path:
        Path(cover_path).unlink(missing_ok=True)
    return {"deleted": True, "book_id": book_id}


# ---------------------------------------------------------------------------
# Chapters & Reading progress
# ---------------------------------------------------------------------------


@app.get("/api/books/{book_id}/chapters/{chapter_index}")
def get_chapter_content(book_id: str, chapter_index: int) -> Dict[str, Any]:
    book = db.get_book_summary(book_id)
    if not book:
        raise HTTPException(status_code=404, detail="Book not found.")
    chapter = db.get_chapter(book_id, chapter_index)
    if not chapter:
        raise HTTPException(status_code=404, detail="Chapter not found.")

    cached_analysis = db.get_cached_ai(f"analysis:{book_id}:{chapter_index}")
    saved_keepsakes = {k["chapter_index"]: k for k in db.list_keepsakes(book_id)}
    return {
        "book_id": book_id,
        "total_chapters": book["total_chapters"],
        "chapter": chapter,
        "has_prev": chapter_index > 0,
        "has_next": chapter_index < book["total_chapters"] - 1,
        "is_completed": chapter_index in book.get("completed_chapters", []),
        "cached_analysis": cached_analysis,
        "keepsake_saved": chapter_index in saved_keepsakes,
    }


@app.post("/api/books/{book_id}/progress")
def save_progress(book_id: str, body: ProgressUpdateRequest) -> Dict[str, Any]:
    book = db.get_book_summary(book_id)
    if not book:
        raise HTTPException(status_code=404, detail="Book not found.")
    if body.current_chapter >= book["total_chapters"]:
        raise HTTPException(status_code=400, detail="Chapter index out of range.")
    chapter = db.get_chapter(book_id, body.current_chapter)
    title = chapter["title"] if chapter else ""
    updated = db.update_progress(
        book_id=book_id,
        current_chapter=body.current_chapter,
        current_paragraph=body.current_paragraph,
        scroll_ratio=body.scroll_ratio,
        mark_completed=body.mark_completed,
        chapter_title=title,
    )
    updated.pop("cover_path", None)
    return {"progress": updated}


# ---------------------------------------------------------------------------
# AI Analysis, Highlights, Themes
# ---------------------------------------------------------------------------


@app.post("/api/books/{book_id}/chapters/{chapter_index}/analyze")
def analyze_chapter_endpoint(
    book_id: str,
    chapter_index: int,
    force_refresh: bool = Query(default=False),
) -> Dict[str, Any]:
    chapter = db.get_chapter(book_id, chapter_index)
    if not chapter:
        raise HTTPException(status_code=404, detail="Chapter not found.")

    cache_key = f"analysis:{book_id}:{chapter_index}"
    if not force_refresh:
        cached = db.get_cached_ai(cache_key)
        if cached:
            cached["source"] = "cache"
            return {"analysis": cached}

    analysis = sarvam_client.analyze_chapter(chapter["title"], chapter["paragraphs"])
    payload = analysis.model_dump()
    # Only cache real Sarvam results so retry works when API comes back
    if analysis.source == "sarvam":
        db.set_cached_ai(cache_key, "analysis", payload, book_id=book_id, chapter_index=chapter_index)
    return {"analysis": payload}


# ---------------------------------------------------------------------------
# Chapter Keepsake Cards
# ---------------------------------------------------------------------------


@app.get("/api/books/{book_id}/chapters/{chapter_index}/keepsake")
def get_chapter_keepsake(
    book_id: str,
    chapter_index: int,
    force_refresh: bool = Query(default=False),
) -> Dict[str, Any]:
    chapter = db.get_chapter(book_id, chapter_index)
    if not chapter:
        raise HTTPException(status_code=404, detail="Chapter not found.")

    cache_key = f"keepsake:{book_id}:{chapter_index}"
    saved_map = {k["chapter_index"]: k["card"] for k in db.list_keepsakes(book_id)}

    if not force_refresh:
        if chapter_index in saved_map:
            return {"keepsake": saved_map[chapter_index], "saved": True}
        cached = db.get_cached_ai(cache_key)
        if cached:
            cached["source"] = "cache"
            return {"keepsake": cached, "saved": False}

    card = sarvam_client.generate_keepsake(chapter_index, chapter["title"], chapter["paragraphs"])
    payload = card.model_dump()
    if card.source == "sarvam":
        db.set_cached_ai(cache_key, "keepsake", payload, book_id=book_id, chapter_index=chapter_index)
    return {"keepsake": payload, "saved": chapter_index in saved_map}


@app.post("/api/books/{book_id}/keepsakes")
def save_keepsake_endpoint(book_id: str, card: KeepsakeCard) -> Dict[str, Any]:
    if not db.get_book_summary(book_id):
        raise HTTPException(status_code=404, detail="Book not found.")
    saved = db.save_keepsake(book_id, card.chapter_index, card.model_dump())
    return {"keepsake": saved, "saved": True}


@app.get("/api/books/{book_id}/keepsakes")
def list_keepsakes_endpoint(book_id: str) -> Dict[str, Any]:
    if not db.get_book_summary(book_id):
        raise HTTPException(status_code=404, detail="Book not found.")
    return {"keepsakes": db.list_keepsakes(book_id)}


@app.delete("/api/books/{book_id}/keepsakes/{chapter_index}")
def delete_keepsake_endpoint(book_id: str, chapter_index: int) -> Dict[str, Any]:
    deleted = db.delete_keepsake(book_id, chapter_index)
    return {"deleted": deleted, "chapter_index": chapter_index}


# ---------------------------------------------------------------------------
# Spoiler-free "Previously..." Recap
# ---------------------------------------------------------------------------


@app.post("/api/books/{book_id}/recap")
def book_recap_endpoint(book_id: str, body: RecapRequest) -> Dict[str, Any]:
    book = db.get_book_summary(book_id)
    if not book:
        raise HTTPException(status_code=404, detail="Book not found.")

    # Strictly limit recap to chapters BEFORE current reading position or explicitly completed chapters
    current_ch = book.get("current_chapter", 0)
    completed = sorted(set(book.get("completed_chapters", [])))

    if body.up_to_chapter is not None:
        cutoff = min(body.up_to_chapter, book["total_chapters"] - 1)
        allowed_indices = sorted(set(idx for idx in range(cutoff)))
    else:
        prior_by_pos = set(range(current_ch))
        allowed_indices = sorted(prior_by_pos.union(idx for idx in completed if idx <= current_ch))

    allowed_indices = [idx for idx in allowed_indices if 0 <= idx < book["total_chapters"]]
    if not allowed_indices:
        recap = sarvam_client.generate_recap(book_id, book["title"], [])
        return {"recap": recap.model_dump()}

    cache_key = f"recap:{book_id}:{','.join(map(str, allowed_indices))}"
    if not body.force_refresh:
        cached = db.get_cached_ai(cache_key)
        if cached:
            cached["source"] = "cache"
            return {"recap": cached}

    prior_chapters: List[Dict[str, Any]] = []
    for idx in allowed_indices:
        ch = db.get_chapter(book_id, idx)
        if ch:
            prior_chapters.append(ch)

    recap = sarvam_client.generate_recap(book_id, book["title"], prior_chapters)
    payload = recap.model_dump()
    if recap.source == "sarvam":
        db.set_cached_ai(cache_key, "recap", payload, book_id=book_id)
    return {"recap": payload}


# ---------------------------------------------------------------------------
# Translation (Sarvam Translate) & Read Aloud (Sarvam Bulbul)
# ---------------------------------------------------------------------------


@app.post("/api/translate", response_model=TranslateResponse)
def translate_endpoint(body: TranslateRequest) -> TranslateResponse:
    digest = hashlib.sha256(f"{body.source_language_code}:{body.target_language_code}:{body.text}".encode("utf-8")).hexdigest()[:24]
    cache_key = f"translate:{digest}"
    cached = db.get_cached_ai(cache_key)
    if cached and cached.get("translated_text"):
        return TranslateResponse(
            original_text=body.text,
            translated_text=cached["translated_text"],
            source_language_code=body.source_language_code,
            target_language_code=body.target_language_code,
            cached=True,
        )

    try:
        translated = sarvam_client.translate_text(
            text=body.text,
            target_language_code=body.target_language_code,
            source_language_code=body.source_language_code,
        )
    except sarvam_client.SarvamAPIError as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from exc

    db.set_cached_ai(cache_key, "translate", {"translated_text": translated})
    return TranslateResponse(
        original_text=body.text,
        translated_text=translated,
        source_language_code=body.source_language_code,
        target_language_code=body.target_language_code,
        cached=False,
    )


@app.post("/api/tts", response_model=TTSResponse)
def tts_endpoint(body: TTSRequest) -> TTSResponse:
    try:
        audio = sarvam_client.synthesize_speech(
            text=body.text,
            language_code=body.language_code,
            pace=body.pace,
        )
    except sarvam_client.SarvamAPIError as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from exc
    return TTSResponse(**audio)


# ---------------------------------------------------------------------------
# Personal Notes (persistent SQLite)
# ---------------------------------------------------------------------------


@app.get("/api/books/{book_id}/notes")
def get_notes(book_id: str) -> Dict[str, Any]:
    if not db.get_book_summary(book_id):
        raise HTTPException(status_code=404, detail="Book not found.")
    return {"notes": db.list_notes(book_id)}


@app.post("/api/books/{book_id}/notes")
def add_note(book_id: str, body: NoteCreateRequest) -> Dict[str, Any]:
    if not db.get_book_summary(book_id):
        raise HTTPException(status_code=404, detail="Book not found.")
    note = db.create_note(book_id, body.model_dump())
    return {"note": note}


@app.put("/api/notes/{note_id}")
def edit_note(note_id: int, body: NoteUpdateRequest) -> Dict[str, Any]:
    note = db.update_note(note_id, body.model_dump(exclude_unset=True))
    if not note:
        raise HTTPException(status_code=404, detail="Note not found.")
    return {"note": note}


@app.delete("/api/notes/{note_id}")
def remove_note(note_id: int) -> Dict[str, Any]:
    deleted = db.delete_note(note_id)
    if not deleted:
        raise HTTPException(status_code=404, detail="Note not found.")
    return {"deleted": True, "id": note_id}


# ---------------------------------------------------------------------------
# Static Frontend
# ---------------------------------------------------------------------------

if STATIC_DIR.exists():
    app.mount("/static", StaticFiles(directory=str(STATIC_DIR)), name="static")


@app.get("/")
def serve_index():
    index_file = STATIC_DIR / "index.html"
    if not index_file.exists():
        return JSONResponse({"message": "LearnReads API is running. Frontend static/index.html not found yet."})
    return FileResponse(index_file)
