# BMO data and privacy

Effective September 10, 2026, for BMO 1.2.0.

BMO processes PDFs on your Windows computer. It has no analytics, advertising,
automatic crash-report upload or BMO account system. Its built-in viewing,
editing, OCR, comparison, redaction and certificate-signing engines run locally.
Documents and review data can leave the computer when you choose a shared or
synchronized folder, export/send a file yourself, or use an external application
or storage service. Those services have their own data handling policies.

## Network activity

- Public source builds have no update service by default. In configured builds,
  update checks send the BMO version to the update server, which also sees your
  IP address. Automatic checks can be disabled in Settings or through
  administrator policy. Downloads and installations require your action.
- Open URL downloads from the address you supply. Managed host allowlists are
  checked on every redirect. The remote host sees ordinary request information,
  including your IP address.
- Installing an OCR language downloads the selected pinned model from the
  official Tesseract data repository and verifies its checksum. PDF content is
  not sent to the language host.
- The optional veraPDF setup script downloads its pinned installer. Subsequent
  PDF/A/PDF/UA validation is local. Java and veraPDF are separate installations.
- Following a hyperlink, opening a download page or using a shared folder may
  activate your browser, network filesystem or sync client. Shared review itself
  uses files; invitations and reminders are drafts, never automatically sent.
- Certificate validation currently runs without online certificate retrieval or
  revocation checks. A cryptographically intact signature is not automatically a
  trusted or long-term-valid identity.

## Local storage

Fill profiles contain the contact details you save. BMO encrypts personal and business profiles with its local vault. Folder search remembers the selected folders in settings. Extracted text and search results stay in memory. The sharing check keeps redaction phrases in memory for the open document. A packet template stores its title, source paths and OCR setting in the JSON file you choose.

Settings, recent document paths, reusable form templates, batch recipes and local
activity logs reside under `%APPDATA%\BMO`. Logs can contain document names,
actions, timestamps and local user/machine identifiers. Recipe passwords and
certificate passwords are not saved in preferences or recipe checkpoints.

Independent crash recovery stores modified documents under the BMO recovery
folder. New checkpoints are protected by Windows DPAPI for the current Windows
user; existing PDF password protection is also retained. Legacy recovery files
from earlier versions can still be read. Recovery is separate from optional
autosave, which may save eligible named documents over their originals.

OCR models and optional validation tools use `%LOCALAPPDATA%\BMO`. Temporary
working files may contain decrypted content during Office conversion, standards
validation or editing. Use an appropriately protected Windows profile and disk.
Application process isolation is not a security sandbox.

PDF annotations are stored in the PDF. Bookmarks, personal review state and other
sidecar metadata can be stored beside a document. Exported batch outputs and
checkpoints stay in the output folder you choose. Shared-review project folders
contain PDF versions, comments, self-reported reviewer names, signing requests
and completion records. Folder permissions and synchronization determine who can
access them; BMO does not encrypt an entire review project automatically.

Support diagnostics are saved locally and exclude document contents, names,
paths, usernames and credentials. BMO never sends the diagnostic file itself.
Uninstalling BMO retains user documents and profile data. Profile data and shared
projects should be removed separately only when you intend to discard them.

For questions, visit the [BMO project](https://github.com/CyberBigfoot/BMO).
Keep private documents and personal information out of public issues.
