# Unreleased source candidate (v2)

- Add `recall_recovery.py` (carve / integrity / evaluate): read-only WindowCapture carving across DB pages, all WAL generations, freelist trunk pages and unallocated space; measured Id recall of 85.2% / 77.7% on two before/after pairs, exact output rows of 84.8% / 77.5%, and 0 unknown Ids within the ground-truth range (legacy `.recover`: 68.2% / 64.9%).
- Recovery tab: merge carver results into `re_WindowCapture` with a `RecoverySource` column; `.recover`/WAL-page steps are no longer fatal. Measured GUI output: Id recall 85.2% / 78.0% and exact rows 85.0% / 77.5% (pairs A / B), 0 unknown Ids within range, evidence hashes unchanged.
- Carve deleted App/Web rows and WindowCapture-App/Web relations (relations accepted only between known Ids); pair A: App 14/26 recovered, 0 unknown Ids within range. The legacy WAL page step recovered none of these.
- SRUM loader selects the AppResourceUseInfo CSV explicitly.
- Replace the unreadable README screenshot with one rendered from a synthetic store.
- Identify the cause of `integrity_check` failure (missing `msft_icu` FTS5 tokenizer); structure checks `ok` once the FTS5 definition is excluded on a copy.
- Fix evidence modification: the GUI opened the selected ukg.db read-write, so SQLite checkpointed and truncated the WAL. The GUI now analyses copies in `Recover_Output/working_copy/` (ukg.db/WAL, browser History, SRUDB.dat + ESE logs, SOFTWARE hive); SrumECmd output no longer lands in the evidence folder.
- `parse_recovery.py`: detect sqlite3 builds without `.recover`; accept relative paths.
- `parse_process.py`: create an empty `re_WindowCapture` when nothing is recoverable instead of failing the Recovery tab.
- Evidence safety: the GUI refuses input files under `Recover_Output/`. `make_working_copy`/`make_artifact_copy` refuse a source inside the folder they would clear. Previously, choosing a file from the working copy, `recovered_with_wal.db` or `remained.db-wal` deleted it, and a new SRUDB copy deleted the SOFTWARE copy (now in a sibling `software_hive/`).
- WAL frames are checked against cumulative checksums and commit markers. The current generation follows SQLite's rule: the chain starts at the header and nothing after the first mismatch is verified. Older generations are anchored once per salt run and never re-anchored after a mismatch. The first implementation re-anchored and could label frames after a corrupted frame as committed. Carved versions carry `page_check` (`verified_page`/`unverified_page`) and the Recovery tab adds `PageSourceCheck`. Both state where the bytes came from, not content accuracy. On both test stores the checker matches SQLite's own frame count.
- `evaluate` reports Id recall, exact rows for any carved version, and exact rows for the version actually output (pair A 716, pair B 644). Documentation reports Recovery-tab output as Id recall and exact rows: 85.2%/85.0% for pair A, 78.0%/77.5% for pair B.
- `sqlite_recover+carver` now requires identical content. Same Id with different content is labelled `sqlite_recover (carver version differs)`.
- Evaluation wording: "0 false positives" replaced by "0 unknown Ids within the ground-truth Id range", with newer candidates reported as unjudgeable.
- SRUM: `ForegroundCycleTime` is shown as a CPU cycle count with the SRUM write time. It was previously divided by 10^7 and shown as minutes/seconds. Executable names are matched literally (`regex=False`). New `srum_reader.py` (optional `dissect.esedb`) is used when SrumECmd is missing or writes no CSV. SrumECmd exits 0 even when it cannot open the database.
- Recovery tab: millisecond formatting fixed (5 ms was shown as `.500`).
- InternalAudit search rewritten as a per-capture expression evaluator (`audit_query.py`). Previously `%Field%` conditions were ANDed regardless of `||`/`!!`/parentheses, and NOT misbehaved with NULLs and multiple joined rows; 7 of 13 synthetic expressions were wrong. The new evaluator is checked by 20 documented cases plus 300 random expressions against a reference evaluator. The 38 bundled presets give unchanged counts on a real store.
- Fix a v2 regression: after the switch to working copies, images were looked up next to the copy instead of in the evidence ImageStore. They are now read in place (`evidence_paths.py`).
- ImageTable: the end of the time range now includes the whole second; the default range had dropped the last image (33/34).
- AppTable: selecting a row when no Prefetch data was loaded raised an exception that also hid the LNK and SRUM panels. Prefetch name matching is now literal (`regex=False`).
- Recovery tab: all carved versions and every conflicting `.recover` row are kept in `re_WindowCapture_versions`; `CarvedVersions` shows the count per Id.
- SRUM: the legacy ±1 min line is kept, and an interval-based line (first write after the capture, previous write, out-of-range and same-minute flags) is added; neither is presented as proof for a single capture. `dissect.esedb` added to requirements.txt.
- Per-case output: a new case moves the previous `Recover_Output` contents to `Recover_Output/cases/<timestamp>/`. `evidence_manifest.json` records input hashes. A second instance on the same folder is refused. SRUM/Prefetch/LNK state is reset per case. LECmd output moved from `Desktop\Recall_load` to `Recover_Output/lecmd_output/`.
- `synthetic_eval.py`: reproducible synthetic before/after experiment (`docs/synthetic-validation.json`).
- `docs/feature-status.md`: implemented vs research-only features and how each was checked.
- Review 4 fixes:
  - **New case reset:** browser-History paths are cleared when a new case opens. Before, the paths of the previous case stayed in memory; after archiving they pointed to moved files, and `sqlite3.connect` would recreate them as empty databases.
  - **WAL choice:** explicit selection first, then the WAL next to ukg.db, then none. A selected WAL is refused if its magic, page size or header checksum does not fit the database. A WAL that differs from the sibling WAL needs confirmation, and both checks happen before the previous case is touched. The working copy and the carver use the same WAL, and the manifest records how it was chosen.
  - **Recovery status:** the Recovery tab reports complete, partial (naming the failed steps), failed or no candidates. It no longer reports "성공적으로 실행되었습니다" (completed successfully) when a step failed. Failures of the legacy WAL-page step are now detected.
  - **Prefetch:** PECmd output moved to `Recover_Output/prefetch_output/` so it is archived with the case. Opening a new case waits for a running PECmd thread, and a late result from the previous case is discarded.
  - **Manifest:** recursive folders (ImageStore), automatically used sidecars (WAL, `-journal`, History `-wal`/`-journal`, ESE logs, SOFTWARE `.LOG*`), a working-copy hash comparison and the recovered-database hash. It is described as a hash log, not a chain of custody.
  - **re_App/re_Web/relations:** a `RecoverySource` column separates rows copied by the legacy WAL-page step (live or not live in the evidence) from rows carved as deleted.
