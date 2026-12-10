# Validation record — BMO 1.4.1

September 15, 2026. Windows 11; Python 3.13.11; PyMuPDF 1.27.2.3.

## 1.4.1 title-bar dragging fix

- Reproduced the reported immovable-window behavior with mouse events aimed at the actual empty document-tab strip. Before the fix, the window position stayed unchanged during a drag. The tab bar consumed mouse input outside its tabs in both themes.
- Empty-strip presses, moves, releases and double-clicks now reach the existing title-bar window controls. The event filter survives theme restyling and leaves clicks/drags on document tabs and buttons to those controls.
- The initial focused check passed **4 tests** in **16.58 seconds**. It covers repeated light/dark switching with and without a document, double-click maximizing, dragging down to restore, subsequent movement and tab close behavior. The checks use offscreen Qt mouse dispatch; they are not a physical multi-monitor test.
- The final title-bar, visual-refresh, window-layout and version subset passed **21 tests** in **128.99 seconds**. Mouse-driven tab selection/reordering and the Home button keep their original behavior and do not move the window; the isolated tab-interaction check also passed in **4.52 seconds**.
- Source compilation and duplicate-definition checks passed.
- The clean PyInstaller build completed in approximately **200 seconds**. All **144 application modules**, the entry point, core resources and SVG icons matched the source. The executable reports file/product version **1.4.1.0**.
- The packaged runtime check passed in **3.52 seconds**, covering encrypted saves, worker processes, text editing/outlines, bundled OCR, redaction, watermarking, sanitization and shared-image transformations.
- Inno Setup produced `installer/BMO_Setup_1.4.1.exe` in **77.453 seconds** (110,131,123 bytes). This is an unsigned development installer; the running app was not replaced and clean-machine installation was not tested.
- The corresponding source backup is `installer/release-1.4.1/BMO-source-1.4.1.zip`. Source-archive verification checks every entry against the workspace and validates ZIP integrity. SHA-256 sidecars, `installer/SHA256SUMS-1.4.1.txt` and the verification receipt accompany the release; logs are under `installer/release-1.4.1/validation`.

## Previous release: 1.4.0

September 14–15, 2026. Windows 11; Python 3.13.11; PyMuPDF 1.27.2.3.

## 1.4.0 visual refresh

- Implemented the user-approved light/dark editor and start-page designs in native Qt widgets. Actual application captures use six synthetic three-page PDFs and an isolated temporary profile. No customer PDFs or live preferences were used.
- `scripts/validate_visual_refresh.py` captures both themes at 1600×1000 and the editor/Home at 1366×768 and 900×650 (100% text), plus 1366×900 (200% text). Visual review corrected the properties-panel width, title-bar height, checkbox focus styling and responsive Home action layout. The inspector scrolls vertically at large text sizes.
- `scripts/ui_validation.py` checked all nine contextual toolbars at 100% and 200% text: no vertically clipped visible tool buttons. Hidden copies of file actions, which now live in the title bar, are excluded from this measurement. Keyboard navigation reveals the final task tab at 900 pixels. Content-edit dialog action buttons remain within the dialog at 100/125/150/200%; large dialog forms scroll. These are offscreen Qt checks, not physical-monitor DPI, screen-reader or clean-machine installation tests.
- The initial home/navigation/window/visual-refresh subset passed **31 tests** in 152.60 seconds. Source compilation and duplicate-definition checks passed after the final layout refinements.
- Full regression suite: **306 passed**, one upstream deprecation warning, in **438.74 seconds** while the visual checks were running. Coverage includes Home search/filter/sort, document-tab movement and close, returning from Home without losing page/tool state, focus/presentation chrome, image rotate/delete/Undo, shared-image preservation, encrypted-preview exclusion and version consistency.
- The final visual-refresh and large-font inspector subset passed again: **8 passed** in **61.28 seconds** after the title-bar, panel-width, icon and checkbox-focus refinements.
- The packaged **1.4.0** executable passed its runtime self-test in **4.65 seconds**, including encrypted saves, spawned workers, text editing/outlines, bundled English OCR, OCR redaction, watermarking, sanitization and shared-image movement/resizing. Its Windows file/product versions are **1.4.0.0**.
- The clean PyInstaller build completed successfully in approximately **326 seconds**. The build verifier confirmed all **144 application modules**, the entry point, core resources and SVG icons against the current source; this verification passed again when work resumed before compiling the installer.
- Inno Setup produced `installer/BMO_Setup_1.4.0.exe` successfully in **83.078 seconds** (110,110,494 bytes). The installer is an unsigned development build. Installation over the user's live app and clean-machine installation were not performed.
- The source backup is `installer/release-1.4.0/BMO-source-1.4.0.zip`. SHA-256 sidecars and `installer/SHA256SUMS-1.4.0.txt` cover both release artifacts. Source-archive verification checks ZIP integrity and byte-for-byte agreement with workspace files. The verification receipt, build/runtime/test reports and actual screenshots are retained in `installer/release-1.4.0/validation`.

