# Changes

## 1.5.0 — December 1, 2026

**Windows installer made with OnlyCyber Setup.** `python build.py --onlycyber` compiles the same `BMO_Setup.iss` with OnlyCyber Setup instead of Inno Setup. The 1.5.0 installer is about 143 MB, up from 110 MB, because OnlyCyber compresses with Deflate rather than LZMA2. OnlyCyber can't close a running BMO, so setup stops with a file-in-use error and rolls back if BMO is open. It installs over an Inno-installed 1.4.x in the same folder, under the same uninstall entry. It can't read Inno's uninstall log, so it replaces it, and files that only 1.4.x installed stay behind after a later uninstall.

**Error messages in plain words.** A message used to say what failed and then show the library's text, such as "Could not open the document: code=2: cannot open document" or "[Errno 13] Permission denied". Now it says what didn't happen and why, in words you can act on:
- "The file is damaged, or it isn't the kind of file its name says."
- "BMO isn't allowed to use this file. Close it in any other program that has it open…"
- "The disk is full. Free up some space, or save somewhere else."
- Similar sentences cover missing files, passwords, low memory and unreachable web addresses.

BMO's own explanations are shown as before. The technical text is written to `errors.log` in BMO's logs folder for support. 88 messages, the status bar, and several labels and previews changed.

**Find a tool has a close button.** The Find a tool window (Ctrl+K) had no title bar, so the only way out was Esc, which the window didn't mention. It now has a title and a ✕ button. A line at the bottom names the keys (↑ ↓ to choose, Enter to use, Esc to close), and clicking anywhere outside it closes it, as a menu does. The search box has a clear button.

**A Print dialog with Acrobat's options.** Print (Ctrl+P) now opens one window with the settings on the left and a live preview of every sheet on the right. It replaces Qt's stock preview, which had three options.

- **Printer:**
  - Choose the printer, copies and Collate, and the paper.
  - **Print in grayscale** and **Save ink/toner**.
  - **Page setup…** for the paper tray and margins.
- **Pages to print:** all pages, the current page, the selected thumbnails, or a typed range such as `1-3, 8`. **Odd or even pages only** and **Reverse pages**.
- **Page sizing & handling**, as in Acrobat:
  - **Size:** Fit, Actual size, Shrink oversized pages, or a custom scale.
  - **Poster:** tile scale, overlap, cut marks, labels, and *Tile only large pages*.
  - **Multiple:** 2, 4, 6, 9, 16 or a custom number of pages per sheet, page order, and page borders. In Auto orientation, BMO turns the paper whichever way prints the pages larger.
  - **Booklet:** both sides, front only or back only, and left or right binding. Booklets print landscape, with two-sided short-edge printing switched on when the printer can.
  - Orientation (Auto, Portrait, Landscape) and **Print on both sides** (long or short edge). It says when a printer can't print on both sides.
- **Comments & forms:** Document and markups, Document, **Document and stamps**, or Form fields only. **Summarize comments…** is in the same box.
- **More options:**
  - **Print as image** at 150, 300 or 600 dpi.
  - **Page info**: file name, page and date under each page.
  - **Watermark text** for this print only. The default still comes from Settings.
- The preview has Previous/Next buttons, and a line saying how many sheets will print, for example "8 pages on 2 sheets of Letter paper, both sides".
- BMO remembers your choices for the next print.

**Every prompt asks a question in words.** The remaining 36 input prompts that had one-word labels such as "Action:", "Label:", "Page:" or "Container role: Sect" now say what they want and give an example where it helps. *Search & redact* asks once, in a small window with a *Find a pattern instead* checkbox, instead of a text box followed by "Treat the input as a regular expression?".

**Drag pages to reorder them, and plainer words everywhere.** These are the changes from the [December 1 usability audit](BMO_UX_AUDIT_2026-12-01.md). No command was removed.

- **Dragging pages works** in Organize pages and in the Pages sidebar. Every drop used to be refused. A blue bar shows where the pages will land. Several selected pages move together and stay selected afterwards, and the list scrolls when you drag near its edge. Each move is one Undo step.
- **Drop PDFs into Organize pages** from Explorer to insert them between pages. Organize pages also shows what is selected, and its size slider now responds to clicks and arrow keys.
- **The thumbnail menu acts on the pages you chose.**
  - **Split document here** splits before the page you right-clicked; it used to use the current page.
  - **Move one place earlier / later** (was Move up / down) and **Move to page number…** move every selected page, not only the first.
  - Delete is dimmed when every page is selected.
