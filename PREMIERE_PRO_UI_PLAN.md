# PREMIERE_PRO_UI_PLAN — Adobe Premiere Pro jaisi exact UI

**Status: PLAN ONLY.** Is session mein koi code change nahi hoga. User OK ke
baad hi Phase 1 shuru hoga. Base HEAD: `a4b231d` (Project Panel Steps 1–6 DONE
+ committed). Suite baseline: **740 passed / 16 skipped / 8 warnings**.
Har phase ke end par: targeted tests + full suite (≥740, zero regression) +
asli EXE GUI verify (screenshots, real mouse) + ek local commit. Push nahi.

Premise: Talib Video Studio ki existing features (Project Panel Steps 1–6,
bundled FFmpeg export, undo/redo, proxy, offline badge, `.tvs` persistence)
bilkul preserve rahengi. Yeh plan sirf visual theme + layout + controls ko
Premiere Pro ke pattern par laata hai. **Har visible control genuinely kaam
karega** — decorative/disabled-without-reason koi button nahi hoga.

---

## 1. Current-State Audit (inspection @141–@149, file:line refs)

### 1.1 Kya pehle se EXIST karta hai (Premiere-like base ready hai)

| Cheez | State | Ref |
|---|---|---|
| Color tokens (Premiere palette) | `colors.py` PALETTE: bg-dark `#1f1f1f`, bg-mid `#232323`, bg-light `#2a2a2a`, border `#3a3a3a/#3d3d3d`, text `#e6e6e6/#9a9a9a`, accent `#2680eb`, danger `#e05a4e`, track colors | `src/ui/colors.py` (33 lines) |
| Token-driven QSS | `theme.qss` (171 lines) `expand()` se `var(--token)` resolve hota hai load par; zero parse warnings gate pehle se chal rahi hai | `src/ui/theme.qss`, `src/main.py` |
| QSS base coverage | QMainWindow/QToolBar/QDockWidget title, inputs/combo/spinbox (spin-arrow assets), sliders, progressbar, lists, graphicsview, scrollbars 11px, splitter handle, QTabWidget tabs, status bar, menus, tooltip | `theme.qss` |
| Central layout | Vertical splitter: Program Monitor upar (stretch 3), Timeline neeche (stretch 2) — Premiere pattern ke qareeb | `main_window.py:256-265` |
| Dock panels | 6 QDockWidgets `dock()` helper (Movable\|Floatable\|Closable), left tab group (Project/Media Bin + Source Monitor + Effects), right tab group (Properties + Color + Export) | `main_window.py:270-328` |
| Workspace save/restore | `workspace_state()` / `apply_workspace_state()` — `saveState()` base64 + splitter sizes + panel visibility `.tvs` view dict mein persist; Workspace menu (Save/Restore/Reset) | `main_window.py:413-416, 442-522` |
| Panel visibility toggles | View menu checkable actions + `_set_panel_visible`/`_sync_panel_actions` | `main_window.py:386-411, 481-501` |
| Program Monitor | `VideoPlayerWidget`: Play/Pause/Stop, prev/next-frame, Fullscreen, timecode, timeline slider, Set In/Out/Clear Trim, `toggle_play()` (Space note) | `src/ui/player.py:40, 91-185, 247` |
| Source Monitor | `MonitorPanel(mode="source")`: Source/Program tabs, apna transport (Step Frame/Play/Pause/Stop), timecode + In/Out labels, Set In/Out/Clear Trim, frame stepping, overlays | `src/ui/panels/monitor.py:33, 83-224, 359-371` |
| Track headers | `TrackHeader`: **M** mute, **S** solo, **L** lock, **V** visibility — checkable 20×20 tool buttons, signals, state sets, undo commit | `timeline.py:589-642, 667-689, 1179-1196, 1254-1297` |
| Track state engine | Mute/solo/lock/hidden `.tvs` mein persist; `sequence_renderer` (mute/solo :81-97), `preview_timeline` (mute/solo/hidden :179-181), export panel — sab wired | `project_file.py:61-64,226-240`; `sequence_renderer.py:81-97,678-694`; `export_panel.py:747-748` |
| Tool system | Select/Razor tools (`set_tool`, auto-exclusive Razor button), razor click-split + `S` split shortcut, clip_razored signal | `timeline.py:523-533, 743-746, 873-878, 2411-2464` |
| Shortcuts registry | Qt-free registry: Space play/pause, Left/Right frame step, I/O set in/out, U clear, S split, V select tool, C/B razor, Ctrl+Z/Y undo/redo, Delete/Ctrl+D, markers M/Shift+M/Ctrl+M, zoom Ctrl+=/-/0, Home/End, Ctrl+A/C/V | `src/core/shortcuts.py:23-57` |
| QAction shortcuts | Ctrl+O/S/Shift+S/P proxy, undo/redo — global event filter se typing-safe | `main_window.py:184-195, 376` |
| Color panel | Lumetri-ish sliders (brightness/contrast/saturation/vibrance/warmth/tint) + Reset + LUT .cube import/clear, signals wired | `workspace.py` ColorPanel |
| Effects panel | 6 effects searchable list → real controls (text/chroma/grade/speed/fades/audio), double-click routing | `workspace.py` EffectsPanel |
| Properties panel | Clip inspector: speed, in/out ms, Apply signal | `workspace.py` PropertiesPanel |
| THEME history | P1 palette DONE, P2 QSS token-driven DONE, P3 inline-hex sweep DONE, P4 light theme DEFERRED, P5 Segoe UI font DONE, VR spin/combo arrows DONE | `WINDOWS_PROGRESS.md:923-1052` |

