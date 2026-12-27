"""Backend-only Sarvam AI client with strict validation and graceful fallbacks.

Endpoints (verified against https://docs.sarvam.ai/):
- Chat Completions: POST https://api.sarvam.ai/v1/chat/completions (model: sarvam-105b)
- Translation:      POST https://api.sarvam.ai/translate (model: sarvam-translate:v1)
- Text-to-Speech:   POST https://api.sarvam.ai/text-to-speech (model: bulbul:v3)
"""

from __future__ import annotations

import json
import logging
import re
from collections import Counter
from typing import Any, Dict, List, Optional

import requests

from app.config import (
    SARVAM_CHAT_MODEL,
    SARVAM_CHAT_URL,
    SARVAM_TIMEOUT_SECONDS,
    SARVAM_TRANSLATE_MODEL,
    SARVAM_TRANSLATE_URL,
    SARVAM_TTS_MODEL,
    SARVAM_TTS_SPEAKER,
    SARVAM_TTS_URL,
    SUPPORTED_LANGUAGE_CODES,
    VALID_HIGHLIGHT_CATEGORIES,
    VALID_THEMES,
    get_sarvam_api_key,
)
from app.schemas import ChapterAnalysis, HighlightItem, KeepsakeCard, RecapResponse

logger = logging.getLogger(__name__)


class SarvamAPIError(RuntimeError):
    """Raised when a Sarvam API request fails."""


def _auth_headers() -> Dict[str, str]:
    key = get_sarvam_api_key()
    if not key:
        raise SarvamAPIError("SARVAM_API_KEY is not configured in .env.")
    return {
        "api-subscription-key": key,
        "Content-Type": "application/json",
    }


def _extract_json_object(raw_text: str) -> Dict[str, Any]:
    """Safely extract a JSON object from an LLM response string."""
    text = raw_text.strip()
    # Strip markdown code fences if present
    fenced = re.search(r"```(?:json)?\s*(\{.*?\})\s*```", text, flags=re.DOTALL | re.IGNORECASE)
    if fenced:
        text = fenced.group(1)
    else:
        start = text.find("{")
        end = text.rfind("}")
        if start != -1 and end != -1 and end > start:
            text = text[start : end + 1]
    return json.loads(text)


def _chat_completion(
    system_prompt: str,
    user_prompt: str,
    max_tokens: int = 1200,
    temperature: float = 0.25,
) -> str:
    payload = {
        "model": SARVAM_CHAT_MODEL,
        "messages": [
            {"role": "system", "content": system_prompt},
            {"role": "user", "content": user_prompt},
        ],
        "reasoning_effort": None,
        "max_tokens": max_tokens,
        "temperature": temperature,
    }
    try:
        resp = requests.post(
            SARVAM_CHAT_URL,
            headers=_auth_headers(),
            json=payload,
            timeout=SARVAM_TIMEOUT_SECONDS,
        )
    except requests.RequestException as exc:
        raise SarvamAPIError(f"Could not reach Sarvam AI: {exc}") from exc

    if resp.status_code != 200:
        detail = resp.text[:300].strip()
        logger.warning("Sarvam chat returned %s: %s", resp.status_code, detail)
        raise SarvamAPIError(f"Sarvam AI returned status {resp.status_code}.")

    data = resp.json()
    try:
        content = data["choices"][0]["message"]["content"]
    except (KeyError, IndexError, TypeError) as exc:
        raise SarvamAPIError("Unexpected response format from Sarvam AI.") from exc
    if not content:
        raise SarvamAPIError("Sarvam AI returned an empty response.")
    return str(content)


def _excerpt_for_analysis(paragraphs: List[str], max_chars: int = 7500) -> str:
    """Build a representative chapter excerpt respecting token limits."""
    joined = "\n\n".join(paragraphs)
    if len(joined) <= max_chars:
        return joined
    head = joined[: int(max_chars * 0.65)]
    tail = joined[-int(max_chars * 0.30) :]
    return f"{head}\n\n[...]\n\n{tail}"


