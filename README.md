# LearnReads

I started building LearnReads because I kept buying ebooks, reading two chapters, getting busy for a week, and never picking them back up again. Most web readers feel like reading a PDF, and adding a noisy chatbot on the side just makes it harder to focus.

This is a calm, browser-based EPUB reader built for the Sarvam Year-End Hackathon. The idea is simple: keep the book front and center, shift the page atmosphere gently with the chapter's mood, surface small helpful context when you want it, and make it easy to remember what happened so far without spoiling what comes next.

## What it does

- **Reads real EPUB files.** Upload a `.epub` and it extracts the metadata, cover art, chapter order, and paragraphs straight from the archive (including nested OPF folders, URL-encoded paths, EPUB 2 NCX, and EPUB 3 Nav TOCs). If `alice.epub` is in the project root on first run, it gets imported automatically so you have something to read right away.
- **Keeps the book text untouched.** Paragraphs are rendered as plain text nodes. AI highlights sit on top using validated verbatim matches, so the model can never rewrite or inject markup into the author's words.
- **Scroll-triggered emoji sparks.** When you turn on highlights (`Illuminate`) and scroll past a highlighted phrase, a small semantic emoji pops out of those words, floats upward briefly, and disappears. Nothing sits permanently beside the text, and `prefers-reduced-motion` falls back to a quiet fade. You can also turn sparks off in the `Aa` menu or hit `Replay sparks` to see them again.
- **Mood-responsive pages.** The outer reading desk shifts gradually to match the chapter's mood (warm sunlit gold for whimsy, deep twilight indigo for mystery, soft sage for nature, dusty rose for romance, and so on), while keeping the reading folio itself bright and easy on the eyes.
- **Spoiler-free recaps (`Previously…`).** When you come back to a book, the recap only looks at chapters you have already read or finished.
- **Chapter keepsake cards.** At the end of a chapter, you can unfold a short summary card with three recap lines, characters, key moments, mood, and a memorable line, then save it to your scrapbook drawer to revisit later. No quizzes.
- **Translation and read aloud.** Select any word, phrase, highlight, recap, or keepsake to translate it with Sarvam Translate (Tamil, Hindi, Telugu, Kannada, Malayalam, Bengali, Marathi, Gujarati, Odia, Punjabi, or English) or listen to it with Sarvam Bulbul TTS.
- **Margin notes and progress.** A floating, draggable notes panel persists your thoughts to SQLite alongside reading progress, completed chapters, and reading history.
- **Graceful fallback.** If the Sarvam API key isn't set or a request fails, you can still read, take notes, track progress, and use basic offline highlights and keepsakes.

## Tech stack

- **Backend:** Python 3.10+, FastAPI, Uvicorn, Pydantic, Requests, SQLite (standard library `sqlite3`)
- **EPUB parsing:** Standard library (`zipfile`, `xml.etree.ElementTree`, `html.parser`) with zip-slip and file-size guards
- **Frontend:** Plain HTML, CSS, and JavaScript (no bundler or build step)
- **AI services (backend only):**
  - `sarvam-105b` for chapter highlights, moods, keepsake cards, and spoiler-free recaps
  - `sarvam-translate:v1` for translations
  - `bulbul:v3` for text-to-speech narration

## Project layout

```text
app/
  config.py          Environment loading, paths, upload limits, supported languages
  schemas.py         Pydantic models for requests, responses, and AI output checks
  epub_parser.py     EPUB archive reader, TOC resolver, cover extractor, safety checks
  db.py              SQLite schema and helpers (books, chapters, progress, cache, keepsakes, notes)
  sarvam_client.py   Sarvam chat, translate, and TTS calls with JSON validation and fallbacks
  main.py            FastAPI routes and static file serving
static/
  index.html         Library, open-book reader, drawers, recap modal, notes panel
  styles.css         Parchment design tokens, mood atmospheres, spark and card animations
  app.js             Client state, safe DOM highlighting, IntersectionObserver sparks, audio
tests/
  test_learnreads.py EPUB parser tests and end-to-end API tests
```

## Running it locally

1. **Clone and set up a virtual environment**

   ```bash
   git clone https://github.com/jackso1328/Read-Book.git
   cd Read-Book
   python -m venv .venv
   ```

   Activate it on Windows (PowerShell):

   ```powershell
   .\.venv\Scripts\Activate.ps1
   ```

   Or on macOS/Linux:

   ```bash
   source .venv/bin/activate
   ```

2. **Install dependencies**

   ```bash
   pip install -r requirements.txt
   ```

3. **Add your Sarvam API key**

   Create a `.env` file in the project root:

   ```env
   SARVAM_API_KEY=your_key_here
   ```

   `.env` is gitignored and only ever read on the backend. Without it, the app still runs in offline fallback mode.

4. **Start the server**

   ```bash
   uvicorn app.main:app --reload
   ```

   Open `http://127.0.0.1:8000`.

## Running the tests

```bash
pip install pytest httpx
pytest -v
```

The test suite covers nested EPUB parsing, invalid/empty archive handling, `alice.epub` (when present locally), upload validation, reading progress, spoiler-free recap boundaries, keepsake saving, notes CRUD, and the offline analysis fallback.

## Privacy and security notes

- API requests to Sarvam only happen on the backend; keys are never sent to the browser.
- `.env`, `.venv/`, `data/`, SQLite files, and local `.epub`/`.zip` files are excluded in `.gitignore`.
- Uploaded EPUBs are checked for extension, file size, zip entry count, extracted size, and path traversal before anything is parsed.
- AI responses are validated with Pydantic and checked against the chapter text before highlights are shown.