### 1.2 Kya MISSING hai ya Premiere se farq hai (gap list)

| # | Gap | Detail | Ref |
|---|---|---|---|
| G1 | Timecode color FONT galat | `timecode-fg #5ce65c` (green on `#101810`) + Courier New bold — Premiere mein timecode digits **light/white** hote hain (green sirf safe-margin/audio meter mein). MonitorPanel timecode label ka **inline stylesheet** QSS ko bypass karta hai | `colors.py`; `monitor.py:159-162` |
| G2 | Panel tab look nahi | DockWidget title bar hi panel header hai (bold, bg-light left-aligned) — Premiere jaisa **panel tab strip** (active tab accent underline + dark strip) styling create karna hai QSS/QDockWidget::title se | `theme.qss` QDockWidget |
| G3 | Workspace switcher bar nahi | Sirf Workspace **menu** (Save/Restore/Reset) hai. Premiere-style top switcher buttons (Editing/Color/Effects/Audio/Export) nahi hain — preset switching button se hona chahiye | `main_window.py:413-416` |
| G4 | 4-quadrant layout nahi | Source Monitor left dock bottom tab hai (Media Bin ke peeche chhupa), Effect Controls panel hi nahi (Properties right tab hai), Timeline center hai (Premiere mein bhi center-bottom hi hai — yeh theek hai), Program top-center hai (theek hai) — lekin **top-left quadrant = Source + Effect Controls tab group** aur **bottom-left = Project/Media Bin** alag-alag hona chahiye | `main_window.py:286-301` |
| G5 | Vertical Tool Palette nahi | Razor button timeline toolbar mein horizontal hai; Premiere jaisi left vertical tool strip (Selection V, Razor C) nahi hai. Tools exist karte hain, palette UI nahi | `timeline.py:743-746` |
| G6 | Master Audio Meter nahi | Koi meter widget kahin nahi. `core/audio_mixer.py` (dB params) exist karta hai lekin UI meter zero hai | grep `meter` = 0 hits in src/ui |
| G7 | Track target toggles nahi | V1/A1 source-patch target toggles (Premiere ke V1/A1 buttons) nahi — headers par sirf M/S/L/V hain. Single import append target V1/A1 hardcoded hai | `timeline.py:614-642` |
| G8 | Transport J/K/L nahi | Play/Pause/Stop/frame-step buttons hain, lekin Premiere shuttle (J reverse, K pause, L forward, repeated presses faster) nahi. `QMediaPlayer.setPlaybackRate` available hai Qt6 mein — wire karna hai | `player.py`, `monitor.py:200-224` |
| G9 | Timecode entry nahi | Timecode **display** hai (toolbar label + monitors), lekin click-karke type karne wala timecode field (Premiere monitor ke neeche) nahi — `format_timecode` core mein hai, parse helper chahiye | `main_window.py:232-236`; `core/timecode.py` |
| G10 | Hardcoded literals bache hain | Splitter handle `#101010`, scrollbar thumb `#4a4a4a`, hover `#3a3a3a`, disabled `#666`, checked tint `#2f5f8f`, status colors (`#f0c674/#9fb3c8/#7fa6c9`), TrackHeader inline bg (`timeline.py:598-600`), monitor inline timecode style — in sab ko tokens/QSS mein lana hai | `theme.qss`; `timeline.py:598`; `monitor.py:159` |
| G11 | Hidden-track gaps | `preview_engine.py:531` hidden_tracks `[]` hardcode; `core/undo.py:145` snapshot hidden_tracks `[]` — visibility preview/undo mein drop hoti hai | `preview_engine.py`, `core/undo.py` |
| G12 | Lumetri section grouping nahi | ColorPanel sliders flat hain — Premiere Lumetri jaisi collapsible sections (Basic Correction / Creative / Curves placeholder nahi — sirf real sections) nahi | `workspace.py` ColorPanel |
| G13 | Effect Controls panel nahi | PropertiesPanel clip inspector hai lekin Premiere Effect Controls jaisa per-clip effect list + enable checkboxes (text/chroma/grade/fades/speed) nahi — render flags pehle se core mein hain, panel UI banana hai | `workspace.py` PropertiesPanel; `core/effects_registry.py` |
| G14 | Keyboard Shortcuts dialog purana | Help dialog shortcuts list karta hai — naye J/K/L/I/O/C/V bindings add karne par dialog update lazmi | `main_window.py` show_keyboard_shortcuts |
| G15 | Splitter/hover polish | Splitter handle 1px border color tokens par nahi, hover accent hai lekin width/look Premiere (subtle 1px line, drag par accent) par refine hona hai | `theme.qss` QSplitter |

