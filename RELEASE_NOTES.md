# BMO update notes

## 1.5.0 — December 1, 2026

BMO now works the way Acrobat and Foxit users expect. Commands have Acrobat's names and keyboard shortcuts. You can fill in forms and type comments directly on the page. When something goes wrong, the message says why in plain words. Every change is listed in [the changelog](CHANGELOG.md).

### Print with Acrobat's options

- Press **Ctrl+P** to open the new Print window. Your settings are on the left, and a live preview of every sheet is on the right.
- Print all pages, the current page, the pages selected in the sidebar, or a range such as `1-3, 8`. You can also print only odd or even pages, or print in reverse order.
- Choose how pages fit the paper:
  - **Fit**, **Actual size**, **Shrink oversized pages** or a custom scale.
  - **Poster** spreads a large page across several sheets, with overlap, cut marks and labels.
  - **Multiple** puts 2, 4, 6, 9, 16 or a custom number of pages on each sheet.
  - **Booklet** prints a folded booklet bound on the left or right.
- Print on both sides, in grayscale, or with less ink or toner. You can add the file name, page number and date under each page, or add a watermark to this print only.
- Choose whether comments, stamps or only form fields print. A line under the preview says how many sheets will print. BMO remembers your choices for next time.

### Rearrange pages by dragging

- Choose **Pages ▸ Organize pages** to see every page as a large thumbnail. Drag pages into a new order there or in the Pages sidebar. A blue bar shows where the pages will go. Selected pages move together, and one **Undo** reverses each move.
- Drag PDF files from File Explorer between two pages to insert them there.
- Right-click thumbnails to move, delete or split the pages you selected. **Move to page number…** moves them to an exact position. **Split document here** splits the document before the page you right-clicked.
- **Delete pages…** asks which pages to delete. **Replace pages…** swaps pages for pages from another PDF, in the same positions.
- **Export pages as images** exports all pages, the current page or the selected pages.

### Fill in, type and comment on the page

- To fill in a form, choose **Select** or **Hand**, click a field and type. **Tab** moves to the next field, and **Esc** puts back the original value.
- To add a text box, choose **Comment ▸ Add text box**, click or drag on the page, and type. The box grows as you type. **Edit PDF ▸ Add text** adds text to the page itself, which you can change later with **Edit text**.
- **Edit text** now works as in a word processor:
  - A click puts the cursor where you clicked.
  - Text wraps and reflows as you type.
  - **Undo** reverses your typing step by step.
  - When a letter is missing from the PDF's font, BMO uses the closest font on your computer.
  - You can edit PDFs saved from Word and Google Docs.
- On a scanned page, click **Recognize text** to make the words searchable and editable. When you edit recognized words, BMO changes the page you see, not only the hidden search text.
- Press **Delete** to remove the selected comment. Right-click a comment to reply, set its status or open its properties. You can add a note to a highlight.
- New comment types: **Insert text**, **Replace text**, **Squiggly underline**, **Area highlight**, **Callout**, **Cloud**, **Polygon**, **Polyline** and **Attach file**. To highlight, underline or strike out words, drag across them.
- Stamps are chosen from a palette:
  - standard business stamps;
  - dynamic stamps that show your name and the date;
  - **Sign here** banners;
  - custom stamps made from your own pictures.

  **Add initials** is next to **Place signature**.

### Acrobat's names, keys and layout

- The first ribbon tab is now **File**, and **Check** replaces the **Review** tab. Ribbon groups follow the steps of a task, and every small button has a name. In a narrow window, groups fold into drop-down menus instead of disappearing off the edge.
- Commands use familiar names, such as **Combine files**, **Add password**, **Delete pages…** and **Bookmarks**. BMO's private marks are now **Page marks**. **Find a tool** (**Ctrl+K**) still finds every command by its earlier name.
- Acrobat's shortcuts work:
  - **Ctrl+0** Fit page, **Ctrl+1** Actual size, **Ctrl+2** Fit width.
  - **Ctrl+D** Properties, **Ctrl+Shift+N** Go to page.
  - Single letters choose tools: **V** Select, **H** Hand, **U** Highlight, **K** Stamp.
  - Hold **Space** to move the page with any tool.
  - To turn off the single-letter shortcuts, go to **Settings ▸ Appearance**.
- **Rotate view** turns the display without changing the PDF. New installations scroll through pages continuously by default.
- **Settings** is grouped into five sections with plain labels, and every option is explained.