- Review 5 fixes:
  - **Sibling WAL check:** the automatically used WAL next to ukg.db (selection cancelled, or live mode) now gets the same structural check as a selected WAL. Previously the check ran only on explicit selection, so a damaged sibling WAL was used unchecked.
  - **Testable rule:** the WAL rule lives in `resolve_wal()`, which has no UI. An empty (0-byte) WAL is accepted.
  - **FileTable:** verified in the GUI on a store with File rows.
- Review 6 fix:
  - **No live captures:** the Recovery tab no longer stops when no WindowCapture row is live in the database file, which happens when every snapshot was deleted and the deletion was checkpointed. It used to report "WindowCapture 테이블에서 최소 Id를 가져올 수 없습니다" and recover nothing, although deleted records remained.
  - **Verification:** on a synthetic store of this kind (300 fictional captures, all deleted), v2.5 recovered nothing and v2.6 recovered 221 Ids, 220 of them exact, with 0 unknown Ids.
  - **Regression test:** runs the tab code in a temporary copy of the program.
- Tests: 6 → 51 (synthetic carving, WAL generations and frame checks, App/Web/relation carving, recovered-DB merge and content labelling, tokenizer isolation, evidence immutability and input refusal, SRUM helpers and matching modes, InternalAudit search, per-case workspace, synthetic experiment).

# Earlier source candidate

- Compare both input ZIPs, local GUI sources and local full-code archive.
- Fix malformed Whale regex introduced during v2 assembly.
- Remove stale generated WAL/SHM sidecars when opening another database.
- Respect the selected database filename.
- Remove minimum-ID heuristic that incorrectly skipped recovery.
- Stop recovery pipeline when external dump command fails.
- Open database.py query connections read-only.
- Preserve Prefetch CSV output; format its in-memory view only.
- Retain bounded preset expansion, image navigation fix and research CLI.
- Exclude duplicate legacy trees, evidence and bundled external binaries.

Experimental WAL reconstruction is retained, not certified. Full package-layout migration and complete recovery correctness validation are outstanding.