### 1.3 Shortcuts ki asal haalat (plan ke liay ground truth)

Registry (`core/shortcuts.py:23-57`) mein pehle se hain: Space, Left/Right,
**I/O** set in/out, U clear, S split, **V select tool, C/B razor tool**,
Ctrl+Z / Ctrl+Shift+Z, Ctrl+C/V/D, Delete/Shift+Delete, M markers, zoom,
Home/End, Ctrl+A, Shift+H visibility. **Missing sirf J/K/L shuttle** hai
(registry mein koi J/K/L binding nahi) + `Ctrl+Y` redo alias (QAction level
par hai, registry mein nahi — dono jagah sync rakhna hai).

---

## 2. Decisions (D-items — plan ke defaults, user approval par lock)

- **D1 — Layout engine: QDockWidget hi rahega, fixed splitters nahi.**
  Premiere bhi dockable panels + workspace presets hai. Existing
  `saveState()`/`restoreState()` + `.tvs` view persistence (`main_window.py:442-479`)
  reusable hai — workspace switcher sirf **preset save-states** apply karega.
  Fixed 4-quadrant splitter UI dockability tod dega aur `.tvs` restore risk
  layega. Default layout (Editing workspace) Premiere 4-quadrant jaisa dikhega:
  top-left tab group = Source Monitor + Effect Controls; top-center/right =
  Program Monitor; bottom-left = Project/Media Bin + vertical Tool Palette;
  bottom = Timeline (full width) + master meter strip right end par.
- **D2 — "Sab controls genuinely work" rule.** Koi bhi naya button tab tak
  ship nahi hoga jab tak uska handler real state/render ko affect na kare.
  Agar koi cheez engine mein nahi hai (maslan audio meter levels), to pehle
  core measurement wire hoga (preview/export ke existing audio params se),
  phir UI. Decorative placeholder bilkul nahi — Curves jaisa section bina
  engine support ke nahi aayega.
- **D3 — Timecode digits light honge.** Token `timecode-fg` Premiere pattern
  par light (`#e6e6e6` family) + tabular/monospace font (Courier New keep ya
  Consolas fallback), bg `#101010` token par. Green sirf audio meter scale par
  rahega. Yeh visual change hai, koi logic nahi — status/dirty colors
  (amber/blue) status bar mein waise hi rahenge, unko bhi tokens mein daala
  jayega (behavior same).
