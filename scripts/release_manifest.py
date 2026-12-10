"""Generate the runtime dependency inventory, license files and app source ZIP.

Does not assert legal clearance or download credentials/private documents.
Run from the development venv: python scripts/release_manifest.py --output PATH
"""
from __future__ import annotations
import argparse
import hashlib
import importlib.metadata as metadata
import json
from pathlib import Path
import re
import zipfile
from packaging.requirements import Requirement

ROOT = Path(__file__).resolve().parents[1]


def source_files(root):
    """Keep private release configuration and local audit reports out of source ZIPs."""
    for name in (
        ".gitignore", "main.py", "build.py", "BMO.spec", "BMO_Setup.iss",
        "version_info.txt", "requirements.txt", "requirements-dev.txt",
        "README.md", "CHANGELOG.md", "DEPLOYMENT.md", "IMPLEMENTATION_STATUS.md",
        "LICENSE.txt", "NOTICE.txt", "PRIVACY.md", "RELEASE_NOTES.md", "VALIDATION.md",
        "assets/bmo-logo.svg", "assets/bmo-pdf-logo.png", "assets/bmo_icon.ico",
        "assets/bmo-mascot-wide.png", "assets/tessdata/eng.traineddata",
        "assets/tessdata/LICENSE.txt", "assets/tessdata/manifest.json",
        "licenses/dependency-inventory.json",
    ):
        if (root / name).is_file():
            yield root / name
    for pattern in ("app/**/*.py", "tests/**/*.py", "scripts/**/*.py", "scripts/**/*.ps1",
                    "assets/icons/*.svg", "assets/fonts/*.ttf", "assets/fonts/*.otf",
                    ".github/workflows/*.yml", ".github/workflows/*.yaml"):
        for path in root.glob(pattern):
            if path.is_file() and path.name.lower() != "_updates_local.py":
                yield path
    for path in (root / "licenses").rglob("*"):
        if path.is_file() and any(word in path.name.lower() for word in ("license", "licence", "copying", "notice", "bmo-legacy-")):
            yield path


def build(output):
    output = Path(output).resolve()
    output.mkdir(parents=True, exist_ok=True)
    inventory = []
    pending = [Requirement(line.split("#")[0].strip()).name
               for line in (ROOT/"requirements.txt").read_text(encoding="utf-8").splitlines()
               if line.strip() and not line.lstrip().startswith("#")]
    seen = set()
    while pending:
        name = pending.pop()
        normalized = re.sub(r"[-_.]+", "-", name.lower())
        if normalized in seen:
            continue
        seen.add(normalized)
        dist = metadata.distribution(name)
        for raw in dist.requires or []:
            req = Requirement(raw)
            if req.marker is None or req.marker.evaluate({"extra": ""}):
                pending.append(req.name)
        notices = []
        for item in dist.files or []:
            relative = str(item).replace("\\", "/")
            if ".dist-info/" in relative and any(part in item.name.lower() for part in ("license", "licence", "copying", "notice")):
                source = Path(dist.locate_file(item))
                if not source.is_file():
                    continue
                target = output/"licenses"/normalized/relative.split(".dist-info/", 1)[1]
                target.parent.mkdir(parents=True, exist_ok=True)
                target.write_bytes(source.read_bytes())
                bundled = ROOT/"licenses"/normalized/relative.split(".dist-info/", 1)[1]
                bundled.parent.mkdir(parents=True, exist_ok=True)
                bundled.write_bytes(source.read_bytes())
                notices.append(str(target.relative_to(output)).replace("\\", "/"))
        inventory.append({"name": dist.metadata["Name"], "version": dist.version,
                          "license": dist.metadata.get("License-Expression") or dist.metadata.get("License") or "Review package notices",
                          "project_urls": dist.metadata.get_all("Project-URL") or [],
                          "notices": notices, "source_distribution": f"https://pypi.org/project/{normalized}/{dist.version}/#files"})
    manifest = {"format": "BMO dependency inventory 1", "dependencies": sorted(inventory, key=lambda x:x["name"].lower()),
                "release_requirement": "Supply complete corresponding source for distributed copyleft dependencies, including native libraries and build inputs. PyPI links alone do not verify fulfillment."}
    (output/"dependency-inventory.json").write_text(json.dumps(manifest, indent=2), encoding="utf-8")
    (ROOT/"licenses"/"dependency-inventory.json").write_text(json.dumps(manifest, indent=2), encoding="utf-8")
    archive = output/"BMO-source.zip"
    with zipfile.ZipFile(archive, "w", zipfile.ZIP_DEFLATED) as z:
        for path in sorted(set(source_files(ROOT))):
            z.write(path, path.relative_to(ROOT))
    (output/"SHA256SUMS.txt").write_text(f"{hashlib.sha256(archive.read_bytes()).hexdigest()}  {archive.name}\n", encoding="ascii")
    return archive


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--output", required=True)
    print(build(parser.parse_args().output))
