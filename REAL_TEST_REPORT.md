# REAL_TEST_REPORT — Full Real-World Edit Test (Talib Video Studio)

**Date:** 2026-12-08 · **Tester:** automated GUI driving (pyautogui) against the real EXE window
**EXE tested:** `dist\TalibVideoStudio\TalibVideoStudio.exe` (built from code **1b5916a** `Stacking fix…`, 2026-12-08 15:36:36 +0530)
**Note on HEAD:** during this test a docs-only commit **08d489d** (16:07:43) landed in the repo (FINAL_REPORT.md + WINDOWS_PROGRESS.md only). The tested EXE/code is unaffected. Session-start HEAD told to user: 1b5916a.
**Code changes in this session: NONE.** All work on scratch copies. Originals in `C:\Users\asus\TalibTestClips` verified untouched at end (sizes + 2025-10-17 mtimes unchanged).
**Scratch:** `C:\Users\asus\MasterWorkspace\scratch\talib_realtest\` (clips\, shots\, frames\, out\, drivers rb*.py/stage*.py, *.json logs, `realtest_rebuild.tvs`, `test_lut16_swap.cube`)
**Launch conditions:** EXE with stripped PATH (System32 only) → bundled FFmpeg/ffprobe 9.1 confirmed in status bar.

---

## STEP 1 — Probe of source clips (bundled ffprobe 9.1)

| Clip | Duration | Frames | Resolution | Video codec | FPS | Audio | Size (bytes) |
|---|---|---|---|---|---|---|---|
| 1.mp4 | 9.600 s | 960 | 1920×1080 | h264 | 100 | pcm_s16be 48 kHz stereo (+ data stream) | 125,844,701 |
| 2.mp4 | 5.280 s | 528 | 1920×1080 | h264 | 100 | pcm_s16be 48 kHz stereo | 71,313,145 |
| 3.mp4 | 4.800 s | 480 | 1920×1080 | h264 | 100 | pcm_s16be 48 kHz stereo | 62,923,945 |
| 4.mp4 | 4.800 s | 480 | 1920×1080 | h264 | 100 | pcm_s16be 48 kHz stereo | 62,923,945 |
| 5.mp4 | 3.840 s | 384 | 1920×1080 | h264 | 100 | pcm_s16be 48 kHz stereo | 54,534,225 |

Total 28.32 s. All 1080p100 sources. Clips 3 and 4 have identical size but different SHA256 (3=`3B093672…`, 4=`0245E776…`). App `get_media_info` agrees with ffprobe. **STEP 1: PASS.**

## STEP 2 — Build the edit in the real window

### 2a Import all clips, Generate Proxy, Use Proxy ON — PARTIAL

| Sub-step | Result | Evidence / time |
|---|---|---|
| Import 1–5 | PASS (Media Bin) | 5.15 / 5.14 / 5.11 / 5.17 / 5.13 s each (rebuild run, typed-path + Open button). First attempt clips 2–5: ~5.07–5.10 s. Shots `04_import1_done3.png`, `05_import5.png` |
| Auto-place on timeline on import | **FAIL (finding)** | Only clip 1 landed on V1+A1; clips 2–5 entered Media Bin only, silently not placed (overlap at position 0 rejected). Timeline stayed "2 clips" after all imports |
| Generate Proxy | PARTIAL (finding) | Button proxies **only the current source media** (last imported = 5.mp4); selecting bin clips does not change it; no batch/all-clips proxy in GUI. `clips\proxies\5_proxy.mp4` 2,820,993 B (960×540) in **6.19 s** (first attempt 7.7 s) |
| Use Proxy Media ON | PASS | Toolbar highlighted, status "Proxy media enabled" (shot `07_use_proxy_on.png`); saved `proxy.enabled=true`. Clips 1–4 have no proxy file → preview/export fall back to sources |

### 2b Join 1–5 in order on V1+A1 — PASS (with workaround)

- **Media Bin drag-to-timeline: FAIL.** Repeated drags (4 driver variants) only select the item; no drag ghost, timeline unchanged (shots `11–14`). Suspected cause (code read, not runtime-proven): `MediaBinPanel.startDrag` (media_bin.py:175) is defined on the panel widget, but the clip list is a plain `QListWidget`, so the default drag mime carries the clip id (UserRole), not the file path the timeline drop handler expects. **Listed only, not fixed.**
- Workaround (still pure GUI): dragged the files from Windows Explorer onto the lanes — worked, snapped to clip ends within 8 px. Cumulative ends measured within 3 px of analytic (exact end .tvs values in §2c). Final: 10 clips, order 1-2-3-4-5 V+A, no gaps (shot `22_assembled_clean.png`, rebuild `37b_rb_assembled_clean.png`).
- **Visual geometry bug (finding):** a clip dropped while timeline zoom ≠ 1.0 renders at wrong width (computed at default 0.1 px/ms, not refreshed — e.g. clip 2 spanned 528 px = 15.8 s worth at 33.5 px/s, shots `18/19`), while stored durations are correct. A zoom −/+ tweak refreshes widths. Same family affects razor segments (§2c).

### 2c Trim every clip + razor on 2 clips — PASS (data exact)

Every V and A clip trimmed **+510 ms start / −510 ms end** (edge drags, Snap ON, Ripple OFF). Ground truth from saved .tvs:

| Clip | start | dur | in_point | out_point |
|---|---|---|---|---|
| 1 | 510 | 8580 | 510 | 9090 |
| 2 | 10110 | 4260 | 510 | 4770 |
| 3 | 15390 | 3780 | 510 | 4290 |
| 4 | 20190 | 3780 | 510 | 4290 |
| 5 | 24990 | 2820 | 510 | 3330 |

Razor (2 clips): 2V split at in 2140 → `r1` 10110/1630 (in 510–2140) + `r2` 11740/2630 (in 2140–4770); 4V split at in 2360 → `r3` 20190/1850 + `r4` 22040/1930. Sums match pre-split durations exactly. **Finding:** razor 2nd segments render at default-scale width and without thumbnails until a zoom tweak (razor_clip sets `ms_to_px` after VisualClipItem init without `_update_geometry`, timeline.py:2436-2437). Data always correct.

### 2d XFade between 1–2 and 3–4 — PASS

`crossfade` 500 ms ×2, exact in .tvs: 1→2r1 (r1 shifted 10110→8590, overlap 8590–9090) and 3→4r3 (r3 shifted 20190→18670, overlap 18670–19170). White transition markers visible (shots `47/48`).

### 2e Titles — PASS

Per-clip title UI only (right-click clip → "Set Clip Title…"; no track-title API): dragged 5.mp4 onto **V2** → **TEST TITLE**; clip 1 (V1) → **OPENING TITLE**. Both stored (`text_overlay`+`text_style`) and **burned into the export** (§3, frames f1/f2). Timeline labels show `5.mp4 — TEST TITLE`.
Minor finding: Enter key does not activate mouse-opened context menus (hover+click required).

### 2f LUT — PASS in export (restore-on-load bug)

Color → Import LUT… → `test_lut16_swap.cube` (size-16 R↔B swap, 114,785 B, generated test cube). Saved `lut_path` in .tvs; export proof in §3 (output R≈source B, B≈source R on all 5 checked frames).
**Finding:** after reopen, the Color dock shows "No LUT" — load does not restore the LUT into the Color panel (the .tvs file still contains `lut_path`; re-export-after-reopen behaviour not tested).

### 2g Volume 80%, mute, solo — PASS with findings

- **No per-clip volume/mute UI exists** (finding): Properties panel = speed + in/out only; volume is one global Export-panel slider (0–200); mute/solo are **track** buttons only.
- Volume set to **exactly 80%** (saved `volume=0.80`) by slider groove clicks. Finding: Left/Right arrows are consumed app-wide as playhead steps (`main_window.py` eventFilter) even when the slider has focus, so keyboard adjustment of sliders is impossible.
- Mute: A1 track **M** toggled ON (shot `70`) then OFF — final `muted_tracks=[]` (left ON would have silenced the export).
- Solo: A1 track **S** ON, left on — saved `solo_tracks=[2]` (A1 is the only audio track, so export audio unaffected by it).
- Speed slider was test-clicked to 0.2× during calibration and restored to exactly 1.0× (verified in .tvs).

### 2h Undo/Redo 10×, Save, close, reopen — PASS (2 UI-persistence findings)

- 10× Undo → 13 clips became 4; 10× Redo → restored exactly (status "Timeline: 13 clip(s)", shot `95_redo_10.png`). Minor finding: automation clicks on the timeline-panel Undo button (505,360) produced no visible effect in one run; top-bar Undo/Redo worked.
- Save → `realtest_rebuild.tvs` (scratch). Close via X: **exit in 1.74 s**, no dialog, no crash. Reopen EXE (window in 3.03 s) + Open Project: 13 clips, both titles, transition markers, volume 80%, speed 1.0×, solo in file — **everything back** (shots `110/111`).
- Findings: (1) window title stays "Untitled Project" even after Save-As/Open; (2) **encoder choice is not persisted** — reopened Export panel shows "Auto (render preset)" although h264_amf was selected and saved during the session; (3) LUT label not restored (§2f).

## STEP 3 — Export 1080p h264_amf (full timeline)

Encoder h264_amf selected in Export Panel (dialog has no encoder field); 1920×1080; output `out\realtest_1080p_amf.mp4`, 69,395,049 B. **Time: 119 s app-timed ("Elapsed 1:59"), 126.79 s wall-clock poll.**

| Check | Result | Evidence |
|---|---|---|
| Duration vs timeline | **PASS** | ffprobe 27.81 s = timeline end 27810 ms exactly |
| Resolution / codec | **PASS** | h264 1920×1080, aac 48 kHz stereo stream present |
| FPS | **FAIL (finding)** | Output is **100 fps** (2781 frames, PTS step 0.010 s) although panel/dialog FPS = 30. Cause (code read): `sequence_render_geometry()` prefers `preset.fps OR sequence.fps OR panel fps`; sequence fps detected from the 100 fps clips wins (export_panel.py:722) |
| Titles burned in | **PASS** | f1 (t=2.0) "OPENING TITLE", f2 (t=9.5) "TEST TITLE" on V2 — visually confirmed (`frames\out_f1_*`, `out_f2_*`) |
| LUT applied | **PASS** | Mean RGB out vs source: R≈src_B, G≈src_G, B≈src_R on all 5 frames (e.g. f4 out [92.3,114.4,133.6] vs src [135.8,115.5,91.5]) |
| Cut/timing accuracy (5 frames) | **PASS** | Gray SSIM vs expected source frames: f1 0.907, f2 0.727 (title overlay), f3 0.886, f4 0.878, f5 0.784 (proxy upscale). Offset scan: ±0.4 s shifted references drop to 0.40–0.45 → timing is exact, SSIM ceiling is encode/proxy/title, not mis-timing |
| Gaps black at right places | **PASS** | Mean luma 0.0 at t = 0.25 / 11.4 / 15.0 / 21.3 / 24.5; content (luma 117.0) at 15.5 |
| Audio | **FAIL — silent** | volumedetect: mean **−91.0 dB**, max −91.0 dB (digital silence); audio stream only **0.51 s** (25 frames = lead pad before first audio clip at 510 ms). Sources measure ≈ −13.5 dB mean / −0.9 dB max |

**Audio root cause (proven by isolation, listed only — not fixed):** the renderer's audio graph (`sequence_renderer.py:587-620`) delays every clip with `adelay=<start_ms>` then `amix`. On bundled FFmpeg 9.1, adelay-shifted amix inputs emit only up to the first clip's start delay, then EOF. Micro-repros (rb19/rb20): same graph **without** adelay → works (8.58 s, −11.7 dB); **with** adelay — even contiguous clips with no gap → fails identically (0.51 s silence). So any timeline whose audio clips start after 0 ms (trimmed first clip, or effectively every real edit) exports silent/truncated audio. Solo indexing was verified innocent (repro has no solo). One unexplained minor: a stray `afade=t=out` appeared on one audio clip in the library diag render (rb18).

## STEP 4 — Exit, logs, RAM

| Item | Result |
|---|---|
| Close via X (pid 9596) | Exit in **1.74 s**, clean, no dialog |
| Close via X (reopened pid 1852) | Exit in **1.31 s**, clean |
| faulthandler log | Only "faulthandler enabled" stamps (…, 3876, 13012, 14416, 9596, 1852). **No crash dumps/tracebacks this session** |
| Error log | **Unchanged** (9,424 B, mtime 2026-12-07) — tail contains only old 2026-12-05 entries (KeyboardModifier, setTrim); zero new entries |
| RAM (WorkingSet64, pid 9596) | Start (fresh launch) **172,802,048 B** → pre-export 128,634,880 B → post-export 142,782,464 B → pre-close 109,780,992 B. Reopened+loaded project (pid 1852): 313,376,768 B |

## STEP 5 — Incident list (whole run)

1. **Export audio silent/truncated** — adelay+amix broken on FFmpeg 9.1 (§3). Highest severity finding.
2. **Export FPS ignores panel setting** — 100 fps output despite FPS=30 (§3).
3. **Media Bin drag-to-timeline does not work** (suspected dead `startDrag` on panel vs plain QListWidget) — Explorer drag used instead.
4. Import silently places only the first imported clip on the timeline; later imports go to Media Bin only.
5. Generate Proxy handles only the current source clip (last imported); no batch proxy.
6. Wrong visual clip widths after drop/razor at zoom ≠ 1.0 (data correct; zoom tweak refreshes). Razor segments also lack thumbnails initially.
7. No per-clip volume/mute UI; global volume + track mute/solo only.
8. Arrow keys hijacked app-wide for playhead — focused sliders can't be keyboard-adjusted.
9. Encoder selection not persisted in .tvs (reopen → Auto). LUT not restored in Color UI on load (file retains path).
10. Window title remains "Untitled Project" after Save-As/Open.
11. Import dialog: Enter in the path field triggers Browse… instead of Open.
12. Context-menu Enter activation fails (hover+click needed for "Set Clip Title…").
13. Export dialog's "Input" field shows the source-monitor file (5.mp4) — misleading label, timeline export itself correct.
14. Timeline-panel Undo button: one automation run showed no effect (top-bar Undo/Redo fine) — unconfirmed, possibly driver/coordinate issue.
15. **External closure:** during a pause the first-attempt app (pid 3876, assembly unsaved) exited (an "Unsaved Changes" dialog was seen; cause unknown — possibly a Discard click outside this automation). First assembly was lost; user approved a rebuild (done, then safety-saved). Two extra EXE launches (pids 13012/14416) opened `scratch\realtest_stack.tvs` mid-session and one such stray window briefly intercepted a drag (recovered, ours unaffected). One driver mistake of ours maximised that dialog once; Cancel restored the app intact.
16. External "Email Scan" antivirus popup appeared over the app at launch (not an app dialog; dismissed with its OK).
17. **No app crash, hang, or stray console window observed.** No new error-log entries; faulthandler has no dumps.

---

## Jo mujhe khud dekhna hai

Automation se jo verify nahi ho sakta — ye aap khud dekhein:

1. **Colour look** — export frames mein swap-LUT ka blue cast saaf dikhta hai (f2). Ye test LUT by design hai; asal LUT lagakar uska look aapki nazar se check karein. Color sliders (brightness/contrast/…) ka visual asar bhi aankh se hi judge hoga.
2. **Preview smoothness** — preview playback is test mein measure nahi hui (100 fps sources + proxy on/off dono mein scrub/play karke dekhein, khaas kar xfade overlaps 8.59–9.09 s aur 18.67–19.17 s par).
3. **Preview audio** — export audio silent hai (bug #1); preview mein audio sunai deta hai ya nahi, ye kaan se check karein (preview ka audio path alag hai, is test mein ear-test nahi hua).
4. **Titles ki look** — "TEST TITLE"/"OPENING TITLE" font, size aur position export mein sahi jagah hai (f1/f2 frames), lekin final aesthetics aap decide karein.
5. **Xfade blend** — output mein dono transitions ke 500 ms blends kaisi lagti hain (frames `out_f*` ke aas-paas ke timestamps par video chala kar dekhein).
6. **Proxy quality** — segment 26.0 s (5.mp4 proxy upscale) SSIM 0.784 — preview/export mein softness acceptable hai ya nahi, aankh se dekhein.
7. **Export quality/AMF artefacts** — 119 s mein 27.81 s timeline (100 fps output ki wajah se 2781 frames); motion mein AMF artefacts dikhte hain ya nahi.
8. Reopened project ki **encoder/LUT UI state** (bugs #9) — dobara export karne se pehle settings dobara set karni padengi, ye dhyan dein.

**Failures above are listed only — no code was changed in this session, per instructions.**

---

## FOLLOW-UP 2026-12-09 — Bugs 1–5 FIXED + final export measured numbers

Commits (no push):

| Bug | Commit | Fix |
|---|---|---|
| 1 — Export audio silent on FFmpeg 9.1 (adelay+amix, §3) | `7a23707` | Rebase adelay lanes (`asetpts=N/SR/TB`) + `apad` to total length before `amix` |
| 2 — Export FPS ignores panel (100 fps out despite panel 30, §3) | `b7795b5` | `sequence_render_geometry` fps priority settings > preset > sequence, so panel FPS wins |
| 3 — Media Bin drag-to-timeline broken (§2b) | `0ddba2b` | `_ClipListWidget.mimeData` emits file URLs + `x-talib-clip` (panel `startDrag` was dead code) |
| 4 — Import places only first clip; proxy only current clip (§2a) | `ea99400` | Batch proxy for all imported clips; import appends after track end (was always position 0, silently rejected after first import) |
| 5 — Encoder/LUT not restored on project load (§2f/§2h) | `3700285` | Restore encoder and LUT UI on project load |

### Final export — measured (not "pass" by assertion)

- **File:** `C:\Users\asus\MasterWorkspace\scratch\talib_bug5\out\BUG5_FINAL_1080P_H264AMF.MP4`
- **Size:** 69,766,906 bytes · **Export wall time:** 130.2 s (`b5_result.json: final_export_seconds`)
- **Tool:** bundled `dist\TalibVideoStudio\_internal\bin\ffprobe.exe` / `ffmpeg.exe` — **FFmpeg/FFprobe 9.1-full_build**
- **Project/timeline source:** `C:\Users\asus\MasterWorkspace\scratch\talib_bug5\bug5.tvs` (`export_settings`: 1920x1080, fps 30, codec `h264_amf`, volume 0.8, LUT `test_lut16_swap.cube`)

Command: `ffprobe -v error -show_format -show_streams -of json BUG5...MP4` and `ffmpeg -i BUG5...MP4 -af volumedetect -f null NUL`

| Measurement | Value |
|---|---|
| Video stream codec | `h264` (profile **Main**, level 42, `avc1`, pix_fmt `yuv420p`, encoder tag `Lavc63.24.100 h264_amf`) |
| Resolution | **1920×1080** (`coded_width`/`coded_height` 1920×1080, SAR 1:1, DAR 16:9) |
| FPS | **30/1** (`r_frame_rate` = `avg_frame_rate` = `30/1`; 834 frames — cf. Bug 2: previously 100 fps) |
| Video duration | **27.800000 s** (`duration_ts` 427008 @ time_base 1/15360; 834 frames / 30 fps = 27.8 s) |
| Audio stream codec | `aac` LC, 48,000 Hz, stereo, 108,398 bit/s, 1,305 frames |
| **Audio duration** | **27.810000 s** (`duration_ts` 1,334,880 @ 1/48000) |
| Format duration / size | 27.810000 s · 69,766,906 bytes · 20,069,588 bit/s |
| volumedetect `mean_volume` | **−14.7 dB** |
| volumedetect `max_volume` | **−1.9 dB** |
| Timeline expected duration | **27.810 s** = 27,810 ms = max(`start`+`duration`) over all clips in `bug5.tvs` (last clips `5.mp4` V+A: 24,990 + 2,820 = 27,810 ms) |

**Audio kitne second tak hai? 27.81 s tak** — audio stream `start_time` 0.000000 se `duration` 27.810000 s, yaani poori timeline ke end tak. Purana Bug-1 symptom (audio stream sirf 0.51 s, mean/max −91.0 dB digital silence, §3) is export mein nahi hai: mean −14.7 dB / max −1.9 dB. Video duration timeline se 0.01 s (ek 30 fps frame) chhoti hai (27.80 vs 27.81 s); audio timeline end se exact match hai (27.81 = 27.81 s).

Bugs 1–5: **FIXED** (`7a23707`, `b7795b5`, `0ddba2b`, `ea99400`, `3700285`).
