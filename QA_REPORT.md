# QA Report — Talib Video Studio

> Sirf padha gaya hai, koi code fix nahi kiya gaya. Fix user ke "OK" ke baad hoga.
> Sources padhe gaye: `C:\Users\asus\MasterWorkspace\scratch\talib_qa\results_phase1.json`,
> `results_reopen.json`, `results_stress.json`, aur sabse naye logs (`run6.log` 06-12-2026 12:51:45,
> `stress_stdout.log` 12:54:55, `reopen_stdout.log`, `harness_stdout.log`, `faulthandler_app.log`).
> Screenshots: `C:\Users\asus\MasterWorkspace\scratch\talib_qa\shots\...`
> Counting: sweep ke 10 items = item 1–9 (phase 1) + item 10 stress (phase 3), jaisa
> `qa_sweep.py:3-5` mein define hai. Item 0 launch precondition hai (neeche note dekho).

## QA sweep — 10 items ki table

| # | Item | Status | Saboot (number / screenshot path) |
|---|------|--------|-----------------------------------|
| 1 | import (spaced naam wali file) | PASS | `file_status='File: my clip [final] v2.mp4'`, clips=2 ids=['v1','a1'], bin=['my clip [final] v2.mp4'] — `shots/01_import_A_spaced_name.png` |
| 2 | trim / move / razor / S-split / undo-redo | PASS | trim 12000→9433 ms (undo 12000, redo 9433); move start 0→2000 (undo 0); razor 2→3 clips (undo 2); S split 2→3 playhead=6000 (undo 2) — `shots/02b_after_trim_end.png`, `shots/02d_after_razor.png`, `shots/02e_after_S_split.png` |
| 3 | color sliders (brightness/contrast/saturation/vibrance/warmth/tint) | PASS | baseline avg=126.94; brightness=57 delta_avg=+64.13 (MAD 70.699); contrast=170 MAD 13.27; saturation=20 MAD 87.245; vibrance=80 MAD 2.083; warmth=80 MAD 1.627; tint=80 MAD 1.593; passed sab True, playhead=3000 — `shots/03_color_baseline.png`, `shots/03_color_brightness.png` … `shots/03_color_tint.png` |
| 4 | properties (speed, in/out) / text / chroma | PASS | speed 1.5 → duration 8000; in/out 1000–9000 → duration 8000, restore 12000; text 'QA TEXT 123' preview_diff_frac=0.002; chroma preview_diff_frac=0.0, fallback export `out/chroma_on.mp4` ok elasped_s=11.7 — `shots/04a_properties.png`, `shots/04b_text_preview.png`, `shots/04c_chroma_preview.png` |
| 5 | audio volume / mute / solo | PARTIAL | volume50: slider=50 settings_volume=0.5; export dB vol100=-2.6, vol50=-91.0 (diff 88.4); mute=[2] par muted_export mean=-6.0 dB, audio_stream=True; solo_present=False, headers sirf M/L/V (V2,V1,A1,A2) — files `out/vol100.mp4`, `out/vol50.mp4`, `out/muted.mp4`; shots `shots/05b_track_headers_no_solo_check.png`, `shots/05c_after_mute_click.png` |
| 6 | xfade / transition UI | PASS | A move start=8033; B import ok (v2, duration 8000); transitions=[{kind: crossfade, duration_ms: 500, from v2 to v1, track 1}] — `shots/06a_A_moved_right.png`, `shots/06b_after_B_import.png`, `shots/06c_after_xfade_click.png` |
| 7 | proxy generate + use | PASS | proxy exists=True elapsed=2.5s size=2881697 bytes, 960x540, duration 8.0 (`proxies/clip-b_proxy.mp4`); use: toolbar_checked=True, panel_checked=True, scale=0.5, resolution 960x540, status 'Proxy media enabled' — `shots/07a_after_generate_proxy.png`, `shots/07b_use_proxy_enabled.png` |
| 8 | export 1080p | PASS | `out/final_1080p.mp4` ok elapsed_s=38.0, message 'Elapsed 0:34', streams h264 1920x1080 + aac, duration=19.500000, size=30712966; frame_2s 1920x1080 — `shots/08_final_export_done.png`, `out/frame_final_2s.png` |
| 9 | save / close / reopen | PASS | file `qa_project.tvs` exists=True size=4005; reopen subprocess returncode=0; clips=3 match=True, transitions_match=True, grade_match=True, volume 0.0->0.0, text 'QA TEXT 123' match, proxy_match=True, chroma_match=True, playhead 0->0 (results_reopen.json bhi PASS) — `shots/09a_save_dialog.png`, `shots/09b_after_save.png`, `shots/09e_after_reopen.png` |
| 10 | stress test (10 min, random ops) | NOT RUN | Sabse naye run mein complete nahi hua: `run6.log` sirf "[main] running stress subprocess (10 min)" tak gaya, koi [RESULT] 10 nahi; `stress_stdout.log` (12:54:55) t=189s ops=213 clips=4 par ruk gaya, aakhri shots `shots/10_stress_0068s.png`, `shots/10_stress_0129s.png`, `shots/10_stress_0189s.png` — is sweep ke liye item NOT RUN hai |

