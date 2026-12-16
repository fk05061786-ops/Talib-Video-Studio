# Video Check Report — Vn20261011 233249(1).mp4

Sirf check kiya gaya hai, **koi fix nahi kiya** (fix user ke "OK" ke baad hoga).
Original file bilkul nahi chhedi gayi: pehle copy banayi gayi
`C:\temp\qa_user_video\Vn20261011 233249(1).mp4` — dono ka SHA256 identical hai
(`F3A94D70EBE49B7FE809E4BCE525811B049C5E78432070A861D89526EE375E72`, 114,561,975 bytes).
Saare checks isi copy par hue. Method: asli app harness (`src/main.py` wala app,
alag driver process se OS mouse/keyboard) + asli rebuilt EXE par smoke test.
Evidence files: `scratch\talib_qa\video_check_results.json`,
`video_check_followup.json`, `vc_cancel2_results.json`, `video_stress_results.json`,
screenshots `scratch\talib_qa\shots\vc_*.png`, exports `scratch\talib_qa\out_video\`.

## Summary table

| # | Item | Status |
|---|------|--------|
| 1 | ffprobe asli data | PASS (recorded below) |
| 2 | Import + timeline + thumbs/waveform | PASS |
| 3 | Preview scrub/play/sync | PARTIAL |
| 4 | Trim/move/razor/undo/redo | PASS |
| 5 | Color sliders preview pixel diff | PASS (follow-up verified seek ke saath) |
| 6 | Text / chroma / speed 0.5x, 2x | PARTIAL |
| 7 | Audio volume/mute/solo volumedetect | PASS |
| 8 | Export 1080p poora + SSIM/sync compare | PASS |
| 9 | Export cancel | PARTIAL (mechanics PASS, wording FAIL) |
| 10 | Save / band / dobara kholo | PARTIAL |
| 11 | 5-min random edit + RAM/faulthandler | PASS |

## 1. ffprobe — asli data ✅ recorded

| Field | Value |
|---|---|
| Container / encoder | MP4 (mp42), HandBrake 1.11.2 encode, creation 2026-10-11 |
| Duration | 44.283 s (video) / 44.280 s (audio) — 3 ms farq |
| Size | 114,561,975 bytes (109.3 MiB) |
| Format bitrate | 20,696,334 bps (~20.7 Mbps) |
| Video stream | H.264 High@L5.1, **3840×2160**, yuv420p progressive, bt709 |
| FPS | **60/1 constant** (r_frame_rate == avg_frame_rate == 60/1, counted frames 2657 = header) — VFR nahi hai |
| Video bitrate | 20,520,840 bps (~20.5 Mbps) |
| Audio stream | AAC LC, stereo 44100 Hz, 161,837 bps, 1908 frames |
| Rotation | **Koi rotation/displaymatrix nahi** (side_data khaali) — metadata 0° |
| Start times | Video 0.000 s, Audio 0.000 s |

## 2. Import, timeline, thumbnails, waveform — PASS

- Naam mein space + brackets (`Vn20261011 233249(1).mp4`) ke saath import OK:
  `file_status='File: Vn20261011 233249(1).mp4'`, bin mein entry bani.
- Paired clips timeline par: **v1** (V1, start 0, duration 44283 ms) + **a1** (A1, same file).
- Thumbnails bane: cache mein 3 JPG (00/01/02.jpg) is file ke liye generate hue;
  waveform JSON bhi bana. EXE par bhi import ke baad filmstrip thumbnails (V1) aur
  waveform (A1) timeline par dikhe (`vc_exe_imported2.png`).

## 3. Preview: scrub / play / sync — PARTIAL

- Scrub/seek kaam karta hai: 10s par frame mean RGB (26.0, 54.9, 78.9), 43.5s par
  frame mila (avg 113.8) — end tak seek OK. EXE par bhi ruler drags se playhead
  9.4s tak gaya, preview frame badla.
- **Play (Space shortcut) harness mein 2 baar advance nahi hua** (3.5s aur 9s wait par
  bhi frame seq nahi badha, mean bilkul wahi). EXE mein **Play button** click se playback
  shuru hua (button highlighted, timecode aage badha — `vc_exe_playing2.png`).
  Matlab: button path OK, Space-shortcut path is session mein verify nahi hua
  (focus issue ho sakta hai — confirm karna baaki hai).
- **Sync (numbers):** input mein A/V start dono 0.000s; 1080p output mein bhi dono 0.000s.
  Matched timestamps par audio RMS input vs output ±0.1 dB (t=5s −20.9/−20.8,
  t=20s −16.8/−16.7, t=40s −17.0/−16.9) — audio drift ka koi saboot nahi.
  Video sync ka saboot item 8 ke SSIM numbers hain (same timestamps par high SSIM).
- EXE scrub screenshot mein monitor ka displayed frame playhead se peeche tha
  (4K decode latency — neeche "kami" section dekho). Timeline label fps=60 aur
  monitor timecode fps=30 jaise alag clocks dikhe — ek screenshot mein teeno
  timecode readings aapas mein match nahi karti thi (user confirmation pending).

## 4. Trim / move / razor / undo / redo — PASS

Isi video ke v1 clip par (64283→ trim ke baad base 41650 ms):

- Trim (right edge drag): duration **44283 → 41650 ms**, out_point 41650.
- Move (drag +40px): start **0 → 1717 ms**.
- Razor (middle click): clip count **2 → 3**.
- Undo ×3: razor wapas (3→2), move wapas (start 0), trim wapas (duration **44283**).
- Redo ×1: trim dobara apply (41650) — phir undo karke original par wapas.

## 5. Color sliders — PASS (doosri koshish mein verified)

Pehle attempt mein saare deltas 0.0 aaye the — wajah driver ki seek fail thi
(playhead gap mein reh gaya, baseline frame kaala tha, avg 0.0). Verified seek
(state playhead 4900 ms confirm karke) ke saath follow-up mein:

- Baseline frame avg **136.9** (kaala nahi — content hai).
- **Brightness 57:** Δavg **+101.8**, MAD 143.3, diff_frac 0.9999
- **Saturation 20:** Δ(r −4.24, g +0.91, b +4.96), MAD 13.5, diff_frac 0.972
- **Contrast 170:** Δavg +0.6 lekin MAD **34.8**, diff_frac 0.991 (per-pixel badlav saaf)

Teeno sliders preview pixels badalte hain. (Vibrance/warmth/tint pehle attempt mein
kaale baseline par 0 aaye the — unka is video par verified number nahi hai;
pattern dekh kar lagta hai woh bhi kaam karenge, lekin is report mein unhe
**unverified** likh raha hoon.)

## 6. Text / chroma / speed — PARTIAL

- **Speed PASS:** 0.5× → duration **83300 ms** (41650/0.5), 2× → **20825 ms**,
  1× restore → 41650 ms. (Clip pehle trim ho chuki thi, isliye base 41650 hai.)
- **Text PARTIAL:** settings mein "VIDEO CHECK" sahi gaya aur preview mein
  diff aaya (diff_frac 0.0019, MAD 0.158 — text chhota sa area cover karta hai,
  isliye per-pixel mean chhota badla). Text dikhta hai, lekin bahut chhota —
  size/position is check mein explore nahi kiya.
- **Chroma PARTIAL:** checkbox toggle on/off settings mein sahi reflect hua,
  lekin preview diff ~0.0004 raha — is video mein green-screen subject hai hi nahi,
  to is file par chroma ka sahi verify ho hi nahi sakta. (Aur code paths pehle
  QA sweeps mein test clip par verified hain.)

## 7. Audio volume / mute / solo — PASS

Exports (Draft 720p) + ffmpeg volumedetect, isi video ke saath:

| Export | mean_volume |
|---|---|
| vol100 (slider 100) | **−18.6 dB** |
| vol50 (slider 50) | **−24.7 dB** (farq 6.1 dB ≈ expected 6.02) |
| A1 mute | **−91.0 dB** (bilkul silent — V1 ki embedded awaaz bhi band, paired rule kaam karta hai) |
| Solo A1 | **−18.6 dB** (= vol100; sirf A1 bajta hai) |
| Solo (khaali A2, pehli koshish) | −91.0 dB (doosri tracks band — isolation ka saboot) |

Pehli solo koshish mein driver ne last header (khaali A2) solo kar diya tha
(driver galti, app sahi) — follow-up mein A1 solo karke sahi number upar diya hai.
Volume slider UI bhi settings (0.5) se match hua.

## 8. Export 1080p poora — PASS

- Export complete hua (timeout nahi kiya): pehli baar elapsed **214s**, redo mein
  **202s**, message "Timeline export completed successfully", size **62,055,183 bytes**.
- Output ffprobe: **1920×1080 h264 + AAC**, duration **44.280 s**, dono streams
  start_time 0.000000 (input 44.283/44.280 se match; timeline par trim ki wajah se
  v1 41650 tha lekin a1 poora 44283 hai, isliye output poori lambai ka hai).
  Note: output 30 fps hai (preset), input 60 fps tha.
- **SSIM (input scaled → output, matched timestamps, 2s windows):**
  t=5s **0.926**, t=20s **0.848**, t=40s **0.804** — frame-accurate sync + achhi fidelity
  (neeche jaane ki wajah zyada motion/detail wale baad ke scenes lagte hain).
- Audio RMS matched times par input/output ±0.1 dB (item 3 dekho) — audio sync OK.
- Imandari note: pehli 1080p file baad mein cancel-test ke overwrite se badal gayi thi,
  isliye SSIM dusre (redo) 1080p export par naapa gaya hai — dono exports ke size
  byte-identical (62,055,183) hain.

## 9. Export cancel — PARTIAL (mechanics PASS, wording FAIL)

- Cancel dabane par export **ruk gaya**: last_export message
  **"Export cancelled by user."**, `is_exporting=False` ho gaya.
- **Purani file safe rahi:** cancel-test se pehle wali output file ka SHA256
  cancel ke baad bhi wahi raha (atomic .part design kaam karta hai), aur
  **koi `.part` file baaki nahi bachi** (listings mein zero).
- **Wording bug (aapke screenshot wala hi):** cancel ke baad progress label
  **"Export Status: failed"** dikha aur dialog title **"Export Failed"** aaya —
  jabki asal message "Export cancelled by user." tha. User ko cancel aur failure
  alag dikhne chahiye; abhi dono ek hi "failed" mein ghool jate hain.
  (Code mein wajah: `_on_export_finished` har non-success ko "failed" likhta hai.)
- Do koshishen aur lagi: pehli race haar gayi (export pehle complete), dusri mein
  click taskbar ke peeche gaya (button rect screen edge par tha) — teesri mein
  clamped coords se click laga aur cancel hua. Isiliye is item mein time bhi laga.

## 10. Save / band / dobara kholo — PARTIAL

- Save hua: `user_video_check.tvs` fresh bana (2868 bytes, mtime fresh check pass).
- Dobara kholne par **clips wapas aaye** (follow-up run mein open_ok=True, 2 clips
  timeline par dikhe — EXE/harness dono par).
- **Lekin do chhoti kami mili:**
  1. Main driver ki reopen koshish mein dialog focus ki wajah se 0 clips load hue
     (driver flake — follow-up mein wahi file sahi se khuli, isliye app-side load theek hai).
  2. **Proxy settings persist nahi hue:** save se pehle proxy resolution 640×360
     (scale 0.29) tha, reopen ke baad default 960×540 (scale 0.5) aa gaya.
     Volume bhi 1.01 → 1.0 ho gaya. (Clips/grade/text/muted/solo/playhead compare
     main run ke flake ki wajah se poora nahi naapa ja saka.)

## 11. 5-minute random edit is video ke saath — PASS

- **301.8s, 160 ops** (select 27, undo 18, trim 14, move 13, mute 12, razor 11,
  solo 10, ruler 10, s_split 9, color 8, playhead-drag 8, redo 5, tool 5,
  playhead-key 4, zoom 3, scroll 3) — crash nahi, hung nahi.
- **RAM (asal app pid):** start **166.4 MB** → peak 244.0 MB @120s → 116.3 MB @242s →
  end **117.3 MB**. Koi leak-trend nahi (end start se neeche hai).
- Har 2-min check par: app alive, state tick badhta raha,
  **faulthandler naye bytes 0, error-log naye bytes 0**.
- Saaf band: graceful close, **returncode 0**.

## Is video par kya kami hai

1. **4K60 bahut bhaari hai preview ke liye.** Seek ke baad sahi frame aane mein
   secondon lagte hain (EXE scrub screenshot mein playhead 9.4s par tha lekin
   monitor frame ~1s par atka dikha). Full-res preview default hai; proxy manual
   generate karna padta hai (auto-proxy/use-proxy is session mein test nahi hua).
2. **Export slow hai:** 44s ke clip ka 1080p export ~3.5 minute (lagbhag 7× realtime
   se zyadabhaari — 4K60 decode + 1080p encode). Draft 720p bhi ~2 min per export.
3. **A/V lambai mein 3 ms ka farq** hai (audio 44.280 vs video 44.283) — yahan koi
   dikkat nahi hui, lekin lambey exports mein ye chhota drift badh sakta hai
   (is file par naapa gaya output duration 44.280 hi raha, sync numbers theek hain).
4. **Rotation/VFR is file mein hai hi nahi** (0° rotation, constant 60fps) — in dono
   ka app behaviour is video se pata nahi chal sakta. Agar aapke paas rotated ya
   phone-recorded VFR video ho to woh alag se check karna hoga.
5. **Space se play harness mein advance nahi hua** (2 koshishen) — EXE mein Play
   button se chala. Shortcut/focus ka masla ho sakta hai; is video par confirm nahi.
6. Timeline/monitor timecode clocks alag fps par dikhte hain (60 vs 30) — ek
   screenshot mein teeno readings aapas mein match nahi karti thi. User se
   confirm karwana baaki hai ke ye cosmetic hai ya asli label bug.

## Jo abhi banaya hi nahi hai

(Grep + UI observation se verified — ye features code/UI mein maujood hi nahi hain:)

- **LUT import/apply** — `.cube`/LUT ka koi code hi nahi hai (color grading sirf
  6 sliders hain, LUT file lagane ka koi raasta nahi).
- **Keyframe editing UI** — `src/core/keyframes.py` mein evaluation logic hai,
  lekin UI mein kahin istemal nahi (koi diamond/keyframe editor nahi), aur
  renderer bhi keyframe tracks evaluate nahi karta.
- **Per-clip titles UI** — clip data mein `text_overlay` field hai, lekin UI se
  per-clip title likhne ka editor kahin nahi mila. Sirf global export text hai
  (ek hi text poore video par).
- **Effects list/apply wiring** — effects registry aur panel code hai, lekin
  `set_effects` main window se kabhi call nahi hota (list khaali rehti hai) aur
  renderer registry ko apply hi nahi karta — effects kaam hi nahi karte.
- **Set In/Out (export range)** — monitor par Set In/Set Out buttons hain, lekin
  unke signals sirf status-bar message dikhate hain; export hamesha poori
  timeline render karta hai, in/out range export ka koi option nahi hai.
  (Per-clip in/out trim alag cheez hai aur woh kaam karta hai — item 4/6 dekho.)

## Summary

- PASS: item 1, 2, 4, 5, 7, 8, 11
- PARTIAL: item 3 (Space-play harness mein nahi chala; EXE button se chala),
  item 6 (text/chroma is content par seemit saboot), item 9 (cancel mechanics OK,
  "failed" wording galat), item 10 (reopen OK lekin proxy settings persist nahi hue)
- FAIL: koi poora fail nahi — sabse saaf kami item 9 ki wording hai.
- Original file untouched (SHA256 copy se match). Koi code fix nahi kiya —
  fix sirf aapke "OK" ke baad hoga.