## Previous release: 1.3.0

## 1.3.0 navigation, editing and reliability checks

- Full regression suite: **298 passed** in 88.76 seconds, with one upstream oscrypto datetime deprecation warning. The final navigation/content/forms/layout/version/interaction subset passed again: **61 passed** in 124.05 seconds while other validation jobs were running. After the last layout changes, the navigation/window subset passed **22 tests** in 71.16 seconds and the added large-font inspector overlap test passed in **11.95 seconds**.
- Mixed-style replacement preserves unchanged fonts, colors and emphasis, including bold blue text and italic runs at 0/90/180/270 degrees. Glyph/overflow guards and original-document preservation remain covered.
- Shared image movement/resizing retains original image digests and other placements. Annotation movement preserves the rendered appearance of line, ink and free-text fixtures. Canvas checks cover selection handles, resizing, nudging, cancellation and Undo.
- Navigation checks verify tab order, command locations/descriptions, persistent Select, keyboard tab changes and search results showing menu locations. Isolated offscreen Qt captures cover all nine tabs at 100% and 200% application font sizes, with dialog captures at 100/125/150/200%. Keyboard navigation reveals the last tab in a 900-pixel-wide window. The complete edit preview stays visible while its form scrolls independently; the object inspector has explicit control minimums and hides old controls before replacing them. These are not physical monitor DPI or screen-reader tests.
- The expanded source runtime check passed in **14.71 seconds**, including mixed-style replacement and shared-image resizing as well as encrypted saves, spawned workers, OCR, redaction, watermarking and sanitization. Compilation and duplicate-definition checks passed.
- The packaged 1.3.0 executable passed the expanded runtime check in **4.90 seconds**. All **142 application modules**, the entry point and core resources matched the final source, including the last inspector layout fix. PyInstaller completed its clean application build successfully.
- Inno Setup produced `installer/BMO_Setup_1.3.0.exe` successfully in **104.266 seconds**. Release finalization resumed after an interruption: the build verifier again confirmed all 142 application modules, the entry point and core resources against the current source. SHA-256 sidecars accompany the installer and `installer/release-1.3.0/BMO-source-1.3.0.zip`; `installer/SHA256SUMS-1.3.0.txt` lists both artifacts. The source ZIP was checked for integrity and byte-for-byte agreement with its workspace files. Validation reports are retained under `%LOCALAPPDATA%/BMO_Build/validation/1.3.0`, with build/runtime logs copied into `installer/release-1.3.0/validation`. Installation into the user's live app was not performed.
- `scripts/validate_public_documents.py` passed in **52.95 seconds** during concurrent validation. Public samples were the [six-page IRS W-9](https://www.irs.gov/pub/irs-pdf/fw9.pdf) and [41-page NASA Artemis I press kit](https://www.nasa.gov/wp-content/uploads/static/artemis-i-press-kit/img/Artemis%20I_Press%20Kit.pdf). Source hashes and per-document results are recorded in the JSON report; original inputs were unchanged.
- All **47 pages** matched their original 54-DPI render hashes after save/reopen; outlines and canonical field names survived. Poppler independently rendered first-page outputs. The W-9's saved test value agreed in both the canonical field dictionary and widget, including after sanitization. A rasterized copy underwent real OCR, text extraction, name-only area redaction, sanitize and save/reopen while retaining more than 100 other words. The NASA copy retained a visible watermark on every page after sanitize/save/reopen. The application's Qt print path rendered the first page of each document to a test PDF; no physical printer was used.
- The public samples are not error-free conformance fixtures: the original W-9 has structure-tree errors and missing xref objects 1074/1077, and pypdf reports a trailer-size mismatch in the NASA input. Stage-by-stage diagnostics confirmed that form filling and sanitization did not introduce the W-9 warnings. These checks establish the workflows above, not comprehensive tag/signature or Acrobat interoperability validation.

## Previous release: 1.2.1

September 10, 2026. Windows 11; Python 3.13.11; PyMuPDF 1.27.2.3.

## 1.2.1 regression and security checks

- Full regression suite: **282 passed** in 149.40 seconds. One upstream oscrypto datetime deprecation warning. After the final control-sizing and sanitization adjustments, the relevant interaction/OCR/layout/home/forms subset passed again: **46 passed** in 28.66 seconds.
- Copy Text after real OCR uses the same selection path as Comment > Select, changes out of editing mode, and copies either the existing selection or the page. The four supplied error screenshots were unavailable, so their exact error wording could not be reproduced.
- OCR area redaction preserves pixels outside the mark and removes covered text on pages rotated 0/90/180/270 degrees. A legacy OCR fixture reproduces the full-page black-out caused by transparent replacement images; the repair removes those placeholders before applying redaction. New OCR output no longer creates them.
- Redaction removes covered form fields, annotation contents and links. Crossing vector paths are removed from the underlying PDF while a scrubbed rendering preserves their appearance outside the mark. Tests inspect saved text, image pixels and source drawing objects, not only the preview.
- Inserted-image movement preserves original image pixels and other placements of shared image resources. Rotated-page movement, canvas dragging and Undo passed.
- Link hit testing and actual Qt mouse clicks reached the browser-opening handler at 0/90/180/270 degrees. The link subset passed again: **8 passed** in 4.15 seconds. URI validation rejects unsafe schemes. Browser launching was stubbed in these tests, so no external browser was opened.
- Text watermark placement passed on cropped/rotated pages, including corners. Both watermarking and redaction now require reviewing the actual before/after document before committing.
- Sanitization fixtures contain nested JavaScript, additional/open actions, launch actions, XMP/document metadata and attachments in both name trees and annotations. Saved objects and decoded streams were inspected to confirm that the selected secrets/payloads were removed. Page appearance, OCR text, safe web links, form values and multiple outline entries survived; category opt-outs and Undo passed.
- The extended source runtime check passed in **8.74 seconds**, exercising encryption, spawned workers, text editing/outlines, bundled English OCR, OCR area redaction, watermarking and sanitization.
- Python compilation and duplicate-definition checks passed.
- The packaged 1.2.1 executable passed the same runtime checks in **4.12 seconds**. All **138 application modules**, the entry point, English OCR model, branding assets and core release resources matched the current source. Packaging initially encountered a read-only directory in the prior generated distribution; clearing that generated output with the build helper allowed packaging to complete.
- Inno Setup successfully produced `installer/BMO_Setup_1.2.1.exe` (107.70-second compile). A SHA-256 sidecar records the resulting installer. The source archive and dependency inventory were refreshed after the final changes. Installation into the user's live app was not performed.

## Earlier checks retained from 1.2.0

- Full regression suite: **256 passed** in 99.56 seconds. One upstream oscrypto datetime deprecation warning.
- OCR regression covers mixed typed/scanned pages, repeat recognition without duplicate words, blank pages and explicit skipping. Existing appearance differs by at most one antialiasing intensity level on the mixed-page fixture.
- The real OCR action passed in an isolated Qt test profile through the worker, result application, Undo and Redo. Flat-form choices and interactive field entry/apply/undo passed; form dialogs and the refreshed title-bar icon were rendered and visually inspected.
- Duplicate module/class definitions: none. Python compilation checks passed.
- Real veraPDF rejects an ordinary PDF and accepts the generated PDF/A-2b archive, including after DocumentState Save As.
- Native UI: existing paragraph selection, replacement preview, Apply, Undo and document health checked on a synthetic PDF.
- Actual installed Microsoft Excel and PowerPoint converted synthetic XLSX/PPTX files to readable, one-page PDFs.
- WIA discovery found a Brother HL-L2380DW. Physical paper capture and feeder operation were not tested.
- Cancellation test verified that a Windows PDF worker and its owned child process exit together.
- Packaged startup diagnosis identified an unrelated Poppler ICU DLL collected from the build machine's PATH. Removing that incompatible library passed the packaged encryption, worker, text-editing and OCR checks. The build now restricts DLL discovery and rejects dependencies outside the project/interpreter/Windows directories; CI and Clean Export run the packaged smoke check.
- The subsequent clean build passed the packaged runtime check in 6.94 seconds. All 135 embedded application modules, the entry point, OCR model, branding assets and core release resources matched the current source.

## Synthetic corpus baseline (1.2.0)

One warm local process; first-page renders at up to 1000 pixels wide. Concurrent builds and tests may affect timings. These are engine measurements, not Acrobat comparisons.

| Case | Pages | Open ms | First render ms | Save ms | Round trip |
|---|---:|---:|---:|---:|---|
| text_catalog_annotations | 1 | 8.75 | 4.55 | 70.42 | pass |
| aes256 | 1 | 153.9 | 3.63 | 166.42 | pass |
| tagged | 1 | 74.81 | 4.98 | 98.9 | pass |
| scan | 1 | 34.32 | 37.93 | 47.23 | pass |
| mixed_scan_text | 2 | 30.77 | 53.18 | 41.88 | pass |
| rotated_cropped | 1 | 74.68 | 2.17 | 78.66 | pass |
| forms_calculations | 1 | 65.38 | 4.13 | 75.83 | pass |
| signed | 1 | 66.14 | 4.03 | 69.42 | pass |
| mixed_sizes_drawing | 3 | 36.37 | 3.16 | 57.84 | pass |
| subset_multilingual | 1 | 37.05 | 6.23 | 40.85 | pass |
| large_500_pages | 500 | 56.43 | 6.01 | 436.97 | pass |

Peak working set of the benchmark process: 119.86 MB. This excludes the full desktop UI and independently running workers.

## UI measurements

The earlier 1.2.0 isolated headless Qt run took 5.96 seconds to import/build/show the window, followed by 2.49 seconds from open to the first worker image. Python launch and the splash delay are excluded. These timings were collected during other development activity.

Layout captures cover a 1366×768 window with 100%, 125%, 150% and 200% application font scaling. Apply/Cancel remained visible; long content scrolls. The offscreen test explicitly loads Windows fonts. It is not a physical monitor DPI or assistive-technology test.

The 1.2.1 captures add the Home ribbon, Watermark and Sanitize dialogs. Large-font search fields, numeric/combo inputs, color labels and dialog footers were inspected after correcting their sizing and padding. This run used isolated offscreen Qt windows, not the user's live editing session.

## Release checks still outside this run

No clean-machine installation/upgrade/uninstall test, physical printing, screen-reader audit, real-customer corpus, independent Acrobat/Foxit comparison, macOS/web/mobile validation, trusted installer signing, or hosted signing-service verification is claimed. Native dependency corresponding-source completeness still needs a release audit.
