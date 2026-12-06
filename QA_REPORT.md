# QA Report — Talib Video Studio

Final sweep: **run8** (06-12-2026). Method: asli Windows app (`app_harness.py` =
real `MainWindow`), asli mouse/keyboard (pyautogui driver alag process,
`qa_driver.py`), har item ke baad `results_phase1.json` rewrite. Har FAIL fix ke
baad poora sweep dobara chalaya gaya. Koi feature nahi banaya, push nahi kiya.

Saboot files: `C:\Users\asus\MasterWorkspace\scratch\talib_qa\results_phase1.json`,
`run8.log`, screenshots `scratch\talib_qa\shots\...`, exports `scratch\talib_qa\out\...`

## QA sweep — final table (run8)

| # | Feature | Status | Saboot (number / screenshot) |
|---|---------|--------|------------------------------|
| 1 | Import (naam mein space/brackets) + timeline add | PASS | `file_status='File: my clip [final] v2.mp4'`, clips=2 ids=['v1','a1'] — `shots/01_import_A_spaced_name.png` |
| 2 | Trim, move, razor, S key, Undo/Redo | PASS | trim duration 12000→9433 (undo 12000, redo 9433); move start 0→2000 (undo 0); razor 2→3 clips (undo 2); S-split 2→3 playhead=6000 (undo 2) — `shots/02b_after_trim_end.png`, `shots/02d_after_razor.png`, `shots/02e_after_S_split.png` |
| 3 | Color tab — har slider alag (brightness, contrast, saturation, vibrance, warmth, tint) | PASS | baseline avg 126.94. Values: brightness=57 (Δavg +64.13), contrast=170, saturation=20, vibrance=80, warmth=80, tint=80. Sab 6 ka preview-frame pixel-diff PASS (MAD: brightness 70.7, contrast 13.27, saturation 87.2, vibrance 2.083, warmth 1.627, tint 1.593; diff_frac 1.0/0.995/1.0/0.076/0.059/0.059) — `shots/03_color_baseline.png`, `shots/03_color_<slider>.png` |
| 4 | Properties (speed, In/Out), text overlay, chroma key | PASS | speed 1.5 → duration 8000; In/Out 1000–9000 → duration 8000, restore 12000/1.0; text settings `'QA TEXT 123'`, preview mein dikha — `shots/04b_text_preview.png`; chroma `enabled=True`, preview diff_frac=0.1728 — `shots/04a_properties.png`, `shots/04c_chroma_preview.png` |
| 5 | Audio: volume slider, mute, solo; output awaaz check | PARTIAL | volume UI: slider=51, settings=0.51 ✓. Export levels (ffmpeg volumedetect): vol100=-9.0 dB, vol50=-15.1 dB (diff 6.1 dB ≈ expected 6.0) ✓. Mute A1 → muted export -91.0 dB (bilkul silent) ✓. **Solo: PASS (Item 3 fix ke baad)** — S button chaaron headers par hai, solo/multi-solo asal volumedetect se verified (neeche fix log dekho) — `out/vol100.mp4`, `out/vol50.mp4`, `out/muted.mp4`, `shots/05b_track_headers_no_solo_check.png`. Preview mein awaaz sunai dena agent verify nahi kar sakta — **user ki aankh/kkan se**. |
| 6 | Xfade transition | PASS | `transitions=[{kind:'crossfade', duration_ms:500, from 'v2' to 'v1', track 1}]`, A start=8033, B import ok — `shots/06a_A_moved_right.png`, `shots/06c_after_xfade_click.png` |
| 7 | Proxy generate + use | PASS | `proxies/clip-b_proxy.mp4` 2,881,697 bytes, 960x540 h264+aac, duration 8.000s, audio mean -9.0 dB; use: toolbar+panel checked=True, scale=0.5, status 'Proxy media enabled' — `shots/07a_after_generate_proxy.png`, `shots/07b_use_proxy_enabled.png` |
| 8 | Export 1080p (ffprobe duration/streams, awaaz) | PASS | `out/final_1080p.mp4`: streams h264 1920x1080 + aac, duration=19.500000s, audio mean/max -9.0/-5.6 dB (awaaz hai), elapsed 35.3s — `shots/08_final_export_done.png`, `out/frame_final_2s.png` |
| 9 | Save project, close, reopen — sab wapas? | PASS | Fresh file `qa_project.tvs` 4006 bytes; reopen: clips=3 match, transitions match, grade match, volume 1.01→1.01, text 'QA TEXT 123' match, proxy match, chroma match, playhead 0→0 — `shots/09a_save_dialog.png`, `shots/09e_after_reopen.png` |
| 10 | 10-minute random edit stress + faulthandler | PASS | duration=601s, ops=704 (s_split 72, undo 71, trim 88, select 114, ruler 69, razor 79, move 97, playhead_key 42, redo 35, tool_toggle 22, zoom 15), final_clips=9, alive_end=True, crash_lines=[] (faulthandler clean), project reload ok — `shots/10_stress_*.png` |

