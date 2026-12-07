# Final Report — Master Checklist

Table har item ke baad update hoga. Push nahi; har item ka alag local commit.

| Item | Status | Saboot | Unverified |
|------|--------|--------|------------|
| STEP 0 | DONE | Pehle se committed: `9f64935` (`.gitignore` `*.log` + `main_window.py` restore sync), `git status` clean | — |
| A2-verify | DONE | Asli rebuilt EXE (HEAD `9f64935`, build log `scratch\talib_qa\a2verify_build.log`), real mouse: file restore checked/29%/640x360 `shots\a2v_03_proxy_opened.png`; old project (no proxy key) same session mein defaults unchecked/50%/960x540, koi leak nahi `shots\a2v_04_old_opened.png`; GUI se set checked/29%/640x360 `shots\a2v_06_set_in_gui.png`; Save ke baad on-disk `proxy={enabled:true, scale:0.29, resolution:640x360}`; EXE band + reopen ke baad wahi settings `shots\a2v_09_reopened.png`. Tests: proxy persist 7 OK; full suite is code par 568 OK (skipped=16) | Is item mein kuch nahi. (User ki original media nahi chhedi — scratch copies use hui.) |
| A3 | DONE | Asli EXE (fix ke saath rebuild): Space play `00:00:00:26 -> 00:00:02:28`, pause `00:00:03:05` frozen (2 samples), resume `00:00:05:09` — `shots\a3x_tc_montage.png`. Root cause: stale engine-seek echo playhead peeche khichta tha; fix `MainWindow._on_engine_position` guard + `tests/test_ui/test_engine_position_guard.py`. Full suite 571 OK (skipped=16) | Preview *picture* Space playback mein continuously update nahi hoti (playhead/timecode realtime aage badhte hain, frame last seek par freeze) — ye B2 preview-smoothness ka hissa hai, A3 mein nahi chheda |
| A4 | PENDING | — | Sab kuch |
| B1 | PENDING | — | Sab kuch |
| B2 | PENDING | — | Sab kuch |
| C1 | PENDING | — | Sab kuch |
| C2 | PENDING | — | Sab kuch |
| C3 | PENDING | — | Sab kuch |
| D | PENDING | — | Sab kuch (sirf plan likhna hai) |