Precondition note: item 0_launch PASS tha — `visible=True title='Talib Video Studio'`,
`shots/00_launch.png`. Upar wali table item 1–10 ki hai, isliye 0 usmein count nahi kiya.

### Item 10 stress par khaas note (purana run vs naya run)

- `results_stress.json` (mtime 06-12-2026 12:28:21) ek PURANA completed run dikhata hai:
  status PASS, duration=601s, ops=710 (s_split 68, undo 81, trim 92, select 119, ruler 63,
  razor 75, move 96, playhead_key 46, zoom_btn 17, redo 34, tool_toggle 19), final_clips=10,
  alive_end=True, crash_lines=[].
- Lekin usi purane run mein close saaf nahi hua: `close.exited_gracefully=false, returncode=1`,
  aur error_log_tail mein `TypeError: int() argument ... not 'KeyboardModifier'` at
  `src/ui/main_window.py:959/973` (`int(event.modifiers()) | event.key()`).
- Isliye table mein stress ko PASS **nahi** likha — sabse naye sweep (`run6.log` 12:51 →
  `stress_stdout.log` 12:54) mein stress 189s par interrupt ho gaya aur complete result
  nahi bana. Upar NOT RUN is naye incomplete run ke liye sahi status hai; purana PASS
  sirf us caveat ke saath yaad rahe ki uska close bhi fail tha.

## FAIL / PARTIAL sub-checks ke root-cause andaze (fix nahi, sirf andaza)

Top-level koi item pure FAIL nahi hai — item 5 PARTIAL hai, aur item 3/4 ke andar
kuch sub-checks kamzor hain. Unke andaze:

1. **Item 5 — muted export FAIL (mute_export=false).**
   Andaza: audio track A1 (track 2) mute karne par bhi video clip v1 ka embedded audio
   export mix mein gaya, isliye muted.mp4 ka mean -6.0 dB raha (silent nahi). Export
   message khud keh raha hai "Skipped clip 'a1': track 2 is muted" — yaani mute
   audio-track clip par laga, lekin video-clip ke embedded audio ko rokne wala gate
   nahi tha, to wahi audio sunai diya. (Baseline check: paired import mein a1 + v1
   dono ek hi file se aate hain, isliye double-audio / mute-bypass dono isi wajah se
   possible hain.)
2. **Item 5 — solo FAIL (solo_present=false, solo_ok=false).**
   Andaza: feature missing hai, bug nahi — chaaron track headers (V2/V1/A1/A2) par
   sirf M (mute), L (lock), V (visibility) buttons mile, S (solo) button hi nahi hai.
3. **Item 5 — volume 50% par -91.0 dB (vol100=-2.6 dB).**
   Andaza: 50% volume ka matlab roughly -6 dB hona chahiye, -91 dB matlab export
   lagbhag bilkul silent hai. Ya to slider→gain mapping 50 par effectively 0 de raha
   hai (double application / galat scale), ya vol50 export ke time volume settings
   0.5 ke bajaye 0 lag gaya. UI side slider=50/settings=0.5 sahi dikha, isliye
   shaq export path ki gain mapping par hai — confirm karna padega.
4. **Item 4 — chroma preview FAIL-ish (preview_diff_frac=0.0, settings ended enabled=False, run6 mein "[wait timeout] chroma enabled (15s)").**
   Andaza: QA driver chroma-enable toggle ko preview mein on hi nahi kar paya
   (15s wait timeout), isliye preview frame mein koi change nahi aaya. PASS ka
   verdict fallback export (`out/chroma_on.mp4`, frame mean badla) par mila hai,
   preview path par nahi. Ye driver-interaction issue bhi ho sakta hai aur asli
   preview-enabling bug bhi — bina dobara chalaye confirm nahi hoga.
