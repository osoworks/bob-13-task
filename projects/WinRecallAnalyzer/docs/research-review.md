# Research validation checkpoint

Supersedes the previous checkpoint. Aggregate figures are in `recovery-validation.json`; no evidence content is published.

## Datasets

Two before/after snapshot pairs of the same Recall store (`ukg.db` + `ukg.db-wal`, taken from the original archives rather than from previously opened extracted folders). In both pairs, every Id in the BEFORE snapshot is missing from the AFTER snapshot's live table, so the BEFORE rows serve as deletion ground truth. The earlier statement that "844 vs 83 rows share no identical row" holds because the Id ranges are disjoint (2–3850 vs 4719–4856); it doesn't mean the two databases are unrelated.

## Integrity check

`PRAGMA integrity_check` fails with `SQL logic error` because the FTS5 table `WindowCaptureTextIndex` declares `tokenize = 'msft_icu'`, which only Windows Recall provides. On a disposable copy with only the FTS5 definition removed, `integrity_check` returns `ok` for all four databases. The b-tree structure is intact. The FTS index content itself is not validated (`recall_recovery.py integrity`).

## Deleted-record recovery

Id recall = deleted Ids recovered at all. Exact = the row actually output equals the ground truth in all 9 original columns, as a share of all deleted rows. Ground truth is read from a copy of the BEFORE database together with its WAL.

| Method | Pair A (844 GT): Id recall / exact | Pair B (831 GT): Id recall / exact | Unknown Ids within GT range |
|---|---|---|---|
| `recall_recovery.py carve`, version it outputs | 719 (85.2%) / 716 (84.8%) | 646 (77.7%) / 644 (77.5%) | 0 / 0 |
| `recall_recovery.py carve`, any carved version | – / 717 | – / 644 | |
| Legacy pipeline (`sqlite3 .recover` on DB file) | 576 (68.2%) / 575 | 539 (64.9%) / 537 | 0 / 0 |
| Legacy pipeline after WAL checkpoint | 548 (64.9%) / 547 | – | 0 |
| GUI Recovery tab (legacy + carver merged, stored rows) | 719 (85.2%) / 717 (85.0%) | 648 (78.0%) / 644 (77.5%) | 0 / 0 |

"Unknown Ids" are carved Ids no larger than the largest ground-truth Id that are absent from the ground truth. This is the only false-positive measure the data supports, and it does not detect a correct Id carrying wrong content. Pair A also yields 504 candidates with larger Ids, timed strictly between the two snapshots. They are consistent but unjudgeable.

Rows in the GUI output with a correct Id but wrong content:
- Pair A: Id 1615 (carver, Properties missing) and Id 2704 (`.recover`, TimeStamp 17613963273741 and different Properties bytes of the same length).
- Pair B: Ids 2181 and 2907 (carver, Properties missing), 2547 (`.recover`, TimeStamp 11021004179206, different Properties bytes) and 2786 (`.recover`, TimeStamp 0, empty Properties).

The cause is not established. Large Properties values span overflow pages. The carver resolves overflow chains from the database-file pages plus the single WAL page being scanned, so pages that were reused, or pages from different points in time, may be combined. `.recover` reads only the database file.

### Page-source check

