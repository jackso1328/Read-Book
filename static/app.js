/* LearnReads — "The Living Storybook" Frontend Engine
 * Book prose is rendered strictly via DOM text nodes so AI output can never rewrite or inject markup.
 * Highlight emojis are NEVER static; they emerge dynamically from each highlight on scroll via IntersectionObserver.
 */

const state = {
  books: [],
  languages: [
    { code: "ta-IN", name: "Tamil", native: "தமிழ்" },
    { code: "hi-IN", name: "Hindi", native: "हिन्दी" },
    { code: "te-IN", name: "Telugu", native: "తెలుగు" },
    { code: "kn-IN", name: "Kannada", native: "ಕನ್ನಡ" },
    { code: "ml-IN", name: "Malayalam", native: "മലയാളം" },
    { code: "bn-IN", name: "Bengali", native: "বাংলা" },
    { code: "mr-IN", name: "Marathi", native: "मराठी" },
    { code: "gu-IN", name: "Gujarati", native: "ગુજરાતી" },
    { code: "pa-IN", name: "Punjabi", native: "ਪੰਜਾਬੀ" },
    { code: "od-IN", name: "Odia", native: "ଓଡ଼ିଆ" },
    { code: "en-IN", name: "English", native: "English" },
  ],
  targetLang: localStorage.getItem("lr_lang") || "ta-IN",
  fontSize: parseInt(localStorage.getItem("lr_font_size") || "19", 10),
  themeOverride: localStorage.getItem("lr_theme_override") || "auto",
  readingMode: localStorage.getItem("lr_reading_mode") || "scroll",
  showHighlights: true,
  emojiSparksEnabled: localStorage.getItem("lr_emoji_sparks") !== "false",

  book: null,
  chapters: [],
  chapter: null,
  chapterIndex: 0,
  analysis: null,
  keepsake: null,
  keepsakeSaved: false,
  savedKeepsakeIndices: [],
  notes: [],
  editingNoteId: null,
  selectedParagraphIndex: null,
  selectedText: "",

  pageIndex: 0,
  pages: [],
  lastRecapText: "",
  lastKeepsakeText: "",
  currentTooltipTerm: "",
  audioUrl: null,
  progressTimer: null,
  bannerDismissed: false,
};

// Scroll-triggered emoji spark observer state
let sparkObserver = null;
const sparkCooldowns = new Map(); // key -> timestamp ms
let sparkQueue = [];
let sparkTimer = null;
const SPARK_COOLDOWN_MS = 8000;
const SPARK_STAGGER_MS = 380;

function toRoman(num) {
  const pairs = [[10, "X"], [9, "IX"], [5, "V"], [4, "IV"], [1, "I"]];
  let n = Math.max(1, num);
  let out = "";
  for (const [val, sym] of pairs) {
    while (n >= val) { out += sym; n -= val; }
  }
  return out;
}

function pickSemanticEmoji(item) {
  const existing = (item && item.emoji || "").trim();
  const txt = `${item && item.text || ""} ${item && item.explanation || ""}`.toLowerCase();
  // Prefer Sarvam's emoji unless missing or generic sparkle
  if (existing && existing !== "✨" && existing !== "✦") return existing;
  if (/rabbit|hare|bunny/.test(txt)) return "🐇";
  if (/watch|clock|time|late|hour|minute/.test(txt)) return "⌚";
  if (/flower|rose|garden|petal|bloom|daisy/.test(txt)) return "🌸";
  if (/tear|cry|wept|pool|rain|water|sea/.test(txt)) return "💧";
  if (/key|lock|door/.test(txt)) return "🗝️";
  if (/tea|cup|kettle|saucer/.test(txt)) return "🍵";
  if (/cake|marmalade|tart|eat|drink|bottle/.test(txt)) return "🍰";
  if (/queen|king|crown|royal|court|duchess/.test(txt)) return "👑";
  if (/cat|cheshire|grin/.test(txt)) return "🐈";
  if (/card|spade|diamond|club/.test(txt)) return "🃏";
  if (/book|read|library|page|story/.test(txt)) return "📖";
  if (/heart|love|affection|beloved/.test(txt)) return "💗";
  if (/tree|forest|leaf|grass|nature|meadow/.test(txt)) return "🌿";
  if (/map|compass|latitude|longitude|earth|world/.test(txt)) return "🧭";
  return existing || "✦";
}

const $ = (id) => document.getElementById(id);

function showToast(msg, duration = 3200) {
  const el = $("toast");
  el.textContent = msg;
  el.classList.remove("hidden");
  clearTimeout(showToast._timer);
  showToast._timer = setTimeout(() => el.classList.add("hidden"), duration);
}

async function apiFetch(url, options = {}) {
  const resp = await fetch(url, options);
  let data = null;
  try {
    data = await resp.json();
  } catch {
    data = null;
  }
  if (!resp.ok) {
    const msg = (data && (data.detail || data.message)) || `Request failed (${resp.status})`;
    throw new Error(msg);
  }
  return data;
}

// Map themes or mood adjectives cleanly to our Living Storybook CSS atmospheres
function resolveAtmosphere(theme, moodLabel = "") {
  if (state.themeOverride !== "auto") return state.themeOverride;
  const mood = `${theme || ""} ${moodLabel || ""}`.toLowerCase();
  if (/joy|happy|cheer|sunny|bright|delight/.test(mood)) return "joyful";
  if (/myster|dark|shadow|secret|eerie|suspense/.test(mood)) return "mystery";
  if (/tense|urgent|danger|anxious|storm|dramatic/.test(mood)) return "tense";
  if (/reflect|thought|nostalg|wistful|contemp|dream/.test(mood)) return "reflective";
  if (/melanchol|sad|sorrow|tear|lonely|grief/.test(mood)) return "melancholy";
  if (/romanc|love|tender|warm|affection|heart/.test(mood)) return "romance";
  if (/nature|forest|garden|peace|pastoral|serene|gentle/.test(mood)) return "nature";
  if (/adventur|quest|journey|brisk|bold|exciting/.test(mood)) return "adventure";
  if (/whims|curious|playful|magic|wonder/.test(mood)) return "whimsy";
  if (/calm|quiet/.test(mood)) return "calm";
  return theme || "classic";
}

function applyTheme(detectedTheme, moodLabel = "") {
  const resolved = resolveAtmosphere(detectedTheme, moodLabel);
  document.documentElement.setAttribute("data-theme", resolved);
}

function applyFontSize(size) {
  state.fontSize = Math.max(16, Math.min(26, size));
  document.documentElement.style.setProperty("--reader-font-size", `${state.fontSize}px`);
  localStorage.setItem("lr_font_size", String(state.fontSize));
  $("font-size-slider").value = String(state.fontSize);
}

function populateLanguages() {
  const select = $("language-select");
  select.innerHTML = "";
  state.languages.forEach((lang) => {
    const opt = document.createElement("option");
    opt.value = lang.code;
    opt.textContent = `${lang.name} (${lang.native})`;
    if (lang.code === state.targetLang) opt.selected = true;
    select.appendChild(opt);
  });
}