- **Export pages as images** asks for all pages, the current page, or the selected pages. It used to export only the current page. Formats and sharpness are described in words.
- **Every small ribbon icon has a name.** A group that has shrunk to an icon shows a short name under it: Draw, Measure, Manage, Numbering, Form data, Build form.
- **One name per command, inside the dialog too:**
  - Combine files opens "Combine files", with a **Combine** button.
  - Add password opens "Add password", with an **Add password** button.
  - Reduce file size opens "Reduce file size", with four described choices.
  - Insert pages from PDF asks where the pages should go, starting with "After page N".
- **Plain settings:**
  - Watermark positions and sizes are in words, and only the rows that apply are shown.
  - Header & footer adds page numbers, dates and file names with buttons.
  - Compare uses Older and Newer version and keeps its fine-tuning under More options.
- **Messages are titled with the task** (Open PDF, Save, Extract pages…) instead of "BMO". Common ones say what to do next.

**Polish an Acrobat or Foxit user notices.** These are the Priority 3 changes from the [November 30 UX audit](BMO_UX_AUDIT_2026-11-30.md). No command was removed.

- **Group names under the ribbon buttons** in comfortable density, as in Office and Foxit. Compact density hides them for a shorter ribbon. A long name is shortened instead of widening its group.
- **Status bar.** *Document health* is now **Signatures & security**, the name of what it opens. Signature and password facts are listed first. The **Fit page** button switches to **Fit width** once the page is fitted, so one button covers both fits. The zoom box still lists both.
- **Layers** is dimmed on the navigation rail when the PDF has no layers. A PDF without layers leaves the Layers panel for Pages.
- **Stamps** are picked from a palette in the Stamp panel, then placed with a click, with no prompt:
  - **Standard** business stamps, now in their usual colors (green Approved, red Void).
  - **Dynamic** stamps carry your name and the date and time. The name is set in the panel.
  - **Sign here** banners: Sign here, Initial here, Witness, Accepted, Rejected.
  - **Custom** stamps from your own PNG or JPEG pictures, such as a seal or logo. BMO keeps a copy in its stamp library.

  Every stamp is a real PDF stamp comment that other readers show. A checkbox applies one color to all stamps instead of each stamp's own.
- **More comment types:**
  - **Comment ▸ Mark up text ▸ More markup**: **Insert text** (a caret holding the new text), **Replace text** (the old words struck through, grouped with a caret holding the replacement), **Squiggly underline** and **Area highlight**.
  - **Comment ▸ Draw ▸ Shapes**: **Callout** (a text box with an arrow, typed in place), **Cloud**, **Polygon** and **Polyline**. Click the corners, then double-click or press Enter. Backspace removes a corner and Esc drops the shape.
  - **Comment ▸ Add comments ▸ Attach file**: embeds a file in a paperclip comment. Right-click the comment to save the file.
- **Text markup by dragging.** Highlight, Underline, Strikethrough, Squiggly underline and Replace text mark the words when you drag across text, as in Acrobat. A drag that starts beside the text still marks a box.
- **Readable panel.** The saved-styles box has the panel's full width (it was cut off as "Apply saved pres"), with **Save this style…** below it.
- **Add initials** sits beside **Place signature** on Forms & Sign. It uses the same dialog, filled in with your initials. With either one, a click places a box sized for initials or a signature.
- **Folding.** Less-used groups shrink to icons before an everyday group folds. Mark up text and Add comments stay open on Comment, and Fill and Signatures stay open on Forms & Sign.

**Acrobat's keys, names and tools.** These are the Priority 2 changes from the [November 30 UX audit](BMO_UX_AUDIT_2026-11-30.md). No command was removed; renamed commands are still found by their earlier names.

- **Acrobat's shortcuts.**
  - Zoom: Ctrl+0 Fit page, Ctrl+1 **Actual size** (new), Ctrl+2 Fit width.
  - Commands: Ctrl+D Properties, Ctrl+Shift+N Go to page (Ctrl+G still works), Ctrl+Shift+D / I / T Delete pages / Insert pages / Crop, Ctrl+L Present, Ctrl+H Focus.
  - Single-letter tools: V Select, **H Hand** (H was Highlight), Z Zoom area, S Sticky note (N still works), U Highlight, D Draw, K Stamp, X Text box. **Settings ▸ Appearance** can turn the letters off.
  - Hold **Space** to pan with any tool.
