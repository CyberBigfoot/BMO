"""User-local OCR language data from pinned, hash-verified upstream models."""
import hashlib
import json
import os
from pathlib import Path
import shutil
import uuid
import requests
from app.utils.paths import asset_path


def data_dir():
    folder = Path(os.environ.get("LOCALAPPDATA", str(Path.home()/".local/share")))/"BMO"/"tessdata"
    folder.mkdir(parents=True, exist_ok=True)
    english = asset_path("tessdata", "eng.traineddata")
    if english.exists() and not (folder/english.name).exists():
        temp = folder/f"eng-{uuid.uuid4().hex}.tmp"
        shutil.copyfile(english, temp)
        temp.replace(folder/english.name)
    return folder


def installed():
    from app.tools.ocr import resolve_tessdata
    folder = resolve_tessdata()
    if not folder:
        return set()
    return {p.stem for p in Path(folder).glob("*.traineddata") if p.is_file() and p.stat().st_size > 0}


def install(doc, report, cancelled, *, code):
    manifest = json.loads(asset_path("tessdata", "manifest.json").read_text(encoding="utf-8"))
    if code not in manifest["languages"]:
        raise ValueError("This language is not in the verified model catalog.")
    record = manifest["languages"][code]
    target = data_dir()/f"{code}.traineddata"
    temp = target.with_suffix(f".{uuid.uuid4().hex}.tmp")
    digest = hashlib.sha256()
    done = 0
    try:
        with requests.get(record["url"], stream=True, timeout=30) as response:
            response.raise_for_status()
            with temp.open("xb") as output:
                for chunk in response.iter_content(256*1024):
                    if cancelled() or report(done, record["size"], f"Installing {code}"):
                        raise InterruptedError("Language installation cancelled")
                    done += len(chunk)
                    if done > record["size"]:
                        raise ValueError("Language download exceeds its expected size.")
                    digest.update(chunk)
                    output.write(chunk)
        if done != record["size"] or digest.hexdigest() != record["sha256"]:
            raise ValueError("Language verification failed. The existing model was preserved.")
        temp.replace(target)
        return code
    finally:
        temp.unlink(missing_ok=True)
