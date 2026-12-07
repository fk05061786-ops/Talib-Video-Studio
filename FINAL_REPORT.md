# Final Report — Master Checklist

Table har item ke baad update hoga. Push nahi; har item ka alag local commit.

| Item | Status | Saboot | Unverified |
|------|--------|--------|------------|
| STEP 0 | DONE | Pehle se committed: `9f64935` (`.gitignore` `*.log` + `main_window.py` restore sync), `git status` clean | — |
| A2-verify | DONE | Asli rebuilt EXE (HEAD `9f64935`, build log `scratch\talib_qa\a2verify_build.log`), real mouse: file restore checked/29%/640x360 `shots\a2v_03_proxy_opened.png`; old project (no proxy key) same session mein defaults unchecked/50%/960x540, koi leak nahi `shots\a2v_04_old_opened.png`; GUI se set checked/29%/640x360 `shots\a2v_06_set_in_gui.png`; Save ke baad on-disk `proxy={enabled:true, scale:0.29, resolution:640x360}`; EXE band + reopen ke baad wahi settings `shots\a2v_09_reopened.png`. Tests: proxy persist 7 OK; full suite is code par 568 OK (skipped=16) | Is item mein kuch nahi. (User ki original media nahi chhedi — scratch copies use hui.) |
| A3 | DONE | Asli EXE (fix ke saath rebuild): Space play `00:00:00:26 -> 00:00:02:28`, pause `00:00:03:05` frozen (2 samples), resume `00:00:05:09` — `shots\a3x_tc_montage.png`. Root cause: stale engine-seek echo playhead peeche khichta tha; fix `MainWindow._on_engine_position` guard + `tests/test_ui/test_engine_position_guard.py`. Full suite 571 OK (skipped=16) | Preview *picture* Space playback mein continuously update nahi hoti (playhead/timecode realtime aage badhte hain, frame last seek par freeze) — ye B2 preview-smoothness ka hissa hai, A3 mein nahi chheda |
| A4 | DONE | Asli EXE preview: chroma ON par corner RGB `(0,127,0)->(0,28,0)`, red centre unchanged; text `A4 OVERLAY` preview mein dikha — `shots\a4v_01_chroma_on.png`, `a4v_02_text.png`. Asli EXE export (7 s, 1920x1080): corner `(0,28,0)`, red intact, centre-band white text pixels 2654 (source 0) — `shots\a4_export_frame.png`. Targeted tests 70 OK; koi code change nahi | Neeche asal background layer ke saath chroma composite (is clip mein neeche kuch hai hi nahi; alpha path `test_preview_command` se covered hai), centred preset ke alawa text styles |
| A5 | DONE | Asli rebuilt EXE (scratch moving clip `a5verify\a5_moving.mp4`, real keyboard): baseline `00:00:05:01` → Space play `05:03` → `05:11`, Program Monitor crop pixel-diff MAD~8/diff_frac 0.0667 aur 7/0.0627 (tasveer timecode ke saath badli); Space pause `05:11` frozen, diff MAD 0/0.0; resume `05:15`, diff 6/0.0549 — `shots\a5x_05..10_*.png`. Fix: Space → Play-button engine path (`toggle_play`), source fallback barkaraar. Tests `test_space_play_routing` 5 OK; full suite 576 OK (skipped=16) | Frame cadence dheemi measured (~2 frame pehle 1.6s sample mein, phir ~8/1.6s) — ye Play button wala hi purana engine path hai, smoothness B2 ka scope hai; source-dock-only fallback playback ki tasveer EXE par is item mein dobara verify nahi ki (unit test se covered) |
| B1 | PENDING | — | Sab kuch |
| B2 | PENDING | — | Sab kuch |
| C1 | PENDING | — | Sab kuch |
| C2 | PENDING | — | Sab kuch |
| C3 | PENDING | — | Sab kuch |
| D | PENDING | — | Sab kuch (sirf plan likhna hai) |
