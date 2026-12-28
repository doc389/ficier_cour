import html, re, unicodedata, uuid, os, io
from supabase import create_client
import markdown, nh3
from PIL import Image, ImageOps

BUCKET = "cours-pdfs"
MATH = re.compile(r"\$\$.+?\$\$|\\\[.+?\\\]|\\\(.+?\\\)|(?<![\\$])\$[^$\n]+?\$", re.S)
TAGS = {"h1","h2","h3","h4","p","br","ul","ol","li","strong","em","mark","div","span",
        "table","thead","tbody","tr","th","td","blockquote","sub","sup","hr","code","pre"}

def clean(h):
    return nh3.clean(h, tags=TAGS, attributes={t: {"class"} for t in TAGS})

def md_html(text, words=()):
    store = []
    def keep(m):
        store.append(html.escape(m.group(0)))
        return f"MATHX{len(store)-1}X"
    text = MATH.sub(keep, text)
    out = markdown.markdown(text, extensions=["tables", "sane_lists"])
    if words:  # surligne les mots cherchés, hors balises
        rx = re.compile("(" + "|".join(map(re.escape, words)) + r")(?![^<]*>)", re.I)
        out = rx.sub(r"<mark>\1</mark>", out)
    for i, m in enumerate(store):
        out = out.replace(f"MATHX{i}X", m)
    return clean(out)

def shrink(raw):
    im = ImageOps.exif_transpose(Image.open(io.BytesIO(raw))).convert("RGB")
    im.thumbnail((2000, 2000))
    buf = io.BytesIO(); im.save(buf, "JPEG", quality=88)
    return buf.getvalue()

def db():
    return create_client(os.environ["SUPABASE_URL"], os.environ["SUPABASE_KEY"])

def table():
    return db().table("courses")

def save(title, matiere, pages):
    c = {"id": uuid.uuid4().hex[:12], "title": title, "matiere": matiere, "pages": pages,
         "page_count": len(pages), "texte": "\n\n".join(pages)}
    table().insert(c).execute()
    return c

def load(cid):
    rows = table().select("*").eq("id", cid).execute().data
    if not rows:
        raise KeyError(cid)
    return rows[0]

def listing():
    rows = table().select("id,title,matiere,page_count,created_at").order("created_at", desc=True).execute().data
    return [{"id": c["id"], "title": c["title"], "matiere": c["matiere"], "date": c["created_at"][:10],
             "pages": c["page_count"]} for c in rows]

def update(cid, **values):
    table().update(values).eq("id", cid).execute()

def put_pdf(cid, name, data):
    db().storage.from_(BUCKET).upload(f"{cid}/{name}.pdf", data,
                                      {"content-type": "application/pdf", "upsert": "true"})

def get_pdf(cid, name):
    try:
        return db().storage.from_(BUCKET).download(f"{cid}/{name}.pdf")
    except Exception:  # pas encore généré
        return None

def delete(cid):
    load(cid)
    bucket = db().storage.from_(BUCKET)
    names = [f"{cid}/{f['name']}" for f in bucket.list(cid)]
    if names:
        bucket.remove(names)
    table().delete().eq("id", cid).execute()

def full_text(c):
    return "\n\n".join(f"<!-- page {i} -->\n{p}" for i, p in enumerate(c["pages"], 1))

def blocks(c):
    out, section = [], ""
    for n, page in enumerate(c["pages"], 1):
        for part in re.split(r"\n\s*\n|\n(?=#)", page):
            part = part.strip()
            if not part:
                continue
            if part.startswith("## "):
                section = part.splitlines()[0][3:].strip()
            out.append({"id": len(out), "page": n, "section": section, "text": part})
    return out

def norm(s):
    return unicodedata.normalize("NFD", s.lower()).encode("ascii", "ignore").decode()

STOP = set("donne moi la le les de des du un une partie ou on parle explique comme si avais ans que qui est sur dans avec pour grand cours".split())

def words_of(q):
    return [w for w in re.findall(r"\w{3,}", q) if norm(w) not in STOP]

def rank(bs, q):
    ws = [norm(w) for w in words_of(q)]
    scored = [(sum(norm(b["text"]).count(w) + 2 * (w in norm(b["section"])) for w in ws), b) for b in bs]
    return [b for s, b in sorted(scored, key=lambda x: -x[0]) if s]

def section_of(bs, q):
    """Repère « Grand II » ou « partie 2 » dans la question."""
    m = re.search(r"\b(?:grand|partie|section|chapitre)\s+([ivx]+|\d+)\b", norm(q))
    if not m:
        return []
    romans = "i ii iii iv v vi vii viii ix x xi xii".split()
    v = m[1]
    if v.isdigit() and 0 < int(v) <= 12:
        v = romans[int(v) - 1]
    rx = re.compile(rf"^(?:(?:grand|partie|section|chapitre)\s+)?(?:{v}|{m[1]})\b")
    return [b for b in bs if rx.match(norm(b["section"]))]

def blocks_html(bs, q=""):
    out, last = [], None
    for b in bs:
        key = (b["page"], b["section"])
        if key != last:
            out.append(f'<p class="source">Page {b["page"]} · {html.escape(b["section"])}</p>')
            last = key
        out.append(md_html(b["text"], words_of(q)))
    return "".join(out)
