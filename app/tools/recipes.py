"""Saved multistep batch recipes with per-file checkpoints and safe restart."""
import hashlib
import json
import os
from pathlib import Path
import uuid
from app.state.document_state import DocumentState
from app.tools.batch import _apply, OPERATIONS, BatchItemResult
import fitz

OPERATIONS.setdefault("redact_review", "Pause for redaction review")


def public_steps(steps):
    return [{"operation": step["operation"], "options": {key: value for key, value in step.get("options", {}).items()
             if key not in ("user_pw", "owner_pw", "password")}} for step in steps]


def validate(steps):
    if not 1 <= len(steps) <= 20:
        raise ValueError("A recipe needs 1–20 steps.")
    for index, step in enumerate(steps):
        if step.get("operation") not in OPERATIONS:
            raise ValueError("Unsupported recipe operation.")
        if step["operation"] == "extract_text" and index != len(steps)-1:
            raise ValueError("Text export must be the final step.")
        if step["operation"] == "encrypt" and any(s["operation"] == "redact_review" for s in steps[index+1:]):
            raise ValueError("Place redaction review before encryption so the review checkpoint stays usable.")
        if step["operation"] == "encrypt" and any(s["operation"] == "extract_text" for s in steps[index+1:]):
            raise ValueError("Plain text export cannot follow encryption. Choose a PDF output for protected recipes.")


def _hash(path):
    h = hashlib.sha256()
    with open(path, "rb") as stream:
        for data in iter(lambda: stream.read(1024*1024), b""):
            h.update(data)
    return h.hexdigest()


def checkpoint_path(output_dir, steps):
    recipe_id = hashlib.sha256(json.dumps(public_steps(steps), sort_keys=True).encode()).hexdigest()[:20]
    return Path(output_dir).resolve()/f".bmo-recipe-{recipe_id}.json"


def pending_reviews(output_dir, steps):
    path = checkpoint_path(output_dir, steps)
    if not path.exists():
        return {}
    records = json.loads(path.read_text(encoding="utf-8"))
    return {source: record for source, record in records.items() if record.get("status") == "needs_review"}


def approve_review(output_dir, steps, source, reviewed_file, password=None):
    """Called only after the user confirms review of a saved, redacted PDF."""
    path = checkpoint_path(output_dir, steps)
    records = json.loads(path.read_text(encoding="utf-8"))
    record = records.get(source, {})
    if record.get("status") != "needs_review" or _hash(source) != record["source_hash"]:
        raise ValueError("The source or review checkpoint changed. Run the recipe again.")
    data = Path(reviewed_file).read_bytes()
    with fitz.open(stream=data, filetype="pdf") as doc:
        if doc.needs_pass and not doc.authenticate(password or ""):
            raise ValueError("Unlock the reviewed PDF with its input password before approving it.")
        if any(a.type[0] == fitz.PDF_ANNOT_REDACT for p in doc for a in p.annots()):
            raise ValueError("The reviewed PDF still has pending redactions. Apply them and save before approving.")
    target = path.parent/f"reviewed-{uuid.uuid4().hex}.pdf"
    temporary = target.with_suffix(".tmp")
    temporary.write_bytes(data)
    temporary.replace(target)
    record.update(status="review_approved", review_output=target.name, review_hash=digest_bytes(data))
    temporary = path.with_suffix(f".{uuid.uuid4().hex}.tmp")
    temporary.write_text(json.dumps(records, indent=2), encoding="utf-8")
    temporary.replace(path)


def digest_bytes(data):
    return hashlib.sha256(data).hexdigest()


def run_recipe(files, steps, output_dir, *, resume=True, input_password=None, progress=None, cancelled=lambda:False):
    validate(steps)
    folder = Path(output_dir).resolve()
    folder.mkdir(parents=True, exist_ok=True)
    checkpoint = checkpoint_path(folder, steps)
    try:
        records = json.loads(checkpoint.read_text(encoding="utf-8"))
        if not isinstance(records, dict):
            records = {}
    except (OSError, ValueError):
        records = {}
    # Never reuse a result when new encryption credentials might differ.
    resume = resume and not any(s["operation"] == "encrypt" for s in steps)
    results = []
    for index, item in enumerate(files):
        if cancelled():
            break
        source = Path(item).resolve()
        state = DocumentState()
        key = str(source)
        try:
            fingerprint = _hash(source)
            old = records.get(key, {})
            previous = folder/str(old.get("output", ""))
            if resume and old.get("status") == "complete" and old.get("source_hash") == fingerprint and previous.parent == folder and previous.is_file():
                if _hash(previous) == old.get("output_hash"):
                    results.append(BatchItemResult(source, True, "Already complete (verified)", previous))
                    continue
            first_step = 0
            review_file = folder/str(old.get("review_output", ""))
            if old.get("source_hash") == fingerprint and old.get("status") in ("needs_review", "review_approved"):
                if old["status"] == "needs_review":
                    results.append(BatchItemResult(source, False, "Paused: open the review PDF, apply redactions, save, then approve the saved copy in Batch.", review_file))
                    continue
                if review_file.parent != folder or not review_file.is_file() or _hash(review_file) != old.get("review_hash"):
                    raise ValueError("The approved review copy changed. Approve it again before resuming.")
                first_step = int(old["next_step"])
                state.open_path(review_file, input_password)
            else:
                state.open_path(source, input_password)
            paused = False
            for number in range(first_step, len(steps)):
                step = steps[number]
                if cancelled() or (progress and progress(index, len(files), f"{source.name}: step {number+1}/{len(steps)}")):
                    return results
                if step["operation"] == "redact_review":
                    review_file = folder/f"{source.stem}-review-{uuid.uuid4().hex[:12]}.pdf"
                    state.save(review_file)
                    records[key] = {"source_hash": fingerprint, "status": "needs_review", "review_output": review_file.name, "next_step": number+1}
                    temporary = checkpoint.with_suffix(f".{uuid.uuid4().hex}.tmp")
                    temporary.write_text(json.dumps(records, indent=2), encoding="utf-8")
                    temporary.replace(checkpoint)
                    results.append(BatchItemResult(source, False, "Paused for redaction review. Apply redactions, save, and approve the saved copy in Batch.", review_file))
                    paused = True
                    break
                if step["operation"] != "extract_text":
                    _apply(state, step["operation"], step.get("options", {}))
            if paused:
                continue
            suffix = ".txt" if steps[-1]["operation"] == "extract_text" else ".pdf"
            target = folder/f"{source.stem}-{uuid.uuid4().hex[:12]}{suffix}"
            if suffix == ".pdf":
                state.save(target)
            else:
                temporary = target.with_suffix(".tmp")
                try:
                    with temporary.open("x", encoding="utf-8") as stream:
                        stream.write("\n".join(page.get_text() for page in state.doc))
                        stream.flush()
                        os.fsync(stream.fileno())
                    temporary.replace(target)
                finally:
                    temporary.unlink(missing_ok=True)
            records[key] = {"source_hash": fingerprint, "output": target.name, "output_hash": _hash(target), "status": "complete"}
            temp = checkpoint.with_suffix(f".{uuid.uuid4().hex}.tmp")
            temp.write_text(json.dumps(records, indent=2), encoding="utf-8")
            temp.replace(checkpoint)
            results.append(BatchItemResult(source, True, "Done", target))
        except Exception as exc:
            results.append(BatchItemResult(source, False, str(exc)))
        finally:
            state.close()
        if progress and progress(index+1, len(files), source.name):
            break
    return results