- **Rotate view** (View ▸ Page display, Ctrl+Shift++ / Ctrl+Shift+-) turns the display without changing the PDF. Pages still scroll downward.
- **Continuous scrolling** is the default page display for new installations. Existing settings are kept; change them in Settings ▸ Page display.
- **Text is typed on the page.**
  - **Comment ▸ Add text box**: click or drag, then type. The box grows as you type, and the right panel sets font, size, alignment and color. Double-click a text box to retype it in place.
  - **Edit PDF ▸ Add text** (new) writes real page text, as Acrobat's Add Text does; Edit text changes it later. "Add text here" from Edit text does the same.
  - **Type on form** now shows as active while the text box tool is.
- **Check** replaces the Review tab (Compare, Preflight, Tags, Standards). **Shared review** moved to Comment ▸ Manage comments. "Review" still selects the tab from scripts.
- **Combine files…** (was Merge files into PDF…), with the same Create PDF menu also on the Convert tab. **Build a Packet** is described as combining with a contents page.
- **Delete pages…** (was Delete page) asks which pages, filled in with the selected thumbnails or the current page. **Replace pages…** swaps pages for pages of another PDF, keeping their positions.
- **Organize pages** shows every page as a large thumbnail. Drag to reorder, or rotate, delete, duplicate, extract, insert and replace the selected pages, with a size slider.
- **Protect ▸ Integrity** is one **Hash & audit log** dropdown.
- **Everyday groups fold last** in a narrow window: Arrange (Organize, Rotate, Delete pages) on Pages, Export (Export to Word) on Convert, and Page display (including Rotate view) on View.
- **Distinct icons.** Shield, T, image, list and lock icons each stood for six or more commands. Now each icon is shared only by close variants, such as JSON, XML and FDF export.

**Works the way Acrobat and Foxit users expect.** These are the Priority 1 changes from the [November 30 UX audit](BMO_UX_AUDIT_2026-11-30.md). No command was removed.

- **Fill forms on the page.** With Select or Hand, click a field and type. A check box or radio button toggles with one click, and a list opens its choices. Tab and Shift+Tab move through the fields in tab order, Enter accepts, and Esc restores the original value. Field rules and calculations apply as in **Fill form**. Saving includes the field you are typing in, and each field is one Undo step.
- **The ribbon fits the window.** When a tab is too wide, its groups fold from the right into dropdowns named for the group, then shrink to icons. Nothing scrolls out of sight. A folded group is highlighted when its tool is active. **Signatures** now comes right after **Fill** on Forms & Sign.
- **Delete and reply to comments.** Select a comment, link or image and press **Delete**. Right-click a comment for **Open note**, **Reply**, **Set status**, **Delete** and **Properties**. The object panel and the Comments panel offer the same actions, and Delete in the Comments panel removes the selected rows in one Undo step. Replies are standard PDF replies that Acrobat shows in the same thread. You can now add a note to a highlight.
- **File, not Home.** The ribbon's first tab is now **File**, because **Home** is the start screen. Its groups are **Open & create** and **Document**. Scripts can still select it as "Home".
- **Bookmarks are the PDF's bookmarks.** The outline panel is now **Bookmarks**, which is Acrobat's and Foxit's name for it. BMO's private, this-computer-only marks are **Page marks**, and the panel says they are not saved in the PDF.

**Tools are easier to find.** Every ribbon group is now named for a step in a job, and each command has one home. No command was removed.