- **D4 — Track target toggles (V1/A1 patch) default V1+A1 ON.** Import append
  aur paste ka target in toggles se ayega; agar user V1 OFF kare to video
  sirf bin mein jayega (audio A1 par) — warning status message ke saath.
  Default behavior purane jaisa hi hai (V1+A1), isliay regression risk zero
  ke qareeb. State `.tvs` timeline dict mein naye keys (`video_target`,
  `audio_target`) tolerant read ke saath save hoga; version 1 hi rahega.
- **D5 — J/K/L shuttle `QMediaPlayer.setPlaybackRate` par.** J = reverse
  play (`setPlaybackRate(-1)`, repeat press par -2/-4 clamp), K = pause,
  L = forward (1x/2x/4x clamp). Space = play/pause toggle (existing).
  Dono monitors (Source + Program) par same registry bindings; active
  monitor ko jata hai. VLC backend (agar player.py mein kabhi aaye) par
  rate API alag hogi — us waqt adapter method `set_shuttle_rate` chhupega.
- **D6 — Workspace switcher top bar par checkable buttons.** Toolbar row 2
  (ya main toolbar ke end par) par: Editing / Color / Effects / Audio /
  Export — checkable exclusive actions. Har workspace = dock visibility +
  tab raise + splitter sizes ka preset (D1 save-states). Manual dock move
  par koi check-button achanak uncheck nahi hoga (Premiere behavior:
  custom = koi button checked nahi). Active workspace naam `.tvs` view dict
  mein `workspace` key par save hoga (tolerant read).
- **D7 — Har step chhota, verified, committed.** Ek step = ek commit.
  Tests pehle (Qt-free core helpers) ya saath mein. EXE verify har phase-end
  par lazmi (beech steps par targeted screenshot jab layout badle).

---

## 3. Phased Plan (Steps 1..N)

### Phase 1 — Exact Premiere theme tokens + QSS polish
*Goal: palette/QSS Premiere-accurate; koi layout/logic change nahi.*

- **Step 1.1 — Token refinement (`src/ui/colors.py`, `src/ui/theme.qss`)**
  - Naye/updated tokens: `panel-tab-bg`, `panel-tab-active-fg`,
    `panel-header-bg`, `timecode-fg` → light (`#e6e6e6`), `timecode-bg` →
    `#101010`, `splitter-hover`, `scrollbar-thumb`, `disabled-fg`,
    `checked-bg`, status tokens (`status-dirty`, `status-timeline`,
    `status-ffmpeg`) — sab literals tokens mein (G10).
  - Timecode typography: `timecode-display` QSS rule — light digits,
    bold, monospace, letter-spacing 0; monitor inline stylesheet
    (`monitor.py:159-162`) **hata kar** QSS class use hogi (G1).
  - TrackHeader inline bg (`timeline.py:598-600`) → QSS objectName
    (`track-header-video`/`track-header-audio`) ya `expand()` token style.
  - QDockWidget title → Premiere panel-tab look: active dock ka title
    accent underline + light text, inactive muted (G2, QSS `QDockWidget::title`
    + `QDockWidget::close-button/float-button` styling).
  - QTabBar tabs refine (selected accent bottom border already hai —
    colors tokens par, hover state add).
  - QSplitter handle: 1px line tokens par, hover accent (G15).
  - Spin/combo arrows (VR assets) waise hi rahenge.
  - **Tests:** existing theme tests + naya token-presence test (har literal
    hex `theme.qss` mein sirf token definitions mein ho — allowlist ke
    saath). Zero QSS parse warnings gate (existing harness).
  - **Verify:** EXE rebuild, screenshot — timecode light digits dikhen,
    panel titles Premiere-tab jaisay, koi layout shift nahi.
- **Step 1.2 — Status/semantic colors tokenize** (agar 1.1 mein bacha ho):
  dirty/timeline/ffmpeg labels ki hardcoded colors (`theme.qss` status
  section) tokens par; behavior same. Tests + screenshot.

### Phase 2 — 4-Quadrant layout + Workspace switcher + Tool Palette + Meter
*Goal: Premiere workspace structure. Har naya widget real handler ke saath.*

