from __future__ import annotations

import hashlib
import json
import shutil
import urllib.request
import zipfile
from pathlib import Path

DATASET_URL = (
    "https://archive.ics.uci.edu/static/public/501/"
    "beijing+multi+site+air+quality+data.zip"
)
RAW_DIR = Path("data/raw")
ARCHIVE = RAW_DIR / "beijing-air-quality.zip"


def sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def safe_extract(archive: zipfile.ZipFile, destination: Path) -> None:
    root = destination.resolve()
    for member in archive.infolist():
        target = (destination / member.filename).resolve()
        if root not in target.parents and target != root:
            raise ValueError(f"Unsafe path in archive: {member.filename}")
    archive.extractall(destination)


def main() -> None:
    RAW_DIR.mkdir(parents=True, exist_ok=True)
    if not ARCHIVE.exists():
        request = urllib.request.Request(DATASET_URL, headers={"User-Agent": "SkyPulse/1.0"})
        with urllib.request.urlopen(request, timeout=120) as response, ARCHIVE.open("wb") as output:
            shutil.copyfileobj(response, output)
    checksum = sha256(ARCHIVE)
    extract_dir = RAW_DIR / "beijing-multisite"
    if not list(extract_dir.rglob("*.csv")):
        extract_dir.mkdir(parents=True, exist_ok=True)
        with zipfile.ZipFile(ARCHIVE) as archive:
            safe_extract(archive, extract_dir)
    metadata = {"url": DATASET_URL, "sha256": checksum, "archive_bytes": ARCHIVE.stat().st_size}
    (RAW_DIR / "dataset.json").write_text(json.dumps(metadata, indent=2), encoding="utf-8")
    print(json.dumps(metadata, indent=2))


if __name__ == "__main__":
    main()