function estimateReadingMinutes(wordCount) {
  const mins = Math.max(1, Math.round((wordCount || 0) / 220));
  return `${mins} min read`;
}

function showPageVeil(title, durationMs = 460) {
  const veil = $("page-veil");
  const kicker = $("page-veil-kicker");
  if (kicker) kicker.textContent = "Opening Storybook";
  $("page-veil-title").textContent = title || "Opening chapter…";
  veil.classList.remove("hidden");
  requestAnimationFrame(() => veil.classList.add("visible"));
  return new Promise((resolve) => {
    setTimeout(() => {
      veil.classList.remove("visible");
      setTimeout(() => veil.classList.add("hidden"), 380);
      resolve();
    }, durationMs);
  });
}

// ==================== SCROLL-TRIGGERED EMOJI SPARK ENGINE ====================

function cleanupSparkObserver() {
  if (sparkObserver) {
    sparkObserver.disconnect();
    sparkObserver = null;
  }
  sparkQueue = [];
  if (sparkTimer) {
    clearTimeout(sparkTimer);
    sparkTimer = null;
  }
}

function triggerEmojiBurst(el, emoji, key, force = false) {
  if (!el || !emoji || !el.isConnected) return;
  if (!state.emojiSparksEnabled && !force) return;

  const now = Date.now();
  const last = sparkCooldowns.get(key) || 0;
  if (!force && now - last < SPARK_COOLDOWN_MS) return;
  sparkCooldowns.set(key, now);

  // Brief subtle glow on the exact highlighted phrase
  el.classList.add("spark-active");
  setTimeout(() => el.classList.remove("spark-active"), 900);

  // Spawn ephemeral emoji directly from the highlight element
  const burst = document.createElement("span");
  burst.className = "hl-emoji-burst";
  burst.textContent = emoji;
  burst.setAttribute("aria-hidden", "true");
  el.appendChild(burst);

  const removeBurst = () => {
    if (burst.parentNode) burst.parentNode.removeChild(burst);
  };
  burst.addEventListener("animationend", removeBurst, { once: true });
  setTimeout(removeBurst, 2400);
}

function replayVisibleSparks() {
  const container = $("chapter-content");
  if (!container) return;
  const targets = Array.from(container.querySelectorAll(".hl-span[data-spark-emoji]"));
  const visible = targets.filter((el) => {
    const r = el.getBoundingClientRect();
    return r.bottom > 0 && r.top < window.innerHeight;
  });
  const pool = visible.length ? visible : targets.slice(0, 4);
  if (!pool.length) {
    showToast("Click ✦ Illuminate first to reveal story highlights.");
    return;
  }
  pool.forEach((el, idx) => {
    setTimeout(() => {
      triggerEmojiBurst(el, el.dataset.sparkEmoji, el.dataset.sparkKey || String(idx), true);
    }, idx * 280);
  });
}

function processSparkQueue() {
  if (sparkTimer || !sparkQueue.length) return;
  const next = sparkQueue.shift();
  triggerEmojiBurst(next.el, next.emoji, next.key, false);
  if (sparkQueue.length) {
    sparkTimer = setTimeout(() => {
      sparkTimer = null;
      processSparkQueue();
    }, SPARK_STAGGER_MS);
  }
}

function setupHighlightSparkObserver(container) {
  cleanupSparkObserver();
  if (!state.emojiSparksEnabled || !("IntersectionObserver" in window)) return;

  const targets = container.querySelectorAll(".hl-span[data-spark-emoji]");
  if (!targets.length) return;

  sparkObserver = new IntersectionObserver(
    (entries) => {
      const now = Date.now();
      entries.forEach((entry) => {
        if (!entry.isIntersecting) return;
        const el = entry.target;
        const key = el.dataset.sparkKey;
        const emoji = el.dataset.sparkEmoji;
        if (!key || !emoji) return;

        const last = sparkCooldowns.get(key) || 0;
        if (now - last < SPARK_COOLDOWN_MS) return;

        // Avoid duplicate queuing of the same highlight
        if (!sparkQueue.some((item) => item.key === key)) {
          sparkQueue.push({ el, emoji, key });
        }
      });
      processSparkQueue();
    },
    {
      // Trigger gently as the phrase approaches the comfortable reading band
      rootMargin: "-8% 0px -16% 0px",
      threshold: 0.35,
    }
  );

  targets.forEach((el) => sparkObserver.observe(el));
}

// ==================== INITIALIZATION ====================

async function init() {
  applyFontSize(state.fontSize);
  $("theme-select").value = state.themeOverride;
  $("toggle-emoji-sparks").checked = state.emojiSparksEnabled;
  updateReadingModeButtons();
  updateRatioReadout();
  window.addEventListener("resize", updateRatioReadout, { passive: true });
  populateLanguages();
  bindEvents();
  initNotesDrag();

  try {
    const health = await apiFetch("/api/health");
    if (health.supported_languages) {
      state.languages = health.supported_languages;
      populateLanguages();
    }
    const badge = $("sarvam-badge");
    if (health.sarvam_configured) {
      badge.textContent = "Sarvam AI Ready";
      badge.classList.add("ok");
    } else {
      badge.textContent = "Offline fallback mode";
    }
  } catch {
    $("sarvam-badge").textContent = "API status unknown";
  }

  await loadLibrary();
}