- **Step 2.1 — Default dock arrangement change (`main_window.py:285-328`)**
  - Left area 2 rows ke liay: `addDockWidget(Left)` order —
    Source Monitor dock **upar**, Project/Media Bin dock **neeche**
    (tabify sirf same-row groups mein: upar = Source + Effect Controls
    (Step 2.3 tak Properties temporary), neeche = Project + Effects tab).
  - Right area: Program Monitor central hi rahega (Premiere pattern);
    right tab group = Color + Export (Properties Effect Controls banega).
  - `resizeDocks` proportions Premiere-ish: left width ~30%, right ~25%,
    timeline height ~35% (splitter stretch 3:2 already).
  - `reset_workspace()` default bhi isi arrangement par (2.1 ke baad).
  - **Tests:** dock objectNames/areas/tabify assertions update;
    `workspace_state` round-trip test.
  - **Verify:** EXE screenshot — 4 quadrants clearly: TL source, TR-right
    program center, BL project, bottom timeline.
- **Step 2.2 — Workspace switcher bar (`main_window.py` toolbar)**
  - Main toolbar mein separator ke baad exclusive checkable actions:
    Editing, Color, Effects, Audio, Export (D6). Har action preset apply
    karta hai: dock visibility set + relevant tab raise + splitter sizes.
    - **Editing:** TL=Source, BL=Project, Program center, Timeline bottom,
      right=Properties tab.
    - **Color:** right tab = Color raised + bada, TL=Source off/hidden,
      BL=Project compress.
    - **Effects:** TL tab = Effect Controls raised, right=Effects panel.
    - **Audio:** BL=Audio Meter strip visible (Step 2.4), timeline bara.
    - **Export:** right tab = Export raised full height.
  - Presets code mein dict `WORKSPACE_PRESETS` (panels visible set +
    splitter sizes + raised tab). `.tvs` view dict mein `workspace` key
    (tolerant). Manual dock change par sab buttons uncheck (custom).
  - Workspace menu (Save/Restore/Reset) barkarar — switcher usi
    `apply_workspace_state` infra par chalta hai.
  - **Tests:** har preset ke baad expected visibility map assert;
    round-trip `.tvs` save/reopen workspace naam persist.
  - **Verify:** EXE mein har button click screenshot — layout badalta hai,
    Program/Timeline kabhi gayab nahi hote (min sizes).
- **Step 2.3 — Vertical Tool Palette (timeline left strip)**
  - `TimelinePanel` mein track headers ke left ek vertical strip:
    Selection (**V**), Razor (**C**) tool buttons (existing `set_tool`
    wired, `timeline.py:873-878`). Auto-exclusive, checkable, tooltip
    shortcut ke saath. Horizontal Razor button strip se hata jayega
    (duplicate nahi).
  - **Tests:** tool switch button→`current_tool` assert; shortcut V/C
    registry se same actions.
  - **Verify:** EXE screenshot vertical palette; click razor → timeline
    click-split kaam kare (ek clip par click-split screenshot).
- **Step 2.4 — Master Audio Meter strip (timeline right end)**
  - Chhota vertical meter widget: L/R bars, scale tokens par (green →
    yellow → red segments — yeh ek jaga hai jahan green sahi hai).
    Level source: preview engine ke existing audio params / QMediaPlayer
    audio output state — pehle explore: agar live level API nahi to
    **honest fallback**: export/preview render ke `volumedetect`-style
    peak values timeline clips se compute karke static peak-hold display.
    (D2 rule: fake animated meter nahi; jo data hai wahi dikhega.)
  - Audio workspace (2.2) mein yeh strip prominent; Editing mein bhi
    timeline ke right edge par chhoti strip.
  - **Tests:** meter value compute helper (Qt-free core function:
    clips+track mute/solo → peak dB) unit tests.
  - **Verify:** EXE screenshot meter strip with real numbers tooltip.

### Phase 3 — Track headers complete + Transport/timecode bar + Shortcuts
*Goal: Premiere ke core editing controls — sab wired.*

