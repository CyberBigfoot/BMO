# Open-source Windows deployment

BMO is development source under AGPL-3.0-only. Build artifacts must match the source and dependency inventory used for that build.

## Build and signing

1. Create a Python 3.13 environment and install `requirements.txt` plus PyInstaller.
2. Run `python -m pytest -q` and `python scripts/release_manifest.py --output <release-folder>`.
3. Run `python build.py --installer`. Builds use `%LOCALAPPDATA%\BMO_Build`; the builder never force-closes an editing session. To compile the same `BMO_Setup.iss` with OnlyCyber Setup instead of Inno Setup, run `python build.py --onlycyber`. It looks for `..\OnlyCyber App Installer\bin\ocscc.exe`, or the path in the `OCSCC` environment variable. OnlyCyber Setup has no Restart Manager, so it can't close BMO automatically. If BMO is open, setup stops with a file-in-use error and undoes its changes, so close BMO first. It also cannot read an Inno Setup uninstall log, so an upgrade over an Inno-installed BMO replaces that log.
4. Review the dependency inventory, notices and complete corresponding source for the exact shipped builds. Include source for native dependencies (Qt, MuPDF, Tesseract, Leptonica and their applicable components), build inputs and license notices. The app source ZIP and upstream links alone do not certify those obligations.
5. With a publicly trusted certificate installed in the Windows certificate store, run `python build.py` to create the executable, use `scripts/Sign-Release.ps1` on BMO.exe, compile the installer with `python -c "import build; build.build_installer()"`, then sign the installer. Private keys/passwords are never passed in command arguments. A token or provider may prompt for its PIN.
6. Test installation, upgrade, uninstall and timestamped trust on a clean Windows machine. There is no trusted signing certificate configured in this workspace. No newly built package should be advertised as a trusted public release until verified.

The Inno Setup installer supports its standard `/VERYSILENT /SUPPRESSMSGBOXES /NORESTART` deployment flags. Register file associations through the installer tasks; Windows still controls the user's default application choice.

## Download and update notes

Public source builds skip update checks. To enable them, create
`app/utils/_updates_local.py` before running or packaging BMO. Replace the
example addresses below with your own. Git ignores this file and the source
archive omits it. Packaged builds include the settings, so keep credentials
out of both addresses.

```python
MANIFEST_URL = "https://updates.example.invalid/bmo/updates.json"
TRUSTED_HOSTS = ("downloads.example.invalid",)
```

Serve a JSON manifest over HTTPS. For example, a release could use

```json
{
  "version": "1.5.0",
  "url": "https://downloads.example.invalid/bmo/",
  "notes": "See the release notes for changes."
}
```

Use the shipped version and a short summary from [RELEASE_NOTES.md](RELEASE_NOTES.md).
BMO offers to open the download page in the browser when the version is newer.
The page must use HTTPS and a trusted host or one of its subdomains.

## Managed preferences

Administrators can place `policy.json` in `%PROGRAMDATA%\BMO`. Supported keys are `check_for_updates`, `recovery_interval`, `auto_save_interval`, `startup_behavior`, `theme`, `ui_scale`, `block_open_url` and `allowed_url_hosts`. Example:

```json
{
  "check_for_updates": false,
  "recovery_interval": 1,
  "auto_save_interval": 0,
  "block_open_url": true
}
```

Managed keys override per-user settings; settings changes cannot override them. Use OS file permissions to protect this file. This is configuration management, not a security sandbox. `allowed_url_hosts` accepts exact HTTPS hostnames and is checked again after redirects.

Help > Support diagnostics exports a version/configuration report without document contents, names, paths, usernames or credentials. Reports are saved locally; BMO does not send them automatically.

## Release validation still needed

Validate real customer documents in Acrobat and another independent reader, including printing and screen-reader use. Test scanners and network folders with the intended hardware and infrastructure. Automated synthetic tests establish regressions, not universal PDF compatibility or PDF/A/PDF/UA conformance.

## Optional standards validator

Install a supported Java runtime, then run `python scripts/setup_verapdf.py`.
The script downloads the official veraPDF 1.30.2 installer over HTTPS, verifies
a pinned SHA-256, and installs only its CLI under
`%LOCALAPPDATA%\BMO\tools\verapdf-1.30.2`. It refuses a nonempty conflicting
installation directory. Java and veraPDF are optional external installations;
they are not silently bundled into BMO. The official distribution retains its
own license and notices. Source: https://software.verapdf.org/releases/1.30/.

Review > Validate standards runs actual veraPDF profiles (PDF/A-1b, 2b, 3b, 4,
PDF/UA-1 and 2). Results apply to the bytes submitted. PDF/UA machine checks
cannot establish reading order, alternate-text quality or screen-reader usability
without human review. Convert / OCR > Export > Create image PDF/A-2b copy
rasterizes pages and validates before opening a separate unsaved result.

## Shared storage and signatures

Review > Shared review creates or opens a project in a user-selected folder.
Use Windows permissions, SMB access control or the chosen sync client's sharing
controls to grant access. Documents are stored by SHA-256, and append-only
version/comment/request events prevent ordinary concurrent writes from silently
overwriting one another. Concurrent branches are displayed for reconciliation;
BMO does not promise transactional consistency across an eventually consistent
cloud sync service. Finish syncing before publishing or recording signer returns.

A review project includes document content, comments, names and signing records.
It is not encrypted as a whole by BMO. Protected PDFs retain their PDF encryption;
use an appropriately protected folder for all project metadata. Opened versions
become separate unsaved tabs, so Save cannot overwrite an immutable version.

Signing coordination accepts one incremental certificate signature at a time on
the exact prior PDF. Review the returned pages and verify the signer's identity
independently. The completion record retains cryptographic and certificate-trust
results; a self-signed certificate is recorded as untrusted. Invitations/reminders
are editable drafts and are never sent automatically. Hosted identity verification,
trusted timestamps, online revocation/LTV and service delivery require a provider.

## Repeatable local validation

`python scripts/pdf_benchmark.py --output <new-validation-folder>` builds synthetic
fixtures for scans, mixed pages, drawings, rotations/crops, subset multilingual
fonts, forms/calculations, tags, encryption, attachments and signatures, plus a
500-page document. It records engine open/render/save timings and process peak
working set. These warm local measurements are not application startup/scrolling
benchmarks and are not comparisons with Acrobat. Keep customer PDFs out of
public fixtures and source archives.

## Packaged-runtime verification

After building, run `python scripts/verify_build.py --dist <dist/BMO> --work
<build/BMO>` on one command line. It compares embedded application bytecode,
the entry point and core resources with the source used for the release.

The opt-in CLI `BMO.exe --self-test <report.json>` exercises a generated encrypted
PDF, a spawned PDF/render job, existing-text editing, outline preservation and
the bundled English OCR model. It writes a local JSON result and exits. It uses
synthetic temporary documents and does not inspect user PDFs. Run this check on
a clean target machine as well as on the developer workstation.

Installer compression uses LZMA2 normal to reduce build and decompression memory
requirements. Its configuration follows the official Inno Setup documentation:
https://jrsoftware.org/ishelp/topic_setup_compression.htm.