function bindEvents() {
  $("btn-home").addEventListener("click", showLibraryView);

  // Upload dropzone
  const dz = $("upload-dropzone");
  const input = $("epub-file-input");
  dz.addEventListener("click", () => input.click());
  dz.addEventListener("keydown", (e) => {
    if (e.key === "Enter" || e.key === " ") {
      e.preventDefault();
      input.click();
    }
  });
  dz.addEventListener("dragover", (e) => {
    e.preventDefault();
    dz.classList.add("dragover");
  });
  dz.addEventListener("dragleave", () => dz.classList.remove("dragover"));
  dz.addEventListener("drop", (e) => {
    e.preventDefault();
    dz.classList.remove("dragover");
    if (e.dataTransfer.files && e.dataTransfer.files[0]) {
      pulseDropzone();
      uploadEpub(e.dataTransfer.files[0]);
    }
  });
  input.addEventListener("change", () => {
    if (input.files && input.files[0]) {
      pulseDropzone();
      uploadEpub(input.files[0]);
      input.value = "";
    }
  });

  // Topbar reader controls
  $("btn-toc").addEventListener("click", () => {
    renderTocDrawer();
    $("toc-drawer").classList.toggle("hidden");
  });
  $("btn-recap").addEventListener("click", openRecapModal);
  $("btn-banner-recap").addEventListener("click", () => {
    $("recap-banner").classList.add("hidden");
    openRecapModal();
  });
  $("btn-banner-dismiss").addEventListener("click", () => {
    state.bannerDismissed = true;
    $("recap-banner").classList.add("hidden");
  });
  $("btn-analyze").addEventListener("click", () => analyzeCurrentChapter(true));
  const replayBtn = $("btn-replay-sparks");
  if (replayBtn) replayBtn.addEventListener("click", replayVisibleSparks);
  $("btn-keepsakes-drawer").addEventListener("click", openKeepsakesDrawer);
  $("btn-notes-toggle").addEventListener("click", () => $("notes-panel").classList.toggle("hidden"));
  $("btn-notes-close").addEventListener("click", () => $("notes-panel").classList.add("hidden"));
  $("btn-settings").addEventListener("click", (e) => {
    e.stopPropagation();
    $("settings-popover").classList.toggle("hidden");
  });

  // Drawer close buttons
  document.querySelectorAll("[data-close]").forEach((btn) => {
    btn.addEventListener("click", () => $(btn.dataset.close).classList.add("hidden"));
  });

  // TOC drawer tabs
  document.querySelectorAll("[data-toc-tab]").forEach((btn) => {
    btn.addEventListener("click", () => {
      document.querySelectorAll("[data-toc-tab]").forEach((b) => b.classList.remove("active"));
      btn.classList.add("active");
      const tab = btn.dataset.tocTab;
      $("chapter-list").classList.toggle("hidden", tab !== "chapters");
      $("history-list").classList.toggle("hidden", tab !== "history");
    });
  });

  // Settings
  $("font-size-slider").addEventListener("input", (e) => applyFontSize(parseInt(e.target.value, 10)));
  $("language-select").addEventListener("change", (e) => {
    state.targetLang = e.target.value;
    localStorage.setItem("lr_lang", state.targetLang);
    showToast(`Translation language set to ${e.target.options[e.target.selectedIndex].text}`);
  });
  $("theme-select").addEventListener("change", (e) => {
    state.themeOverride = e.target.value;
    localStorage.setItem("lr_theme_override", state.themeOverride);
    applyTheme(state.analysis ? state.analysis.theme : "classic", state.analysis ? state.analysis.mood_label : "");
  });
  $("toggle-emoji-sparks").addEventListener("change", (e) => {
    state.emojiSparksEnabled = e.target.checked;
    localStorage.setItem("lr_emoji_sparks", String(state.emojiSparksEnabled));
    if (state.emojiSparksEnabled) {
      setupHighlightSparkObserver($("chapter-content"));
      showToast("Scroll emoji sparks enabled.");
    } else {
      cleanupSparkObserver();
      showToast("Scroll emoji sparks paused.");
    }
  });
  $("mode-scroll").addEventListener("click", () => setReadingMode("scroll"));
  $("mode-paged").addEventListener("click", () => setReadingMode("paged"));

  // Pagination & chapter nav
  $("btn-page-prev").addEventListener("click", () => goToPage(state.pageIndex - 1));
  $("btn-page-next").addEventListener("click", () => goToPage(state.pageIndex + 1));
  if ($("btn-margin-prev")) $("btn-margin-prev").addEventListener("click", () => goToPage(state.pageIndex - 1));
  if ($("btn-margin-next")) $("btn-margin-next").addEventListener("click", () => goToPage(state.pageIndex + 1));
  $("btn-prev-chapter").addEventListener("click", () => {
    if (state.chapterIndex > 0) loadChapter(state.chapterIndex - 1);
  });
  $("btn-next-chapter").addEventListener("click", async () => {
    if (!state.book) return;
    await saveProgress(true);
    if (state.chapterIndex < state.book.total_chapters - 1) {
      loadChapter(state.chapterIndex + 1);
    } else {
      showToast("You reached the final page of this book.");
      loadKeepsakeCard(state.chapterIndex);
    }
  });
  $("btn-open-keepsake").addEventListener("click", () => loadKeepsakeCard(state.chapterIndex));

  // Keepsake actions
  $("btn-save-keepsake").addEventListener("click", saveCurrentKeepsake);
  $("btn-listen-keepsake").addEventListener("click", () => {
    if (state.lastKeepsakeText) playTTS(state.lastKeepsakeText, "Chapter keepsake");
  });
  $("btn-translate-keepsake").addEventListener("click", async () => {
    if (!state.lastKeepsakeText) return;
    await translateInto(state.lastKeepsakeText, $("keepsake-translation"));
  });

  // Recap actions
  $("btn-listen-recap").addEventListener("click", () => {
    if (state.lastRecapText) playTTS(state.lastRecapText, "Previously recap");
  });
  $("btn-translate-recap").addEventListener("click", async () => {
    if (!state.lastRecapText) return;
    await translateInto(state.lastRecapText, $("recap-translation"));
  });

  // Highlight tooltip actions
  $("tooltip-close").addEventListener("click", () => $("highlight-tooltip").classList.add("hidden"));
  $("tooltip-translate").addEventListener("click", async () => {
    if (!state.currentTooltipTerm) return;
    await translateInto(state.currentTooltipTerm, $("tooltip-result"));
  });
  $("tooltip-listen").addEventListener("click", () => {
    if (state.currentTooltipTerm) playTTS(state.currentTooltipTerm, "Selected phrase");
  });
  $("tooltip-note").addEventListener("click", () => {
    openNoteWithPrefill(state.currentTooltipTerm, $("tooltip-desc").textContent);
    $("highlight-tooltip").classList.add("hidden");
  });

  // Text selection popover
  document.addEventListener("mouseup", handleTextSelection);
  $("sel-translate").addEventListener("click", async () => {
    if (!state.selectedText) return;
    $("selection-popover").classList.add("hidden");
    const tip = $("highlight-tooltip");
    $("tooltip-badge").textContent = "translation";
    $("tooltip-term").textContent = state.selectedText.slice(0, 120);
    $("tooltip-desc").textContent = "";
    $("tooltip-result").classList.add("hidden");
    tip.style.left = `${Math.max(16, Math.min(window.innerWidth - 340, window.innerWidth / 2 - 165))}px`;
    tip.style.top = "120px";
    tip.classList.remove("hidden");
    state.currentTooltipTerm = state.selectedText;
    await translateInto(state.selectedText, $("tooltip-result"));
  });
  $("sel-listen").addEventListener("click", () => {
    if (!state.selectedText) return;
    $("selection-popover").classList.add("hidden");
    playTTS(state.selectedText, "Selected passage");
  });
  $("sel-note").addEventListener("click", () => {
    if (!state.selectedText) return;
    $("selection-popover").classList.add("hidden");
    openNoteWithPrefill("Saved passage", `"${state.selectedText}"`);
  });

  // Notes composer
  $("btn-note-save").addEventListener("click", saveNote);
  $("btn-note-cancel").addEventListener("click", resetNoteComposer);

  // Audio close
  $("btn-audio-close").addEventListener("click", () => {
    $("audio-element").pause();
    $("audio-bar").classList.add("hidden");
  });

  // Scroll tracking
  window.addEventListener("scroll", handleScroll, { passive: true });

  // Outside click to close popovers
  document.addEventListener("click", (e) => {
    const settings = $("settings-popover");
    if (!settings.classList.contains("hidden") && !settings.contains(e.target) && e.target !== $("btn-settings")) {
      settings.classList.add("hidden");
    }
    const sel = $("selection-popover");
    if (!sel.classList.contains("hidden") && !sel.contains(e.target)) {
      sel.classList.add("hidden");
    }
  });

  // Keyboard shortcuts
  document.addEventListener("keydown", (e) => {
    if (e.key === "Escape") {
      $("highlight-tooltip").classList.add("hidden");
      $("recap-modal").classList.add("hidden");
      $("settings-popover").classList.add("hidden");
      $("toc-drawer").classList.add("hidden");
      $("keepsakes-drawer").classList.add("hidden");
    }
    if (state.book && state.readingMode === "paged" && !["TEXTAREA", "INPUT"].includes(document.activeElement.tagName)) {
      if (e.key === "ArrowRight") goToPage(state.pageIndex + 1);
      if (e.key === "ArrowLeft") goToPage(state.pageIndex - 1);
    }
  });
}