### Clearer messages

- Error messages now say what didn't happen and what you can do about it. For example: "The disk is full. Free up some space, or save somewhere else." Technical details for support are written to `%AppData%\BMO\logs\errors.log`.
- Every prompt asks its question in words, with an example where it helps. Message titles name the task, such as **Save** or **Extract pages**, instead of "BMO".
- **Find a tool** has a close button and lists the keys you can use. Clicking outside it closes it.

### Installing this update

- The Windows installer is now made with OnlyCyber Setup. Its window follows the Windows light or dark mode. The download is about 143 MB.
- Close BMO before you install. If BMO is open, setup stops and undoes everything it did, so nothing is left half installed.
- The update installs over BMO 1.4 in the same folder and keeps your settings. If you uninstall BMO later, a few files from earlier versions may stay in the **BMO PDF Suite** folder. You can delete them.

### Short summary for the update notification

BMO now works the way Acrobat users expect. The new Print window has a live preview and Acrobat's options, including several pages per sheet, booklets, posters and printing on both sides. Drag pages into a new order in Organize pages, fill in forms and type comments on the page, and use Acrobat's command names and shortcuts. Error messages explain problems in plain words. Close BMO before you install this update.

## 1.4.4 — November 23, 2026

Open **Help → Check for updates…** from Home or an open PDF. To move the window, drag the BMO logo or the blank space beside the minimize button. Drag any edge or corner to resize the window after restoring it from maximized view.

## 1.4.3 — November 22, 2026

Print drawings at actual size or a custom percentage, or tile a large sheet across several pages. Print preview can rotate the drawing to match the paper and print just the form fields. Fine linework and text outlines retain vector detail on supported pages.

Recovery saves edits in the background. Second View and autosave protect the original PDF if another view or application changes it. This release also includes the November fixes for Office imports, form calculations, PDF permissions and document hash verification. See [the changelog](CHANGELOG.md).

## 1.4.2 — October 22, 2026

### Edit text directly on your PDF

- Choose **Edit Text**, then click a paragraph to highlight it or drag across the text you want to replace. Type your changes directly on the page.
- Fine-tune the font, size, line spacing and text-box position using the panel on the right.
- See changes as you type. Use **Done** to finish, **Cancel** or **Esc** to restore the paragraph, or **Undo** to reverse a completed edit.
- If text does not fit or cannot be applied, the right panel explains the issue so you can adjust it.

### See more detail in tool previews

- Zoom in and out, enter a zoom percentage, or choose **Fit page** and **Fit width** in Detect Fields, image editing, before-and-after reviews and PDF comparison.
- Hold **Ctrl** and scroll to zoom, then drag the preview to move around the page.
- Detect Fields opens with a larger preview and an adjustable divider. Switching between detected fields keeps your zoom level and brings the selected field into view.
- Resize or maximize tool windows for more working room.

### Reliability and security fixes

- An unexpected error in a command no longer closes BMO. Your documents stay open, a message explains what happened, and BMO saves a recovery checkpoint. Details are written to `%AppData%\BMO\logs\crash.log`.
- Applying redactions now also removes the redacted text from places you can't see on the page: document properties and metadata, bookmarks, comments on any page, form values, alternate text and other stored text. Attachments that contain it are removed. A summary shows what was changed.
- BMO now honors the restrictions set by a document's permissions (owner) password. Printing, copying and editing are turned off when the document doesn't allow them, and changing or removing the document's security requires that password. To lift the restrictions for this session without changing the file, choose **Protect ▸ Unlock restrictions…** and enter the permissions password.
- Long OCR and batch jobs now run to completion instead of stopping after 15 minutes. **Cancel** still stops them at any time.
- After you confirm the warning and save an edited copy of a signed PDF, you can keep saving that copy. Reopened copies whose signatures are all broken work the same way.
- Text boxes, stamps, link labels, measurement labels, inserted images and placed signatures now appear upright on rotated pages, and measurement labels stay within the page.

### Short summary for the update notification

Edit text directly on your PDF: click a paragraph or select the words you want to change, then type on the page. Fine-tune formatting in the right-side panel. Detect Fields and other PDF previews now include zoom, fit-to-page and panning controls, with larger, resizable tool windows. This update also improves reliability and security: errors no longer close BMO, redaction removes hidden copies of the redacted text, owner-password restrictions are honored, and long OCR and batch jobs are no longer cut off.
