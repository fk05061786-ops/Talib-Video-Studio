# PROJECT_PANEL_PLAN — Premiere jaisa Project Panel (Media Bin upgrade)

Status: **PLAN ONLY.** Is session mein koi code change nahi. Har step user ke OK ke
baad shuru hoga, ek step kaam + verify + alag commit, phir rukna (repo rule:
one item at a time, report, wait OK, no push).

Base: HEAD `04bf594` — "docs: REAL_TEST_REPORT Bugs 1-5 FIXED + final export
measured numbers". Docs pehle padhe gaye: `WINDOWS_PROGRESS.md`,
`FINAL_REPORT.md`, `REAL_TEST_REPORT.md`.

Premise (Premiere Pro strip): neeche-left wala **Project panel** — jahan saari
imported media bins (folders) mein rehti hai, list/icon views, search/sort,
multi-select, right-click actions, aur missing media red mein dikhta hai.
Yahan abhi wahi dock hai ("Project / Media Bin"), lekin andar ek seedhi list hai.

---

## 1. Abhi ka code kaisa hai (verified, HEAD 04bf594)

### 1.1 `src/ui/panels/media_bin.py` — 306 lines (poori padhi)

| Class | Lines | Kaam |
|---|---|---|
| `_ClipListWidget(QListWidget)` | 43–87 | `mimeData()` override: selected items ke `UserRole` clip-id resolve karke **saari paths ki QUrls** + `application/x-talib-clip` (sirf pehli path) emit karta hai. Bug 3 fix yahi tha — plain `QListWidget` drag timeline tak pahunch hi nahi raha tha. |
| `_ThumbnailSignals(QObject)` | 90–93 | `ready(str, object)` signal. |
| `_ThumbnailWorker(QRunnable)` | 96–118 | `MediaAssetCache.thumbnails(path, count=1, 320x180)` worker thread par; sirf file paths emit, `QPixmap` GUI thread par banta hai. |
| `MediaBinPanel(BasePanel)` | 121–306 | Panel. Signals: `clip_selected(dict)`, `clip_dropped(dict,int)` (dusra ab kahin emit nahi hota). State: `_clips`, `_selected_clip`, thumbnail LRU cache (cap 64, key=`str(path)`), `_thumb_pending`, `QThreadPool` max 2. |

Panel ki haqiqat:

- `setup_ui` (145): header "Media Bin", **`SingleSelection`** list (161),
  `itemClicked -> _on_clip_clicked`, neeche Details frame (name, duration,
  resolution, format, size MB + 160x90 thumbnail).
- `set_clips(clips)` (199): list clear karke har clip par ek item —
  text sirf `"{name} ({format})"`, `UserRole = clip.id`. **Har call par poori
  rebuild**: selection/scroll preserve nahi hoti (import/restore har baar
  poora panel reset karta hai).
- `get_selected_clip()` (218): sirf `currentItem` — multi-select API nahi.
- `_on_clip_clicked` (226): `clip_selected.emit(clip.to_dict())` →
  MainWindow source monitor mein load karta hai (`_on_media_selected`,
  main_window.py:918).
- Thumbnail: selection par ek-ek karke; file missing ho to cache mein `None`
  store — **koi offline nishan nahi** (278–280).
- Koi bins, search, sort, icon view, context menu, multi-select **nahi hai**.
  `connect_signals()` khaali `pass` hai (193).

### 1.2 `src/app/project.py` — 180 lines

- `MediaClip` dataclass (17–42): `id, name, path: Path, duration (sec),
  resolution "WxH", fps, format, size, imported_at` + `to_dict/from_dict`
  (`from_dict` strict `cls(**data)` hai — naya field default ke saath end mein
  aayega to purani dicts chalengi).
- `Project` (83+): `media_clips` list, `add_clip/remove_clip/get_clip`
  (linear). `remove_clip` pehle se hai — "Remove from project" ke liye reuse.
- **Nahi hai:** `bin_id`, alag **display name** (rename = file name overwrite
  ho jayega abhi), `Bin` dataclass, `Project.bins`.