function pulseDropzone() {
  const dz = $("upload-dropzone");
  dz.classList.remove("selected");
  void dz.offsetWidth;
  dz.classList.add("selected");
}

// ==================== LIBRARY ====================

async function loadLibrary() {
  try {
    const data = await apiFetch("/api/books");
    state.books = data.books || [];
    renderLibrary();
  } catch (err) {
    showToast(`Failed to load library: ${err.message}`);
  }
}

function renderLibrary() {
  const grid = $("book-grid");
  const empty = $("empty-library");
  grid.innerHTML = "";
  if (!state.books.length) {
    empty.classList.remove("hidden");
    return;
  }
  empty.classList.add("hidden");

  state.books.forEach((book, index) => {
    const card = document.createElement("article");
    card.className = "book-card";
    card.style.animationDelay = `${Math.min(0.45, index * 0.08)}s`;

    const coverWrap = document.createElement("div");
    coverWrap.className = "book-cover-wrap";
    if (book.has_cover) {
      const img = document.createElement("img");
      img.src = `/api/books/${book.id}/cover`;
      img.alt = `${book.title} cover`;
      img.loading = "lazy";
      coverWrap.appendChild(img);
    } else {
      const placeholder = document.createElement("div");
      placeholder.className = "book-cover-placeholder";
      placeholder.textContent = book.title;
      coverWrap.appendChild(placeholder);
    }

    const body = document.createElement("div");
    body.className = "book-card-body";

    const title = document.createElement("h3");
    title.className = "book-card-title";
    title.textContent = book.title;

    const author = document.createElement("p");
    author.className = "book-card-author";
    author.textContent = book.author;

    const meta = document.createElement("div");
    meta.className = "book-card-meta";
    meta.textContent = `${book.total_chapters} chapters · ${book.progress_percent}% read`;

    const track = document.createElement("div");
    track.className = "progress-track";
    const fill = document.createElement("div");
    fill.className = "progress-fill";
    fill.style.width = `${book.progress_percent}%`;
    track.appendChild(fill);

    const actions = document.createElement("div");
    actions.className = "book-card-actions";
    const openBtn = document.createElement("button");
    openBtn.className = "primary-btn small";
    openBtn.textContent = book.progress_percent > 0 ? "Continue reading" : "Open book";
    openBtn.addEventListener("click", () => openBook(book.id, book.title));

    const delBtn = document.createElement("button");
    delBtn.className = "ghost-btn small";
    delBtn.textContent = "Remove";
    delBtn.addEventListener("click", () => deleteBook(book.id, book.title));

    actions.append(openBtn, delBtn);
    body.append(title, author, meta, track, actions);
    card.append(coverWrap, body);
    grid.appendChild(card);
  });
}

async function uploadEpub(file) {
  const status = $("upload-status");
  if (!file.name.toLowerCase().endsWith(".epub")) {
    status.textContent = "Please choose a valid .epub file.";
    return;
  }
  status.textContent = `Opening “${file.name}”…`;
  const form = new FormData();
  form.append("file", file);
  try {
    const res = await apiFetch("/api/books/upload", { method: "POST", body: form });
    status.textContent = "";
    showToast(`Added “${res.book.title}” (${res.book.total_chapters} chapters)`);
    await loadLibrary();
    await openBook(res.book.id, res.book.title);
  } catch (err) {
    status.textContent = err.message;
  }
}

async function deleteBook(bookId, title) {
  if (!confirm(`Remove “${title}” from your reading table?`)) return;
  try {
    await apiFetch(`/api/books/${bookId}`, { method: "DELETE" });
    showToast(`Removed “${title}”`);
    await loadLibrary();
  } catch (err) {
    showToast(err.message);
  }
}

function showLibraryView() {
  cleanupSparkObserver();
  state.book = null;
  $("reader-view").classList.add("hidden");
  $("reader-breadcrumb").classList.add("hidden");
  $("reader-controls").classList.add("hidden");
  $("notes-panel").classList.add("hidden");
  $("toc-drawer").classList.add("hidden");
  $("keepsakes-drawer").classList.add("hidden");
  $("library-view").classList.remove("hidden");
  $("scroll-progress-bar").style.width = "0%";
  applyTheme("classic");
  loadLibrary();
}

// ==================== READER ====================

async function openBook(bookId, previewTitle = "Opening storybook…") {
  const veilPromise = showPageVeil(previewTitle, 420);
  try {
    const data = await apiFetch(`/api/books/${bookId}`);
    state.book = data.book;
    state.chapters = data.chapters || [];
    state.savedKeepsakeIndices = data.saved_keepsake_indices || [];
    state.bannerDismissed = false;

    await veilPromise;
    $("library-view").classList.add("hidden");
    $("reader-view").classList.remove("hidden");
    $("reader-breadcrumb").classList.remove("hidden");
    $("reader-controls").classList.remove("hidden");

    const startChapter = Math.min(state.book.current_chapter || 0, Math.max(0, state.book.total_chapters - 1));
    await Promise.all([loadChapter(startChapter), loadNotes()]);

    if (startChapter > 0 && !state.bannerDismissed) {
      $("recap-banner").classList.remove("hidden");
    }
  } catch (err) {
    showToast(`Could not open book: ${err.message}`);
  }
}

async function loadChapter(chapterIndex) {
  if (!state.book) return;
  cleanupSparkObserver();
  sparkCooldowns.clear();
  $("toc-drawer").classList.add("hidden");
  $("highlight-tooltip").classList.add("hidden");
  $("keepsake-section").classList.add("hidden");
  $("keepsake-translation").classList.add("hidden");

  try {
    const data = await apiFetch(`/api/books/${state.book.id}/chapters/${chapterIndex}`);
    state.chapterIndex = chapterIndex;
    state.chapter = data.chapter;
    state.analysis = data.cached_analysis || null;
    state.keepsakeSaved = Boolean(data.keepsake_saved);
    state.pageIndex = 0;

    $("chapter-kicker").textContent = `Chapter ${chapterIndex + 1} of ${data.total_chapters}`;
    $("chapter-title").textContent = state.chapter.title;
    const runningTitle = $("running-book-title");
    const runningNum = $("running-chapter-num");
    if (runningTitle && state.book) runningTitle.textContent = state.book.title;
    if (runningNum) runningNum.textContent = toRoman(chapterIndex + 1);
    $("current-chapter-label").textContent = state.chapter.title.length > 24
      ? state.chapter.title.slice(0, 24) + "…"
      : state.chapter.title;
    $("chapter-reading-time").textContent = estimateReadingMinutes(state.chapter.word_count);

    $("btn-prev-chapter").disabled = !data.has_prev;
    $("btn-next-chapter").textContent = data.has_next ? "Next chapter →" : "Finish book";

    // Replay subtle chapter heading entrance
    const header = document.querySelector(".chapter-header");
    header.classList.remove("animate-in");
    void header.offsetWidth;
    header.classList.add("animate-in");

    updateMoodUI();
    renderChapterContent();
    window.scrollTo({ top: 0, behavior: "smooth" });
    updateNoteLocationLabel();
    await saveProgress(false);

    // Highlighting is mandatory: automatically analyze each chapter on entry if not cached
    if (!state.analysis) {
      analyzeCurrentChapter(false);
    } else {
      updateAnalyzeIndicator("ready");
    }
  } catch (err) {
    showToast(`Failed to load chapter: ${err.message}`);
  }
}