WAL frames are labelled by checksum and commit markers.
- Current generation: the chain starts at the WAL header, and every frame after the first mismatch is `unverified` (SQLite's rule).
- Older generations: the chain start was overwritten, so it is anchored once at the first surviving frame of the salt run and never re-anchored after a mismatch.

Synthetic tests corrupt each frame of a valid WAL and the WAL header to check this. An earlier version re-anchored after a mismatch and therefore labelled frames after a corrupted frame as committed. On the two real stores no checksum mismatch occurs, so the counts below did not change with the fix.

| | Pair A | Pair B |
|---|---|---|
| current generation, committed | 824 | 937 |
| previous generation, committed | 188 | 118 |
| previous generation, unverified | 3 | 2 |
| SQLite `wal_checkpoint` frame count on a copy | 824 | 937 |

The unverified frames are the anchor frames of overwritten generations. Every recovered ground-truth row and every one of the 504 unjudgeable candidates has at least one copy on a database-file page or a committed frame (`verified_page`). This qualifies the origin of the bytes, not the correctness of the record. Id 1615 above, for example, is `verified_page` but lacks its Properties.

In the GUI merge, 874 of 875 pair A Ids found by both methods have identical content. The exception, Id 2704, has a wrong TimeStamp in the `.recover` output (17613963273741, year 2528). The carver returned a different committed version of that row (IsProcessed 0, Properties missing) that is not correct either. It is now labelled `sqlite_recover (carver version differs)` instead of "found by both". Pair B: 537 of 537 identical.

### App, Web and relation tables

| Table | Pair A deleted / recovered (exact) | Pair B deleted / recovered | False positives |
|---|---|---|---|
| App | 26 / 14 (13) | 17 / 0 | 0 / 0 |
| Web | 10 / 0 | 8 / 1 (1) | 0 / 0 |
| WindowCaptureAppRelation | 136 / 0 | 120 / 0 | 0 / 0 |
| WindowCaptureWebRelation | 15 / 0 | 9 / 1 | 0 / 0 |

The legacy WAL page-replacement step recovers none of these in either pair. It only copies the live tables. The carver accepts a relation record (two integers) only when both Ids are known WindowCapture/App/Web Ids. Only 18 and 8 distinct deleted pairs survive physically, so relation recovery is limited by the data, not the filter. A relaxed filter would add 1 true pair per dataset and, in pair B, 1 false pair.

## Evidence-handling defects found and fixed

* The GUI opened the selected `ukg.db` read-write (Internal_Audit, ImageTable). When the last connection closed, SQLite checkpointed the WAL into the database and truncated the WAL. This was reproduced, and the resulting hash equals that of a previously extracted research folder. The GUI now works only on copies in `Recover_Output/working_copy/` (also browser History, SRUDB.dat with ESE logs, and the SOFTWARE hive). Recovery reads the untouched evidence, which raised GUI recovery output on pair A from 839 to 875 rows.
* The bundled `sqlite3.exe` was removed from the release, and some `sqlite3` builds on PATH (e.g. Anaconda 3.45.3) lack `.recover`. `parse_recovery.py` now detects this and stops with an explanation.
* Relative output paths failed the permission check in `parse_recovery.py`.
* A database without deleted cells produced a "no such table" error instead of an empty recovery table.
* `make_artifact_copy` emptied its target folder without checking where the input was. Choosing a file under `Recover_Output/` could delete it, and the same applied to `recovered_with_wal.db` / `remained.db-wal`, which were deleted before being copied. Recreating the SRUDB copy also deleted the SOFTWARE copy. Inputs under `Recover_Output/` are now refused. A GUI run that selected the working copy left all 10 files in `Recover_Output/` unchanged.

## SRUM correlation

Data: SRUDB.dat (with ESE logs), SOFTWARE and ukg.db from the same 2024-12-20 collection; the ukg.db is the pair A before-deletion store.

* Reader: SrumECmd 0.5.1 on Windows 10 19045 cannot open this SRUDB.dat ("Database engine is incompatible"), exits with code 0 and writes no CSV. `srum_reader.py` (dissect.esedb) was validated against the archived SrumECmd AppResourceUseInfo CSV of the 2024-11-18 SRUDB.dat. All 320 rows are identical in Id, Timestamp, ExeInfo, Sid, UserId, AppId, Foreground/BackgroundCycleTime and FaceTime (multiset comparison, 0 rows on either side only). The SRUDB.dat used is byte-identical to the entry in requested2.zip. This check needs the optional dissect.esedb and is not part of the unit tests.
* SRUM content: 462 AppResourceUseInfo rows. The captures span 07:01–07:55 UTC. The only SRUM row time in that window is 07:38, and the preceding row time in the file is 2024-11-02 05:27, 48 days earlier. What period the 07:38 row aggregates is not established by this file: the device may have been off, and rows existing only in ESE logs are not replayed. SRUM times are truncated to the minute.
* Tool output, using its own `get_srum_related_data` (±1 minute, first row in CSV order). Of 135 App rows, 8 received a value. By time order only:
  * 4 rows were written after the capture.
  * 2 were written in the same minute.
  * 2 were written before the capture.

  104 rows had no SRUM row within ±1 minute, and 23 had no SRUM row for the executable name.
* 52 captures occurred after the last SRUM row in the file. For the other 83: assuming the first SRUM write after a capture covers it, 77 have a row for the same executable with ForegroundCycleTime > 0 at that write, and 6 have none. This is consistency under an assumption, not validated correlation accuracy. SRUM timestamps do not establish exact execution times.
* `ForegroundCycleTime` is a CPU cycle count. The tool divided it by 10^7 and displayed it as minutes and seconds ("1106분 49초" for 664,098,319,182 cycles). It now shows the cycle count and the SRUM write time. The ±1 minute criterion is left unchanged. Any alternative matching rule is a research-design decision.

## GUI function checks (this candidate)

Each check calls the GUI functions themselves on copies of real evidence; screenshots are read from the evidence ImageStore copy. All input hashes were unchanged after every run.

| Function | Data | Result |
|---|---|---|
| Image display (ImageTable, AllTable row selection, InternalAudit grid) | pair A before, 34 images | all found and shown. In the previous candidate (v2.2) none were shown: images were looked up next to the working copy. This was a regression from the working-copy change, now fixed. |
| ImageTable navigation / auto-play step | same | worked |
| ImageTable time filter | same | default range: 33/34 before the fix (end of range truncated to the second), 34/34 after; sub-range 12/12 |
| ImageTable OCR keyword search | same | equal to SQL |
| InternalAudit composite search | synthetic store | old 6/13 correct, new 13/13; unit tests: 20 cases + 300 random expressions |
| InternalAudit on real data | pair A before | 38 bundled presets + 3 simple queries: same counts old/new; the composite query (0 old, 3 new) differs as expected |
| FileTable | pair B before | 2 File rows equal SQL (pair A has none) |
| AppTable AppDwellTime | pairs A/B before | `HourStartTimestamp` is the first event of the hour, never an exact hour; DwellTime shown for 27/135 and 17/116 rows (the bucket-opening captures). Unchanged. |
| AppTable row panels | full run | before the fix, selecting a row without Prefetch data raised an exception that also skipped LNK and SRUM; fixed. With data, Prefetch, LNK and both SRUM lines are shown. |
| Full analysis run (ukg.db+WAL, 3 History, Prefetch/PECmd, Recent/LECmd, SRUDB+SOFTWARE) | 530 input files | All 530 unchanged. AllTable 844, AppTable 135, WebTable 97, Prefetch 413, SRUM 462 (clean venv; without dissect.esedb and with SrumECmd failing, SRUM stays empty and the log says so). The store has no deleted records, so the Recovery tab is correctly empty. |
| Two consecutive cases in one window | pairs A then B (after) | A's results (1223 rows) archived under `cases/`, B's own (648); A's SRUM state not carried over; manifests list only each case's inputs |
| Clean venv, requirements.txt only, no external tools | – | 38 tests pass; Recovery tab carver-only 1223 rows, Id recall 719, exact 716 (pair A); SRUM fallback 462 rows; image checks pass |

The instance lock is covered by a unit test. Two real GUI processes were not started concurrently.

## Review 4 scenario checks

The checks drove the real GUI (offscreen) in a clean venv against copies of pair A, pair B and the 530-file collection; all input hashes were unchanged afterwards.

| Scenario | Result |
|---|---|
| Case with 3 History files, then a case without History | History paths cleared; stale paths not recreated as files (before the fix they stayed in memory) |
| WAL selection cancelled | the WAL next to ukg.db is used and recorded (`auto`), working-copy hash equal |
| WAL of another case selected, answer No | question shown; `Recover_Output` unchanged |
| Same, answer Yes | proceeds; manifest note `explicit: … 다름 (분석자가 확인)` (differs from the sibling WAL; confirmed by the analyst) |
| Non-WAL file selected | refused; `Recover_Output` unchanged |
| WAL selection cancelled, damaged WAL next to ukg.db (review 5) | refused with a warning (header checksum); `Recover_Output` unchanged. Before the fix the sibling was used without any check. |
| FileTable in the GUI, pair B before (review 5) | 2 File rows shown, equal to SQL. The pair A store has no File rows, so its FileTable check earlier was not a verification. |
| All captures deleted and checkpointed (synthetic, 300 fictional rows; review 6) | v2.5 stopped with "최소 Id를 가져올 수 없습니다" (cannot get the minimum Id) and recovered nothing; now 복구 완료 (complete), 221/300 Ids, 220 exact, 0 unknown Ids, inputs unchanged. With the deletion only in the WAL, v2.5 was not affected (300/300). |
| Recovery, all steps ok | 복구 완료 (complete); recovered-database hash recorded |
| Recovery without sqlite3 `.recover` | 부분 복구 완료 (partial), failed step named |
| `.recover` and carver both failing (carver failure simulated) | 복구 실패 (failed); no success wording |
| Store without deleted records | 복구 후보 없음 (no candidates) |
| re_App / App-relation provenance (pair A) | 2 live rows copied by the legacy step + 19 carved; 8 live relation rows + 1 carved |
| New case opened while PECmd was running | thread waited for; late result discarded; previous Prefetch CSV archived under `cases/`; nothing written to the program folder |
| Prefetch without interruption | loads normally |

## Not verified here

* Browser correlation (pair A before-deletion snapshot, Chrome/Edge/Whale History): of 98 browser-window captures, 42 have a same-title History visit within ±1 s (the tool's criterion), 20 more within 60 s, 6 more later, and 30 titles never appear in History. The one ±1 s match that also has a Recall `Web.Uri` points to the same URL (Recall stores it without the scheme). This is a consistency check, not an accuracy measurement.
* Prefetch (PECmd) and LNK (LECmd) parsing run end-to-end without ground truth; Prefetch matching has no time component and LNK uses only `SourceCreated` (see docs/feature-status.md).
* Live (target-PC) collection.
* Registry, Jump Lists, SemanticIndex (`.sidb`) and other research-only topics are not implemented (docs/feature-status.md).
* Current (encrypted) Recall stores are out of scope.