5. **Item 3 — warmth/tint/vibrance ke mean-deltas lagbhag zero; warmth aur tint ke means bilkul identical (r=126.254359…, teeno channels same).**
   Andaza (do hisson): (a) test clip baseline itself neutral grey hai
   (r≈g≈b≈127), to saturation/vibrance/warmth/tint ka mean par asar dikhna hi
   mushkil hai — driver ne pix MAD/diff_frac se PASS diya hai, mean se nahi.
   (b) warmth aur tint ke frame means ka hustle-bhar identical hona suspicious hai —
   ya dono sliders ek hi shift par map ho rahe hain, ya preview mein dono ke liye
   ek hi cached frame reuse ho raha hai. Ye confirm karne ke liye rang-birangi
   (non-grey) test clip par dobara check chahiye.
6. **Item 8 — export PASS hai par audio -91.0 dB (bilkul silent).**
   Andaza: item 5 ke baad volume settings 0.0 reh gayi thi (`settings_before.volume=0.0`
   results mein dikhta hai), to final 1080p export silent hi aaya. Video/resolution
   PASS hai, audio level is run se verify nahi hua — item 5 wali volume problem ka
   hi downstream asar lagta hai.
7. **Item 10 (purana run) — close returncode=1, eventFilter TypeError.**
   Andaza: `src/ui/main_window.py:973` par `int(event.modifiers())` — PySide6 mein
   `event.modifiers()` ek KeyboardModifier flag/enum deta hai, int() seedha us par
   fail hota hai (`.value` / `int(... .value)` chahiye hota hai). Ye stress ke
   keyboard ops ke dauran exception phenk sakta hai aur graceful close rok sakta hai.
   (Ye andaza traceback se seedha hai, lekin fix abhi nahi kiya gaya.)

## Git sthiti (kya mila, kya maine badla)

- HEAD wahi hai jo bataya gaya tha: `199dcf1 Fix Windows shortcuts firing while typing in text fields`.
- **Lekin working tree clean nahi mili** — mere padhne se pehle hi ye 4 files modified thin:
  `src/core/preview_audio.py`, `src/core/sequence_renderer.py`,
  `tests/test_core/test_preview_audio.py`, `tests/test_core/test_sequence_renderer.py`
  (diff ka theme wahi audio-mute / `include_video_audio` wala hai jo upar item 5 ke
  root-cause andaze se mel khata hai; mtimes 06-12-2026 13:10–13:11).
- Maine is session mein koi code change nahi kiya. Is report ke alawa koi nayi file
  nahi banayi. Upar wale uncommitted audio changes ka verification (item 5 dobara
  chalana) abhi **NOT RUN** hai — unhe fix proven mat samjhna.

## Summary

- PASS: item 1, 2, 3, 4, 6, 7, 8, 9 (8 items) — item 3 aur 4 mein upar diye gaye caveats ke saath.
- PARTIAL: item 5 (audio) — mute export aur solo fail, volume-50 mapping suspicious.
- NOT RUN: item 10 (stress) — naye run mein 189s par interrupt; purana completed run
  hai lekin uska close returncode=1 tha.

Ruka hua hoon — fix tabhi hoga jab user "OK" kahe.

---

## Fix log (user ke "OK" ke baad)

Upar wali table pre-fix QA snapshot hai. Neeche har fix ka record hai.

### PEHLE — shuruaat wala `git status --short` aur 4 modified files ka diff

Pehle jab check kiya gaya tha, working tree mein ye 4 files modified thin
(HEAD tab `199dcf1` tha):

```
 M src/core/preview_audio.py
 M src/core/sequence_renderer.py
 M tests/test_core/test_preview_audio.py
 M tests/test_core/test_sequence_renderer.py
?? QA_REPORT.md
```

Diff kis kaam ka tha: **Item 2 (mute) ka aadha-kaam** — paired import
(v1+a1 ek hi file se) par video clip ka embedded audio export/preview
dono mein band karna, taaki audio double na ho aur A1 mute karne par
V1 ka audio bhi band ho. `preview_audio.py` mein raw (pre-mute-filter)
audio-track presence dekh kar video-audio suppress, `sequence_renderer.py`
mein wahi logic `include_video_audio` parameter ke saath, aur dono ke
tests (paired double nahi, muted paired silent, video-only fallback bana
rehta hai). Maine unke tests chalaye the: 35 tests OK — kaam code+test
dono mein poora lag raha tha, sirf commit pending tha.

**Zaroori note:** mere is session ke investigation ke dauran ye 4 files
ek **bahari (external) process se commit ho gayi** — `a809172 Fix
paired-import audio doubling and ineffective audio-track mute`
(06-12-2026 13:16:59, author OpenCode). Maine is session mein koi
`git add`/`git commit` un files par nahi chalaya; commit se pehle aur
baad dono ke diff-stats bilkul same the (4 files, 111 insertions).
Is commit ka asal-video verification (ffmpeg volumedetect par muted
export silent) Item 2 ke turn mein hoga.