function updateMoodUI() {
  if (state.analysis) {
    const label = state.analysis.mood_label || state.analysis.theme || "Classic";
    applyTheme(state.analysis.theme, label);
    $("mood-label").textContent = label;
    $("highlight-legend").classList.remove("hidden");
  } else {
    applyTheme("classic");
    $("mood-label").textContent = "Classic Parchment";
    $("highlight-legend").classList.add("hidden");
  }
}

function getActiveRatioLabel() {
  const w = window.innerWidth;
  if (w <= 680) return "9:16 · Mobile page";
  if (w <= 1024) return "4:5 · Tablet folio";
  return "3:4 · Laptop folio";
}

function updateRatioReadout() {
  const el = $("page-ratio-readout");
  if (el) el.textContent = getActiveRatioLabel();
  const right = $("folio-footer-right");
  if (right && state.chapter) {
    right.textContent = getActiveRatioLabel().split("·")[0].trim();
  }
}

function setReadingMode(mode) {
  state.readingMode = mode;
  localStorage.setItem("lr_reading_mode", mode);
  updateReadingModeButtons();
  state.pageIndex = 0;
  renderChapterContent();
}

function updateReadingModeButtons() {
  $("mode-scroll").classList.toggle("active", state.readingMode === "scroll");
  $("mode-paged").classList.toggle("active", state.readingMode === "paged");
  $("reader-view").classList.toggle("is-paged", state.readingMode === "paged");
  const mp = $("btn-margin-prev");
  const mn = $("btn-margin-next");
  if (mp) mp.classList.toggle("hidden", state.readingMode !== "paged");
  if (mn) mn.classList.toggle("hidden", state.readingMode !== "paged");
}

function paginateParagraphs(paragraphs) {
  const pages = [];
  const targetChars = window.innerWidth <= 680 ? 850 : (window.innerWidth <= 1024 ? 1050 : 1250);
  let current = [];
  let charSum = 0;
  paragraphs.forEach((p, idx) => {
    current.push({ text: p, idx });
    charSum += p.length;
    if (charSum >= targetChars && current.length >= 1) {
      pages.push(current);
      current = [];
      charSum = 0;
    }
  });
  if (current.length) pages.push(current);
  return pages.length ? pages : [[]];
}

function goToPage(idx) {
  if (idx < 0 || idx >= state.pages.length) return;
  const dir = idx > state.pageIndex ? "turn-next" : "turn-prev";
  state.pageIndex = idx;
  renderChapterContent(dir);
  window.scrollTo({ top: 0, behavior: "smooth" });

  // Mandatory highlighting: ensure analysis runs on page turn if missing, and spark visible highlights
  if (!state.analysis) {
    analyzeCurrentChapter(false);
  } else if (state.emojiSparksEnabled) {
    setTimeout(() => replayVisibleSparks(), 380);
  }
}

function renderChapterContent(turnClass = "") {
  const container = $("chapter-content");
  cleanupSparkObserver();
  container.innerHTML = "";
  if (!state.chapter) return;

  container.classList.remove("chapter-swap", "turn-next", "turn-prev");
  void container.offsetWidth;
  container.classList.add(turnClass || "chapter-swap");

  const noteParas = new Set(
    state.notes
      .filter((n) => n.chapter_index === state.chapterIndex && n.paragraph_index !== null)
      .map((n) => n.paragraph_index)
  );

  const highlights = state.analysis && Array.isArray(state.analysis.highlights)
    ? state.analysis.highlights
    : [];

  const sparkAssigned = new Set();
  const fLeft = $("folio-footer-left");
  const fRight = $("folio-footer-right");

  let itemsToRender;
  if (state.readingMode === "paged") {
    state.pages = paginateParagraphs(state.chapter.paragraphs);
    state.pageIndex = Math.min(state.pageIndex, state.pages.length - 1);
    itemsToRender = state.pages[state.pageIndex] || [];
    container.classList.toggle("is-chapter-start", state.pageIndex === 0);
    $("pagination-bar").classList.remove("hidden");
    $("page-indicator").textContent = `Page ${state.pageIndex + 1} of ${state.pages.length}`;
    $("btn-page-prev").disabled = state.pageIndex === 0;
    $("btn-page-next").disabled = state.pageIndex >= state.pages.length - 1;
    if ($("btn-margin-prev")) $("btn-margin-prev").disabled = state.pageIndex === 0;
    if ($("btn-margin-next")) $("btn-margin-next").disabled = state.pageIndex >= state.pages.length - 1;
    if (fLeft) fLeft.textContent = `p. ${state.pageIndex + 1} / ${state.pages.length}`;
    if (fRight) fRight.textContent = getActiveRatioLabel().split("·")[0].trim();
  } else {
    container.classList.add("is-chapter-start");
    $("pagination-bar").classList.add("hidden");
    itemsToRender = state.chapter.paragraphs.map((text, idx) => ({ text, idx }));
    if (fLeft) fLeft.textContent = `Ch. ${toRoman(state.chapterIndex + 1)}`;
    if (fRight) fRight.textContent = getActiveRatioLabel().split("·")[0].trim();
  }

  itemsToRender.forEach(({ text, idx }) => {
    const p = document.createElement("p");
    p.dataset.paraIndex = String(idx);
    if (noteParas.has(idx)) p.classList.add("has-note");
    renderParagraphWithHighlights(p, text, highlights, sparkAssigned, idx);
    container.appendChild(p);
  });

  // Start observing highlights for scroll-triggered emoji bursts
  setupHighlightSparkObserver(container);
}

