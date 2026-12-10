# Acrobat competitor implementation — BMO 1.4.1

The original review in BMO_REVIEW.md is the baseline. This records the delivered
Windows implementation and its practical limits, not full Acrobat parity.

## Delivered

- [x] Empty title-bar space supports window dragging and double-click maximize/restore across theme changes; document tabs retain selection and reordering.
- [x] Approved light/dark visual refresh: searchable recent-file library with memory-only PDF previews and pins; title-bar document tabs and file actions; bottom page/zoom controls; navigation rail and clearer object properties.
- [x] Nine task-based tabs with one-row command groups, a More menu, tool descriptions, keyboard/overflow navigation and command search showing each menu location. Signatures are together with forms; OCR and batch jobs are together under Convert.
- [x] Direct rotate/delete for supported isolated image placements with Undo; shared placements and original image pixels remain intact. Tagged and unsupported compound content retain safeguards.
- [x] Mixed-style paragraph editing with style inheritance, preserved font/color/emphasis, box reflow and cardinal text rotations. Preview and failure checks run before replacing the original.
- [x] Image/annotation/link selection, resize handles, exact geometry, keyboard nudging and Escape cancellation. Isolated shared-image placements retain original pixels and other placements; annotation appearance survives movement.
- [x] Reproducible public-document validation using a six-page IRS form and a 41-page NASA publication. Includes save/reopen, field values, real OCR/redaction, watermark/sanitize and the Qt print-to-PDF path. See VALIDATION.md for coverage and limits.
- [x] Sanitization handles usage-rights permission arrays, and form filling updates only changed fields to avoid unnecessary appearance rewrites.

- [x] Encryption survives snapshots, editing, undo and repeated saves, including the original owner credentials.
- [x] Transactional saves validate output and keep the live document usable after file replacement failure.
- [x] Cryptographic signature and permitted-change validation; byte-exact unchanged signed saves; acknowledged separate copies for invalidating edits.
- [x] OCR adds a text layer while preserving original document structures, including metadata, bookmarks and attachments. Mixed typed/scanned pages are included by default; existing words are masked to avoid duplicate text.
- [x] Rendering, search and long document jobs run in isolated, cancellable processes; Windows jobs contain owned subprocess lifetimes.
- [x] Independent recovery defaults, DPAPI-protected contents, atomic per-document indexes and active-session exclusion.
- [x] Supported existing text/image editing with preview, font/glyph/overflow checks and undo; invisible OCR correction.
- [x] Workflow tabs; persistent Save/Undo/Redo/page/zoom controls; visible tool search; named controls and actionable document health.
- [x] Comparison aligns inserted/deleted/moved pages, highlights word changes, filters margins/tolerance and runs in a cancellable worker.
- [x] Form candidate detection, real radio groups, explicit tab order, safe calculations, required/number/date validation and separate filling/design workflows. Flat forms offer typing, detection and manual field creation instead of an empty dialog.
- [x] Scan cleanup/deskew/orientation previews, pinned language downloads, OCR correction and single-page WIA capture.
- [x] Image optimization presets with previews; DOCX/DOC/XLSX/PPTX import through available engines; OCR-assisted table candidates and CSV/XLSX export.
- [x] Tag-tree and reading-order editing, alternate/actual text and table semantics; real optional veraPDF validation; verified separate image PDF/A-2b copies.
- [x] Saved multistep batch recipes, per-file checkpoint/resume hashes and explicit pause/approval for redaction review.
- [x] Optional shared-folder review, immutable versions, fork/conflict detection, comments/replies/resolution, XFDF export and ordered certificate-signing coordination with invitation/reminder drafts and completion records.
- [x] Focused editing/forms/scan/standards/health controllers and duplicate-definition CI checks.
- [x] Consistent bold blue-and-white document branding across the title bar, splash and application/installer icons; AGPL-3.0-only application license, dependency inventory/notices, source archive generation, managed preferences and private diagnostics.
- [x] Reusable synthetic corpus, 500-page measurements, native UI checks and large-font layout captures. See VALIDATION.md.
- [x] Copy Text enters selection mode and preserves existing selections; inserted images can be dragged with Undo; validated web/email and internal PDF links open by clicking.
- [x] Visible watermark and redaction result previews; OCR region redaction repairs legacy transparent-image placeholders and removes covered interactive content. Sanitize walks nested PDF actions, attachments and metadata and validates selected categories before committing.
- [x] Large-font control sizing, numeric-input padding, color buttons, search-header height and scrollable dialog sizing corrected.

## Scope limits

Existing text editing requires untagged blocks with consistent cardinal direction
and reusable fonts with the required glyphs. Mixed font/color/size runs are
supported; arbitrary angles, complex shaping and source-document-wide reflow are
not. Inserted images with isolated placement streams can be moved and resized
while preserving shared image resources.
Other image replacement/editing requires independent, untagged raster resources;
unsupported compound or inline image content is rejected.

When a redaction crosses vector artwork, BMO removes the intersecting source
paths and preserves the unmarked appearance using a scrubbed rendering at up to
300 DPI (subject to a 40-megapixel limit). Text outside the marks remains
searchable, but the affected page's visible artwork has raster resolution.
Sanitize removes the selected active content, attachments and document metadata;
ordinary comments, visible page content and form values remain unless redacted.

Unchanged signed files and additional certificate signatures preserve prior
signed bytes. Other signed-document edits use a separate copy; general
signature-preserving incremental annotation/form editing is not delivered.

Form rules run in BMO when filling or importing; portable PDF JavaScript and XFA
are not included. Scanner capture is one page at a time. Office conversion
fidelity depends on the installed engine and the document. Table/OCR results
need user review.

Basic tagging is limited to supported unmarked PDFs, and human remediation is
necessary. Nested form content is rejected by automatic tagging. Machine
PDF/UA validation cannot establish usability. The PDF/A converter creates page
images and explicitly discards searchable/interactive/security structures; the
original remains open separately.

Shared review uses a folder or existing storage sync service. Folder access,
identity verification and delivery are externally managed. Drafts are never
sent automatically. There is no authenticated hosted e-signature service,
trusted completion audit trail, online revocation/LTV or automatic reminder
service. Event conflicts on eventually consistent storage require review.

## External release work

- Obtain a publicly trusted code-signing certificate; verify timestamped signatures on the executable and installer.
- Audit and supply complete corresponding source/build inputs for all shipped copyleft/native components. The generated application ZIP and source links alone do not establish completeness.
- Validate installation/upgrade/uninstall on clean Windows machines, representative customer PDFs, printing, physical DPI configurations and assistive technology.
- Choose and provision a provider before offering authenticated remote signing and delivery.
- Validate additional operating systems before making macOS, web or mobile availability claims.

These external items remain open. The local build is suitable for development
review and testing; it should not be marketed as a fully verified Acrobat Pro replacement.