- **Step 3.1 — Track header polish + target toggles (`timeline.py`)**
  - Headers par **V1/A1 target buttons** (video track headers par "V1"
    patch toggle, audio par "A1") — D4 semantics. Ek waqt mein sirf ek
    video target + ek audio target ON (radio behavior).
  - Header buttons ki visual Premiere jaisi: M/S/L/V letters tokens par,
    checked state accent/danger (mute checked = red tint), tooltip +
    shortcut hints (`Shift+H` visibility).
  - **G11 fixes:** `preview_engine.py:531` hidden_tracks pass karo;
    `core/undo.py:145` hidden_tracks snapshot mein include — dono
    regression tests ke saath (visibility preview mein asar + undo
    visibility restore).
  - State `.tvs` (`video_target`/`audio_target`, tolerant).
  - Import append/paste target toggles use kare (`main_window.py`
    `_import_single_file` + paste) — default V1/A1 = purana behavior.
  - **Tests:** header toggle → state → `.tvs` round-trip; export render
    muted/hidden track excluded (existing renderer tests par new cases);
    target OFF par import bin-only + status message.
  - **Verify:** EXE — V1 target OFF karke import, clip bin mein, timeline
    khaali; ON karke wapas import, timeline par. Screenshot dono states.
- **Step 3.2 — Transport bars upgrade (dono monitors)**
  - Program (`player.py`) + Source (`monitor.py`) transport rows ko ek
    jaisi Premiere pattern par: Go-to-start (|◀), Prev frame (◀|), Play/
    Pause (toggle text), Next frame (|▶), Go-to-end (▶|), timecode
    display center. Existing buttons reuse, labels/icons tokens par.
  - **J/K/L shuttle (D5):** registry mein J/K/L bindings add
    (`core/shortcuts.py`), handlers `player.py`/`monitor.py` mein
    `set_shuttle_rate` via `setPlaybackRate`; repeat-press acceleration
    clamp ±4x; K pause + rate reset. Space existing play/pause se sync.
  - **Timecode entry field (G9):** monitor ke neeche editable timecode
    `QLineEdit` — type `HH:MM:SS:FF` ya seconds → seek. Core parse helper
    `core/timecode.py` mein `parse_timecode(text, fps) -> ms|None`
    (Qt-free, tests). Invalid input par red border flash + purani value
    restore (status message).
  - **Tests:** parse helper cases (valid/invalid/fps variants); shuttle
    rate state machine Qt-free helper par (rate clamp logic core mein,
    player sirf apply karega).
  - **Verify:** EXE — J dabao (reverse chalti hai), L L (fast forward),
    K ruke; timecode field mein `00:00:02:00` type → playhead jump.
    Screenshots.
- **Step 3.3 — Shortcut completeness + Help dialog update**
  - Registry sync check: Ctrl+Y redo alias registry mein add (QAction
    pehle se hai); J/K/L (3.2) add; har binding ka handler existence
    test (registry ↔ dispatch map mismatch = fail).
  - `show_keyboard_shortcuts` dialog registry se **generate** hoga
    (hardcoded list khatam — G14) taake future additions auto-show hon.
  - **Tests:** har registry action_id ka handler registered assert;
    dialog text mein J/K/L/I/O/C/V present.
- **Step 3.4 — In/Out + marker band polish (timeline ruler)**
  - Ruler par in/out region shading + I/O keys (existing registry) ka
    visual: range highlight tokens par; marker diamonds tokens par
    (logic existing). Sirf visual + existing handlers ki screenshot proof.

### Phase 4 — Color / Effects / Export polish + final E2E
*Goal: Lumetri-style panels + Effect Controls; phir poora matrix re-verify.*

- **Step 4.1 — Lumetri-style Color panel (`workspace.py` ColorPanel)**
  - Collapsible sections: **Basic Correction** (existing 6 sliders grouped),
    **Creative** (sirf agar engine param exist kare — warna nahi, D2),
    **LUT** section (existing import/clear/move). Section headers
    checkable/collapsible QToolButton, tokens par.
  - Har slider ka numeric readout Premiere style (double-click reset =
    existing Reset button bhi barkarar).
  - **Tests:** section toggle visibility; slider→grade signal values same.
  - **Verify:** EXE Color workspace screenshot.
- **Step 4.2 — Effect Controls panel (PropertiesPanel upgrade)**
  - Naam `EffectControlsPanel` (PropertiesPanel ki jagah, same dock) —
    Premiere pattern: selecte
...[truncated 4054 chars]