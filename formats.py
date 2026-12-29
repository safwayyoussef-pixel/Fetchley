"""Version 2 readers: documents, media, Minecraft NBT, databases."""
import gzip, html, io, json, os, re, sqlite3, struct, tempfile, zipfile
import xml.etree.ElementTree as ET

LIMIT = 200_000_000  # most bytes any one file may unpack to

def _zip(data):
    z = zipfile.ZipFile(io.BytesIO(data))
    if sum(i.file_size for i in z.infolist()) > LIMIT: raise ValueError("unpacks too large")
    return z

def _local(e): return e.tag.rsplit("}", 1)[-1]
def _paras(xml, tags=("p",)):
    for e in ET.fromstring(xml).iter():
        if _local(e) in tags:
            yield "".join(x.text or "" for x in e.iter() if _local(x) == "t")
def _number(name): return int((re.findall(r"\d+", name) or [0])[-1])

def docx(path, data):
    z, out = _zip(data), []
    for n in ("word/document.xml", "word/footnotes.xml", "word/comments.xml"):
        if n in z.namelist():
            if out: out.append(f"--- {n[5:-4]} ---")
            out += _paras(z.read(n))
    yield path, "line", "\n".join(out), "one line per paragraph"

def pptx(path, data):
    z = _zip(data)
    names = sorted((n for n in z.namelist() if re.fullmatch(r"ppt/slides/slide\d+\.xml", n)), key=_number)
    yield path, "page", "\f".join("\n".join(_paras(z.read(n))) for n in names), "pages are slides, by file number"

def xlsx(path, data):
    z = _zip(data)
    shared = []
    if "xl/sharedStrings.xml" in z.namelist():
        shared = ["".join(x.text or "" for x in si.iter() if _local(x) == "t") for si in ET.fromstring(z.read("xl/sharedStrings.xml"))]
    rels = {r.get("Id"): r.get("Target") for r in ET.fromstring(z.read("xl/_rels/workbook.xml.rels"))}
    for s in ET.fromstring(z.read("xl/workbook.xml")).iter():
        if _local(s) != "sheet": continue
        rid = next(v for k, v in s.attrib.items() if k.endswith("}id"))
        target = rels[rid].lstrip("/")
        target = target if target.startswith("xl/") else "xl/" + target
        rows = []
        for row in ET.fromstring(z.read(target)).iter():
            if _local(row) != "row": continue
            cells = []
            for c in row:
                kids = {_local(k): k for k in c}
                v = kids["v"].text if "v" in kids else "".join(x.text or "" for x in c.iter() if _local(x) == "t")
                if c.get("t") == "s" and v: v = shared[int(v)]
                if "f" in kids and kids["f"].text: v = f"={kids['f'].text} -> {v}"
                if v: cells.append(f"{c.get('r')}: {v}")
            rows.append(" | ".join(cells))
        yield f"{path}!/{s.get('name')}", "line", "\n".join(rows), "sheet"

def opendocument(path, data):
    root = ET.fromstring(_zip(data).read("content.xml"))
    yield path, "line", "\n".join("".join(e.itertext()) for e in root.iter() if _local(e) in ("p", "h")), ""

def epub(path, data):
    z = _zip(data)
    for n in sorted(z.namelist()):
        if n.lower().endswith((".xhtml", ".html", ".htm")):
            s = z.read(n).decode("utf-8", "replace")
            s = re.sub(r"(?is)<(script|style)\b.*?</\1>", "", s)
            s = re.sub(r"(?i)</(p|h\d|li|div)>|<br\s*/?>", "\n", s)
            yield f"{path}!/{n}", "line", html.unescape(re.sub(r"<[^>]+>", "", s)).strip(), "chapter file"

def notebook(path, data):
    cells = json.loads(data)["cells"]
    yield path, "line", "\n".join(f"# --- cell {i} ({c['cell_type']})\n{''.join(c.get('source', ''))}" for i, c in enumerate(cells, 1)), "outputs omitted"

def image(path, data):
    from PIL import Image
    with Image.open(io.BytesIO(data)) as im:
        yield path, "none", "", f"image {im.width}x{im.height} {im.format}, {getattr(im, 'n_frames', 1)} frame(s), {len(data)} bytes"