- `Project.save_project/load_project` (JSON) purana legacy path lagta hai;
  asal `.tvs` save/load `core/project_file.py` se hota hai (MainWindow wahi
  use karta hai). Plan legacy ko **nahi chhedega**.

### 1.3 `src/core/project_file.py` — 310 lines, `PROJECT_VERSION = 1`

- `ProjectDocument` (35): `name, timeline, playhead_ms, export_settings,
  text_style, view, created/modified`. `to_dict()` sirf
  version/name/timestamps/playhead/timeline/export/text_style/view likhta hai.
- **CRITICAL GAP:** `.tvs` mein **media-bin clips, bins, clip order save hi
  nahi hote** — sirf timeline clips hote hain.
- `deserialize_project` (135): version `< 1` ya `> 1` reject; root par unknown
  keys tolerant (module docstring: "tolerant of unknown fields so future
  versions can add data without breaking older builds"). Matlab naya top-level
  key **version = 1 hi rakh kar** add ho sakta hai: purani build ignore karegi,
  nayi build purani file mein key na mile to legacy fallback chalegi.
- `load_project` missing-media warning sirf timeline clips ke liye deta hai.

### 1.4 `src/ui/main_window.py` — 1863 lines (relevant hisse verified)

- Dock: `MediaBinPanel` "Project / Media Bin" dock mein (282–284), startup par
  raised. `clip_selected -> _on_media_selected` (918: source monitor load).
- `_build_document` (1420): `ProjectDocument(...)` — **bin/media state bilkul
  save nahi** hota. Yahi requirement 7 ka gap hai.
- `_restore_document` (1535): timeline pehle restore, phir bin clips **sirf
  timeline clips se reconstruct**, dedupe by path, **missing files silently
  skip** (1563–1568). Nuksan: bin-only clips, offline clips, asal
  `MediaClip.id` (timeline ka `v{seq}` id lag jata hai), source duration
  (timeline segment duration lag jata hai), `imported_at` — sab kho jata hai.
- `handle_import` (1642): `show_import_dialog` → **single file**. Player +
  source monitor load, `get_media_info`, fps set, V(track1)+A(track2)
  `track_end_ms` par append, `MediaClip(id=f"m{seq}")` +
  `media_bin_panel.set_clips(...)`. Multi-file/folder import bilkul nahi.
- `generate_proxy(source=None)` (990): no-source = **saari** bin clips batch
  (`ProxyManager.ensure_all`), explicit = sirf wohi ek. Selected-clips wala
  mode (list lena) nahi hai — chhota extension chahiye.
- `mark_dirty()` (550) pehle se hai — har bin operation ke baad isi ko call
  karna hai.

### 1.5 Timeline drop already multi-path ready hai (good news)

`timeline.py` `dropEvent` (453–497): pehle `mime.urls()` leta hai, phir
**har path ko loop** karke usi track par sequentially (`position_ms +=
duration`, 496) `add_clip_to_timeline` karta hai. Overlap/locked track par
woh `None` lautata hai aur position aage nahi badhta (495) — safe.
Caveat: drop par V+A pair **nahi** banta, sirf drop-track wala clip banta hai
(girane wali track jaisi). Yeh behavior plan v1 mein **nahi badlega**.

### 1.6 Baaki reuse-ready cheezein

- `src/core/media.py` (154 lines, Qt-free): `get_media_info(path)` →
  `{duration, resolution, fps, format, size}` (kisi bhi failure par defaults
  1920x1080/30). Properties dialog + folder import isi par chalega. Per file
  ek ffprobe subprocess hai — folder import mein UI-freeze risk (Step 6 dekho).
- `src/core/media_cache.py` (203 lines): `MediaAssetCache.thumbnails(...)`
  disk-cached, prune-bounded (256 dirs/512 files). Icon view isi par banega.
- `src/core/proxy.py` (194 lines, Qt-free): `ProxyManager.ensure/ensure_all`
  batch pehle se hai; `proxy_path_for` = source ke folder mein
  `{stem}_proxy.mp4`. Generation **synchronous** hai (UI block limitation,
  Bug 4 se known) — selected batch bhi wahi path lega, naya worker is plan
  mein nahi.
- `src/ui/dialogs.py`: `ImportMediaDialog` (46) custom single-path dialog hai
  (`getOpenFileName` 116, `SUPPORTED_EXTENSIONS` 33 =
  mp4/mov/mkv/avi/webm), `show_import_dialog` (440) single `Path | None`.
  Multi/folder ke liye naye helper chahiye; custom dialog ko chhedna zaruri nahi
  (usi file mein naye functions add honge, Properties dialog bhi wahi).
- Timeline undo (`snapshot/apply_state`, `_commit`) sirf timeline state cover
  karta hai — bin operations undo mein **nahi** aati. Is liye Remove par
  confirmation dialog hi guard hai (Step 4).
- Koi existing clip-Properties dialog nahi (PropertiesPanel = timeline clip
  ke liye hai). Clip properties ke liye naya chhota `QDialog` banna hai.

### 1.7 Test baseline (docs ke hisaab se)

Bug 4 ke baad: **pytest 668 passed / 16 skipped**, unittest `Ran 684 OK`.
Bug 5 ne `tests/test_ui/test_restore_encoder_lut.py` add kiya (count docs mein
update nahi). Step 1 se pehle baseline dobara run karke record hoga (plan
approve hone par sabse pehla kaam). Media-bin tests aaj:
`test_media_bin_drag.py`, `test_media_bin_thumbnail.py`; persistence:
`test_project_file.py`, `test_c1_reopen_persistence.py`, `test_proxy_batch.py`.

---

## 2. Design decisions (recommended defaults — plan OK = in par OK)

- **D1 — Views:** Wahi `QListWidget` (`_ClipListWidget`) rakha jayega,
  `setViewMode(ListMode/IconMode)` switch hoga. List mode mein columns
  (QTableWidget) **nahi** banenge — item text ek line mein saare fields
  lega: `name • duration • fps • resolution • size`. Wajah: Bug 3 ka sabit
  shuda drag-mime sirf isi widget par chalta hai; table par dobara drag
  todne ka risk bada hai. Asli column-table baad mein alag item ban sakta hai.
- **D2 — Bins flat (v1):** Bin = flat list (`All Clips`, `Unsorted`, phir user
  bins). Nested bins (bin ke andar bin) v1 mein nahi — data model mein
  `parent_id` ka khana baad mein bin ko bina migration ke nested kar dega,
  lekin abhi model flat hai. Clip par `bin_id` (None = Unsorted).
- **D3 — Rename = display name only:** Clip rename sirf `display_name` badlega,
  **disk par file kabhi rename nahi hogi**. Bin rename sirf `Bin.name`.
  Timeline par baad mein drop hue clip ka naam file name hi rahega (usey
  timeline ka apna naam hai) — Project panel sirf bin label badlega.
- **D4 — Remove from project jab timeline use kar raha ho:** Confirmation
  dialog bole ga "yeh N clips timeline par bhi hain". Options:
  *Cancel* / *Sirf bin se hatao (timeline clips rehte hain, woh apne path se
  chalte rahenge)* / *Sab jagah se hatao (bin + timeline se bhi)*.
  Default focus Cancel par. Yeh Step 4 ka gate hai — user chahe to badal sakte hain.
- **D5 — Bulk import timeline par nahi:** Single-file import ka aaj ka
  behavior (V+A append) **waise hi rahega**. Multi-file / folder import =
  **bin-only** (currently selected bin mein), timeline par kuch append nahi —
  warna 100 clips timeline bhar denge. Duplicate path (pehle se bin mein) skip
  + report count. Ek file ka current-player side-effect (source monitor,
  export input) sirf single import par rahega.
- **D6 — Persistence bina version bump:** `PROJECT_VERSION` **1 hi rahega**.
  Naya top-level key `media_bin` add hoga (unknown-key tolerant reader).
  Purani `.tvs` khulne par legacy reconstruction (aaj wala code) fallback
  chalega. Nayi file purani build mein khulegi to bin data ignore hoga,
  timeline/export bilkul safe.

### Data model

```python
# src/app/project.py (Qt-free, MediaClip ke saath)
@dataclass
class Bin:
    id: str            # "b1", "b2", ... (ya uuid4 hex)
    name: str

@dataclass
class MediaClip:       # maujuda fields + 2 naye (end mein, defaults ke saath)
    ...
    display_name: str = ""        # "" = file name use karo (path.name)
    bin_id: Optional[str] = None  # None = Unsorted

    @property
    def label(self) -> str:       # panel har jagah yeh use karega
        return self.display_name or self.name
```

`Project` mein `bins: List[Bin]` + `add_bin/rename_bin/remove_bin` helpers
(remove_bin clips ko `bin_id=None` kar dega — clips kabhi delete nahi hote).

`.tvs` mein naya section (dua: order = clips array ka order hi save order hai,
alag order list ki zarurat nahi):

```json
"media_bin": {
  "version": 1,
  "bins":  [{"id": "b1", "name": "Wedding"}],
  "clips": [{"id": "m3", "name": "a.mp4", "display_name": "Drone shot",
             "bin_id": "b1", "path": "C:/.../a.mp4", "duration": 12.5,
             "resolution": "1920x1080", "fps": 30.0, "format": "mp4",
             "size": 12345, "imported_at": "2026-..."}]
}
```

- `ProjectDocument.media_bin: Dict = {}` naya field; `to_dict` mein
  `"media_bin": _jsonable(self.media_bin)`; `deserialize_project` missing key
  → `{}` (purani file), present → halki validation (list/dict shapes;
  tolerant policy ke hisaab se kharaab entry skip + warning, file reject nahi).
- Restore (Step 1): `media_bin.clips` present ho to unhi se `MediaClip` list
  banao — **missing-path clips bhi rakho** (offline entries, id/duration/
  imported_at sab asal). Na ho to aaj wala timeline-reconstruction code
  bilkul waise hi fallback (utar kar helper mein, behavior same).
- View state (`view.media_bin = {mode, sort, icon_size, selected_bin_id}`)
  bhi isi Step 2 mein `document.view` ke andar save hoga — naye top-level key
  ki zarurat nahi, view dict pehle se tolerant hai.

### Panel signals (naya contract, purana `clip_selected` waise hi)

Panel user intent emit karega, mutation MainWindow karega (aaj ka pattern):

```python
bin_created(str)              # naam   -> MainWindow Project bana kar set_bins()
rename_bin_requested(str, str)     # (id, naya naam)
delete_bin_requested(str)     # id
move_clips_requested(list[str], object)  # clip ids, bin_id|None
remove_clips_requested(list[str])
rename_clip_requested(str, str)          # clip id, display name
reveal_clip_requested(str)    # path
proxy_clips_requested(list[str])         # paths
```

Panel ke andar sirf view-state rahegi: current bin filter, search text, sort
mode, list/icon mode, icon size. `set_clips()/set_bins()` ke baad
`_rebuild_view()` selection ids + scroll preserve karke filter+sort apply
karega (master order `_clips` list ka order — sort kabhi master ko nahi
chhedega, sirf view ko).

---

## 3. Kaun si files badlengi

| File | Kya badlega | Kab |
|---|---|---|
| `src/app/project.py` (180) | `MediaClip.display_name/bin_id/label`, `Bin`, `Project.bins` + helpers | Step 1, 3 |
| `src/core/project_file.py` (310) | `ProjectDocument.media_bin`, `to_dict`, tolerant `deserialize` parse | Step 1 |
| `src/ui/main_window.py` (1863) | `_build_document/_restore_document` media_bin; bin signals wiring; `generate_proxy` list-mode; bulk remove/reveal handlers; multi/folder import entry | Step 1, 3, 4, 6 |
| `src/ui/panels/media_bin.py` (306 → ~750 est.) | Toolbar (search/sort/view/slider), bins strip, ExtendedSelection, `_rebuild_view`, context menu, offline badges, naye signals | Step 2–5 |
| `src/ui/dialogs.py` (~450) | Multi-file/folder helpers (`show_import_files_dialog`, `show_import_folder_dialog`), `ClipPropertiesDialog` | Step 5, 6 |
| `src/ui/theme.qss` | Sirf agar chhota — offline item red text, toolbar spacing (palette vars pehle se maujud) | Step 5 |
| Tests (naye) | `tests/test_core/test_project_media_bin.py` (persistence), `tests/test_ui/test_media_bin_project_panel.py` (bins/view/filter/multi/context/offline) | Har step |
| Docs | `WINDOWS_PROGRESS.md` + `FINAL_REPORT.md` (Step 6 par row add) | Step 6 |

**Nahi badlega:** `timeline.py` (drop already multi-path hai — §1.5),
`media_cache.py`, `proxy.py` ka core (sirf caller list dega), legacy
`Project.save_project` in `app/project.py`.

---

## 4. Steps (har step ke baad: app chalna chahiye, tests pass, EXE verify, alag commit, phir OK ka wait)

### Step 1 — Data model + `.tvs` persistence (UI bilkul same, dikhne mein koi farq nahi)

- `project.py`: `display_name`, `bin_id`, `label`, `Bin`, `Project.bins` + helpers.
- `project_file.py`: `media_bin` field round-trip (version 1 hi).
- `main_window.py`: `_build_document` media_bin likhe (`_project.media_clips`
  order + bins); `_restore_document` pehle persisted clips/bins bhare
  (missing-path rakho), warna legacy timeline-reconstruction fallback.
- Tests: round-trip (bins, clip order, bin_id, display_name, missing clip
  zinda bache), purani-format fixture (media_bin key hi nahi) load ho kar
  legacy bin banaye, nayi file mein extra key purane reader ko na tode
  (deserialize tolerant assert).
- **EXE verify:** EXE rebuild → scratch copy mein purani `.tvs` kholo (timeline
  same numbers: clip count, duration `ffprobe` se), Save As nayi file, band
  karke dobara kholo → bin mein clips ki ginti same (screenshot + status).
  App UI pehle jaisa hi dikhna chahiye — yeh step invisible hai, isiliye
  numbers/ginti hi saboot hai.

### Step 2 — Panel shell: toolbar, search, sort, do views, multi-select

- `media_bin.py`: header ke neeche toolbar — **Search** `QLineEdit`
  (naam/label substring, case-insensitive), **Sort** combo (Name A–Z,
  Duration ↑, Duration ↓, Size, FPS, Date Imported), **List/Icon toggle**
  buttons, **icon-size slider** (sirf icon mode mein enabled, 48–192px).
- Bins strip (abhi read-only): `All Clips` + `Unsorted` do rows — CRUD Step 3.
- List: `ExtendedSelection` (Ctrl/Shift click). `get_selected_clips()` naya
  API (`get_selected_clip()` purana compat rahega). `clip_selected` (source
  monitor) sirf single-click par waise hi; multi-selection par Details mein
  "N clips selected" dikhe.
- List-mode item text: `label • 12.50s • 30fps • 1920x1080 • 4.2 MB`.
- Icon mode: thumbnail `QIcon` item par (worker reuse; sirf filtered clips ke
  liye queue, `_thumb_pending` dedupe pehle se hai). Slider → `setIconSize`.
- `_rebuild_view()`: bin filter + search + sort sirf view par; selection ids
  aur scroll rebuild ke baad restore. View state `view.media_bin` mein save.
- Tests: filter/sort logic (offscreen), selection preserve on `set_clips`,
  mode switch text/icon, multi-select count API.
- **EXE verify:** rebuild → 5–6 scratch clips import → search text se filter
  (screenshot), sort badlo (order badla, screenshots), icon slider ghumao
  (thumbnails bade/chhote), Ctrl+Shift se 3 select (status "3 selected"),
  phir ek clip click → source monitor load purana waise hi. Clean X exit.

### Step 3 — Bins: banao, rename, delete (safe), drag karke daalna

- "+ Bin" button → `QInputDialog` naam → `bin_created` signal → MainWindow
  `Project.add_bin` + `set_bins` + `mark_dirty`.
- Bin row right-click / panel button: **Rename** (`rename_bin_requested`),
  **Delete bin** (`delete_bin_requested` → clips `bin_id=None` = Unsorted,
  **clips delete nahi hote**, confirm dialog mein yeh saaf likha hoga).
- **Drag clips → bin:** bins strip `dragEnter/drop` accept karega
  (`urls`/`x-talib-clip`); paths ko clip ids mein panel resolve karke
  `move_clips_requested(ids, bin_id)` emit karega. Bin par drop highlight.
  `All Clips` par drop = no-op (ya Unsorted? — drop target `Unsorted` row
  hoga, All sirf filter hai).
- Bin row click → wahi bin filter; double-click bin naam = rename inline
  dialog (button bhi rahega). Clip count har bin row par `(n)`.
- Clip order/isolation: bin badalne se master order nahi badalta, sirf
  `bin_id`; reopen par Step 1 ka persisted data clips ko sahi bin mein
  wapas rakhe (test).
- Tests: create/rename/delete-safe model ops, drop-mime → ids mapping,
  filter by bin, delete ke baad clips Unsorted mein (count same).
- **EXE verify:** rebuild → New Bin "Test" → 2 clips drag karke andar
  (mouse drag screenshots), bin click → sirf 2 dikhe, bin delete → clips
  Unsorted mein wapas (count same screenshot), `.tvs` save/reopen → bin aur
  membership same (status/screenshot).

### Step 4 — Bulk actions: ek saath timeline drag, delete, proxy

- **Multi-drag timeline:** panel `ExtendedSelection` ready (§1.5 timeline
  drop urls ki poori list loop karta hai) — kaam: `_ClipListWidget.mimeData`
  abhi `x-talib-clip` mein sirf pehli path dalta hai (86); timeline urls ko
  pehle parhti hai is liye multi active hai, phir bhi `x-talib-clip` payload
  ko saari paths (newline-join ya JSON list) bana diya jayega taake koi bhi
  dusra drop target adhoora na mile. DnD ke dauran koi uncaught exception
  nahi (repo excepthook app band kar deta hai — yeh sabse bara regression
  risk hai, is liye test mein `mimeData` output assert hoga).
- **Bulk delete (Remove from project):** `remove_clips_requested(ids)` →
  MainWindow confirm (§2 D4: timeline-reference count snapshot se gino;
  "sab jagah se" chune to timeline clips bhi snapshot-filter karke hatao —
  bina undo history tode, `apply_state`-style rebuild nahi, sirf matching
  items remove + ek `_commit`). `Project.remove_clip` per id reuse.
  `mark_dirty`. Bin se hatne par thumbnail cache entry rehne do (path-keyed
  hai, agla import reuse karega — safe).
- **Bulk proxy:** `MainWindow.generate_proxy` mein naya `sources` list-mode:
  `proxy_clips_requested(paths)` → `ProxyManager.ensure_all(paths)` (batch,
  existing files reuse, ready/failures dialog aaj wala hi). Ek clip select ho
  to single `ensure()` path. Offline clips skip karke report mein count.
- Tests: mimeData multi-paths assert, bulk remove bin-only vs sab-jagah
  (timeline snapshot count), proxy sources list passthrough (manager mock).
- **EXE verify:** rebuild → 3 clips Ctrl-select → timeline par drag:
  screenshots se pehle/te count; timeline clips ki taadad + `ffprobe` duration
  numbers milao (sequential position). Bulk proxy: scratch copies ke paas
  `*_proxy.mp4` files exist (dir listing + ffprobe duration). Bulk delete:
  confirm dialog screenshot, timeline-referenced clip par teeno options
  (D4) ek-ek karke. Clean X exit.

### Step 5 — Right-click menu, Properties, offline nishan

- Clip item par `customContextMenuRequested` → `QMenu`:
  **Rename…** (display name, `QInputDialog`, file kabhi nahi — D3),
  **Reveal in Explorer** (`explorer /select,<path>`, `no_window_creationflags`,
  bounded; missing ho to parent folder kholo / status message),
  **Remove from Project…** (Step 4 wala flow, selection-based),
  **Generate Proxy** (selection ya usi clip ki), **Properties…**.
  Multi-selection par menu bulk counts dikhaye ("3 clips ke liye Proxy").
- `ClipPropertiesDialog` (dialogs.py): naam/display name, path (missing =
  red "Not found"), status, duration, resolution, fps, format, size,
  imported date, proxy path agar exist. Re-probe `get_media_info` se nahi —
  saved values hi dikhao (import ke waqt ke), missing ho to wahi saved values
  + red status (yeh Step 1 persistence ki asal wajah hai).
- **Offline badge:** rebuild par `Path.is_file()` check — missing clip ka
  item text `⚠ OFFLINE — {label}` + laal foreground (`theme.qss`/palette
  color), Details mein "Status: Missing — file not found" + asal path.
  Thumbnail request aaj ki tarah `None` (bash nahi karega). Note: file baad
  mein wapas aaye to refresh par (restore/rebuild) badge hat jayega —
  live watch nahi (v1 scope-out, risk §5).
- Tests: menu actions existence (offscreen menu exec mock), rename dict →
  `display_name` set + file name same, offline text/color assert,
  properties dialog fields (missing clip par bhi dialog khule).
- **EXE verify:** rebuild → right-click screenshot (menu), Rename → label
  badla, disk par asli file name same (`dir` listing), Reveal → Explorer
  khula screenshot, Properties screenshot, phir ek scratch file ko temp
  naam de kar (copy par kaam, original untouched) project kholo → laal
  OFFLINE item screenshot + status warning; file wapas rakh kar reopen →
  badge gaya.

### Step 6 — Multi-file + folder import, final sweep

- `dialogs.py` naye helpers: `show_import_files_dialog(parent) -> List[Path]`
  (`QFileDialog.getOpenFileNames`, filter `SUPPORTED_EXTENSIONS` se) aur
  `show_import_folder_dialog(parent) -> List[Path]`
  (`getExistingDirectory` → sorted `rglob`, sirf supported extensions,
  hidden/OS-junk files skip — `.git` aadi). Custom single dialog waise hi
  reh sakta hai; toolbar "Import…" ab file-picker kholega (multi-select),
  single select par bhi purana single-import behavior (D5).
- `MainWindow.import_files(paths)`: resolve + dedupe (bin mein pehle se ho
  to skip, count report), har file `get_media_info` + `MediaClip` banao
  (`bin_id` = panel current bin), **timeline par append nahi** (D5).
  Progress status bar par "Importing i/N — naam" (`processEvents` ke saath,
  taake UI freeze-bandh na lage; per-file probe fail → skip + count, baaki
  chalte rahen).
  Summary dialog/status: `Imported N, skipped M (already in project),
  failed K` (failed = probe 0-duration/non-video).
- "Import Folder…" menu action nayi entry (File menu / panel button).
- Docs: `WINDOWS_PROGRESS.md` mein naya section + `FINAL_REPORT.md` mein row
  (numbers ke saath — Step 6 verify ke asli counts).
- Tests: folder walk (tmp dir fixture, supported-only, sorted),
  dedupe logic, bulk import model state (timeline snapshot bilkul na badle).
- **EXE verify (poora 8-requirement matrix):** rebuild → scratch folder
  (5 clips) ek saath import: status summary screenshot, saare bin mein;
  bins CRUD + drag (Step 3), list/icon + slider (Step 2), search/sort,
  multi-drag timeline + ffprobe numbers, bulk proxy files, right-click
  poora menu + Properties + offline (file temp hide), save → band → reopen:
  bins, order, display names, offline clip sab same (screenshots + counts).
  Export ek chhota test-render karke `ffprobe`/`volumedetect` numbers report
  mein — "pass" sirf numbers ke saath. Clean X exit, error/faulthandler log
  khaali.

---

## 5. Risks (aur unka jawab)

1. **Drag mime regression sabse bara khatra hai.** Bug 3 mein panel drag hi
   dead tha; excepthook uncaught exception par app band kar deta hai. Har
   step `mimeData` output assert karega; bins-drop urls + UserRole ids dono
   resolve karega, sirf `x-talib-clip` first-path par depend nahi karega.
2. **`set_clips()` poori rebuild selection/scroll/thumbnail mita deti hai.**
   `_rebuild_view()` preserve karega; test mein selection-save assert.
   Thumbnail pending set rebuild par safe rahega (keyed by path, panel-level).
3. **Folder import UI freeze:** per-file ffprobe subprocess sync hai.
   100 files ≈ kuch second. Jawab v1: sequential + status + `processEvents`;
   background worker is plan se bahar (alag item agar zarurat pade).
   Proxy sync-block bhi aaj jaisa hi rahega (Bug 4 known limitation) —
   selected-batch mein naya risk sirf lamba wait hai, dialog pehle hi
   batch counts report karta hai.
4. **Remove vs timeline references data-loss bana sakti hai.** D4 confirm +
   counts + default Cancel. Bin-only remove par timeline clips apne path se
   zinda; reopen par legacy-fallback unko bin mein wapas la sakta hai
   (agar `media_bin` save na hua ho) — Step 1 ke baad saved file mein bin
   section hoga is liye yeh loop nahi banega.
5. **Rename confusion:** display name vs timeline clip name vs file name
   teen alag cheezein. Panel hamesha `label` dikhayega; Properties mein
   teeno (display, file name, path) saaf likhe honge.
6. **Offline file ki live-pehchān nahi:** badge rebuild/restore par banta
   hai; beech mein file delete ho to badge stale rahega jab tak rebuild na
   ho. v1 mein acceptable — panel focus par recheck ek chhota follow-up hai.
7. **Icon view thumbnail storm:** badi library + icon mode = har visible clip
   ka ffmpeg thumbnail. Pool max 2 hi rahega, cache disk par hai (dosri baar
   turant), queue sirf filtered items. `MediaAssetCache.thumbnails` per-call
   `probe_duration` + prune karta hai — chalta rahega, slow pehli baar hi.
8. **Purani `.tvs` ka fallback id/duration farq:** legacy restore mein
   `MediaClip.id` = timeline id aur duration = segment duration (aaj bhi
   waisa hi). Step 1 fallback isey **nahi badlega** (purani files ka behavior
   same); nayi saved files mein asal values aayengi. Pehli save ke baad
   yeh farq khatm.
9. **PySide6 quirks (repo history):** enum/int (Qt.ItemDataRole int
   comparison), `event.pos()` deprecation, coalesced mouse events — naye
   drag/drop/menu code mein `event.position()` hi use hoga, real-mouse EXE
   verify har step par isi liye hai (offscreen pass kaafi nahi, repo rule).

## 6. Har step ka common verify protocol (asli EXE)

1. Tests: pehle targeted file, phir poori suite
   (`<fixed-python> -m pytest`) — baseline §1.7 se compare, koi naya fail nahi.
2. EXE rebuild: repo ka build script (`scripts/build_exe.py`), bundled
   FFmpeg resolution hi use hogi (PATH stripped) — system ffmpeg kabhi nahi.
3. Sirf `scratch/` copies par kaam; original user media kabhi nahi.
   `.tvs` bhi scratch copies.
4. Real mouse/keyboard (repo ka pyautogui/window-message pattern),
   screenshots scratch mein; har dawa ke saath number
   (clip count, ffprobe duration/fps/resolution, volumedetect jahan geo).
5. App clean X se band (exit time sane), `stderr`/faulthandler/error log
   khaali check; `git status` sirf is step ki files dikhaye.
6. Alag commit (chhota message), **push nahi**, ruk kar user OK.

## 7. Open decisions (defaults §2 mein — plan OK ke waqt confirm/changes)

- D1 list columns ki jagah ek-line fields chalega? (Asli column table chahiye to scope badhega.)
- D2 flat bins v1 theek hai? (Nested bins Premiere jaisa hota hai par drag/filter/tree teeno mushkil honge.)
- D4 remove par timeline clips wala teesra option ("sab jagah se") chahiye ya sirf bin-remove?
- D5 bulk/folder import bin-only (timeline append nahi) — theek hai?

Plan khatm. **Mere OK ke baad hi Step 1 shuru hoga.**

