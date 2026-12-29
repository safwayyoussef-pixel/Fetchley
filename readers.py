"""File readers. New type: write fn(path, data) yielding (path, unit, text, note), add it to READERS."""
import gzip, io, re, struct, tarfile, zipfile
from formats import EXTRA

MAX_TOTAL, MAX_ENTRIES, MAX_DEPTH = 500_000_000, 20_000, 4
ARCHIVES = (".zip", ".mcaddon", ".mcpack", ".mcworld", ".mctemplate", ".jar", ".apk", ".aar", ".war", ".vsix", ".whl")
TARS = (".tar", ".tar.gz", ".tgz", ".tar.bz2", ".tar.xz")

def text_reader(path, data):
    if b"\0" in data[:4096] and data[:2] not in (b"\xff\xfe", b"\xfe\xff"):
        yield path, "none", "", f"binary, {len(data)} bytes"
        return
    enc = "utf-16" if data[:2] in (b"\xff\xfe", b"\xfe\xff") else "utf-8-sig"
    yield path, "line", data.decode(enc, "replace").replace("\r\n", "\n"), ""

def pdf_reader(path, data):
    from pypdf import PdfReader
    pages = [(p.extract_text() or "").replace("\f", " ") for p in PdfReader(io.BytesIO(data)).pages]
    note = "" if any(p.strip() for p in pages) else "no text layer (scanned?)"
    yield path, "page", "\f".join(pages), note

def class_reader(path, data):
    """Java class: list the constant-pool strings (names, referenced classes, asset paths)."""
    out, i = [], 10
    n, k = struct.unpack(">H", data[8:10])[0], 1
    sizes = {3:4, 4:4, 5:8, 6:8, 7:2, 8:2, 9:4, 10:4, 11:4, 12:4, 15:3, 16:2, 17:4, 18:4, 19:2, 20:2}
    while k < n:
        tag = data[i]; i += 1
        if tag == 1:
            ln = struct.unpack(">H", data[i:i+2])[0]
            out.append(data[i+2:i+2+ln].decode("utf-8", "replace")); i += 2 + ln
        else:
            i += sizes[tag]
        k += 2 if tag in (5, 6) else 1
    yield path, "line", "\n".join(out), "compiled class: strings only, not source code"

READERS = {".pdf": pdf_reader, ".class": class_reader, **EXTRA}

def process(path, data, depth=0, budget=None):
    budget = budget if budget is not None else [MAX_TOTAL, MAX_ENTRIES]
    low = path.lower()
    try:
        if low.endswith(ARCHIVES) and depth < MAX_DEPTH:
            with zipfile.ZipFile(io.BytesIO(data)) as z:
                for info in z.infolist():
                    if info.is_dir(): continue
                    budget[0] -= info.file_size; budget[1] -= 1
                    if min(budget) < 0: raise RuntimeError("archive too large")
                    name = info.filename if depth == 0 else f"{path}!/{info.filename}"
                    try: inner = z.read(info)
                    except Exception as e:
                        yield name, "none", "", f"unreadable: {e}"; continue
                    yield from process(name, inner, depth + 1, budget)
            return
        if low.endswith(TARS) and depth < MAX_DEPTH:
            with tarfile.open(fileobj=io.BytesIO(data), mode="r:*") as t:
                for m in t:
                    budget[0] -= m.size; budget[1] -= 1
                    if min(budget) < 0: raise RuntimeError("archive too large")
                    if not m.isfile(): continue
                    name = m.name if depth == 0 else f"{path}!/{m.name}"
                    yield from process(name, t.extractfile(m).read(), depth + 1, budget)
            return
        if low.endswith(".gz") and depth < MAX_DEPTH:
            inner = gzip.GzipFile(fileobj=io.BytesIO(data)).read(budget[0] + 1)
            budget[0] -= len(inner)
            if budget[0] < 0: raise RuntimeError("archive too large")
            yield from process(path[:-3], inner, depth + 1, budget)
            return
        ext = low[low.rfind("."):] if "." in low else ""
        yield from READERS.get(ext, text_reader)(path, data)
    except RuntimeError:
        raise
    except Exception as e:
        yield path, "none", "", f"could not read: {e}"

TOKEN = re.compile(r"""["']([^"'\n]{3,200})["']|((?:geometry|animation|controller|textures|models)[./][\w./:-]+)""")

def aliases(path, unit, text):
    """Names by which other files might refer to this one."""
    p = path.split("!/")[-1]
    stem = re.sub(r"\.[^./]+$", "", p)
    names = {p, stem}
    for marker in ("textures/", "models/", "sounds/"):
        if marker in stem: names.add(stem[stem.index(marker):])
    m = re.match(r"(?:.*/)?(?:assets|data)/([^/]+)/([^/]+)/(.+)", stem)
    if m: names |= {f"{m[1]}:{m[3]}", f"{m[1]}:{m[2]}/{m[3]}"}
    if p.endswith(".class"): names.add(stem)
    if p.endswith(".json"):
        names |= set(re.findall(r'"((?:geometry|animation|controller)\.[\w.]+)"\s*:', text))
        names |= set(re.findall(r'"identifier"\s*:\s*"([^"]+)"', text))
    return names

def references(path, unit, text):
    if unit != "line": return set()
    if path.endswith(".class"): return set(text.split("\n"))
    return {a or b for a, b in TOKEN.findall(text)}
