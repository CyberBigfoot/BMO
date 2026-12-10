"""Office file conversion using installed Office or LibreOffice applications."""
import json
import subprocess
from pathlib import Path
from app.tools import docx_import


def convert_to_pdf(source, target, *, progress=None):
    source, target = Path(source).resolve(), Path(target).resolve()
    if source.suffix.lower() in (".docx", ".doc"):
        key = docx_import.convert_to_pdf(source,target,progress=progress)
        return docx_import.ENGINES[key].label
    if source.suffix.lower() not in (".xlsx", ".pptx"):
        raise ValueError("Choose DOCX, XLSX or PPTX. Macro-enabled formats are not supported.")
    if progress and progress(0,0,"Converting Office document"):
        raise InterruptedError("Conversion cancelled")
    if source.suffix.lower() == ".xlsx":
        script = """
        $app=$null; $book=$null;
        try {
          $app=New-Object -ComObject Excel.Application;
          $app.Visible=$false; $app.DisplayAlerts=$false; $app.AutomationSecurity=3;
          $book=$app.Workbooks.Open([string]$cfg.source,0,$true);
          $book.ExportAsFixedFormat(0,[string]$cfg.target);
        } finally {
          if($book -ne $null) { $book.Close($false) }
          if($app -ne $null) { $app.Quit() }
        }
        """
        label = "Microsoft Excel"
    else:
        script = """
        $app=$null; $deck=$null; $created=$false;
        try {
          try { $app=[Runtime.InteropServices.Marshal]::GetActiveObject('PowerPoint.Application') }
          catch { $app=New-Object -ComObject PowerPoint.Application; $created=$true }
          $previousSecurity=$app.AutomationSecurity; $app.AutomationSecurity=3;
          $deck=$app.Presentations.Open([string]$cfg.source,-1,0,0);
          $deck.SaveAs([string]$cfg.target,32);
        } finally {
          if($deck -ne $null) { $deck.Close() }
          if($app -ne $null) {
            $app.AutomationSecurity=$previousSecurity;
            if($created) { $app.Quit() }
          }
        }
        """
        label = "Microsoft PowerPoint"
    prefix = "$ErrorActionPreference='Stop'; $cfg=([Console]::In.ReadToEnd() | ConvertFrom-Json); "
    errors = []
    try:
        result = subprocess.run(["powershell","-NoProfile","-NonInteractive","-Command",prefix+script],
            input=json.dumps({"source":str(source),"target":str(target)}), capture_output=True,
            text=True, timeout=180, **docx_import._no_window())
        if result.returncode == 0 and target.exists():
            return label
        errors.append(result.stderr.strip()[:1000])
    except (OSError, subprocess.TimeoutExpired) as exc:
        errors.append(str(exc))
    if docx_import.libreoffice_path():
        docx_import._convert_with_libreoffice(source,target)
        return "LibreOffice"
    raise RuntimeError("Install the corresponding Office application or LibreOffice to convert this file.\n"+"\n".join(errors))
