"""Stage pinned public model files in the Hugging Face offline cache layout."""

import hashlib
import json
from pathlib import Path
import sys
from urllib.request import urlopen


def stage(manifest_path: Path, cache_root: Path) -> None:
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    hub = cache_root / "hub"
    for item in manifest["files"]:
        repo = hub / ("models--" + item["repository"].replace("/", "--"))
        path = repo / "snapshots" / item["revision"] / item["filename"]
        path.parent.mkdir(parents=True, exist_ok=True)
        checksum = hashlib.sha256()
        size = 0
        with urlopen(item["url"], timeout=120) as response, path.open("xb") as output:
            while chunk := response.read(1024 * 1024):
                size += len(chunk)
                if size > item["bytes"]:
                    raise ValueError(f"Unexpected model file size for {path.name}")
                checksum.update(chunk)
                output.write(chunk)
        if size != item["bytes"] or checksum.hexdigest() != item["sha256"]:
            raise ValueError(f"Model file failed integrity check: {path.name}")

    for repository, refs in manifest["refs"].items():
        repo = hub / ("models--" + repository.replace("/", "--"))
        directory = repo / "refs"
        directory.mkdir(exist_ok=True)
        for name, revision in refs.items():
            if not (repo / "snapshots" / revision).is_dir():
                raise ValueError(f"Ref points to an unstaged revision: {repository}/{name}")
            (directory / name).write_text(revision, encoding="ascii")


if __name__ == "__main__":
    stage(Path(sys.argv[1]), Path(sys.argv[2]))