function renderParagraphWithHighlights(pEl, text, highlights, sparkAssigned, paraIdx) {
  if (!highlights.length) {
    pEl.textContent = text;
    return;
  }

  const lower = text.toLowerCase();
  const matches = [];
  highlights.forEach((h) => {
    const target = (h.text || "").toLowerCase();
    if (!target || target.length < 2) return;
    const pos = lower.indexOf(target);
    if (pos !== -1) {
      matches.push({ start: pos, end: pos + target.length, item: h });
    }
  });

  if (!matches.length) {
    pEl.textContent = text;
    return;
  }

  matches.sort((a, b) => a.start - b.start || (b.end - b.start) - (a.end - a.start));
  const filtered = [];
  let cursor = 0;
  for (const m of matches) {
    if (m.start >= cursor) {
      filtered.push(m);
      cursor = m.end;
    }
  }

  let last = 0;
  filtered.forEach((m) => {
    if (m.start > last) {
      pEl.appendChild(document.createTextNode(text.slice(last, m.start)));
    }
    const span = document.createElement("span");
    span.className = `hl-span cat-${m.item.category || "concept"}`;
    span.textContent = text.slice(m.start, m.end);
    span.tabIndex = 0;
    span.setAttribute("role", "button");

    const key = (m.item.text || "").toLowerCase();
    const semanticEmoji = pickSemanticEmoji(m.item);
    // NO permanently visible emoji! Store semantic emoji for scroll-triggered burst.
    if (semanticEmoji && !sparkAssigned.has(key)) {
      sparkAssigned.add(key);
      span.dataset.sparkEmoji = semanticEmoji;
      span.dataset.sparkKey = `${state.chapterIndex}:${paraIdx}:${key}`;
    }

    span.addEventListener("click", (e) => {
      e.stopPropagation();
      if (semanticEmoji) {
        triggerEmojiBurst(span, semanticEmoji, span.dataset.sparkKey || key, true);
      }
      openHighlightTooltip(m.item, span);
    });
    span.addEventListener("keydown", (e) => {
      if (e.key === "Enter" || e.key === " ") {
        e.preventDefault();
        if (semanticEmoji) {
          triggerEmojiBurst(span, semanticEmoji, span.dataset.sparkKey || key, true);
        }
        openHighlightTooltip(m.item, span);
      }
    });
    pEl.appendChild(span);
    last = m.end;
  });

  if (last < text.length) {
    pEl.appendChild(document.createTextNode(text.slice(last)));
  }
}

function openHighlightTooltip(item, anchorEl) {
  const tip = $("highlight-tooltip");
  $("tooltip-badge").textContent = `${item.emoji || "✦"} ${item.category || "concept"}`;
  $("tooltip-term").textContent = item.text;
  $("tooltip-desc").textContent = item.explanation;
  $("tooltip-result").classList.add("hidden");
  $("tooltip-result").textContent = "";
  state.currentTooltipTerm = item.text;

  const rect = anchorEl.getBoundingClientRect();
  const top = Math.min(window.innerHeight - 220, Math.max(16, rect.bottom + 10));
  const left = Math.min(window.innerWidth - 344, Math.max(16, rect.left));
  tip.style.top = `${top}px`;
  tip.style.left = `${left}px`;
  tip.classList.remove("hidden");
}

// ==================== AI ANALYSIS & HIGHLIGHTS ====================

let activeAnalysisToken = 0;

function updateAnalyzeIndicator(status) {
  const btn = $("btn-analyze");
  if (!btn) return;
  if (status === "loading") {
    btn.disabled = true;
    btn.innerHTML = `<span aria-hidden="true">✦</span> <span class="btn-text">Highlighting…</span>`;
  } else {
    btn.disabled = false;
    btn.innerHTML = `<span aria-hidden="true">✦</span> <span class="btn-text">Highlighted</span>`;
  }
}

async function analyzeCurrentChapter(forceRefresh = false) {
  if (!state.book || !state.chapter) return;
  const token = ++activeAnalysisToken;
  const targetChapter = state.chapterIndex;
  updateAnalyzeIndicator("loading");
  try {
    const data = await apiFetch(
      `/api/books/${state.book.id}/chapters/${targetChapter}/analyze?force_refresh=${forceRefresh}`,
      { method: "POST" }
    );
    // Ignore stale response if the reader already navigated to another chapter
    if (token !== activeAnalysisToken || state.chapterIndex !== targetChapter) return;
    state.analysis = data.analysis;
    state.showHighlights = true;
    sparkCooldowns.clear();
    updateMoodUI();
    renderChapterContent();

    if (state.analysis.source === "fallback") {
      showToast("Showing offline highlights while Sarvam AI is unavailable.");
    }
  } catch (err) {
    if (token === activeAnalysisToken) {
      showToast(`Could not highlight chapter: ${err.message}`);
    }
  } finally {
    if (token === activeAnalysisToken) {
      updateAnalyzeIndicator("ready");
    }
  }
}

// ==================== CHAPTER KEEPSAKE SCRAPBOOK ====================

async function loadKeepsakeCard(chapterIndex) {
  if (!state.book) return;
  const section = $("keepsake-section");
  const cardEl = $("keepsake-card");
  section.classList.remove("hidden");
  cardEl.classList.remove("unfold");
  void cardEl.offsetWidth;
  cardEl.classList.add("unfold");

  $("keepsake-title").textContent = "Unfolding your chapter keepsake…";
  $("keepsake-summary").innerHTML = "";
  $("keepsake-quote").classList.add("hidden");
  $("keepsake-characters-wrap").classList.add("hidden");
  $("keepsake-events-wrap").classList.add("hidden");
  $("keepsake-translation").classList.add("hidden");
  $("keepsake-notice").classList.add("hidden");
  section.scrollIntoView({ behavior: "smooth", block: "center" });

  try {
    const data = await apiFetch(`/api/books/${state.book.id}/chapters/${chapterIndex}/keepsake`);
    const card = data.keepsake;
    state.keepsake = card;
    state.keepsakeSaved = Boolean(data.saved);

    $("keepsake-title").textContent = card.chapter_title;
    $("keepsake-mood-badge").textContent = card.mood || card.theme || "Reflective";

    const sumWrap = $("keepsake-summary");
    sumWrap.innerHTML = "";
    (card.summary_lines || []).forEach((line) => {
      const p = document.createElement("p");
      p.textContent = line;
      sumWrap.appendChild(p);
    });
    state.lastKeepsakeText = `${card.chapter_title}. ${(card.summary_lines || []).join(" ")}`;

    if (card.memorable_line) {
      $("keepsake-quote").textContent = `“${card.memorable_line.replace(/^[“"]|[”"]$/g, "")}”`;
      $("keepsake-quote").classList.remove("hidden");
    }

    if (card.characters && card.characters.length) {
      const wrap = $("keepsake-characters");
      wrap.innerHTML = "";
      card.characters.forEach((name) => {
        const chip = document.createElement("span");
        chip.className = "chip";
        chip.textContent = name;
        wrap.appendChild(chip);
      });
      $("keepsake-characters-wrap").classList.remove("hidden");
    }

    if (card.key_events && card.key_events.length) {
      const list = $("keepsake-events");
      list.innerHTML = "";
      card.key_events.forEach((ev) => {
        const li = document.createElement("li");
        li.textContent = ev;
        list.appendChild(li);
      });
      $("keepsake-events-wrap").classList.remove("hidden");
    }

    if (card.fallback_notice) {
      $("keepsake-notice").textContent = "Prepared locally while Sarvam AI is temporarily unavailable.";
      $("keepsake-notice").classList.remove("hidden");
    }

    updateSaveKeepsakeBtn();
  } catch (err) {
    $("keepsake-title").textContent = "Could not create keepsake";
    showToast(err.message);
  }
}

