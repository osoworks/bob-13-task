"""Per-case handling of the generated output folder (Recover_Output).

* One running instance per output folder (OS file lock, released when the process ends).
* Starting a new case moves the previous case's generated files to
  Recover_Output/cases/<timestamp>/ instead of overwriting them.
* evidence_manifest.json records every selected input (path, size, SHA-256, time).
Inputs are only read. Nothing outside Recover_Output is moved or deleted.
"""
import datetime as _dt
import hashlib
import json
import os
import shutil

OUTPUT_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), "Recover_Output")
LOCK_NAME = ".instance.lock"
CASES_DIR = "cases"
MANIFEST_NAME = "evidence_manifest.json"


class InstanceLock:
    """Exclusive lock on <output_dir>/.instance.lock held until release() or process exit."""

    def __init__(self, output_dir=OUTPUT_DIR):
        os.makedirs(output_dir, exist_ok=True)
        self.path = os.path.join(output_dir, LOCK_NAME)
        self.handle = None

    def acquire(self):
        handle = open(self.path, "a+")
        try:
            if os.name == "nt":
                import msvcrt
                handle.seek(0)
                msvcrt.locking(handle.fileno(), msvcrt.LK_NBLCK, 1)
            else:
                import fcntl
                fcntl.flock(handle.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError:
            handle.close()
            return False
        self.handle = handle
        return True

    def release(self):
        if self.handle:
            try:
                if os.name == "nt":
                    import msvcrt
                    self.handle.seek(0)
                    msvcrt.locking(self.handle.fileno(), msvcrt.LK_UNLCK, 1)
            finally:
                self.handle.close()
                self.handle = None


def archive_previous_case(output_dir=OUTPUT_DIR):
    """Move generated files of the previous case into cases/<timestamp>/; return that path or None."""
    if not os.path.isdir(output_dir):
        os.makedirs(output_dir, exist_ok=True)
        return None
    items = [n for n in os.listdir(output_dir) if n not in (LOCK_NAME, CASES_DIR)]
    if not items:
        return None
    stamp = _dt.datetime.now().strftime("%Y%m%d-%H%M%S")
    dest = os.path.join(output_dir, CASES_DIR, stamp)
    suffix = 1
    while os.path.exists(dest):
        suffix += 1
        dest = os.path.join(output_dir, CASES_DIR, "%s-%d" % (stamp, suffix))
    os.makedirs(dest)
    for name in items:
        shutil.move(os.path.join(output_dir, name), os.path.join(dest, name))
    return dest


def sha256_file(path, chunk=1 << 20):
    digest = hashlib.sha256()
    with open(path, "rb") as stream:
        for block in iter(lambda: stream.read(chunk), b""):
            digest.update(block)
    return digest.hexdigest()


def _manifest_path(output_dir):
    return os.path.join(output_dir, MANIFEST_NAME)


def start_manifest(output_dir=OUTPUT_DIR):
    os.makedirs(output_dir, exist_ok=True)
    data = dict(created=_dt.datetime.now().astimezone().isoformat(timespec="seconds"),
                note=("Inputs used for this case with SHA-256 taken when selected (and of the working copy "
                      "where one is made); outputs with their hash when written. This is a hash log, not a "
                      "complete chain of custody: files are not re-hashed later, and live collection is not covered."),
                inputs=[], outputs=[], notes=[])
    with open(_manifest_path(output_dir), "w", encoding="utf-8") as stream:
        json.dump(data, stream, indent=2, ensure_ascii=False)


def _load(output_dir):
    manifest = _manifest_path(output_dir)
    if not os.path.exists(manifest):
        start_manifest(output_dir)
    with open(manifest, encoding="utf-8") as stream:
        return json.load(stream)


def _save(data, output_dir):
    with open(_manifest_path(output_dir), "w", encoding="utf-8") as stream:
        json.dump(data, stream, indent=2, ensure_ascii=False)


def _files(path):
    if os.path.isfile(path):
        return [path]
    found = []
    for folder, _, names in os.walk(path):
        found.extend(os.path.join(folder, n) for n in names)
    return sorted(found)


def record_input(role, path, output_dir=OUTPUT_DIR, note=None, copy=None):
    """Append a file, or every file below a directory (recursive), to the manifest.

    copy: path of the tool's working copy of this file; its SHA-256 is compared with
    the source and stored as copy_matches_source.
    """
    data = _load(output_dir)
    now = _dt.datetime.now().astimezone().isoformat(timespec="seconds")
    files = _files(path)
    for item in files:
        entry = dict(role=role, path=os.path.abspath(item), size=os.path.getsize(item),
                     sha256=sha256_file(item), recorded=now)
        if note:
            entry["note"] = note
        if copy and len(files) == 1:
            entry["working_copy"] = os.path.abspath(copy)
            entry["copy_matches_source"] = os.path.exists(copy) and sha256_file(copy) == entry["sha256"]
        data["inputs"].append(entry)
    _save(data, output_dir)
    return len(files)


def record_output(role, path, output_dir=OUTPUT_DIR):
    """Append a generated result file (path, size, SHA-256 at the time of recording)."""
    data = _load(output_dir)
    data.setdefault("outputs", []).append(dict(
        role=role, path=os.path.abspath(path), size=os.path.getsize(path), sha256=sha256_file(path),
        recorded=_dt.datetime.now().astimezone().isoformat(timespec="seconds")))
    _save(data, output_dir)


def record_note(text, output_dir=OUTPUT_DIR):
    data = _load(output_dir)
    data.setdefault("notes", []).append(text)
    _save(data, output_dir)