def _fallback_theme(text: str) -> str:
    low = text.lower()
    scores = {
        "mystery": sum(low.count(w) for w in ("secret", "shadow", "dark", "mystery", "strange", "whisper", "hidden", "locked")),
        "romance": sum(low.count(w) for w in ("love", "heart", "kiss", "beloved", "darling", "tender", "affection", "sweet")),
        "nature": sum(low.count(w) for w in ("garden", "forest", "tree", "river", "flower", "sky", "breeze", "meadow", "grass")),
        "adventure": sum(low.count(w) for w in ("journey", "run", "race", "quest", "sword", "ship", "explore", "escape", "hurried")),
        "melancholy": sum(low.count(w) for w in ("tears", "sad", "cried", "lonely", "sorry", "wept", "grief", "sigh", "pool of tears")),
        "whimsy": sum(low.count(w) for w in ("rabbit", "curious", "wonder", "magic", "tea-party", "queen", "cheshire", "dream")),
    }
    best = max(scores, key=lambda k: scores[k])
    return best if scores[best] >= 2 else "classic"


def _fallback_analysis(title: str, paragraphs: List[str], reason: str) -> ChapterAnalysis:
    """Graceful offline heuristic analysis when Sarvam AI is unavailable."""
    full_text = "\n\n".join(paragraphs)
    theme = _fallback_theme(f"{title} {full_text}")
    mood_map = {
        "mystery": "Mysterious",
        "romance": "Warm & Tender",
        "nature": "Pastoral & Fresh",
        "adventure": "Brisk & Adventurous",
        "melancholy": "Reflective & Melancholic",
        "whimsy": "Playful & Curious",
        "classic": "Calm & Literary",
    }

    # Find likely character names (repeated capitalized words not at sentence starts)
    stop_caps = {
        "The", "And", "But", "She", "He", "They", "You", "Her", "His", "Its",
        "What", "When", "Where", "Why", "How", "This", "That", "There", "Here",
        "Well", "Now", "Then", "Yes", "No", "Oh", "Chapter", "One", "Two",
    }
    candidates = re.findall(r"(?<=[a-z,;:]\s)([A-Z][a-z]{2,}(?:\s+[A-Z][a-z]{2,})?)", full_text)
    counts = Counter(c.strip() for c in candidates if c.strip().split()[0] not in stop_caps)
    highlights: List[HighlightItem] = []
    seen_lower = set()
    for name, _ in counts.most_common(6):
        if name.lower() not in seen_lower and name in full_text:
            seen_lower.add(name.lower())
            highlights.append(
                HighlightItem(
                    text=name,
                    category="character",
                    explanation=f"Recurring figure or named place appearing in {title}.",
                    emoji="👤",
                )
            )

    # Extract a couple of uncommon long words for vocabulary
    words = re.findall(r"\b[a-z]{9,18}\b", full_text.lower())
    common_long = {"something", "everything", "sometimes", "beginning", "thoughtful", "yesterday", "beautiful", "themselves", "remembered", "understand"}
    for word, _ in Counter(w for w in words if w not in common_long).most_common(4):
        match = re.search(rf"\b{re.escape(word)}\b", full_text, flags=re.IGNORECASE)
        if match and match.group(0).lower() not in seen_lower:
            seen_lower.add(match.group(0).lower())
            highlights.append(
                HighlightItem(
                    text=match.group(0),
                    category="vocabulary",
                    explanation="Notable literary vocabulary word found in this chapter.",
                    emoji="📖",
                )
            )

    return ChapterAnalysis(
        theme=theme if theme in VALID_THEMES else "classic",
        mood_label=mood_map.get(theme, "Calm & Literary"),
        mood_reason="Detected locally while Sarvam AI is unavailable.",
        highlights=highlights[:10],
        source="fallback",
        fallback_notice=reason,
    )


