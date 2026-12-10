"""Real veraPDF validation and an explicit raster PDF/A conversion path."""
import io
import os
from pathlib import Path
import shutil
import subprocess
import tempfile
import xml.etree.ElementTree as ET
import fitz

PROFILES = {"PDF/A-1b":"1b", "PDF/A-2b":"2b", "PDF/A-3b":"3b", "PDF/A-4":"4",
            "PDF/UA-1":"ua1", "PDF/UA-2":"ua2"}


def validator_jar():
    root = Path(os.environ.get("LOCALAPPDATA",str(Path.home()/".local/share")))/"BMO/tools"
    candidates = sorted(root.glob("verapdf-*/bin/cli-*.jar"),reverse=True)
    return candidates[0] if candidates else None


def validate_bytes(data, profile="2b", *, jar=None):
    if profile not in PROFILES.values():
        raise ValueError("Unsupported validation profile")
    jar = Path(jar) if jar else validator_jar()
    java = shutil.which("java")
    if not jar or not jar.exists() or not java:
        raise RuntimeError("veraPDF CLI and Java are required. Use the setup instructions in DEPLOYMENT.md.")
    with tempfile.TemporaryDirectory(prefix="bmo-validation-") as folder:
        source = Path(folder)/"document.pdf"
        source.write_bytes(data)
        result = subprocess.run([java,"-jar",str(jar),"--format","xml","--flavour",profile,str(source)],
            capture_output=True,text=True,encoding="utf-8",errors="replace",timeout=180,
            creationflags=getattr(subprocess,"CREATE_NO_WINDOW",0))
    if len(result.stdout) > 20*1024*1024:
        raise RuntimeError("Validation report exceeds the display limit.")
    try:
        xml = ET.fromstring(result.stdout)
        reports = [node for node in xml.iter() if node.tag.split("}")[-1] == "validationReport"]
        if not reports:
            raise ValueError("No validation report")
    except (ET.ParseError,ValueError):
        raise RuntimeError("veraPDF could not validate the file: "+(result.stderr or result.stdout)[-2000:]) from None
    compliant = all(node.attrib.get("isCompliant") == "true" for node in reports)
    failures = []
    for node in xml.iter():
        if node.tag.split("}")[-1] == "rule" and node.attrib.get("status") == "failed":
            description = next((child.text for child in node if child.tag.split("}")[-1] == "description"),"")
            failures.append(description or str(node.attrib))
    return {"compliant":compliant,"profile":profile,"failures":failures,"xml":result.stdout}


def validation_work(doc, report, cancelled, *, data, profile):
    report(0,0,"Validating with veraPDF")
    return validate_bytes(data,profile)


def raster_pdfa(doc, report, cancelled, *, dpi=200):
    """Generate PDF/A-2b candidate as raster pages; validate before returning."""
    from PIL import ImageCms
    from pypdf import PdfReader,PdfWriter
    from pypdf.generic import DictionaryObject as Dict,NameObject as Name,NumberObject as Num,TextStringObject as Text,ArrayObject as Array,DecodedStreamObject
    from xml.sax.saxutils import escape
    if not 100 <= dpi <= 400:
        raise ValueError("Archival image conversion supports 100–400 DPI.")
    with fitz.open() as raster:
        for page in doc:
            if cancelled() or report(page.number,len(doc),"Rendering archival pages"):
                raise InterruptedError("Archival conversion cancelled")
            scale = dpi/72
            if page.rect.width*page.rect.height*scale*scale > 40_000_000:
                raise ValueError("An archival page exceeds the 40-megapixel limit; choose a lower DPI.")
            pix = page.get_pixmap(matrix=fitz.Matrix(scale,scale),colorspace=fitz.csRGB,alpha=False,annots=True)
            target = raster.new_page(width=page.rect.width,height=page.rect.height)
            target.insert_image(target.rect,pixmap=pix)
        writer = PdfWriter(clone_from=PdfReader(io.BytesIO(raster.tobytes(deflate=True))))
    writer.pdf_header = "%PDF-1.7"
    title = doc.metadata.get("title") or "Archival document"
    writer.add_metadata({"/Title":title,"/Producer":"BMO PDF Suite"})
    profile = DecodedStreamObject()
    profile.set_data(ImageCms.ImageCmsProfile(ImageCms.createProfile("sRGB")).tobytes())
    profile[Name("/N")] = Num(3)
    intent = Dict({Name("/Type"):Name("/OutputIntent"),Name("/S"):Name("/GTS_PDFA1"),
        Name("/OutputConditionIdentifier"):Text("sRGB IEC61966-2.1"),Name("/Info"):Text("sRGB"),
        Name("/DestOutputProfile"):writer._add_object(profile)})
    writer._root_object[Name("/OutputIntents")] = Array([writer._add_object(intent)])
    xmp = f'''<?xpacket begin="\ufeff" id="W5M0MpCehiHzreSzNTczkc9d"?>
    <x:xmpmeta xmlns:x="adobe:ns:meta/"><rdf:RDF xmlns:rdf="http://www.w3.org/1999/02/22-rdf-syntax-ns#">
    <rdf:Description rdf:about="" xmlns:pdfaid="http://www.aiim.org/pdfa/ns/id/" pdfaid:part="2" pdfaid:conformance="B"/>
    <rdf:Description rdf:about="" xmlns:pdf="http://ns.adobe.com/pdf/1.3/" pdf:Producer="BMO PDF Suite"/>
    <rdf:Description rdf:about="" xmlns:dc="http://purl.org/dc/elements/1.1/"><dc:title><rdf:Alt><rdf:li xml:lang="x-default">{escape(title)}</rdf:li></rdf:Alt></dc:title></rdf:Description>
    </rdf:RDF></x:xmpmeta><?xpacket end="w"?>'''
    metadata = DecodedStreamObject()
    metadata.set_data(xmp.encode("utf-8"))
    metadata.update({Name("/Type"):Name("/Metadata"),Name("/Subtype"):Name("/XML")})
    writer._root_object[Name("/Metadata")] = writer._add_object(metadata)
    writer.generate_file_identifiers()
    output = io.BytesIO()
    writer.write(output)
    report(0,0,"Verifying PDF/A-2b output")
    result = validate_bytes(output.getvalue(),"2b")
    if not result["compliant"]:
        raise ValueError("Archival conversion did not pass veraPDF: "+"; ".join(result["failures"][:5]))
    return output.getvalue()
