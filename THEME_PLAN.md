# Theme Plan (D) — Premiere jaisi theme, sirf plan (code abhi nahi)

## Status (implementation ke baad)
- **P1 DONE** (`9f82812`): colors.py Premiere palette + naye tokens.
- **P2 DONE** (`0563da8`): theme.qss token-driven, `expand()` se load.
- **P3 DONE** (`8a7094e` + docs `c8b3c59`): inline hex sweep to tokens.
- **P4 DEFERRED**: light theme plan mein optional/baad-ke-liye tha; dark theme
  complete hai, light theme + switcher alag future item hoga (session
  `"theme"` key wiring ready hai uske liye).
- **P5 DONE (no-op)**: font pehle se `Segoe UI` first tha theme.qss mein.

## Aaj ki haalat (verified)
- Dark theme pehle se hai: `src/ui/theme.qss` `src/main.py:248-250` mein load hota hai.
- `src/ui/colors.py` mein `PALETTE` tokens + `expand()` hai; kuch panels (export/monitor/media_bin)
  `var(--token)` use karte hain, lekin `theme.qss` khud hardcoded hex hai aur kai jagah inline
  hex bikhra hai (`timeline.py`, `monitor.py` `#4a90e2/#333`, `workspace.py` `#909090`).
- `src/app/session.py:47` mein `"theme": "dark"` key hai lekin koi switcher UI / light palette nahi.

## Plan (future item, is order mein, har step alag commit + EXE screenshot verify)
1. **Palette ko Premiere-jaise values par lao** (`colors.py`): bg `#1f1f1f`, panel `#232323/#2a2a2a`,
   border `#3a3a3a`, text `#e6e6e6` / secondary `#9a9a9a`, accent blue `#2680eb` (hover/checked),
   danger `#e05a4e`, timecode green barkaraar. Naye tokens: `track-video`, `track-audio`, `selected`.
2. **`theme.qss` ko token-driven banao**: `main.py` mein `expand(theme_path.read_text())` se load;
   qss ke hardcoded hex tokens se replace. (Packaging list mein `theme.qss` pehle se hai — `packaging.py:84`.)
3. **Inline hex sweep**: `timeline.py` (sabse zyada) → `monitor.py` → `workspace.py`/`main_window.py`
   ke inline `setStyleSheet` hex tokens/`expand()` par lao. `paint()` ke clip colors `PALETTE` import karein.
4. **(Optional, baad mein) Light theme**: dusri palette + session `"theme"` key ko asal mein wire karo,
   View menu mein Dark/Light toggle, startup par apply. Default `dark` hi rahegi.
5. **Font**: `Segoe UI` hi rakho (Windows par Adobe Clean jaisa feel, koi naya font bundle nahi).

## Verify (jab implement ho)
- Har step ke baad full suite (abhi 607 OK, skipped=16) + rebuilt EXE screenshots
  (main window, timeline, export panel) pehle wali shots se compare.
- Koi behavior/layout change nahi — sirf rang. Contrast check: secondary text `#9a9a9a` on `#232323` readable.

## Unverified / notes
- **Status update:** P1–P3 + visual review implement aur EXE par verified
  hain (details upar status mein aur `WINDOWS_PROGRESS.md` ke THEME
  sections mein). P4 light theme deferred hai (optional tha), P5 font
  pehle se Segoe UI tha.
- Timeline `paint()` colors QSS se nahi aate — step 3 mein palette import
  zaroori hoga (ho gaya: timeline paint ab PALETTE tokens use karta hai).
- QSS selector specificity ka dhyaan: `objectName` selectors pehle se use ho rahe hain, wahi pattern rakho.
- Dark theme chhoti screen/laptop par abhi unchecked hai (VR note).