### Item 1 — Audio volume: 50% par -91 dB (DONE, is commit mein committed)

**Gain mapping (trace karke mila):** Export panel volume slider
percent 0–200 hai (default 100). `current_settings()` use
`slider/100` karke linear factor 0.0–2.0 banata hai (dB nahi, 0–1 bhi
nahi). Export par ye `export_kwargs(settings)["volume"]` bankar
`SequenceRenderer` ke `defaults` mein jaata hai; `normalize_clips`
clip ka `volume` (na ho to defaults wala) leta hai, aur
`_clip_audio_filters` use ek baar `volume=<linear>` filter se lagata
hai. `merge_export_settings` (toolbar dialog wala merge) volume ko
preserve karta hai — panel-cycle test mein slider 50 → settings 0.5
merge/set_export_settings ke baad bhi 0.5 hi raha.

**Asli root cause (do hisse):**

1. **QA wala -91.0 dB app ka gain bug nahi tha.** Controlled renders se
   saabit hai: defaults volume 0.5 → output exactly -6.0 dB neeche,
   defaults 0.0 → exactly -91.0 dB (QA wala number). Yaani QA ke
   vol50 export ke time slider asal mein 0 par tha. Saboot QA ke apne
   `run6.log` mein hai: teeno baad wale `volume_set` calls par
   "[wait timeout] slider==100/50±1 (20s)" aaya (mouse-drag target par
   kabhi pahuncha hi nahi), driver ne baad wale `volume_set(50)` ka
   return value check bhi nahi kiya, aur item 8 ke `settings_before`
   mein volume exactly 0.0 mila. App-side slider/settings/merge/
   renderer chain bilkul sahi hai.
2. **Ek asal app defect mila:** mono audio sources par 100% export
   input se -3.0 dB kam aata tha. Renderer output hamesha stereo
   (`-ac 2`) karta hai, aur ffmpeg ka auto-inserted swr upmix mono ko
   1/sqrt(2) per channel normalize kar deta hai (-3 dB). QA ka test
   media mono hai, isliye "100% = input" criterion mono par fail hota.

**Minimal fix** (`src/core/sequence_renderer.py`, sirf `build_sequence_command`
ka audio chain): amix ke baad `pan=stereo|c0=c0|c1=c0` joda. pan mono ko
unity par duplicate karta hai aur stereo par identity hai, isliye swr
upmix wala -3 dB nahi lagta. Note: >2-channel inputs par pan FL/FR hi
lega (output waise bhi forced stereo hai; pehle swr center ko mix
karta tha) — ye known trade-off hai, mono/stereo (aam case) par level
exact preserve hota hai.

**Verify (asal Windows + ffmpeg volumedetect, tone clip):**

| Setting | Pehle | Fix ke baad |
|---|---|---|
| 100% (volume=1.0) | -24.1 dB (input -21.1) | **-21.1 dB = input bilkul** |
| 50% (volume=0.5) | -30.1 dB | **-27.1 dB (exactly -6.0 dB)** |
| 0% (volume=0.0) | -91.0 dB | -91.0 dB (QA wala signature, gain-0 confirm) |

Paired (v1+a1) render par bhi 50% = -27.1 dB hi aaya (double nahi hua;
ye manual check a809172 wale Item-2 code ke saath hai).

**Tests:** nayi file `tests/test_core/test_volume_gain.py` (2 tests:
100% == input ±0.6 dB aur 50% == -6.02 ±0.75 dB ffmpeg volumedetect se;
clip-level volume defaults ko override karta hai). **Poora suite:
530 tests OK (16 skipped)** is fix ke saath chalaya gaya.

**Imaandari wali seema:** poori `MainWindow` ko offscreen chala kar
slider→export ka ek integration check likha tha, lekin offscreen
worker thread wahaan hang ho gaya (log mein sirf `thread_running=True`
tak gaya, koi result nahi) — isliye wo specific check complete nahi
hua. Uski jagah asal `ExportPanel` widget par offscreen cycle test
(slider 50 → settings 0.5 → merge ke baad bhi 0.5) aur asal
`SequenceRenderer` + ffmpeg volumedetect se upar wale numbers verify
kiye gaye hain. Item 5 (audio) overall abhi bhi PARTIAL hai — mute
(Item 2) aur solo (Item 3) baaki hain.