def analyze_chapter(title: str, paragraphs: List[str]) -> ChapterAnalysis:
    """Analyze a chapter using Sarvam 105B for semantic highlights and mood theme."""
    full_text = "\n\n".join(paragraphs)
    if not full_text.strip():
        return ChapterAnalysis(theme="classic", mood_label="Quiet", source="fallback")

    excerpt = _excerpt_for_analysis(paragraphs)
    system_prompt = (
        "You are a literary reading companion inside LearnReads. "
        "Analyze ONLY the provided chapter text. Do NOT mention later chapters or spoilers. "
        "Return STRICTLY valid JSON with this exact schema:\n"
        "{\n"
        '  "theme": "classic|mystery|romance|nature|adventure|melancholy|whimsy|calm",\n'
        '  "mood_label": "short 1-3 word mood",\n'
        '  "mood_reason": "one brief sentence explaining the mood",\n'
        '  "highlights": [\n'
        "    {\n"
        '      "text": "EXACT verbatim substring from the chapter text (2-6 words max)",\n'
        '      "category": "concept|character|term|phrase|vocabulary",\n'
        '      "explanation": "clear, friendly 1-sentence note (max 25 words)",\n'
        '      "emoji": "single subtle emoji"\n'
        "    }\n"
        "  ]\n"
        "}\n"
        "Provide 8 to 14 high-value highlights across categories. Every highlight `text` MUST appear verbatim in the chapter."
    )
    user_prompt = f"Chapter Title: {title}\n\nChapter Text:\n{excerpt}"

    try:
        raw = _chat_completion(system_prompt, user_prompt, max_tokens=1100, temperature=0.2)
        parsed = _extract_json_object(raw)
        theme = str(parsed.get("theme", "classic")).lower().strip()
        if theme not in VALID_THEMES:
            theme = _fallback_theme(full_text)

        valid_highlights: List[HighlightItem] = []
        seen = set()
        low_full = full_text.lower()

        for item in parsed.get("highlights", []):
            if not isinstance(item, dict):
                continue
            text = str(item.get("text", "")).strip().strip('"\'')
            if len(text) < 2 or len(text) > 120:
                continue
            if text.lower() in seen:
                continue
            # Strictly ensure highlight exists verbatim (case-insensitive check) so book text is never altered
            if text.lower() not in low_full:
                continue
            category = str(item.get("category", "concept")).lower().strip()
            if category not in VALID_HIGHLIGHT_CATEGORIES:
                category = "concept"
            explanation = str(item.get("explanation", "")).strip() or "Notable detail from this passage."
            emoji = str(item.get("emoji", "✨")).strip()[:4] or "✨"
            seen.add(text.lower())
            valid_highlights.append(
                HighlightItem(
                    text=text,
                    category=category,
                    explanation=explanation[:300],
                    emoji=emoji,
                )
            )
            if len(valid_highlights) >= 16:
                break

        return ChapterAnalysis(
            theme=theme,  # type: ignore[arg-type]
            mood_label=str(parsed.get("mood_label", "Reflective")).strip()[:50] or "Reflective",
            mood_reason=str(parsed.get("mood_reason", "")).strip()[:260],
            highlights=valid_highlights,
            source="sarvam",
        )
    except Exception as exc:
        logger.info("Falling back to local chapter analysis: %s", exc)
        return _fallback_analysis(title, paragraphs, str(exc))


