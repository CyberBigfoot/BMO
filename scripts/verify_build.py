"""Check that packaged application bytecode/resources match the current source."""
import argparse
import hashlib
import marshal
from pathlib import Path
import types
from PyInstaller.archive.readers import CArchiveReader, ZlibArchiveReader

ROOT=Path(__file__).resolve().parents[1]


def normalized(value):
    if isinstance(value, types.CodeType):
        return (value.co_code, normalized(value.co_consts), value.co_names, value.co_varnames,
                value.co_freevars, value.co_cellvars, value.co_argcount, value.co_kwonlyargcount,
                value.co_posonlyargcount, value.co_flags)
    if isinstance(value, (tuple,list)):
        return tuple(normalized(v) for v in value)
    if isinstance(value, (set,frozenset)):
        return tuple(sorted((normalized(v) for v in value),key=repr))
    return value


def verify(dist, work):
    dist,work=Path(dist),Path(work)
    archive=ZlibArchiveReader(str(work/"PYZ-00.pyz"))
    count=0
    for module in archive.toc:
        if module!="app" and not module.startswith("app."):
            continue
        code=archive.extract(module)
        source=ROOT.joinpath(*module.split(".")).with_suffix(".py")
        if not source.exists():
            source=ROOT.joinpath(*module.split("."))/"__init__.py"
        expected=compile(source.read_text(encoding="utf-8-sig"),code.co_filename,"exec",dont_inherit=True,optimize=0)
        if normalized(code)!=normalized(expected):
            raise ValueError(f"Packaged module differs from source: {module}")
        count+=1
    embedded=CArchiveReader(str(dist/"BMO.exe"))
    main=marshal.loads(embedded.extract("main"))
    expected=compile((ROOT/"main.py").read_text(encoding="utf-8-sig"),main.co_filename,"exec",dont_inherit=True,optimize=0)
    if normalized(main)!=normalized(expected):
        raise ValueError("Packaged entry point differs from source")
    for resource in ("PRIVACY.md","DEPLOYMENT.md","LICENSE.txt","NOTICE.txt",
                     "assets/bmo-logo.svg","assets/bmo-pdf-logo.png","assets/bmo_icon.ico",
                     "assets/tessdata/eng.traineddata"):
        if hashlib.sha256((ROOT/resource).read_bytes()).digest()!=hashlib.sha256((dist/"_internal"/resource).read_bytes()).digest():
            raise ValueError(f"Packaged resource differs from source: {resource}")
    for icon in (ROOT/"assets/icons").rglob("*.svg"):
        if icon.read_bytes() != (dist/"_internal"/icon.relative_to(ROOT)).read_bytes():
            raise ValueError(f"Packaged icon differs from source: {icon.name}")
    print(f"Verified {count} application modules, entry point and core resources against the current source.")


if __name__=="__main__":
    parser=argparse.ArgumentParser();parser.add_argument("--dist",required=True);parser.add_argument("--work",required=True)
    args=parser.parse_args();verify(args.dist,args.work)