function updateSaveKeepsakeBtn() {
  $("btn-save-keepsake").textContent = state.keepsakeSaved ? "Saved in scrapbook ✓" : "Save to scrapbook";
}

async function saveCurrentKeepsake() {
  if (!state.book || !state.keepsake) return;
  try {
    if (state.keepsakeSaved) {
      await apiFetch(`/api/books/${state.book.id}/keepsakes/${state.keepsake.chapter_index}`, { method: "DELETE" });
      state.keepsakeSaved = false;
      state.savedKeepsakeIndices = state.savedKeepsakeIndices.filter((i) => i !== state.keepsake.chapter_index);
      showToast("Removed from scrapbook.");
    } else {
      await apiFetch(`/api/books/${state.book.id}/keepsakes`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(state.keepsake),
      });
      state.keepsakeSaved = true;
      if (!state.savedKeepsakeIndices.includes(state.keepsake.chapter_index)) {
        state.savedKeepsakeIndices.push(state.keepsake.chapter_index);
      }
      showToast("Saved to your chapter scrapbook.");
    }
    updateSaveKeepsakeBtn();
  } catch (err) {
    showToast(err.message);
  }
}

async function openKeepsakesDrawer() {
  if (!state.book) return;
  $("keepsakes-drawer").classList.remove("hidden");
  const gallery = $("keepsakes-gallery");
  gallery.innerHTML = `<p class="muted">Opening your scrapbook…</p>`;
  try {
    const data = await apiFetch(`/api/books/${state.book.id}/keepsakes`);
    const list = data.keepsakes || [];
    gallery.innerHTML = "";
    if (!list.length) {
      gallery.innerHTML = `<p class="muted">No saved keepsakes yet. Unfold a chapter keepsake and save it here to remember what you read.</p>`;
      return;
    }
    list.forEach((entry) => {
      const card = entry.card;
      const el = document.createElement("div");
      el.className = "gallery-card";

      const h4 = document.createElement("h4");
      h4.textContent = card.chapter_title;
      el.appendChild(h4);

      const p = document.createElement("p");
      p.textContent = (card.summary_lines || []).join(" ");
      el.appendChild(p);

      if (card.memorable_line) {
        const q = document.createElement("blockquote");
        q.className = "gallery-quote";
        q.textContent = `“${card.memorable_line.replace(/^[“"]|[”"]$/g, "")}”`;
        el.appendChild(q);
      }

      const btn = document.createElement("button");
      btn.className = "ghost-btn small";
      btn.textContent = "Revisit chapter";
      btn.addEventListener("click", () => {
        $("keepsakes-drawer").classList.add("hidden");
        loadChapter(entry.chapter_index);
      });
      el.appendChild(btn);
      gallery.appendChild(el);
    });
  } catch (err) {
    gallery.innerHTML = `<p class="muted">${err.message}</p>`;
  }
}

// ==================== SPOILER-FREE RECAP ====================

async function openRecapModal() {
  if (!state.book) return;
  $("recap-modal").classList.remove("hidden");
  $("recap-translation").classList.add("hidden");
  const body = $("recap-body");
  body.innerHTML = `<p class="muted">Gathering only the chapters you have already read…</p>`;

  try {
    const data = await apiFetch(`/api/books/${state.book.id}/recap`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ up_to_chapter: state.chapterIndex }),
    });
    const r = data.recap;
    state.lastRecapText = r.recap_text;
    body.innerHTML = "";

    const p = document.createElement("p");
    p.textContent = r.recap_text;
    body.appendChild(p);

    if (r.covered_titles && r.covered_titles.length) {
      const cap = document.createElement("p");
      cap.className = "muted";
      cap.textContent = `Covers: ${r.covered_titles.join(" · ")}`;
      body.appendChild(cap);
    }

    if (r.key_reminders && r.key_reminders.length) {
      const ul = document.createElement("ul");
      ul.className = "recap-reminders";
      r.key_reminders.forEach((item) => {
        const li = document.createElement("li");
        li.textContent = item;
        ul.appendChild(li);
      });
      body.appendChild(ul);
    }
  } catch (err) {
    body.innerHTML = `<p class="muted">Could not load recap: ${err.message}</p>`;
  }
}

// ==================== TRANSLATION & TTS ====================

async function translateInto(text, targetEl) {
  targetEl.classList.remove("hidden");
  targetEl.textContent = "Translating…";
  try {
    const data = await apiFetch("/api/translate", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({
        text: text.slice(0, 1400),
        target_language_code: state.targetLang,
        source_language_code: "en-IN",
      }),
    });
    targetEl.textContent = data.translated_text;
  } catch (err) {
    targetEl.textContent = `Translation unavailable: ${err.message}`;
  }
}

async function playTTS(text, label = "Narration") {
  const bar = $("audio-bar");
  const labelEl = $("audio-label");
  const audio = $("audio-element");
  bar.classList.remove("hidden");
  labelEl.textContent = `Preparing audio (${label})…`;

  try {
    const data = await apiFetch("/api/tts", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({
        text: text.slice(0, 2200),
        language_code: "en-IN",
        pace: 1.0,
      }),
    });
    const binary = atob(data.audio_base64);
    const bytes = new Uint8Array(binary.length);
    for (let i = 0; i < binary.length; i++) bytes[i] = binary.charCodeAt(i);
    const blob = new Blob([bytes], { type: data.mime_type || "audio/wav" });
    if (state.audioUrl) URL.revokeObjectURL(state.audioUrl);
    state.audioUrl = URL.createObjectURL(blob);
    audio.src = state.audioUrl;
    labelEl.textContent = label;
    await audio.play().catch(() => {});
  } catch (err) {
    labelEl.textContent = `Audio unavailable: ${err.message}`;
  }
}

function handleTextSelection() {
  if (!state.book) return;
  const sel = window.getSelection();
  const text = sel ? sel.toString().trim() : "";
  const pop = $("selection-popover");
  if (!text || text.length < 2 || text.length > 900) {
    pop.classList.add("hidden");
    return;
  }
  const article = $("reading-article");
  if (!article.contains(sel.anchorNode)) {
    pop.classList.add("hidden");
    return;
  }
  state.selectedText = text;
  const range = sel.getRangeAt(0);
  const rect = range.getBoundingClientRect();
  pop.style.top = `${Math.max(12, rect.top - 46)}px`;
  pop.style.left = `${Math.min(window.innerWidth - 220, Math.max(12, rect.left + rect.width / 2 - 95))}px`;
  pop.classList.remove("hidden");
}

// ==================== PROGRESS & TOC ====================

function handleScroll() {
  if (!state.book) return;
  const docHeight = document.documentElement.scrollHeight - window.innerHeight;
  const ratio = docHeight > 0 ? Math.min(1, Math.max(0, window.scrollY / docHeight)) : 1;
  $("scroll-progress-bar").style.width = `${Math.round(ratio * 100)}%`;

  clearTimeout(state.progressTimer);
  state.progressTimer = setTimeout(() => saveProgress(ratio > 0.92, ratio), 1200);
}

