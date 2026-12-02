# Feature status and verification

This page separates what the source implements from topics that exist only in the 2024 research material, and states how each implemented feature was checked for this candidate. "Verified" means checked against real evidence copies or a synthetic store with known answers. Starting the GUI alone does not count as verification.

## Implemented features

| Feature | What the code does | How it was checked | Known limits |
|---|---|---|---|
| AllTable | Lists WindowCapture rows. Selecting a row shows the capture's image. | Real store copy (pair A before): 844 rows. Selecting a row displayed its image from the evidence ImageStore. | – |
| ImageTable | Image viewer with previous/next, auto play, time range and OCR keyword filter. | Real store copy with 34 images. All loaded and displayed. Next/previous and one auto-play step worked. The default time range returned 34/34, a sub-range 12/12, and an OCR keyword search matched SQL (1/1). | OCR keyword search uses `LIKE` on the FTS5 content table, not FTS `MATCH`. Simple `&&` / `\|\|` only, no `!!`. |
| InternalAudit | Expression search over title, app, web, file and OCR text, with named presets. Results are shown as an image grid. | 20 documented synthetic cases and 300 random expressions checked against a reference evaluator (`tests/test_audit_query.py`). On a real store copy, the 38 bundled presets and 3 simple queries give the same counts as before the fix. The composite query differs, as expected. | Values after `%Field% ==` cannot contain spaces or parentheses. Matching is `LIKE %value%` (ASCII case-insensitive). |
| AppTable – AppDwellTime | Shows DwellTime for the capture whose time is within ±1 s of an `AppDwellTime.HourStartTimestamp`. | Real stores: `HourStartTimestamp` is the time of the first event in the hour, never an exact hour (0/26, 0/17). DwellTime is shown for 27/135 (pair A) and 17/116 (pair B) App rows, which are the captures that opened an hour bucket. | Other captures in the same hour show no DwellTime. Attaching it to every capture in the bucket would be a design change. |
| AppTable – Prefetch | PECmd CSV. Shows ExecutableName, LastRun and FilesLoaded for executables whose name contains the capture's file name. | Real Prefetch folder: 413 entries loaded. Selecting a row showed the matching entries. | No time comparison with the capture. Matching is by base name only, and PECmd truncates names to 29 characters. Needs PECmd.exe. Output is written to `Recover_Output/prefetch_output/`. |
| AppTable – LNK | LECmd JSON. Lists .lnk files whose `SourceCreated` (converted UTC+9) is within ±60 s of the capture. | Real Recent folder: 8 files parsed, and the JSON was written to `Recover_Output/lecmd_output/`. | Uses only the .lnk creation time, ignores the target path, and hard-codes UTC+9. Needs LECmd.exe. No ground truth. |
| AppTable – SRUM | AppResourceUseInfo from SrumECmd, or from `srum_reader.py` (dissect.esedb) when SrumECmd is missing or writes no CSV. Shows the legacy ±1 min match and an interval-based note. | Reader: 320/320 rows equal to an archived SrumECmd CSV. GUI: 462 rows loaded on Windows 10 in a clean venv. Legacy and interval output checked on real rows and in unit tests. | Neither SrumECmd nor dissect.esedb replays ESE logs. SRUM aggregation periods are not established, and the values are supporting evidence only (see README). |
| WebTable | Browser History rows whose title equals the capture title and whose `urls.last_visit_time` is within ±1 s. | Real Chrome/Edge/Whale History: 97 rows. Consistency check: 42/98 browser captures match within ±1 s (docs/research-review.md). | Only `last_visit_time` is used, so earlier visits in `visits` are ignored. Title equality only. |
| FileTable | Lists the File table (Id, Path, Name, Extension, VolumeId). | GUI, pair B before copy: the FileTable shows 2 File rows, identical to SQL. Pair A has no File rows and does not count as a check. | Does not show which captures referenced a file or when. |
| RecoveryTable | `.recover` pipeline plus carver. Also adds `re_WindowCapture_versions`, `CarvedVersions` and `PageSourceCheck`, a `RecoverySource` on App/Web/relation rows (legacy copy vs carved), and a complete/partial/failed/no-candidates status. | Pairs A/B. Id recall and exact rows are in README. All carved versions are kept: 14 Ids in pair A and 4 in pair B have two versions. | See README. |
| Research CLI | `recall_recovery.py` carve/integrity/evaluate, `artifact_tools.py`, `synthetic_eval.py`. | Unit tests and both real pairs. | – |
| Live (target-PC) collection | Copies ukg.db, ImageStore, SRUDB.dat, `reg save` of SOFTWARE, Prefetch, Recent and History from the running system. | **Not verified.** It needs a Recall device and administrator rights. | Experimental. `reg save` exports the live hive without its transaction logs. |

## Research material without an implementation

| Topic | In code | Research material |
|---|---|---|
| Registry analysis (Recall/AIX/Copilot keys, policies, package `settings.dat`) | No. SOFTWARE is only passed to SrumECmd. | Registry CSVs, `.reg` export, AIX package hive and caches |
| Jump Lists | No | JLECmd binaries in the 2024 repository; no code uses them |
| SemanticImageStore / SemanticTextStore (`.sidb`) | No | Copies in several collections |
| ScreenRegion, Topic, WindowCaptureTopicRelation, WebDomainDwellTime tables | No | Present in the databases only |
| ImageStore JPEG metadata (EXIF) | No | Research script |
| Process that takes snapshots (Procmon) | No | Procmon logs |
| Properties BLOB semantics | Partial: hex → zlib decoding in `artifact_tools.py blob` only | Research decoding scripts |
| Window event timeline with app attribution by WindowId | Partial: CLI export attributes apps only through WindowCaptureAppRelation | Research Streamlit script |

## Integrity check scope

| Target | Result |
|---|---|
| Ordinary SQLite tables and indexes, b-tree structure | `ok` on all four databases, with the FTS5 definition excluded on a copy |
| FTS5 index `WindowCaptureTextIndex` | **Not verified.** The `msft_icu` tokenizer exists only on Recall devices. |
| OCR search in this tool | Uses `LIKE` on the FTS5 content table, so it works without the tokenizer. It does not reproduce Recall's own FTS `MATCH` behaviour. |
