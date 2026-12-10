"""Transactional removal of PDF actions, attachments and private metadata."""
from __future__ import annotations
import io
import fitz
from pypdf import PdfWriter
from pypdf.generic import ArrayObject, DictionaryObject, IndirectObject
from app.state.document_state import DocumentState


def _objects(writer):
    """Walk direct and indirect dictionaries, including nested action chains."""
    pending = list(writer._objects)
    visited = set()
    while pending:
        value = pending.pop()
        if isinstance(value, IndirectObject):
            value = value.get_object()
        if not isinstance(value, (DictionaryObject, ArrayObject)) or id(value) in visited:
            continue
        visited.add(id(value))
        pending.extend(list(value.values()) if isinstance(value, DictionaryObject) else list(value))
        if isinstance(value, DictionaryObject):
            yield value


def _unsafe_action(obj):
    action = str(obj.get('/S', ''))
    # /S also identifies structure roles. Never treat arbitrary roles as actions.
    active = {'/JavaScript', '/Launch', '/GoToR', '/GoToE', '/SubmitForm', '/ImportData',
              '/Rendition', '/Movie', '/Sound', '/RichMediaExecute', '/Named',
              '/SetOCGState', '/Hide', '/ResetForm', '/Trans', '/GoTo3DView'}
    if action in active:
        return True
    if action == '/URI':
        from app.security.links import normalize_uri
        try:
            normalize_uri(str(obj.get('/URI', '')))
        except ValueError:
            return True
    return False


def _inspect(writer):
    result = {'javascript': 0, 'embedded_files': 0, 'actions': 0}
    for obj in _objects(writer):
        if '/JS' in obj or str(obj.get('/S')) == '/JavaScript':
            result['javascript'] += 1
        elif _unsafe_action(obj):
            result['actions'] += 1
        result['actions'] += int('/AA' in obj) + int('/OpenAction' in obj)
        if '/EF' in obj:
            result['embedded_files'] += 1
    return result


def analyze(doc: fitz.Document) -> dict[str, int]:
    return _inspect(PdfWriter(clone_from=io.BytesIO(doc.tobytes())))


def has_risky_content(doc: fitz.Document) -> bool:
    return any(analyze(doc).values())


def sanitize(state: DocumentState, *, scripts: bool = True,
             attachments: bool = True, metadata: bool = True) -> dict[str, int]:
    """Strip selected categories on a private clone, then commit one undo step.

    Keep page content, OCR text, ordinary annotations, field values, internal
    links and safe user-activated website/email links. Remove actual actions;
    cleaning page graphics is not a substitute for disabling scripts.
    """
    if not any((scripts, attachments, metadata)):
        return {'javascript': 0, 'embedded_files': 0, 'actions': 0}
    writer = PdfWriter(clone_from=io.BytesIO(state.snapshot()))
    found = _inspect(writer)
    for obj in list(_objects(writer)):
        if scripts:
            unsafe = _unsafe_action(obj) or '/JS' in obj
            for key in ('/AA', '/OpenAction', '/JavaScript', '/Next', '/XFA'):
                # /Next is also an outline sibling pointer.
                if key != '/Next' or '/S' in obj:
                    obj.pop(key, None)
            if unsafe:
                obj.clear()
            for key in ('/RichMediaContent', '/RichMediaSettings', '/3DD', '/3DA'):
                obj.pop(key, None)
        if attachments:
            for key in ('/EF', '/AF', '/EmbeddedFiles'):
                obj.pop(key, None)
            # /Annots also names an array of permissions in usage-rights
            # signatures. Only page dictionaries contain annotation objects.
            if str(obj.get('/Type')) == '/Page' and '/Annots' in obj:
                annots = obj['/Annots']
                if isinstance(annots, ArrayObject):
                    annots[:] = [a for a in annots if not isinstance(a.get_object(), DictionaryObject)
                                 or str(a.get_object().get('/Subtype')) != '/FileAttachment']
        if metadata:
            for key in ('/Metadata', '/PieceInfo', '/LastModified', '/Thumb'):
                obj.pop(key, None)
            if str(obj.get('/Type')) == '/Metadata':
                obj.clear()
                if hasattr(obj, 'set_data'):
                    obj.set_data(b'')
    if metadata:
        writer.metadata = None
    output = io.BytesIO()
    writer.write(output)
    with fitz.open(stream=output.getvalue(), filetype='pdf') as clean:
        data = clean.tobytes(garbage=4, deflate=True)
    with fitz.open(stream=data, filetype='pdf') as compact:
        remaining = analyze(compact)
        if scripts and (remaining['javascript'] or remaining['actions']):
            raise ValueError('Some active PDF content could not be removed. The original was left unchanged.')
        if attachments and remaining['embedded_files']:
            raise ValueError('Some attached files could not be removed. The original was left unchanged.')
    state.begin_edit()
    state.swap_doc_bytes(data)
    state.mark_modified()
    return {key: count if (attachments if key == 'embedded_files' else scripts) else 0
            for key, count in found.items()}
