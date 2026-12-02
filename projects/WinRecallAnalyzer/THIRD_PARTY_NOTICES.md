# Third-party components

The project MIT license does not relicense external programs. No external EXE/DLL is distributed in this source package.

Existing adapters expect PECmd.exe, LECmd.exe, SrumECmd.exe and sqlite3.exe beside main.py. Obtain forensic tools from Eric Zimmerman's official distribution and SQLite from sqlite.org; review their own terms and version-specific runtimes before use or redistribution. Original runtimeconfig files are retained only as historical adapter context and do not guarantee compatibility with newly obtained binaries.

Versions exercised in the end-to-end test: sqlite3 3.47.0 (official build, has `.recover`), LECmd 1.5.0.0, SrumECmd 0.5.1.0, PECmd as previously bundled, on .NET 6/8/9 runtimes. `recall_recovery.py` uses only the Python standard library.

Python dependencies: PySide6, pandas, sqlparse and pytz. dissect.esedb (Apache-2.0, tested 3.18 with dissect.cstruct 4.7 and dissect.util 3.24) is listed in requirements.txt and used only by `srum_reader.py` when SrumECmd output is unavailable. It is not bundled. A clean venv from requirements.txt was tested with PySide6 6.12.1, pandas 3.1.2, sqlparse 0.6.1 and pytz 2026.6. Their own licenses apply. Original WinRecallAnalyzer attribution is preserved in LICENSE.
