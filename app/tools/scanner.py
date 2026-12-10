"""Windows Image Acquisition: enumerate scanners and capture one page."""
import json
import os
from pathlib import Path
import subprocess
import tempfile


def _run(script, payload):
    if os.name != "nt":
        raise RuntimeError("Scanner capture currently supports Windows WIA devices.")
    prefix = "$ErrorActionPreference='Stop'; $cfg=([Console]::In.ReadToEnd() | ConvertFrom-Json); "
    result = subprocess.run(["powershell", "-NoProfile", "-NonInteractive", "-Command", prefix+script],
        input=json.dumps(payload), capture_output=True, text=True, timeout=180,
        creationflags=subprocess.CREATE_NO_WINDOW)
    if result.returncode:
        raise RuntimeError("WIA scanner operation failed. Check the connection and installed scanner driver.\n"+result.stderr.strip()[:1000])
    return result.stdout.strip()


def list_scanners(doc=None, report=None, cancelled=None):
    text = _run("""
    $manager=New-Object -ComObject WIA.DeviceManager;
    $items=@();
    foreach($device in $manager.DeviceInfos) {
      if($device.Type -eq 1) {
        $items += @{ id=$device.DeviceID; name=[string]$device.Properties.Item('Name').Value }
      }
    }
    ConvertTo-Json -InputObject $items -Compress
    """, {})
    return json.loads(text or "[]")


def acquire(doc, report, cancelled, *, device_id):
    from app.tools.image_pdf import image_pdf_bytes
    with tempfile.TemporaryDirectory(prefix="bmo-scan-") as folder:
        image = Path(folder)/"scan.png"
        report(0, 0, "Scanning one page…")
        _run("""
        $manager=New-Object -ComObject WIA.DeviceManager;
        $info=$manager.DeviceInfos | Where-Object { $_.DeviceID -eq $cfg.id } | Select-Object -First 1;
        if($null -eq $info) { throw 'The scanner is no longer connected.' }
        $device=$info.Connect(); $item=$device.Items.Item(1);
        foreach($id in @(6147,6148)) { try { $item.Properties.Item($id).Value=300 } catch {} }
        $image=$item.Transfer('{B96B3CAF-0728-11D3-9D7B-0000F81EF32E}');
        $image.SaveFile([string]$cfg.output)
        """, {"id": device_id, "output": str(image)})
        if cancelled():
            raise InterruptedError("Scan cancelled")
        return image_pdf_bytes([str(image)], page_size="auto")
