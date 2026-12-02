"""Map an analysed working copy of ukg.db back to the evidence folder holding ImageStore.

The GUI opens only a copy of ukg.db (Recover_Output/working_copy), but the screenshots
stay in the evidence folder next to the original ukg.db; they are only read. Without a
registered mapping the folder of db_path itself is used (live mode, direct use).
"""
import os

_IMAGE_ROOTS = {}


def _key(path):
    return os.path.normcase(os.path.abspath(path))


def register_image_root(working_db, evidence_db):
    _IMAGE_ROOTS[_key(working_db)] = os.path.dirname(os.path.abspath(evidence_db))


def image_store_dir(db_path):
    root = _IMAGE_ROOTS.get(_key(db_path), os.path.dirname(os.path.abspath(db_path)))
    return os.path.join(root, "ImageStore")