Precondition: item 0 launch PASS (`shots/00_launch.png`).

## Is QA mein mile aur fix hue app bugs (local commits, push nahi)

| Commit | Bug | Fix |
|--------|-----|-----|
| `046857a` | Xfade GUI se unreachable tha — add/move overlaps reject karte the, transition ke liye overlap chahiye tha | `add_transition` adjacent clips ke liye overlap banata hai (undo-safe) |
| `9ffdb61` | Xfade button click `checked=False` ko duration 0 bana deta tha → transition kabhi nahi banta tha | `clicked` lambda `_checked` ignore karta hai |
| `199dcf1` | Windows par asli key input `eventFilter` tak top-level QWindow `obj` ke saath aata hai, focus spinbox mein hone par bhi Ctrl+A (select-all), S (split), Space, arrows timeline shortcuts fire karte the aur keys field tak nahi pahunchti thin | Shortcut filter ab `obj` ke bajaye focus widget (+ ancestors) dekh kar text-input decide karta hai |
| `a809172` | Paired import (v1+a1 ek hi file) ka audio export/preview mein double ho jata tha, aur A1 mute karne par bhi V1 ki embedded audio sunai deti thi (muted export -6.0 dB measured) | Video-clip audio tabhi mix hota hai jab timeline mein audio-track clips hi na hon (raw pre-mute state se decide); preview + export dono mein |
| `27e107a` | Mono source par 100% export input se -3 dB kam aata tha (ffmpeg swr mono→stereo upmix normalization) | Mix ke baad `pan=stereo|c0=c0|c1=c0` unity duplication; 100% = input level, 50% = exactly -6 dB. (Ye commit QA sweep ke dauraan repo mein aaya; run8 isi code par measure hua — vol100=-9.0 dB = input level, iska saboot hai.) |

Har fix ke saath regression test add hua; full suite final code par: **530 tests OK (skipped=16)**.

## Caveats / user ki aankh se

- **Solo (item 5):** Item 3 mein implement ho gaya (S button, preview+export, multi-solo) — neeche fix log dekho.
- **Item 3 warmth/tint:** dono sliders pixels badalte hain (MAD 1.627 / 1.593, diff_frac ≈0.059), lekin unke preview-frame RGB means float-identical nikle (Δ r=-0.87, g=-0.88, b=-0.56 dono ke liye). Alag frames par mean ka itna exact match suspicious hai (preview cache/reuse ho sakta hai) — rang check **user ki aankh se** karein.
- **Item 5 levels:** source mono hai; pehle stereo export mein ffmpeg mono→stereo upmix -3 dB deta tha — `27e107a` ke baad 100% = input level (-9.0 dB measured), 50% = -15.1 dB (diff 6.1 dB ≈ expected 6.0) ✓.
- **Preview awaaz / exported file VLC mein chalti hai ya nahi:** agent sun nahi sakta — **user ki aankh/kkan se** (purana pending manual test).

## Git sthiti