- Groups follow the order work is done: Redact is *mark or find, then apply*; Forms & Sign is *Fill, Form values, Build form, Signatures*; Pages is *Combine & split, Arrange, Size & print layout, Numbering & watermarks*.
- One name per command. *Review list* and *Comment list* were the same command; it is now **Comment list** on the Comment tab, and the sidebar panel is **Comments**. Labels match the tool hints: **Strikethrough**, **Sticky note**, **Draw**, **Eraser**.
- Plainer labels: **Add password** / **Remove password** (was Encrypt / Remove password protection), **Add image**, **Insert pages from PDF…** (was Merge, easily confused with Merge files into PDF), **Reverse order**, **Reset form**, **Import data**, **Field list**, **Flatten comments**, **Import/Export comments (XFDF)**, **Scan to PDF…** (now under Home ▸ Create PDF, since it creates a new PDF). Find a tool still finds every command by its earlier name.
- Newly on the ribbon: **Insert blank page** (was right-click only), **Full screen** (F11), **Sidebar** (F4) and **Compact ribbon** (was only in Settings).
- Save, Print, Undo, Redo and Find no longer take hidden slots in ribbon groups; they live in the title bar. View's zoom buttons are the same commands as the keyboard shortcuts, so Find a tool lists each once.
- Every command has a one-line explanation on hover and in Find a tool. Find a tool lists only commands, so sort options and empty placeholders no longer appear, while theme choices, recent files and the comment-list exports have descriptive names.
- The start screen adds **Office to PDF** and **Scan to PDF**, which were otherwise unreachable before opening a document.
- **Settings** is grouped into Appearance, Opening documents, Saving and recovery, Privacy and security, and This computer, with plain labels (for example *Save changes automatically* and *Keep recovery copies*) and an explanation on every option. Stored values are unchanged.
- The Help menu is ordered learn, set up, about; the keyboard-shortcut list is grouped and uses the current command names.

**Edit text** was rebuilt so that clicking and typing simply works.

- Every editable paragraph is outlined, and the one under the mouse is highlighted. A click places the caret where you clicked; it no longer selects the whole paragraph, so a key press can't erase it. Double-click selects a word, and a third click the whole text.
- Text grows as you type. One line gets longer until it meets something and then wraps; paragraphs reflow and grow down. If it runs into other text, **Shrink text to fit** is offered. Text is never refused because it doesn't fit its old box.
- Letters missing from a PDF's embedded font are typed in the same family from this computer, or the closest match. Curly quotes, dashes and other characters outside Latin-1 are no longer replaced with dots.
- Tagged PDFs (exported from Word, Google Docs and others) can be edited. New text joins the same accessibility element as the words it replaced.
- Paragraphs are recognized by how they look: wrapped lines flow together, while table cells, list markers, headings and address lines stay separate. Alignment, line spacing and unchanged line breaks are kept.
- What you see while typing is drawn with the fonts and spacing that will be saved. Bold, italic, color, size, font and alignment apply to the selected words or to all of the text. Drag the frame to move the text or change its width.
- Hyperlinks over edited words are kept. Undo steps back through typing instead of discarding the whole edit.
- Right-click **Edit this text** works from the Select tool. Clicking empty space offers to add text there.

**Text recognition (OCR)** takes one click and leads to what you wanted to do.

- A scanned page shows a message with a **Recognize text** button. Clicking its words with Edit text offers to make them editable, and editing continues where you clicked.
- Editing recognized words changes the page itself: the printed words are covered with matching paper and replaced in the closest font, size and ink color. **Correct OCR text** still changes only the hidden searchable text.
- The dialog asks which pages and which language; print quality is under **More options**. Results and problems appear above the page with the next step instead of in message boxes.
- Headings that stand alone are no longer skipped, and sideways or upside-down pages are read upright.

## 1.4.4 — November 23, 2026

- Home and the document view now share the Help menu, including the manual update check and keyboard shortcuts.
- The window reserves space for resizing on all four edges and corners. A title-bar drag area stays accessible even when document tabs fill the strip.

## 1.4.3 — November 22, 2026

- Recovery reuses the current editing snapshot. PDF protection and recovery-file writes run in the background. Saving or discarding a tab clears its queued recovery copy.
- Print preview supports actual size, custom percentages, tiled posters, automatic rotation and form-field or markup selection. Supported text outlines and linework print as vectors. Complex pages render in tiles at up to 300 output DPI.
- Second View autosave preserves the original file. Autosave also preserves local edits when another application changes the file. See the [November options audit](BMO_OPTIONS_AUDIT_2026-11-22.md) for the full list of fixes.

