# WinRecallAnalyzer

<p align="center">
  <img src="docs/recall-logo.png" alt="Windows Recall" width="420">
</p>

Windows Recall forensic research tool. It combines captures, OCR text, application, file and browser records with Windows artifacts. Based on the original [WinRecallAnalyzer](https://github.com/Perk31e/WinRecallAnalyzer) project (2024, MIT license); this version preserves its GUI and research workflows. It is a **research prototype**. See [docs/feature-status.md](docs/feature-status.md) for what is implemented and how each feature was checked.

## What is Windows Recall?

1. Windows Recall takes a snapshot of the screen every few seconds and runs OCR on it, storing the results in a searchable database (`ukg.db`) with the images in `ImageStore`.
2. This lets users revisit and find past screen content directly from that database. For an investigator, the same store records which windows, applications, web pages and files were on screen and when.

## Project layout

The modules stay in one flat folder, as in the original project: they import each other by name and the Recovery tab starts the `parse_*.py` scripts from the program folder.

| Area | Files |
|---|---|
| Start | [`launch.py`](launch.py), [`start.cmd`](start.cmd), [`main.py`](main.py) (main window, case handling) |
| Tabs | [`image_table_one.py`](image_table_one.py) (ImageTable), [`app_table.py`](app_table.py) (AppTable, Prefetch, LNK, SRUM), [`web.py`](web.py) (WebTable), [`file_table.py`](file_table.py) (FileTable), [`recovery_table.py`](recovery_table.py) (RecoveryTable), [`Internal_Audit.py`](Internal_Audit.py) (InternalAudit) |
| Data access | [`database.py`](database.py), [`image_loader.py`](image_loader.py), [`evidence_paths.py`](evidence_paths.py) |
| Recovery | [`recall_recovery.py`](recall_recovery.py) (carver, CLI), [`parse_recovery.py`](parse_recovery.py) and [`parse_process.py`](parse_process.py) (`sqlite3 .recover` pipeline), [`recovery-wal-app-gui.py`](recovery-wal-app-gui.py) (legacy WAL-page step), [`wal_audit.py`](wal_audit.py) |
| Search | [`audit_query.py`](audit_query.py), [`search_helpers.py`](search_helpers.py), [`search_terms.json`](search_terms.json) (presets) |
| Evidence handling | [`case_workspace.py`](case_workspace.py) (per-case archive, manifest, instance lock) |
| SRUM | [`srum_reader.py`](srum_reader.py) |
| Research tools | [`artifact_tools.py`](artifact_tools.py), [`synthetic_eval.py`](synthetic_eval.py) |
| UI helpers | [`FlowLayout.py`](FlowLayout.py), [`no_focus_frame_style.py`](no_focus_frame_style.py), [`style.qss`](style.qss) |
| Tests and docs | [`tests/`](tests), [`docs/`](docs) |

## Documentation

- [docs/feature-status.md](docs/feature-status.md): what is implemented, what exists only as research material, and how each feature was checked
- [docs/research-review.md](docs/research-review.md): validation details on real data
- [docs/recovery-validation.json](docs/recovery-validation.json) and [docs/synthetic-validation.json](docs/synthetic-validation.json): figures behind the tables below
- [CHANGELOG.md](CHANGELOG.md), [THIRD_PARTY_NOTICES.md](THIRD_PARTY_NOTICES.md), [CONTRIBUTING.md](CONTRIBUTING.md), [LICENSE](LICENSE)

## Run on Windows

Use Python 3.12 or 3.13 (64-bit).

```powershell
python -m venv .venv
.venv\Scripts\Activate.ps1
python -m pip install -r requirements.txt
python launch.py
```

Choose **No / analysis mode** to examine copied evidence; **Yes** selects live collection on the running PC (experimental, not verified for this candidate).

All, Image, App, Web, File, Recovery and InternalAudit tabs keep their original workflows. A clean venv with only `requirements.txt` installed was tested on Windows 10 with no external tools present. Tests, the Recovery tab (carver only), the SRUM fallback and the image functions all ran.

## Research CLI

```powershell
python recall_recovery.py carve "case/ukg.db" "carved.csv" --deleted-only
python recall_recovery.py integrity "case/ukg.db"
python recall_recovery.py evaluate "before/ukg.db" "after/ukg.db"
python synthetic_eval.py "out_dir"             # reproducible experiment on a synthetic store
python artifact_tools.py events "case/ukg.db" "events.csv"
python artifact_tools.py blob "hex.txt" "decoded.bin" --skip-bytes 4
python -m unittest discover -s tests -v
```

[`recall_recovery.py`](recall_recovery.py) `carve` reads ukg.db and ukg.db-wal as raw bytes and writes every WindowCapture record version with its provenance and a live/deleted status. It covers all pages, all WAL frames including older salt generations, freelist pages and unallocated space.

Each WAL frame is labelled `committed`, `uncommitted` or `unverified`:
- **Current generation:** as in SQLite, the cumulative checksum chain starts at the WAL header, and every frame after the first mismatch is `unverified`.
- **Older generations:** the chain start was overwritten, so it is anchored once at the first surviving frame of each generation. That frame is `unverified`, and the chain is never re-anchored after a mismatch. These labels are weaker: they cannot detect damage to the anchor frame.

On both real test stores, the current-generation committed frames equal the frames SQLite itself reads (824 and 937). A version's `page_check` is `verified_page` when one copy lies on a database-file page or in a committed frame. It describes where the bytes came from, **not whether the record content is correct**.

`integrity` runs `integrity_check` on a temporary copy with the FTS5 definition removed. `evaluate` scores recovery against an earlier snapshot of the same store. Output files must not already exist.

[`synthetic_eval.py`](synthetic_eval.py) builds before/after snapshots of a WAL-mode store with the Recall schema and fictional values from a fixed seed, deletes the older captures, keeps writing, and scores the carver. With the default seed it gives Id recall 940/1000, exact output rows 938/1000 and 0 unknown Ids ([docs/synthetic-validation.json](docs/synthetic-validation.json)). This synthetic store is easier than real Recall data: for example, 940 of 1000 App relations are recovered here against 0 of 136 in pair A. Use it to reproduce the method, not the real-data figures below.

## Optional external tools

PECmd, LECmd, SrumECmd and sqlite3 command-line binaries are not redistributed. Obtain them from their publishers and place them beside [`main.py`](main.py) with their companion files (see [THIRD_PARTY_NOTICES.md](THIRD_PARTY_NOTICES.md)). Without them:
- **Prefetch and LNK panels** stay empty.
- **Recovery tab:** reports that the `.recover` step failed and shows carver results only. It needs a sqlite3 build that has `.recover`, such as official sqlite-tools 3.29+; Anaconda's build lacks it.
- **SRUM:** read through [`srum_reader.py`](srum_reader.py).

SrumECmd uses the host's ESE engine. On a Windows 10 host it cannot open SRUDB.dat from Windows 11 Recall devices, yet exits with code 0 and writes no CSV. In that case, or when SrumECmd is missing, `srum_reader.py` (dissect.esedb, Apache-2.0, included in [requirements.txt](requirements.txt)) produces the same AppResourceUseInfo columns. On a SRUDB.dat with an archived SrumECmd CSV, all 320 rows matched in every column the tool uses. Neither reader replays ESE transaction logs.

## Evidence handling

- **Read-only inputs.** In analysis mode the GUI copies the selected ukg.db/WAL, browser History files, SRUDB.dat and SOFTWARE into `Recover_Output/working_copy/` and opens only those copies. ImageStore screenshots are read in place from the evidence folder. Recovery reads the untouched evidence as bytes. In a full run with 530 input files, every file stayed byte-identical.
- **Refused inputs.** Input files anywhere under `Recover_Output/` are rejected, because the tool deletes and recreates files there.
- **Per-case results.** Opening a new case moves the previous case's generated files to `Recover_Output/cases/<timestamp>/` instead of overwriting them. This includes the PECmd output (`prefetch_output/`) and the LECmd output (`lecmd_output/`). A second instance using the same program folder is refused; copy the program folder to analyse cases concurrently.
- **No carry-over.** SRUM, Prefetch, LNK and browser-History state is reset for each case. A Prefetch analysis still running when a new case is opened is waited for, and its result is discarded.
- **WAL used for analysis.** An explicitly selected WAL is used if there is one; otherwise the `ukg.db-wal` next to the selected ukg.db; otherwise none. The working copy and the carver use the same file. The same structural check applies to a selected WAL and to the automatically used sibling (including live mode): a WAL whose magic, page size or header checksum does not fit the database is refused before the previous case is touched. An empty (0-byte) WAL is accepted. A selected WAL that differs from the one next to ukg.db needs the analyst's confirmation, and the default answer stops the case. Passing the check does not prove that a WAL belongs to that database. When no WAL lies next to ukg.db, the pairing of a selected WAL cannot be verified; the manifest says so.
- **Hash log.** `Recover_Output/evidence_manifest.json` records the following, with path, size and SHA-256:
  - every input actually used: ukg.db, the WAL with how it was chosen, `-journal`, the ImageStore files, History files and their sidecars, SRUDB.dat and its ESE logs, SOFTWARE and its `.LOG*` files, the Prefetch and Recent files;
  - for files the tool copies, whether the working copy's hash equals the source;
  - the hash of the recovered database.

  This is a hash log, not a complete chain of custody: files are not re-hashed later, and live collection is not covered.

Keep your own hashed evidence copies anyway. A small minimum record Id does not prove the absence of deleted records, and recovered candidates need independent corroboration.

## Recovery results (real data)

Recovery was measured on two before/after snapshot pairs of the same store, using the deleted rows of the earlier snapshot as ground truth. Only Ids up to the largest ground-truth Id can be judged; larger Ids were created between the snapshots.

Three measures are reported:
- **Id recall:** the deleted Id was recovered at all.
- **Exact rows:** the row actually shown equals the ground truth in all 9 original columns (share of all deleted rows).
- **Unknown Ids:** recovered Ids in the judgeable range that never existed.

| | Pair A (844 deleted) | Pair B (831 deleted) |
|---|---|---|
| `recall_recovery.py carve` | Id recall 85.2% (719); exact 84.8% (716); 0 unknown Ids; 504 newer candidates unjudgeable | 77.7% (646); 77.5% (644); 0 unknown Ids |
| `sqlite3 .recover` pipeline alone | 68.2% (576); 68.1% (575); 0 unknown Ids | 64.9% (539); 64.6% (537); 0 unknown Ids |
| **Recovery tab (both, merged)** | **85.2% (719); 85.0% (717); 0 unknown Ids; 504 unjudgeable** | **78.0% (648); 77.5% (644); 0 unknown Ids** |

Over both pairs, the Recovery tab recovers 1,367 of 1,675 Ids (81.6%) against 1,115 (66.6%) for `.recover` alone, and 1,361 rows (81.3%) are exact.

Some rows have a recovered Id but wrong content:
- Pair A: 2 Recovery-tab rows.
- Pair B: 4 rows. Two are carved rows without Properties; two are `.recover`-only rows with a wrong TimeStamp or Properties.

The cause is not established. "Unknown Ids: 0" does not mean the output is error-free. Two datasets do not establish general accuracy, and no compatibility with current encrypted Recall stores is claimed.

Recovery of the related tables is **experimental** and much weaker:
- **App:** 14/26 in pair A, 0/17 in pair B.
- **Web:** 0/10 in pair A, 1/8 in pair B.
- **Capture–app/web relations:** 1 of 280.

The `AppName` of a recovered capture is therefore usually unknown.

### Recovery tab columns

`RecoverySource`:
- `sqlite_recover`: found by `.recover` only.
- `carver (...)`: found by the carver only.
- `sqlite_recover+carver`: a carved version has identical content.
- `sqlite_recover (carver version differs)`: same Id, different content. Pair A Id 2704 shows a `.recover` TimeStamp in year 2528 and an older committed carved version; neither is correct.

The tab reports **복구 완료** (complete), **부분 복구 완료** (partial; the failed steps are named), **복구 실패** (both `.recover` and the carver failed) or **복구 후보 없음** (nothing recoverable). Earlier versions always started the message with "성공적으로 실행되었습니다" (completed successfully).

The legacy WAL-page step copies the whole App, Web and relation tables, including rows that were never deleted. These rows now carry a `RecoverySource` of their own: `legacy_wal_page_copy (live in evidence, not deleted)` or `legacy_wal_page_copy (not live in evidence)`. Rows found by the carver are tagged `carver (deleted)`. In pair A, re_App holds 2 live rows copied by the legacy step and 19 carved rows, and the App-relation table holds 8 live rows and 1 carved row.

Other columns and tables:
- `PageSourceCheck`: `verified_page`, `unverified_page` or `sqlite_recover`. This is the origin of the bytes, not a correctness rating.
- `CarvedVersions`: the number of distinct carved versions of that Id.
- `re_WindowCapture_versions` (in `Recover_Output/recovered_with_sqlite_recovery.db`): keeps every carved version and every conflicting `.recover` row, with origin, sources, page check and which one the tab shows. In pair A, 14 Ids have two carved versions; in pair B, 4.

### Integrity check

| Target | Result |
|---|---|
| Ordinary tables, indexes, b-tree structure | `ok` on all four databases with the FTS5 definition excluded on a copy |
| FTS5 index (`WindowCaptureTextIndex`, tokenizer `msft_icu`) | Not verified; the tokenizer exists only on Recall devices |
| OCR search in this tool | `LIKE` on the FTS5 content table; works without the tokenizer but is not Recall's FTS `MATCH` |

## InternalAudit search

Syntax:
- Plain terms search the window title, the app name and the OCR text.
- `%Title%`, `%App%`, `%Web%`, `%File%` and `%OCR% == value` restrict a term to one field; `value` may be `N/A`.
- Operators: `&&`, `||`, `!!`, and parentheses. `&&` binds tighter than `||`.
- `{Preset}` expands a named preset.

The expression is now evaluated per capture ([`audit_query.py`](audit_query.py)). Earlier versions had three problems:
- They pulled every `%Field%` condition out of the expression and joined them with AND, ignoring `||`, `!!` and parentheses.
- NOT failed on captures without App or OCR rows (SQL NULL).
- Conditions were tested per joined row rather than per capture.

On a synthetic store the old code answered 7 of 13 test expressions wrongly. The new code passes 20 documented cases and 300 random expressions checked against a reference evaluator. On a real store copy, all 38 bundled presets return the same counts as before.

## SRUM correlation (observations, not an accuracy measurement)

The App tab shows two lines per capture:
1. **Legacy:** the `ForegroundCycleTime` of the first SRUM row for the same executable written within ±1 minute of the capture.
2. **Interval-based:** the first SRUM write after the capture and the previous one, the same executable's row at that write, "out of range" when no write follows the capture, and a same-minute warning.

`ForegroundCycleTime` is a CPU cycle count. Earlier versions showed it as minutes and seconds.

Data: ukg.db and SRUDB.dat from the same collection (pair A, before deletion).
- **Legacy line:** filled for 8 of 135 App rows. By time order alone, 4 of those SRUM rows were written after the capture, 2 in the same minute (SRUM times are truncated to the minute) and 2 before it.
- **Coverage:** 52 captures happened after the last SRUM row in the file. The only SRUM write inside the 54-minute capture window is 07:38 UTC, and the previous one in the file is 48 days earlier. What period that row aggregates cannot be determined: the device may have been off, and ESE logs are not replayed.
- **Interval assumption:** assuming the first write after a capture covers it, 77 of the 83 earlier captures have a same-executable row with ForegroundCycleTime > 0.

This is consistency under an assumption, not a correlation accuracy, and a SRUM row is not evidence of any single capture.

## Tests

The suite has 51 tests (`python -m unittest discover -s tests`). They cover:
- synthetic carving and WAL generation/frame checks
- the recovered-DB merge with version preservation
- InternalAudit search semantics
- SRUM matching modes
- evidence immutability, input refusal, per-case archiving and the WAL selection rule
- recovery when no WindowCapture row is live
- the synthetic experiment

Real-data checks are documented in [docs/research-review.md](docs/research-review.md) and [docs/recovery-validation.json](docs/recovery-validation.json); the evidence itself is not published.

<p align="center">
  <img src="docs/recovery-tab.png" alt="Recovery tab on a synthetic store" width="900">
</p>

The screenshot uses a synthetic store (fictional apps, titles and times; Recall schema only). Its 200 rows were deleted in the WAL only and are still ordinary cells in the database file, so `.recover` reports none and the carver recovers all 200 with their App relations.

## License

Released under the MIT license; see [LICENSE](LICENSE) for the original authors and terms. Third-party components keep their own terms ([THIRD_PARTY_NOTICES.md](THIRD_PARTY_NOTICES.md)). Contribution guidelines: [CONTRIBUTING.md](CONTRIBUTING.md). Version history: [CHANGELOG.md](CHANGELOG.md).