- HEAD: `27e107a` (upar wale 5 fixes). **Push nahi kiya**, `reset --hard` / `git clean` nahi chalaya.
- QA harness/driver/diag scripts repo ke bahar hain (`scratch\talib_qa\`), repo mein sirf source fixes + tests change hue. Is report ka pehle wala version `27e107a` mein committed tha; ye final run8 version uspar uncommitted overwrite hai.

## Summary

- PASS: item 1, 2, 3, 4, 6, 7, 8, 9, 10 (9 items)
- PARTIAL: item 5 — volume ✓, mute ✓, solo ✓ (Item 3 ke baad; run8 table ka PARTIAL sirf us waqt ki sthiti thi)
- FAIL: koi nahi

---

## Fix log — Item 2 (mute, asal export check) — user ke OK ke baad

Pehle sirf verify kiya (koi code nahi), phir fail par minimal fix. Verification script
repo ke bahar hai: `scratch\talib_qa\item2_verify.py` (deterministic generated media:
440 Hz tone file, silent music file, 880 Hz music file; `SequenceRenderer.render` +
ffmpeg `volumedetect`; preview ke liye `audio_segments` + rendered PCM peak).

### Fix se pehle (current `a809172` rule) — measured numbers

| Case | Expected | Mila (export mean) | Verdict |
|------|----------|--------------------|---------|
| Paired (V1+A1 ek hi file), A1 mute | silent ≈ −91 dB | **−91.0 dB** | PASS |
| Paired, mute nahi | input ke barabar (−21.1), no doubling | **−21.1 dB** | PASS |
| Alag music file A1 par (silent), koi mute nahi | video ki awaaz −21.1 | **−91.0 dB** (video awaaz gayab!) | **FAIL** |
| Alag music file A1 mute | sirf music band, video −21.1 | **−91.0 dB** (sab band) | **FAIL** |
| Paired + alag music, A1 mute | sirf silent music bache → −91 | −91.0 dB | PASS |
| Paired + alag music, A2 (music) mute | 440 file a1 se −21.1 | −21.1 dB | PASS |
| Paired + 880 music, music mute | 440 hi bache −21.1 | −21.1 dB | PASS |

Preview mein bhi wahi galat behavior tha (alag music ho to video segment hi nahi banta tha, PCM peak 0).

**Root cause:** `a809172` ka rule global tha — "timeline mein koi bhi audio-track clip ho
to saari video clips ki embedded audio mix se bahar". Isse paired import to theek hua,
lekin alag music track (different file) par bhi video ki apni awaaz dab gayi. Sahi rule:
video audio sirf tab dabegi jab **usi file** ka clip audio track par bhi maujud ho
(paired import, muted ho ya na ho — raw pre-mute state se decide).

### Fix

- `src/core/sequence_renderer.py`: `prepare()` ab raw audio-track clips ke **paths** ka set
  banata hai aur `build_sequence_command(..., exclude_video_audio_paths=...)` ko deta hai;
  loop mein video clip skip hota hai sirf agar uska path us set mein ho (ya caller ne
  `include_video_audio=False` kaha ho — purani semantics barkarar).
- `src/core/preview_audio.py`: `audio_segments()` mein wahi paired-path rule
  (`has_audio_track` global check hata diya).

### Fix ke baad — measured numbers (wahi script dobara)

Export: paired mute **−91.0** ✓ · paired unmute **−21.1 = input** ✓ · alag music unmuted
**−21.1** ✓ · alag music muted **−21.1** (sirf muted track silent) ✓ · paired+music
mute-A1 **−91.0** ✓ · mute-A2(music) **−21.1** ✓ · 880-music mute par sirf 440 **−21.1** ✓.
Preview (segments + PCM peak) export ke bilkul match: paired-mute peak 0, baaki sahi cases
peak 2981, alag-music cases mein dono segments.

### Regression tests

- `tests/test_core/test_sequence_renderer.py::test_separate_music_track_keeps_video_audio`
  (command mein `[0:a]` + `[1:a]`; music mute par sirf `[0:a]`, anullsrc nahi)
- `tests/test_core/test_preview_audio.py::test_separate_music_track_does_not_suppress_video_audio`
  (dono segments; music mute par sirf video segment)
- Poora suite: **532 tests OK (skipped=16)**.

Note: upar wala run8 hissa parallel process ka likha hua hai (working tree mein uncommitted
tha); is Item-2 commit mein woh bhi shaamil hai taaki report ek jagah rahe. Item 3 (solo)
abhi nahi kiya — user ke agle OK ka wait.

---

## Fix log — Item 3 (Solo S button) — user ke OK ke baad

Pehle state check: solo feature kahin nahi tha (sirf legacy `audio_mixer` mein ek unused
flag). Phir mute ki plumbing ko mirror karke solo joda:

- **UI:** har track header par `M` ke bagal mein checkable **S** button
  (`TrackHeader.solo_btn`, order M–S–L–V). Toggle → `set_track_solo()` (undo commit +
  `track_solo_changed` signal; main window is signal par preview refresh + dirty mark).
- **State:** `TimelineState.solo_tracks` (+ `copy()`, `TimelineTrack.is_solo`,
  manager state conv., snapshot/restore/sync, track-remove shifting).
- **Export:** `normalize_clips`/`prepare`/`render` mein `solo_tracks` — solo set non-empty
  ho to audio-track clips sirf soloed tracks se aate hain (video tracks unaffected);
  muted track hamesha band (mute solo par bhaari). Chain: timeline snapshot →
  `_sequence_export_data` → `SequenceRenderWorker` → renderer.
- **Preview:** `preview_timeline.normalize_preview_clips` wahi filter lagata hai;
  `timeline_revision` mein `solo_tracks` shaamil (cache invalidate); `preview_engine`
  state provider se solo aata hai.
- **Project file:** `timeline.solo_tracks` save/load (purani files mein default `[]`).

### Verification (asal ffmpeg volumedetect + preview + UI), script: `scratch\talib_qa\item3_verify.py` / `item3_ui_check.py`

Media: 440 Hz full (−21.1 dB), 880 Hz half (−27.1 dB), silent video clip.

| Case | Export mean | Verdict |
|------|-------------|---------|
| Koi solo nahi (dono audio tracks) | −20.1 dB | normal ✓ |
| Solo A1 (440 wali) | **−21.1** (sirf 440) | PASS |
| Solo A2 (880-half wali) | **−27.1** (sirf 880) | PASS |
| Dono solo (multi) | −20.1 (= no-solo) | PASS |
| Solo A1 + A1 muted | **−91.0** silent (mute wins) | PASS |
| Paired (V1+A1 ek file) + music, solo music | −27.1 (paired dabaa, doubling nahi) | PASS |
| Paired + music, solo A1 | −21.1 | PASS |

Preview segments/PCM peaks export se match (solo A2 → sirf a2 segment, peak 1544;
muted+solo → peak 0). UI (offscreen asal `TimelinePanel`): chaaron headers par S button,
click → `get_solo_tracks()=[2]`, dusra S → `[2,3]`, off → `[3]`, undo/redo restore ✓.

### Regression tests

- `tests/test_core/test_solo_tracks.py` — real ffmpeg volumedetect export levels +
  preview segments (4 tests)
- `tests/test_ui/test_timeline_solo.py` — S button existence, multi-solo toggle,
  undo/redo (3 tests)
- Poora suite: **539 tests OK (skipped=16)**.

Item 3 complete; Item 4 (main_window modifiers fix) user ke agle OK ka wait.

---

## Fix log — Item 4 (`int(event.modifiers())` TypeError) — user ke OK ke baad

**Repo-wide grep** (`modifiers` har file mein): sirf 3 asal sites hain —
`main_window.py` eventFilter (int conversion), aur `timeline.py:289/446`
(`event.modifiers() & Qt.ControlModifier`, mouse-press/wheel).

**Root cause (probe se verify, PySide6 6.12.0/6.12.1 dono envs):**
`event.modifiers()` ek plain `KeyboardModifier` enum deta hai — `int()` uspar
**TypeError** deta hai (har combination par: NoModifier, Ctrl, Ctrl|Shift sab par
probe kiya), lekin `.value` hamesha sahi Qt bitmask deta hai (0 / 67108864 /
100663296...). Purana code `int(getattr(event.modifiers(), "value", event.modifiers()))`
tha — aam taur par chalta tha lekin fragile: `modifiers()` do baar call hota tha aur
fallback `int(enum)` kabhi bhi TypeError de sakta tha (purana stress log isi
family ki TypeError dikhata hai). `& Qt.ControlModifier` wale timeline sites probe
mein sahi kaam karte hain (Shiboken enum `&` support karta hai) — unmein koi
badlav nahi kiya.

**Fix:** `MainWindow._modifier_bits(event)` static helper — `.value` ko int ho to
wahi, warna `int()` fallback; eventFilter ab yahi use karta hai. Koi aur
`int(event.modifiers())` site repo mein nahi hai (grep se confirm).

**Asal app verification** (`scratch\talib_qa\item4_realapp_close.py`, offscreen asal
`MainWindow`, faulthandler enabled file mein):
- 7 key combos (Ctrl+A, S, Space, Shift+Left, Ctrl+Shift+Z, Ctrl+Z, Escape)
  `eventFilter` + `sendEvent` dono routes par — **koi exception nahi** (NO_EXC)
- Close: "Save changes before closing?" dialog par Discard click karke
  `close accepted=True`, `REALAPP_CLOSE_OK`
- **stderr khaali, faulthandler log khaali** — koi TypeError/traceback nahi

**Regression test:** `tests/test_ui/test_wiring.py::test_modifier_bits_uses_value_not_int`
(real QKeyEvents ke 3 combos + stub event jiska `.value` hai lekin `int()` raise
karta hai — bilkul asal KeyboardModifier jaisa).
Poora suite: **540 tests OK (skipped=16)**.

Item 4 complete; Item 5 (stress 10-min rerun) user ke agle OK ka wait.

---

## Fix log — Item 5 (10-minute stress rerun) — user ke OK ke baad

Note pehle: run8 wale item-10 "PASS" mein close asal mein saaf nahi tha — purane driver
ne `close_app_harness(graceful=False)` (force terminate) use kiya tha, isliye
`results_stress.json` mein `returncode=1` aur error-log tail mein purani (Dec 5 wali)
TypeError padi thi. Is Item-5 run mein driver naya hai
(`scratch\talib_qa\item5_stress_driver.py`, alag process, per-step watchdog: state tick
25s tak na badhe to hung/FAIL; stray modal dialogs driver Discard karke handle karta hai).

**Pehla Item-5 run** bhi app ke liye saaf tha (600.7s, 542 ops, koi crash nahi, graceful
close) lekin driver ke do measurement defects se FAIL bana: close helper early-return
karke returncode capture nahi karta tha, aur RAM venv launcher stub (≈4 MB) ki naapi
gayi thi. Dono fix karke poora run dobara chalaya — neeche dusre (final) run ke asli
numbers hain. `results_stress.json` final run ka hai (purani copies
`results_stress_run8_backup.json` aur `results_stress_prev_*.json` mein scratch par hain).

### Final run — PASS

- **Duration:** 601.4s loop (+ load/close), **538 ops**, 17 op types — select 79, trim 62,
  undo 59, move 54, razor 37, ruler_click 32, s_split 29, solo_toggle 26, playhead_drag 26,
  color_slider 24, redo 23, mute_toggle 22, scroll_wheel 18, playhead_key 15, tool_toggle 14,
  zoom_btn 12, import_clip 6. Final clips 12, hung=False.
- **2-minute checks (t=120/240/360/503s):** app alive, window visible, state tick badhta
  gaya (351→684→1018→1410), **faulthandler naye bytes = 0, error-log naye bytes = 0** har check par.
- **RAM (asal app pid, WorkingSet):** start **165.9 MB** → 236.7 (120s) → 214.2 → 182.6 →
  178.1 → end **163.8 MB**. Shuruaati peak ke baad zyada-tar ghata; end ≈ start — koi leak growth nahi.
- **Close:** X button → "Save changes" dialog par Discard → `exited_gracefully=True`,
  **returncode=0**.
- **Crash:** `crashed=False`, faulthandler + error-log ke naye slices dono **0 bytes**
  (poore run mein koi Traceback/TypeError nahi).

Koi app crash/fail is run mein nahi mila, isliye koi code fix/commit (code) nahi kiya —
Item 5 sirf verification tha. Screenshots: `scratch\talib_qa\shots\item5_*.png`,
stdout: `item5_stress_stdout2.log`.

## Saare items complete

Item 1 (volume) ✅ `27e107a` · Item 2 (mute) ✅ `0d60a42` · Item 3 (solo) ✅ `a3305de` ·
Item 4 (modifiers) ✅ `bce0076` · Item 5 (stress) ✅ asli PASS (upar). Push nahi kiya;
reset/clean nahi chalaya.

---

## Bug 1 — Scrub par kaala console window (sirf EXE mein) — FIXED + asli EXE par verified

**Root cause:** packaged app windowed hai (`console=False`), isliye har
ffmpeg/ffprobe child ko apni console window milti thi. Grep se confirm: `src` mein
kahin `CREATE_NO_WINDOW` nahi tha; 13 subprocess sites hain (preview workers,
ffprobe, thumbnails/waveform, proxy, encoder-probe, export, binary probe) — QProcess kahin nahi.

**Fix:** ek shared helper `src.core.ffmpeg_runner.no_window_creationflags()`
(Windows par `subprocess.CREATE_NO_WINDOW`, warna 0) — saare 13 sites par
`creationflags=` ke saath use hua (10 files). Regression: AST scan test
(`tests/test_core/test_no_window_subprocess.py`) — koi bhi naya spawn site bina
flag ke aaya to test fail.

**Asli EXE par verified:**
- Purana (pre-fix) EXE: 60s ruler scrub → **293 naye ffmpeg.exe spawns**; ek screenshot
  (`shots\bug1_old_scrub_end.png`) mein kaala console window app ke upar caught.
- Controlled experiment (windowless `pythonw` parent): bina flag → **8 visible console
  windows** (CASCADIA/PseudoConsole classes, 162 polls); flag ke saath → **0 windows har poll par**.
  Note: hidden conhost *process* dono modes mein banta hai (~24) — isliye sahi metric
  visible windows hain, conhost pid-ginti nahi.
- Naya EXE: 120s scrub ke screenshots bilkul saaf (koi kaala window nahi) + 30s scrub ke
  dauraan live window-enumeration: **0 nayi console windows sighted**; preview barabar chalta raha.
- Poora suite is change ke saath: **543 tests OK (skipped=16)**.

**Unverified (EXE par nahi chalaya):** EXE ke andar poora export/proxy-generate render —
ye paths bhi isi helper se guzarte hain (grep + AST guard + unit tests cover), lekin
EXE mein end-to-end export is baar nahi chalaya. Bug 2 (playhead int32) agla item hai.

---

## Bug 2 — Playhead timecode 596:31:23:19 (INT_MAX ms) — FIXED + asli EXE par verified

**Root cause:** playhead position kahin bhi upar se bounded nahi thi. Scrub drag ke
dauraan `set_playhead` → `scroll_to_ms` view khiska deta tha → cursor ke neeche scene
coordinates badh jate the → agla mouse-move aur bada ms → runaway feedback. Ek baar
position bada hua to preview engine ka INT_MAX signal-clamp
(`min(position_ms, 2147483647)`) wahi exact INT_MAX value wapas `set_playhead` mein
daal kar lock kar deta tha: label 596:31:23:19, view saare content ke pare scroll
(empty dikhne wali timeline), seeks gaps mein (kala preview). Pichhla clamp sirf
signal par tha — sources kabhi bounded nahi hue the.

**Fix:** har choke point par bounds, invalid reject:
- `TimelinePanel.set_playhead`: non-numeric/negative/NaN/inf **reject** (playhead wahin
  rehta hai); finite values `[0, timeline_end]` mein clamp (khaali timeline par 0);
  scrub drag ke dauraan scroll nahi (feedback loop toota; release par view settle).
- `scrub_position_ms(..., max_ms=timeline_end)`: conversion source par hi clamp.
- `scroll_to_ms`: invalid reject + timeline-end aur scrollbar-maximum clamp.
- `PreviewEngine`: duration-frames track karke `seek()`/`_emit_position()` clamp
  (INT_MAX guard ab sirf last-resort hai).
- `TimelineManager.set_playhead`, `MonitorPanel.set_position`: wahi reject/clamp policy.

**Asli EXE par verified:** naya EXE rebuild karke asal mouse se — playhead ko dono
edges ke paar door tak drag, ruler clicks extremes par, 150× frame-step Right spam
(19500ms end wali QA project). **Timecode ka maximum observed: 00:00:19:15** (= timeline
end, INT_MAX nahi); view content par hi raha, preview frames aate rahe.
Faulthandler log mein sirf startup stamp (koi traceback nahi), error log mein aaj ki
koi nayi entry nahi. Offscreen repro + unit tests: `tests/test_core/test_playhead_bounds.py`,
`tests/test_ui/test_playhead_bounds.py`; ek purana mouse test content wale panel par
update kiya (playhead ab `[0, timeline_end]` mein rehta hai, khaali timeline par 0).
Poora suite: **555 tests OK (skipped=16)**.

**Unverified:** EXE mein lambe continuous playback ka end-cross karna (worker EOF par
rukta hai; frame clamps position ko waise bhi bound karte hain) aur QMediaPlayer
backend ke saath monitor scrubber ko end ke paar drag karna (slider range se by-construction bounded).