- Fixed dialogs closing before input in **Recognize text (OCR)**, **Clean scans**, and **Find sensitive**. Find sensitive now identifies pages that need OCR before their text can be checked.
- Opening a PDF from the file manager goes directly to the document and reuses a running editor. Large documents reuse their page dimensions while zooming and resizing.
- Home adds **Build a Packet** with linked contents, page review and reusable source lists, and **Search my PDF folders** with local OCR and page-level results.
- **Fill from my profile** previews proposed form values before applying them. **Check before sharing** inspects the saved PDF and shows findings beside the corresponding pages.

- **Security: Word documents with crafted file names can no longer run commands.** With
  Microsoft Word installed, converting a `.docx`/`.doc` (Open Office document, Merge Files,
  or Explorer's "Merge into PDF with BMO") put the file path inside a PowerShell script.
  A name containing a typographic quote (’) could close the string and run any command.
  Paths are now passed to PowerShell as data on stdin, as the Excel, PowerPoint and scanner
  paths already were. Builds up to and including 1.4.2 are affected.
- **A PDF's form formula can no longer freeze BMO.** `round()` in a form calculation now
  accepts only whole-number digits from -15 to 15. A formula such as `round(1, -999999999)`
  previously kept the window busy for hours as soon as a field was filled.
- **Permission restrictions now need their own password.** Encrypting with restricted
  permissions requires a permissions password that differs from the open password. Before,
  leaving it blank reused the open password, so anyone who could open the file was its
  owner and the restrictions had no effect.
- **Recorded document hashes can't be forged from the document's folder.** Baselines are
  now stored in your BMO profile (`%AppData%\BMO\integrity.json`) instead of the `.bmo`
  file next to the PDF, which anyone able to change the PDF could rewrite. Baselines
  recorded by earlier versions are no longer trusted; **Verify document hash** says when it
  finds one, and **Record document hash** sets a new one.

## 1.4.2 — development build, October 22, 2026

Download-page and update-notification copy is prepared in [RELEASE_NOTES.md](RELEASE_NOTES.md).

Reliability and security fixes from the October 2026 audit (BMO_AUDIT_2026-10.md, items 1.1–1.6):

- **Errors no longer close BMO.** An unexpected error in a command used to end the whole
  process. It is now logged to `%AppData%\BMO\logs\crash.log`, a recovery checkpoint is
  taken, and a message appears while the documents stay open.
- **Redaction removes hidden copies.** Applying redactions also removes the redacted text
  from document properties and XMP metadata, bookmarks, comments on any page, form values,
  tag alternate text and other object strings. Attachments containing it are removed.
  A summary lists what was changed.
- **Owner-password restrictions are honored.** Print, copy and editing commands that a
  document forbids are disabled. Changing or removing its security requires the
  permissions (owner) password. The new **Protect ▸ Unlock restrictions…** command unlocks
  a session without changing the file.
- **Long jobs are no longer cut off.** Background jobs have no fixed 15-minute limit, so
  long OCR and batch runs complete. Cancel still stops them.
- **Edited signed copies save normally.** After an acknowledged edited copy of a signed
  PDF is saved, later saves of that copy are no longer refused. A reopened copy whose
  signatures are all broken is treated the same way.
- **Upright on rotated pages.** Text boxes, stamps, link labels, measurement labels,
  inserted images and placed signatures now read upright on rotated pages. Measurement
  labels stay on the page.

Full-window PDF previews now offer zoom in/out, an editable percentage, Fit Page,
Fit Width and drag-to-pan. Detect Fields has a larger, adjustable split view;
changing candidates keeps the zoom and centers the selected field. Image editing,
before/after document reviews and PDF comparison use the same controls. Tool
dialogs using the shared responsive layout can be maximized and resized; print
preview and table extraction also expose the larger-window controls.

Edit Text now works directly on the PDF page. Clicking highlights a paragraph;
dragging selects a smaller range for replacement. Font, base size, spacing and
text-box geometry live in the right inspector. Valid changes update live as one
undoable paragraph edit, and save flushes pending typing. Overflow and unsupported
text stay in the inspector without opening another window. The overlay follows
zoom, page layout and cardinal rotations; Esc or Cancel restores the paragraph.

## 1.4.1 — development build, September 15, 2026

Fixed window dragging from the empty area of the title bar, including after
switching between light and dark themes. The document-tab strip had consumed
those mouse events. Empty-space drags and double-clicks now reach the window's
move/maximize behavior; document tabs and buttons keep their own mouse actions.

## 1.4.0 — development build, September 14, 2026

The approved visual redesign is implemented across the light and dark themes.
Home now has a quiet navigation sidebar, searchable and sortable recent files,
pinned documents, first-page previews and Open, New PDF, Images to PDF and Merge
actions. Previews run in a cancellable process and stay in memory; password-locked
and large PDFs retain a file icon.

Document tabs and Save/Undo/Redo/Search/Print live in the title bar. Nine task tabs
lead to a single contextual toolbar with persistent Select/Hand and a More menu.
A slim navigation rail opens page thumbnails and document panels; page navigation
and zoom sit at the bottom. Light surfaces and neutral charcoal use a blue accent,
with matching icons, control states, dialogs and scaled text.

The object inspector has two-column geometry fields, linked proportions and clear
apply/reset controls. Supported image placements can be rotated or deleted with
Undo while preserving other placements of a shared image. Complex or tagged PDF
content retains the existing editing safeguards.

See VALIDATION.md for verification and packaging evidence.

## 1.3.0 — development build, September 14, 2026

The top navigation now groups commands into Home, Edit PDF, Comment, Pages,
Convert, Forms & Sign, Protect, Review and View. Save, Undo/Redo, Select, Hand,
page and zoom controls stay available. Tool descriptions, searchable menu
locations, visible menu arrows and keyboard navigation explain where tools are
and how to use them. Narrow-window scrolling and large-font layouts were improved.

Existing paragraph edits preserve mixed fonts, colors and emphasis, including
text rotated in 90-degree steps. Selected images, annotations and links have
resize handles, exact geometry controls, keyboard nudging and Escape cancellation.
Editing retains preview, supported-content checks and Undo.

Sanitization handles permission arrays found in public forms. Form filling updates
only changed fields to preserve untouched appearances. Public IRS and NASA PDF
checks cover all 47 pages through saving/reopening, plus form filling, OCR, area
redaction, watermarking, sanitization and printing to PDF. The full regression
suite passed 298 tests, with focused checks after the final layout changes.
The packaged executable passed its runtime checks.

See VALIDATION.md for evidence and remaining release checks. The installer is an
unsigned development build; clean-machine installation has not been verified.

## 1.2.1 — development build, September 10, 2026

Copy Text enters text-selection mode after OCR. Image dragging preserves pixels
and other placements of shared resources. PDF links respond to normal clicks.
Watermarking and redaction show before/after previews. OCR area redaction preserves
the unmarked page and repairs legacy transparent-image placeholders. Sanitization
removes selected nested actions, attachments and metadata while retaining form
values and ordinary page content. Large-font controls and dialogs were corrected.

The full regression suite passed 282 tests; the packaged executable passed its
runtime checks. See VALIDATION.md for the tested scope.

## 1.2.0 — development build, September 10, 2026

Document preservation now retains password protection through edits and saves,
keeps unchanged signed PDFs byte-exact, requires separate copies for edits that
invalidate signatures, and preserves document structures while adding OCR.
Failed file replacement leaves the live editing session usable. Independent
recovery uses Windows user-bound encryption and atomic per-document records.

Rendering, search and long PDF jobs use separate processes. Worker cancellation
also closes owned child processes on Windows. Signature status uses actual
cryptographic and permitted-change validation. Duplicate handler checking is
included in the Windows CI workflow.

Existing-content tools edit supported text blocks and independently stored images
with previews, checks and undo. The ribbon has task-oriented tabs and persistent
save, undo, page and zoom controls. Document health and tool search are visible.

Professional workflows include aligned comparison and change highlights; form
detection, radio groups, tab order, calculations and validation; scan cleanup,
language installation and WIA capture; image optimization presets; expanded
Office import and scanned-table candidates; tag/reading-order remediation;
optional veraPDF validation and verified image PDF/A-2b conversion; saved batch
recipes with hash-verified resume and explicit redaction-review pauses; and
optional shared-folder review with ordered signing coordination and drafts.

BMO uses an original document mark. The open-source distribution contains an
AGPL-3.0-only application license, dependency notices, inventory/source packaging,
managed settings, private support diagnostics and certificate-store signing
instructions. No publicly trusted signing certificate is configured.

See IMPLEMENTATION_STATUS.md for practical limitations and verification evidence.
