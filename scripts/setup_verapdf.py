"""Install the pinned optional veraPDF CLI in BMO's per-user tools folder."""
import hashlib
import os
from pathlib import Path
import shutil
import subprocess
import tempfile
import urllib.request
import zipfile
from xml.sax.saxutils import escape

VERSION = "1.30.2"
SHA256 = "6cc6341cb1af644044054b81f00a6590a7918abb18f762243de115258bcad838"
URL = f"https://software.verapdf.org/releases/{VERSION.rsplit('.',1)[0]}/verapdf-greenfield-{VERSION}-installer.zip"


def install():
    java = shutil.which("java")
    if not java:
        raise RuntimeError("Install a supported Java runtime, then rerun this setup script.")
    root = (Path(os.environ.get("LOCALAPPDATA", str(Path.home()/".local/share")))/"BMO/tools").resolve()
    target = (root/f"verapdf-{VERSION}").resolve()
    if target.parent != root:
        raise ValueError("Invalid installer destination")
    if list(target.glob("bin/cli-*.jar")):
        return target
    if target.exists() and any(target.iterdir()):
        raise ValueError(f"The installer destination is not empty: {target}. Inspect it before retrying.")
    root.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix="bmo-verapdf-setup-") as folder:
        folder = Path(folder)
        archive = folder/"installer.zip"
        digest = hashlib.sha256()
        with urllib.request.urlopen(URL, timeout=60) as response, archive.open("wb") as stream:
            size = 0
            while chunk := response.read(1024*1024):
                size += len(chunk)
                if size > 80*1024*1024:
                    raise ValueError("veraPDF installer exceeded the size limit")
                digest.update(chunk)
                stream.write(chunk)
        if digest.hexdigest() != SHA256:
            raise ValueError("The installer checksum changed. Review the official release before updating this script.")
        with zipfile.ZipFile(archive) as zipped:
            for entry in zipped.infolist():
                if not (folder/entry.filename).resolve().is_relative_to(folder.resolve()):
                    raise ValueError("Invalid path inside installer archive")
            zipped.extractall(folder)
        jars = list(folder.rglob("verapdf-izpack-installer-*.jar"))
        if len(jars) != 1:
            raise ValueError("Expected one veraPDF installer")
        config = folder/"install.xml"
        config.write_text(f'''<?xml version="1.0" encoding="UTF-8"?>
<AutomatedInstallation langpack="eng">
<com.izforge.izpack.panels.htmlhello.HTMLHelloPanel id="welcome"/>
<com.izforge.izpack.panels.target.TargetPanel id="install_dir"><installpath>{escape(str(target))}</installpath></com.izforge.izpack.panels.target.TargetPanel>
<com.izforge.izpack.panels.packs.PacksPanel id="sdk_pack_select"><pack index="0" name="veraPDF GUI" selected="false"/><pack index="1" name="veraPDF CLI" selected="true"/><pack index="2" name="veraPDF Documentation" selected="false"/><pack index="3" name="veraPDF Sample Plugins" selected="false"/></com.izforge.izpack.panels.packs.PacksPanel>
<com.izforge.izpack.panels.install.InstallPanel id="install"/>
<com.izforge.izpack.panels.finish.FinishPanel id="finish"/>
</AutomatedInstallation>''', encoding="utf-8")
        result = subprocess.run([java, "-jar", str(jars[0]), str(config)], timeout=180,
                                capture_output=True, text=True, errors="replace",
                                creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
        if result.returncode:
            raise RuntimeError(f"veraPDF installation failed ({result.returncode}): "
                               + (result.stdout + result.stderr)[-3000:])
    if not list(target.glob("bin/cli-*.jar")):
        raise RuntimeError("veraPDF installation did not produce its CLI")
    return target


if __name__ == "__main__":
    print(install())