def audio(path, data):
    import mutagen
    m = mutagen.File(io.BytesIO(data))
    if m is None: raise ValueError("unrecognised audio")
    i = m.info
    yield path, "none", "", f"audio {i.length:.2f}s, {getattr(i, 'sample_rate', '?')} Hz, {getattr(i, 'channels', '?')} ch, {len(data)} bytes"

SIZES = {1: "b", 2: "h", 3: "i", 4: "q", 5: "f", 6: "d"}
ARRAYS = {7: "b", 11: "i", 12: "q"}

def parse_nbt(data, e):
    out, pos = [], 0
    def num(f):
        nonlocal pos
        v = struct.unpack_from(e + f, data, pos)[0]; pos += struct.calcsize(f if f in "bB" else "=" + f)
        return v
    def string():
        nonlocal pos
        n = num("H"); s = data[pos:pos+n].decode("utf-8", "replace"); pos += n
        return s
    def value(tag, name, d):
        nonlocal pos
        if d > 64 or len(out) > 200_000: raise ValueError("NBT too large")
        pad = "  " * d + name
        if tag in SIZES: out.append(f"{pad}: {num(SIZES[tag])}")
        elif tag == 8: out.append(f'{pad}: "{string()}"')
        elif tag in ARRAYS:
            n, f = num("i"), ARRAYS[tag]
            size = {"b": 1, "i": 4, "q": 8}[f]
            if n < 0 or pos + n * size > len(data): raise ValueError("bad array")
            head = struct.unpack_from(f"{e}{min(n, 32)}{f}", data, pos); pos += n * size
            out.append(f"{pad}: array of {n}, first {list(head)}")
        elif tag == 9:
            t, n = num("b"), num("i")
            if n > len(data): raise ValueError("bad list")
            out.append(f"{pad}: list of {n}")
            for i in range(n): value(t, f"[{i}]", d + 1)
        elif tag == 10:
            out.append(pad)
            while (t := num("b")): value(t, string(), d + 1)
        else: raise ValueError("bad tag")
    root = num("b")
    if root not in (9, 10): raise ValueError("not NBT")
    value(root, string() or "root", 0)
    if pos != len(data): raise ValueError("trailing bytes")
    return "\n".join(out)

def nbt(path, data):
    raw, order = data, "<>" if path.lower().endswith(".mcstructure") else "><"
    if data[:2] == b"\x1f\x8b":
        raw = gzip.GzipFile(fileobj=io.BytesIO(data)).read(LIMIT + 1)
        if len(raw) > LIMIT: raise ValueError("unpacks too large")
    elif len(data) > 8 and struct.unpack_from("<I", data, 4)[0] == len(data) - 8:
        raw, order = data[8:], "<"  # Bedrock level.dat header
    for e in order:
        try:
            yield path, "line", parse_nbt(raw, e), f"NBT ({'Java' if e == '>' else 'Bedrock'})"
            return
        except (ValueError, struct.error, RecursionError): pass
    raise ValueError("not a readable NBT file")

def database(path, data):
    fd, tmp = tempfile.mkstemp()
    try:
        os.write(fd, data); os.close(fd)
        c = sqlite3.connect(f"file:{tmp}?mode=ro", uri=True)
        try:
            for name, sql in c.execute("SELECT name, sql FROM sqlite_master WHERE type='table'").fetchall():
                q = name.replace('"', '""')
                cur = c.execute(f'SELECT * FROM "{q}" LIMIT 5000')
                head = " | ".join(d[0] for d in cur.description)
                rows = [" | ".join(f"<{len(v)} bytes>" if isinstance(v, bytes) else str(v) for v in r) for r in cur]
                yield f"{path}!/{name}", "line", "\n".join([sql or "", head, *rows]), "table, first 5000 rows at most"
        finally: c.close()
    finally: os.remove(tmp)

EXTRA = {}
for fn, exts in [(docx, "docx docm"), (pptx, "pptx"), (xlsx, "xlsx xlsm"), (opendocument, "odt ods odp"),
                 (epub, "epub"), (notebook, "ipynb"), (image, "png jpg jpeg gif webp bmp tga tif tiff ico"),
                 (audio, "ogg mp3 wav flac m4a"), (nbt, "nbt dat mcstructure schem schematic litematic"),
                 (database, "db sqlite sqlite3")]:
    for x in exts.split(): EXTRA["." + x] = fn