async function saveProgress(markCompleted = false, scrollRatio = null) {
  if (!state.book) return;
  const docHeight = document.documentElement.scrollHeight - window.innerHeight;
  const ratio = scrollRatio !== null
    ? scrollRatio
    : (docHeight > 0 ? Math.min(1, Math.max(0, window.scrollY / docHeight)) : 0);
  try {
    const res = await apiFetch(`/api/books/${state.book.id}/progress`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({
        current_chapter: state.chapterIndex,
        current_paragraph: 0,
        scroll_ratio: ratio,
        mark_completed: markCompleted,
      }),
    });
    state.book = { ...state.book, ...res.progress };
  } catch {
    // Non-blocking
  }
}

function renderTocDrawer() {
  if (!state.book) return;
  $("drawer-book-title").textContent = state.book.title;
  $("drawer-book-author").textContent = state.book.author;
  $("progress-pct-text").textContent = `${state.book.progress_percent || 0}% read`;
  const completed = state.book.completed_chapters || [];
  $("progress-chapters-text").textContent = `${completed.length} / ${state.book.total_chapters} chapters`;
  $("progress-fill").style.width = `${state.book.progress_percent || 0}%`;

  const list = $("chapter-list");
  list.innerHTML = "";
  state.chapters.forEach((ch) => {
    const li = document.createElement("li");
    const btn = document.createElement("button");
    btn.className = "chapter-item" + (ch.chapter_index === state.chapterIndex ? " active" : "");
    const titleSpan = document.createElement("span");
    titleSpan.textContent = ch.title;
    btn.appendChild(titleSpan);
    if (completed.includes(ch.chapter_index)) {
      const tick = document.createElement("span");
      tick.className = "chapter-done";
      tick.textContent = "✓";
      btn.appendChild(tick);
    }
    btn.addEventListener("click", () => loadChapter(ch.chapter_index));
    li.appendChild(btn);
    list.appendChild(li);
  });

  const hist = $("history-list");
  hist.innerHTML = "";
  const items = (state.book.reading_history || []).slice().reverse();
  if (!items.length) {
    hist.innerHTML = `<li class="muted" style="padding:10px">No reading history yet.</li>`;
    return;
  }
  items.forEach((entry) => {
    const li = document.createElement("li");
    const btn = document.createElement("button");
    btn.className = "chapter-item";
    btn.textContent = `${entry.title}${entry.completed ? " ✓" : ""}`;
    btn.addEventListener("click", () => loadChapter(entry.chapter_index));
    li.appendChild(btn);
    hist.appendChild(li);
  });
}

// ==================== PERSONAL NOTES ====================

async function loadNotes() {
  if (!state.book) return;
  try {
    const data = await apiFetch(`/api/books/${state.book.id}/notes`);
    state.notes = data.notes || [];
    renderNotes();
  } catch {
    // Non-blocking
  }
}

function updateNoteLocationLabel() {
  $("note-location-label").textContent = `Attached to Ch. ${state.chapterIndex + 1}`;
}

function openNoteWithPrefill(title, content) {
  $("notes-panel").classList.remove("hidden");
  $("note-title-input").value = title || "";
  $("note-content-input").value = content || "";
  $("note-content-input").focus();
}

function resetNoteComposer() {
  state.editingNoteId = null;
  $("note-title-input").value = "";
  $("note-content-input").value = "";
  $("btn-note-save").textContent = "Save note";
  $("btn-note-cancel").classList.add("hidden");
}

async function saveNote() {
  if (!state.book) return;
  const title = $("note-title-input").value.trim();
  const content = $("note-content-input").value.trim();
  if (!content) {
    showToast("Write something before saving your note.");
    return;
  }
  try {
    if (state.editingNoteId) {
      await apiFetch(`/api/notes/${state.editingNoteId}`, {
        method: "PUT",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ title, content }),
      });
      showToast("Note updated.");
    } else {
      await apiFetch(`/api/books/${state.book.id}/notes`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          chapter_index: state.chapterIndex,
          paragraph_index: state.selectedParagraphIndex,
          title,
          content,
        }),
      });
      showToast("Note saved.");
    }
    resetNoteComposer();
    await loadNotes();
    renderChapterContent();
  } catch (err) {
    showToast(err.message);
  }
}

function renderNotes() {
  $("notes-count-pill").textContent = String(state.notes.length);
  const list = $("notes-list");
  list.innerHTML = "";
  if (!state.notes.length) {
    list.innerHTML = `<p class="muted">No margin notes yet. Jot down thoughts as you read.</p>`;
    return;
  }
  state.notes.forEach((n) => {
    const card = document.createElement("div");
    card.className = "note-card";
    if (n.title) {
      const h5 = document.createElement("h5");
      h5.textContent = n.title;
      card.appendChild(h5);
    }
    const p = document.createElement("p");
    p.textContent = n.content;
    card.appendChild(p);

    const footer = document.createElement("div");
    footer.className = "note-card-footer";
    const loc = document.createElement("span");
    loc.textContent = `Ch. ${n.chapter_index + 1}`;
    const actions = document.createElement("div");

    const editBtn = document.createElement("button");
    editBtn.className = "ghost-btn small";
    editBtn.textContent = "Edit";
    editBtn.addEventListener("click", () => {
      state.editingNoteId = n.id;
      $("note-title-input").value = n.title || "";
      $("note-content-input").value = n.content || "";
      $("btn-note-save").textContent = "Update";
      $("btn-note-cancel").classList.remove("hidden");
    });

    const delBtn = document.createElement("button");
    delBtn.className = "ghost-btn small";
    delBtn.textContent = "Delete";
    delBtn.addEventListener("click", async () => {
      await apiFetch(`/api/notes/${n.id}`, { method: "DELETE" });
      await loadNotes();
      renderChapterContent();
    });

    actions.append(editBtn, delBtn);
    footer.append(loc, actions);
    card.appendChild(footer);
    list.appendChild(card);
  });
}

function initNotesDrag() {
  const panel = $("notes-panel");
  const handle = $("notes-drag-handle");
  let dragging = false;
  let offsetX = 0;
  let offsetY = 0;

  handle.addEventListener("mousedown", (e) => {
    if (e.target.tagName === "BUTTON") return;
    dragging = true;
    const rect = panel.getBoundingClientRect();
    offsetX = e.clientX - rect.left;
    offsetY = e.clientY - rect.top;
    panel.style.right = "auto";
    panel.style.bottom = "auto";
  });

  document.addEventListener("mousemove", (e) => {
    if (!dragging) return;
    panel.style.left = `${Math.max(8, Math.min(window.innerWidth - 100, e.clientX - offsetX))}px`;
    panel.style.top = `${Math.max(8, Math.min(window.innerHeight - 60, e.clientY - offsetY))}px`;
  });

  document.addEventListener("mouseup", () => {
    dragging = false;
  });
}

init();
