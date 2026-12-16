#!/usr/bin/env python3
"""Bundle reviewed source, original mechanism, UI and verification evidence."""
from pathlib import Path
import hashlib
import json
import os
import zipfile

ROOT = Path(__file__).resolve().parents[1]
OUTPUT = ROOT / "artifacts/naphtha-steam-cracking-learning-v10.zip"
PREFIX = "naphtha-steam-cracking-learning-v10"
EXCLUDED = {".git", ".venv", "node_modules", "__pycache__", ".pytest_cache", ".cache"}
EVIDENCE = ["naphtha-desktop.png", "naphtha-mobile.png", "naphtha-default-scenario.json",
            "naphtha-first-order-report.json", "naphtha-fixed-coil-comparison.json",
            "naphtha-experimental-comparison.json", "naphtha-validation.json",
            "naphtha-data-library.png", "naphtha-library-initial-backup.json",
            "check-v10.log", "browser-v10.log", "api-final-v10.log"]


def main():
    files = [ROOT / name for name in ["README.md", ".gitignore", "requirements.lock"]]
    for directory in ["backend", "frontend", "scripts", "docs", "data"]:
        for parent, directories, names in os.walk(ROOT / directory):
            directories[:] = [name for name in directories if name not in EXCLUDED]
            files.extend(Path(parent) / name for name in names
                         if name != ".env" and not name.startswith(".env.")
                         and not name.endswith((".pyc", ".tsbuildinfo", ".sqlite3", ".sqlite3-wal", ".sqlite3-shm")))
    files.extend(ROOT / "artifacts" / name for name in EVIDENCE)
    files = sorted(set(files))
    missing = [str(path.relative_to(ROOT)) for path in files if not path.is_file()]
    if missing:
        raise RuntimeError(f"Required deliverables missing: {missing}")
    manifest = {str(path.relative_to(ROOT)): hashlib.sha256(path.read_bytes()).hexdigest() for path in files}
    OUTPUT.parent.mkdir(exist_ok=True)
    with zipfile.ZipFile(OUTPUT, "w", zipfile.ZIP_DEFLATED) as archive:
        for path in files:
            archive.write(path, PREFIX + "/" + str(path.relative_to(ROOT)))
        archive.writestr(PREFIX + "/MANIFEST.sha256.json", json.dumps(manifest, indent=2) + "\n")
    with zipfile.ZipFile(OUTPUT) as archive:
        if archive.testzip() is not None:
            raise RuntimeError("Archive CRC verification failed")
        for name in archive.namelist():
            if any(part in EXCLUDED for part in Path(name).parts) or "attachments" in Path(name).parts:
                raise RuntimeError(f"Excluded content found: {name}")
        for name, digest in manifest.items():
            if hashlib.sha256(archive.read(PREFIX + "/" + name)).hexdigest() != digest:
                raise RuntimeError(f"Archive fingerprint differs: {name}")
    digest = hashlib.sha256(OUTPUT.read_bytes()).hexdigest()
    OUTPUT.with_suffix(".zip.sha256").write_text(f"{digest}  {OUTPUT.name}\n")
    print(json.dumps({"path": str(OUTPUT), "bytes": OUTPUT.stat().st_size,
                      "files": len(files) + 1, "sha256": digest, "crc": "passed"}))


if __name__ == "__main__":
    main()
