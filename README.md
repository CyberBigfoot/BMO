# BMO — Your Digital Document Companion

BMO is an open-source Windows PDF editor built with **PyQt6** and **PyMuPDF**.
Version **1.5.0** adds an Acrobat-style Print dialog, drag-and-drop Organize pages, a ribbon regrouped with Acrobat's names and keys, and messages and prompts in plain words.
The 1.4 redesign refreshes the light and dark themes, document library and editor.
Searchable recent files, PDF previews, title-bar document tabs, a compact contextual
toolbar and a clearer object inspector make everyday work easier. The application is licensed under
**AGPL-3.0-only**; third-party components retain their own licenses.

This is a development release. See [implementation status](IMPLEMENTATION_STATUS.md)
and [deployment requirements](DEPLOYMENT.md) for supported scope and release checks.

**Updates** are disabled in builds made from this repository by default.
The [update configuration example](DEPLOYMENT.md#download-and-update-notes)
uses placeholder addresses. Release maintainers can configure their own service locally.

> The local **Home** workspace has searchable pinned/recent files, resume points,
> PDF previews and Open, New PDF, Images to PDF and Merge actions. The editor has
> nine task tabs, a single contextual toolbar, a navigation rail and bottom page/zoom controls.

---

## Highlights

- **Home & workspace** — a useful no-document Home screen with pinned/recent
  files with first-page previews, search and sorting, per-file resume position,
  restore-session, drag-and-drop, blank-PDF, merge and image-to-PDF starts.
  Document-only actions disable on Home and until a PDF is
  open; the ribbon supports comfortable/compact density, Focus reading, and
  interface scaling. Page and zoom controls are directly editable.
- **Viewer** — PyMuPDF rendering in an isolated worker process with an
  LRU page cache and tile rendering at extreme zoom (smooth zoom/scroll on
  heavy documents, next page prefetched), single / continuous / two-page
  modes, fit-page / fit-width / custom zoom, night / sepia / high-contrast
  reading modes, presentation mode (F5), pinch-to-zoom, multi-tab documents,
  drag-and-drop PDFs from Explorer, and a Ctrl+K command palette over every
  action. Files changed on disk by other programs are detected with an offer
  to reload; **Read Aloud** (View tab) speaks the document with Windows voices.
- **Text selection** — drag across body text with the Select tool (word
  snapping, double-click selects a word), Ctrl+C / right-click to copy through
  the secure clipboard, and apply highlight / underline / strikethrough
  straight to the selection.
- **Navigation** — thumbnails (drag-to-reorder, multi-select), **Bookmarks**
  (the PDF's outline, as Acrobat and Foxit name it), private **Page marks**
  (`.bmo` sidecar, this computer only), go-to-page, full-text + regex search, and
  each document reopens at the page and zoom you left it at.
- **Existing-content editing** — edit mixed-style paragraphs while preserving unchanged fonts, colors and emphasis; inserted text inherits the adjacent style. Paragraphs reflow and grow as you type, missing letters use the same or closest installed font, and tagged PDFs keep their structure. Text at 0/90/180/270 degrees is supported. Edit the words in a recognized scan on the page itself, or correct only its searchable text. Select images and annotations to move, resize or nudge them, or enter exact geometry in the side panel. Isolated image placements preserve pixels and other uses of a shared image. Text at other angles, right-to-left and Indic scripts, and unsupported compound/inline image edits are rejected.
- **Editing & page tools** (all operate on the *open* document, Ctrl+Z-able):
  merge, split, extract, delete, reorder, rotate, crop, compress/optimize,
  convert (PNG/JPEG/TIFF/SVG/Text/Markdown), flatten, header/footer, watermark,
  Bates numbering.
- **Annotations & review** — highlight, underline, strikethrough, squiggly underline,
  area highlight, insert and replace text, sticky notes, freehand pen (with stylus
  pressure + stroke smoothing), rectangle/ellipse/line/arrow, callout, cloud,
  polygon and polyline, stamps (standard, dynamic with your name and time, Sign
  here, and your own pictures), text boxes, file attachments, links, eraser, and
  distance/area **measurement tools** —
  all stored in the PDF for Adobe compatibility. Exchange comments with Adobe
  reviewers via **XFDF import/export**, or save a Markdown **comment summary**.
  The local **Review List** adds filterable/sortable page, type, author, date,
  status, subject, and note columns, personal Open/In Progress/Resolved state,
  and CSV/Markdown/PDF review exports without sending documents anywhere.
- **Forms** — fill AcroForms, reset, import/export JSON · XML · FDF, create
  fields, and use a searchable Forms workspace with field properties, required
  hints, field navigation, alignment, duplication, and local reusable templates.
  Add detected field candidates, real radio groups and explicit tab order.
  BMO evaluates safe arithmetic calculations and required/number/date rules
  when filling or importing data. These rules currently run in BMO; values
  and field flags remain standard AcroForms, but portable PDF JavaScript is not generated.
- **Productivity** — **OCR** scanned/image pages into a searchable text layer
  (Tesseract), debounced/cancellable search with snippets and page scope,
  **visual compare** (side-by-side, overlay, difference view, changed-page
  navigator, HTML/CSV/PDF reports), edit document
  **metadata**, manage embedded **attachments** (add / extract / delete),
  **extract embedded images**, and **batch-process** a whole folder (compress,
  watermark, encrypt, Bates, OCR, or extract text). Save multistep recipes and
  resume outputs only when hashes match. A redaction-review step pauses until
  you approve a saved PDF with all pending redactions applied.
- **Security** — AES-256 encryption with granular permissions, decrypt,
  permanent two-step redaction (mark → apply), visual signatures, **real
  cryptographic (PKI) digital signatures** — sign with a .pfx/.p12 digital ID
  (or mint a self-signed one in-app) and validate signature chains with
  intact/valid/trusted verdicts — SHA-256 integrity lock/verify, per-document
  audit log, secure clipboard, auto-lock, auto-save, print-time watermark.
- **Printing** — an Acrobat-style Print dialog with a live preview of every
  sheet: printer, copies and collating, paper, grayscale and save-ink; all,
  current, selected or typed pages, odd or even only, reversed; **Size** (fit,
  actual size, shrink oversized, custom scale), **Poster** (tile scale,
  overlap, cut marks, labels), **Multiple** (2–16 pages per sheet, page order,
  borders) and **Booklet** (subset, binding); orientation and two-sided
  printing; documents with or without markups, stamps only or form fields
  only; print as image, page info and a print-only watermark. Choices are
  remembered between prints.
- **Accessibility and standards** — preliminary preflight plus tag-tree editing,
  sibling reading order, alternate/actual text and table-header semantics.
  Basic tagging is available for supported unmarked PDFs. Optional veraPDF
  performs PDF/A and PDF/UA machine validation. A separate image-only PDF/A-2b
  conversion is offered only after veraPDF accepts it; it explicitly discards
  interactive/searchable structures. Human accessibility review is still necessary.
- **Shared review** — optional shared-folder projects with immutable document
  versions, concurrent-version detection, page comments/replies/resolution and
  XFDF export. Ordered certificate-signing requests include invitation/reminder
  drafts, checks on returned incremental signatures and completion records.
  Folder permissions, delivery, reviewer identity and certificate trust are
  externally managed; no hosted signing service or automatic messaging is included.
- **Scan workflow** — grayscale/black-and-white cleanup, orientation correction,
  deskew and before/after previews; per-user, checksum-verified OCR language
  installation; WIA scanner discovery and single-page capture.
- **Reliability** — encryption retained through snapshots and repeated saves,
  transactional file replacement, byte-exact unchanged signed saves, independent
  Windows user-bound protected recovery, and cancellable process-isolated jobs.
  Modified signed PDFs require an acknowledged separate copy.
- **Managed deployment** — administrator policy overrides and local support
  diagnostics without document contents, names, paths or credentials.
- **Convert** — import DOCX/DOC, XLSX and PPTX through installed Office or
  LibreOffice; DOCX has an explicitly limited built-in fallback. Export to
  **Word (.docx)** with layout reconstruction through **Convert → Export to Word**, plus
  PNG/JPEG/TIFF/SVG, text, and Markdown. Recover scanned table candidates via
  OCR and preview them before CSV/XLSX export. Optimization presets downsample
  eligible images with before/after page previews.
- **Merge loose files into one PDF** — combine PDFs, Word documents and
  pictures in any mix, from Explorer's right-click menu without BMO running.
  See [Merge into PDF from Explorer](#merge-into-pdf-from-explorer).

### Where to find tools

- **Build a Packet** on Home accepts PDFs, Word files and pictures. Add or drop files, set a title and optionally OCR scanned pages. Save a packet template to reuse the source list, order, title and OCR setting. Review the page previews, reorder or uncheck pages, and save a separate PDF with clickable contents and bookmarks. Possible blank and duplicate pages stay included until you uncheck them.
- **Forms & Sign → Fill from my profile** stores personal and business contact details locally. Review the proposed mappings, choose values for unfamiliar field names, and apply the selected changes in one undoable edit. On a flat PDF, BMO can create approved text fields from detected boxes and lines.
- **Protect → Check before sharing** inspects a saved file, including pending redactions, annotations, attachments, filled fields and document metadata. Enter phrases to search for, or use text from redactions applied during the current document session. Select a finding to preview the saved page. Images and the contents of attachments require separate review.
- **Search my PDF folders** on Home searches selected folders and their subfolders for a literal phrase. Optional English OCR reads pages without searchable text. Activate a result to open its page. BMO remembers the folder selection and runs each search locally.

| Tab | Groups, in the order you usually use them |
|---|---|
| File | **Open & create** (Open, Create PDF — including Scan to PDF) · **Document** (Save as, Properties, Attachments) · **Copy** · **App** (Settings) |
| Edit PDF | **Change existing** text or images · **Add new** text (real page text), image or link |
| Comment | **Mark up text** (highlight, underline, strikethrough; More markup: insert text, replace text, squiggly underline, area highlight) · **Add comments** (sticky note, text box, stamp, attach file) · **Draw** (pen; shapes, callout, cloud, polygon, polyline) · **Measure** · **Manage comments** (comment list, shared review, XFDF import/export, summary, eraser, flatten) |
| Pages | **Combine & split** (insert pages from a PDF or a blank page, replace pages, split, extract) · **Arrange** (organize pages, rotate, reverse order, delete pages) · **Size & print layout** (crop, booklet) · **Numbering & watermarks** |
| Convert | **Create** (the same Create PDF menu as File) · **Scanned pages** (OCR, clean scans, correct OCR text) · **Export** (Word, tables, more formats, PDF/A copy) · **Optimize & automate** |
| Forms & Sign | **Fill** · **Signatures** (place signature, add initials, sign with certificate, validate) · **Form values** (import, export, reset, flatten) · **Build form** (detect, add fields, field list, rules, tab order) |
| Protect | **Redact** (mark or find, then apply) · **Before sharing** (check, sanitize) · **Passwords** · **Integrity** (document hash and audit log, in one dropdown) |
| Check | **Compare** · **Accessibility & standards** (preflight, tags, PDF/A and PDF/UA validation) |
| View | **Zoom** (including Actual size) · **Page display** (including Rotate view) · **Reading** (colors, read aloud, focus) · **Present** (present, full screen) · **Window** (second view, sidebar, compact ribbon) |

Save, Print, Undo/Redo and Find are in the title bar; Select and Hand are always
at the left of the ribbon; page and zoom controls are in the status bar.
**Find a tool** (`Ctrl+K`) searches command names, descriptions and locations,
and still finds commands by their earlier names (for example *Encrypt* finds
**Add password**). Hover over any command for a one-line explanation. Tabs
scroll on narrow windows; use arrow keys while a tab has focus, or **⋯** for the
current tab's commands. Each group's name shows under its buttons (Compact
ribbon hides it). When a window is too narrow for a whole tab, the less-used
groups fold into dropdowns named for the group, then shrink to icons, before an
everyday group folds, so nothing scrolls out of sight. The status bar's
**Signatures & security** opens signature validation and password details, and
its fit button switches between Fit page and Fit width. **Layers** on the
navigation rail is dimmed for PDFs without layers. The start screen has a button for every way to create
a PDF, so you can scan, convert an Office file or build a packet before opening
a document.

**Comment ▸ Add text box** and **Edit PDF ▸ Add text** are typed on the page: click
or drag where the text goes and type; the box grows as you type, and the panel on
the right sets font, size, alignment and color. Click elsewhere or press Esc to
finish. A text box is a comment; Add text becomes part of the page, and **Edit
text** changes it later. Double-click a text box to retype it. A **Callout** is
typed the same way: drag from the spot it points at to where the text goes.

Drag across text with **Highlight**, **Underline**, **Strikethrough**, **Squiggly
underline** or **Replace text** to mark the words, as in Acrobat; **Area
highlight** marks a box over a picture or a scan. For **Cloud**, **Polygon** and
**Polyline**, click the corners and double-click or press Enter to finish.

The **Stamp** panel is a palette: choose Standard, Dynamic (with your name and the
date and time), Sign here or Custom (your own PNG or JPEG, such as a seal), then
click the page. Each stamp is a PDF stamp comment that other readers show.
**Forms & Sign ▸ Add initials** works like Place signature; click where your
initials go, or drag a box.

**Rotate view** (View ▸ Page display, Ctrl+Shift++ / Ctrl+Shift+-) turns the
display for reading sideways pages without changing the PDF; **Pages ▸ Rotate**
changes the file. **Organize pages** shows every page as a large thumbnail to
reorder, rotate, delete, duplicate, extract, insert or replace them.

With **Select** or **Hand**, click a form field to fill it on the page: type in a
text field, click a check box or radio button to choose it, or pick from a list.
Tab and Shift+Tab move through the fields in tab order, Enter accepts and Esc
restores the original value. Field rules apply as they do in **Fill form**.

With **Select**, click an image or annotation to show handles and its geometry
panel. Drag a corner to resize; hold Shift for proportional resizing. Arrow keys
nudge by 1 point (Shift: 10 points), and **Delete** removes the selection. Esc
cancels a gesture. Right-click a comment to open its note, reply, set its status,
delete it or show its properties; the Comments panel offers the same. Normal
clicks open links; Alt-click selects a link for moving, resizing or changing its
destination.

With **Edit text**, click any outlined text and type. Double-click selects a word
and a third click selects all of that text. The text grows and reflows as you
type. Use the right panel for font, size, bold, italic, color and alignment, which
apply to the selected words or to everything if nothing is selected. Drag the bar
on top of the frame to move the text, or its side handles to change the width.
Click elsewhere, choose **Done** or press Ctrl+Enter to finish. **Cancel** or Esc
restores the original; finished edits support Undo/Redo. If text runs into what is
below it, **Shrink text to fit** appears. Saving includes the current edit.

On a scanned page, click the words you want to change and choose **Make text
editable**. Your words replace the printed ones in a matching font. The scan's own
pixels stay underneath, so use **Mark redactions** on the Protect tab to remove
confidential content. **Correct OCR text** fixes only the hidden searchable words.

Full-window previews in **Detect fields**, **Edit image**, document before/after
reviews and **Compare PDFs** offer zoom buttons, a percentage input, **Fit page**
and **Fit width**. Use Ctrl+mouse wheel to zoom and drag the preview to pan.
Resize or maximize the tool window for more room. Zooming and resizing leave the
document and checked field candidates unchanged.

### Merge into PDF from Explorer

Select any mix of PDFs, Word documents (`.docx` / `.doc`) and pictures in File
Explorer, right-click, and choose **Merge into PDF with BMO** — BMO opens with
the whole selection queued in a dialog where you set the order and the output
name. It works with BMO closed; the same dialog is on **File ▸ Create PDF ▸ Merge
files into PDF…** when it's already running.

Word files are converted with Microsoft Word or LibreOffice when either is
installed and with BMO's built-in renderer otherwise (approximate layout — the
dialog says so rather than letting you assume otherwise). Each source file
becomes a bookmark in the result, and anything unmergeable (a password-protected
PDF, say) is listed instead of silently dropped.

Turn the menu item on or off with **Settings → Add "Merge into PDF" to the
right-click menu**; the installer offers it as a task for all users. It's
registered against the file *types*, so it never takes `.pdf` away from
whatever app you have set as your default.

> **Windows 11:** this is a classic shell verb, so it lives under **Show more
> options** (or Shift+F10) rather than in the short modern menu. Only packaged
> MSIX extensions can appear in the short menu.

### Default PDF reader

BMO registers itself as a candidate `.pdf` handler (per-user at runtime, and
machine-wide via the installer) so it appears under **Open with** and in
**Settings → Apps → Default apps**. On first launch it asks whether you'd like
to make BMO your default reader, and you can re-trigger this any time from
**Help → Set as Default PDF Reader…**.

> Windows 10/11 deliberately prevents apps from silently seizing the default —
> BMO registers itself and opens the Windows confirmation page (deep-linked to
> BMO), where you make the final choice. That's by design, not a limitation of
> BMO.

> **Honest scope notes:** interactive **XFA** forms are out of scope (rare and
> deprecated; BMO edits any AcroForm fields present). Digital signing of
> *encrypted* documents isn't supported yet — remove encryption first.
> Existing text editing supports the cases described above. Broad Acrobat
> parity, arbitrary typography, signature-preserving incremental content edits,
> authenticated remote e-signatures, macOS, web and mobile are not established.

---

## Requirements

- Windows 10 / 11, 64-bit
- Python 3.12+ (developed and tested on CPython 3.13)
- **OCR needs nothing extra.** The OCR engine (Tesseract + Leptonica) is compiled
  into PyMuPDF, and BMO ships the English language data (`assets/tessdata/`), so
  **Convert → Recognize text (OCR)** works offline with no separate engine install.
  Use **Add language** in its dialog to download a pinned model.
  Models are stored in `%LOCALAPPDATA%\BMO\tessdata`.
- Standards validation requires Java and the optional veraPDF CLI. Run
  `python scripts/setup_verapdf.py`; see [DEPLOYMENT.md](DEPLOYMENT.md).

## Run from source

```powershell
# 1. Create and activate a virtual environment
py -3.13 -m venv .venv
.\.venv\Scripts\Activate.ps1

# 2. Install dependencies
pip install -r requirements.txt

# 3. Launch BMO
python main.py            # or:  python main.py "C:\path\to\file.pdf"
```

## Run the tests

```powershell
pip install -r requirements-dev.txt
python scripts/check_definitions.py
python -m pytest -q
python scripts/pdf_benchmark.py --output "$env:LOCALAPPDATA\BMO_Build\validation"
```

The suite is headless (no window needed) and covers the page tools, Bates /
watermark stamping, text-selection geometry, redaction (text is really gone),
encryption round-trips, integrity lock/verify, and the document model's
undo/save behavior.

## Build the executable (PyInstaller)

```powershell
.\.venv\Scripts\Activate.ps1
pip install pyinstaller==6.21.0
python scripts/release_manifest.py --output "$env:LOCALAPPDATA\BMO_Build\release"
python build.py --installer
```

Output: **`%LOCALAPPDATA%\BMO_Build\dist\BMO\BMO.exe`** plus support files.
Builds use a dedicated local directory and never force-close editing sessions.
The Windows version resource and app icon come from `version_info.txt` and
`assets\bmo_icon.ico`.

## Build the installer (Inno Setup)

1. Install **Inno Setup 6** — <https://jrsoftware.org/isdl.php>.
2. Compile the script (GUI: open `BMO_Setup.iss` → *Build → Compile*, or CLI):

   ```powershell
   & "C:\Program Files (x86)\Inno Setup 6\ISCC.exe" BMO_Setup.iss
   ```

Output: **`installer\BMO_Setup_1.5.0.exe`** (version from `BMO_Setup.iss`) — a
single installer that
installs BMO, creates Start-menu / desktop shortcuts, and optionally registers
BMO as a PDF "open with" handler.

## Code signing (recommended)

The workspace has no publicly trusted signing certificate. Development builds
are unsigned. When a certificate is available, use `scripts/Sign-Release.ps1`
to sign the application **before** packaging, then sign the installer. It
requires a timestamp and a valid Windows trust result. Signing does not
promise the absence of reputation prompts. See [DEPLOYMENT.md](DEPLOYMENT.md).

---

## Project layout

```
BMO/
├── main.py                 # entry point (splash → main window; --merge dialog)
├── BMO.spec                # PyInstaller build spec
├── BMO_Setup.iss           # Inno Setup installer script
├── version_info.txt        # Windows version resource
├── requirements.txt
├── requirements-dev.txt    # + pytest for the headless test suite
├── tests/                  # pytest suite (tools, security, selection, state)
├── assets/                 # icons (generated), fonts, splash art, sounds
└── app/
    ├── main_window.py      # QMainWindow and tab orchestration
    ├── viewer/             # canvas, thumbnails, outline, search
    ├── editor/             # annotations, text/image insertion, forms
    ├── tools/              # page mgmt, watermark, header/footer, bates,
    │                       #   crop, compress, convert, flatten, merge_files
    ├── security/           # encryption, redaction, signatures, audit, integrity
    ├── ui/                 # Home, ribbon, theme, title bar, sidebar,
    │                       #   review/forms workspaces, right panel, dialogs
    ├── state/              # document state + undo, settings, recent files
    └── utils/              # paths, sidecar, clipboard, file helpers,
                            #   shell_merge + merge_queue (Explorer verb)
```

User data lives in `%AppData%\BMO\` (`settings.json`, `recent.json`, `logs\`).
The Explorer merge verb rendezvous uses `%LocalAppData%\BMO\merge-queue\`.

## Fonts

The UI targets **Inter** (and **JetBrains Mono** for metadata), falling back to
**Segoe UI** automatically. To bundle the brand fonts, drop their `.ttf` files
into `assets\fonts\` before building — they are picked up at startup.

## Keyboard shortcuts

BMO uses Acrobat's keys wherever Acrobat has one: Ctrl+0 / Ctrl+1 / Ctrl+2 for
Fit page / Actual size / Fit width, Ctrl+D for Properties, Ctrl+Shift+N to go to a
page, Ctrl+Shift+D / I / T to delete pages, insert pages and crop, Ctrl+Shift++ /
Ctrl+Shift+- to rotate the view, Ctrl+L to present, hold Space to pan, and the
single-letter tools V Select, H Hand, Z Zoom area, S Sticky note, U Highlight,
D Draw, K Stamp and X Text box (Settings ▸ Appearance can turn the letters off).
Open `Help → Keyboard Shortcuts` in the app for the full map.

---

BMO: view, edit, review and protect documents locally.