def _fallback_keepsake(chapter_index: int, title: str, paragraphs: List[str], reason: str) -> KeepsakeCard:
    first = paragraphs[0][:220] + ("..." if len(paragraphs[0]) > 220 else "") if paragraphs else ""
    mid = paragraphs[len(paragraphs) // 2][:180] if len(paragraphs) > 2 else ""
    last = paragraphs[-1][:180] if len(paragraphs) > 1 else ""
    summary_lines = [s for s in [first, mid, last] if s][:3]
    memorable = next((p for p in paragraphs if '"' in p or "“" in p), None)
    if memorable and len(memorable) > 220:
        memorable = memorable[:217].rstrip() + "..."
    theme = _fallback_theme("\n".join(paragraphs))
    return KeepsakeCard(
        chapter_index=chapter_index,
        chapter_title=title,
        summary_lines=summary_lines,
        characters=[],
        key_events=[f"Opened with: {title}"],
        mood=theme.capitalize(),
        theme=theme if theme in VALID_THEMES else "classic",  # type: ignore[arg-type]
        memorable_line=memorable,
        source="fallback",
        fallback_notice=reason,
    )


def generate_keepsake(chapter_index: int, title: str, paragraphs: List[str]) -> KeepsakeCard:
    """Generate a spoiler-free visual chapter keepsake card using Sarvam 105B."""
    excerpt = _excerpt_for_analysis(paragraphs, max_chars=7500)
    system_prompt = (
        "You create beautiful end-of-chapter keepsake cards for ebook readers in LearnReads. "
        "Use ONLY the provided chapter text. No spoilers beyond this chapter. No quizzes. "
        "Return STRICTLY valid JSON:\n"
        "{\n"
        '  "chapter_title": "chapter title",\n'
        '  "summary_lines": ["Line 1 (concise)", "Line 2 (concise)", "Line 3 (concise)"],\n'
        '  "characters": ["Name 1", "Name 2"],\n'
        '  "key_events": ["Short event 1", "Short event 2", "Short event 3"],\n'
        '  "mood": "1-3 word mood",\n'
        '  "theme": "classic|mystery|romance|nature|adventure|melancholy|whimsy|calm",\n'
        '  "memorable_line": "a short verbatim quote from the chapter or null"\n'
        "}"
    )
    user_prompt = f"Chapter Title: {title}\n\nChapter Text:\n{excerpt}"

    try:
        raw = _chat_completion(system_prompt, user_prompt, max_tokens=800, temperature=0.3)
        parsed = _extract_json_object(raw)
        theme = str(parsed.get("theme", "classic")).lower().strip()
        if theme not in VALID_THEMES:
            theme = _fallback_theme(excerpt)
        summary_lines = [str(s).strip() for s in parsed.get("summary_lines", []) if str(s).strip()][:3]
        if not summary_lines:
            summary_lines = [f"A memorable chapter titled {title}."]
        characters = [str(c).strip() for c in parsed.get("characters", []) if str(c).strip()][:10]
        key_events = [str(e).strip() for e in parsed.get("key_events", []) if str(e).strip()][:5]
        memorable = parsed.get("memorable_line")
        memorable_str = str(memorable).strip()[:360] if memorable else None
        return KeepsakeCard(
            chapter_index=chapter_index,
            chapter_title=str(parsed.get("chapter_title") or title).strip()[:180],
            summary_lines=summary_lines,
            characters=characters,
            key_events=key_events,
            mood=str(parsed.get("mood", "Reflective")).strip()[:50] or "Reflective",
            theme=theme,  # type: ignore[arg-type]
            memorable_line=memorable_str,
            source="sarvam",
        )
    except Exception as exc:
        logger.info("Falling back to local keepsake card: %s", exc)
        return _fallback_keepsake(chapter_index, title, paragraphs, str(exc))


def generate_recap(
    book_id: str,
    book_title: str,
    prior_chapters: List[Dict[str, Any]],
) -> RecapResponse:
    """Generate a strictly spoiler-free 'Previously...' recap from already-read chapters."""
    covered_indices = [ch["chapter_index"] for ch in prior_chapters]
    covered_titles = [ch["title"] for ch in prior_chapters]

    if not prior_chapters:
        return RecapResponse(
            book_id=book_id,
            book_title=book_title,
            covered_chapters=[],
            covered_titles=[],
            recap_text="You are just beginning this book. Finish a chapter to unlock a spoiler-free recap here.",
            key_reminders=[],
            source="fallback",
        )

    # Compact each prior chapter strictly to avoid context bloat
    per_ch_budget = max(400, 5500 // max(1, len(prior_chapters)))
    digest_parts = []
    for ch in prior_chapters:
        text = " ".join(ch["paragraphs"])[:per_ch_budget]
        digest_parts.append(f"[{ch['title']}]\n{text}")
    digest = "\n\n".join(digest_parts)

    system_prompt = (
        "You write warm, spoiler-free 'Previously on...' recaps for readers returning to an ebook. "
        "CRITICAL RULE: Only reference events present in the provided chapters. "
        "Never hint at, predict, or reveal anything from later chapters. "
        "Return STRICTLY valid JSON:\n"
        "{\n"
        '  "recap_text": "2-4 inviting sentences summarizing what happened so far",\n'
        '  "key_reminders": ["short reminder 1", "short reminder 2", "short reminder 3"]\n'
        "}"
    )
    user_prompt = f"Book: {book_title}\nChapters completed so far:\n\n{digest}"

    try:
        raw = _chat_completion(system_prompt, user_prompt, max_tokens=550, temperature=0.3)
        parsed = _extract_json_object(raw)
        recap_text = str(parsed.get("recap_text", "")).strip()
        reminders = [str(r).strip() for r in parsed.get("key_reminders", []) if str(r).strip()][:5]
        if not recap_text:
            raise SarvamAPIError("Empty recap generated.")
        return RecapResponse(
            book_id=book_id,
            book_title=book_title,
            covered_chapters=covered_indices,
            covered_titles=covered_titles,
            recap_text=recap_text,
            key_reminders=reminders,
            source="sarvam",
        )
    except Exception as exc:
        logger.info("Falling back to local recap: %s", exc)
        title_list = ", ".join(covered_titles[:4])
        return RecapResponse(
            book_id=book_id,
            book_title=book_title,
            covered_chapters=covered_indices,
            covered_titles=covered_titles,
            recap_text=f"So far in {book_title}, you have read through {title_list}. Revisit your saved keepsake cards to refresh the details before continuing.",
            key_reminders=[f"Completed: {t}" for t in covered_titles[-3:]],
            source="fallback",
            fallback_notice=str(exc),
        )


def translate_text(
    text: str,
    target_language_code: str,
    source_language_code: str = "en-IN",
) -> str:
    """Translate text using Sarvam Translate API."""
    if target_language_code not in SUPPORTED_LANGUAGE_CODES:
        raise SarvamAPIError(f"Unsupported target language: {target_language_code}")
    if target_language_code == source_language_code:
        return text

    payload = {
        "model": SARVAM_TRANSLATE_MODEL,
        "input": text[:1500],
        "source_language_code": source_language_code,
        "target_language_code": target_language_code,
    }
    try:
        resp = requests.post(
            SARVAM_TRANSLATE_URL,
            headers=_auth_headers(),
            json=payload,
            timeout=SARVAM_TIMEOUT_SECONDS,
        )
    except requests.RequestException as exc:
        raise SarvamAPIError(f"Could not reach Sarvam Translate: {exc}") from exc

    if resp.status_code != 200:
        logger.warning("Sarvam Translate returned %s: %s", resp.status_code, resp.text[:250])
        raise SarvamAPIError(f"Sarvam Translate returned status {resp.status_code}.")

    data = resp.json()
    translated = data.get("translated_text")
    if not translated:
        raise SarvamAPIError("Sarvam Translate returned no translated text.")
    return str(translated)


def synthesize_speech(
    text: str,
    language_code: str = "en-IN",
    pace: float = 1.0,
) -> Dict[str, str]:
    """Synthesize speech using Sarvam Bulbul TTS API."""
    if language_code not in SUPPORTED_LANGUAGE_CODES:
        language_code = "en-IN"

    payload = {
        "text": text[:2400],
        "language_code": language_code,
        "model": SARVAM_TTS_MODEL,
        "speaker": SARVAM_TTS_SPEAKER,
        "pace": max(0.5, min(2.0, pace)),
        "speech_sample_rate": 22050,
    }
    try:
        resp = requests.post(
            SARVAM_TTS_URL,
            headers=_auth_headers(),
            json=payload,
            timeout=SARVAM_TIMEOUT_SECONDS,
        )
    except requests.RequestException as exc:
        raise SarvamAPIError(f"Could not reach Sarvam Bulbul TTS: {exc}") from exc

    if resp.status_code != 200:
        logger.warning("Sarvam TTS returned %s: %s", resp.status_code, resp.text[:250])
        raise SarvamAPIError(f"Sarvam TTS returned status {resp.status_code}.")

    data = resp.json()
    audios = data.get("audios") or []
    if not audios:
        raise SarvamAPIError("Sarvam TTS returned no audio data.")
    return {
        "audio_base64": str(audios[0]),
        "mime_type": "audio/wav",
        "language_code": language_code,
        "speaker": SARVAM_TTS_SPEAKER,
    }
