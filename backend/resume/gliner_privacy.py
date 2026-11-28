"""Optional, offline GLiNER Small v2.1 worker for explicit resume reviews."""

import json
from pathlib import Path
import subprocess
import sys
from threading import BoundedSemaphore

MODEL = "urchade/gliner_small-v2.1"
REVISION = "4e091416cf7c3481db542c2a3d26156916f3a47f"
LABELS = {
    "person": "PERSON", "email address": "EMAIL_ADDRESS", "phone number": "PHONE_NUMBER",
    "street address": "STREET_ADDRESS", "city": "LOCATION", "country": "LOCATION",
    "school": "SCHOOL", "organization": "ORGANIZATION", "url": "URL",
}
REVIEW_MINIMUM = 0.20
REPLACE_MINIMUM = 0.90
_worker_slot = BoundedSemaphore(1)


def detect(text):
    # The standalone worker runs this file directly and does not need app settings.
    from backend.config import setting

    cache = setting("GLINER_HF_HOME")
    if not cache or not Path(cache).is_absolute() or not Path(cache).is_dir():
        raise RuntimeError("Local GLiNER cache is unavailable.")
    python = setting("GLINER_PYTHON", sys.executable)
    if not Path(python).is_absolute():
        raise RuntimeError("Local GLiNER interpreter requires an absolute path.")
    if not _worker_slot.acquire(blocking=False):
        raise RuntimeError("Local GLiNER worker is busy.")
    try:
        result = subprocess.run(
            [python, "-B", str(Path(__file__).resolve())],
            input=json.dumps(text, ensure_ascii=False), capture_output=True,
            text=True, encoding="utf-8", timeout=90, check=True,
            env={"HF_HOME": cache, "HF_HUB_OFFLINE": "1", "TRANSFORMERS_OFFLINE": "1",
                 "HF_HUB_DISABLE_TELEMETRY": "1", "HF_HUB_DISABLE_IMPLICIT_TOKEN": "1"},
        )
        findings = json.loads(result.stdout)
        if not isinstance(findings, list):
            raise ValueError
        for item in findings:
            start, end, score, label = item
            if (type(start) is not int or type(end) is not int or not 0 <= start < end <= len(text)
                    or type(score) not in (float, int) or not REVIEW_MINIMUM <= score <= 1
                    or label not in LABELS):
                raise ValueError
        return findings
    except (OSError, subprocess.SubprocessError, ValueError, TypeError):
        raise RuntimeError("Local GLiNER review is unavailable.") from None
    finally:
        _worker_slot.release()


def worker(text):
    from gliner import GLiNER
    import torch

    torch.set_num_threads(1)
    model = GLiNER.from_pretrained(MODEL, revision=REVISION, local_files_only=True).eval()
    findings = {}
    # Keep windows below the model's input limit. Overlap lets entities cross a window edge.
    start = 0
    while start < len(text):
        end = min(start + 640, len(text))
        if end < len(text):
            split = max(text.rfind(" ", start + 480, end), text.rfind("\n", start + 480, end))
            if split > start:
                end = split + 1
        for item in model.predict_entities(text[start:end], list(LABELS), threshold=REVIEW_MINIMUM,
                                           flat_ner=False):
            key = (start + item["start"], start + item["end"], item["label"])
            findings[key] = max(findings.get(key, 0), item["score"])
        if end == len(text):
            break
        start = end - 96
    return [(start, end, score, label) for (start, end, label), score in findings.items()]


if __name__ == "__main__":
    from contextlib import redirect_stdout

    with redirect_stdout(sys.stderr):
        result = worker(json.load(sys.stdin))
    print(json.dumps(result))
