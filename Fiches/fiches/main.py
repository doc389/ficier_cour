import io
import json
import os
import re
from datetime import datetime
from pathlib import Path
from typing import List

import fitz  # PyMuPDF
import google.generativeai as genai
import pytesseract
from fastapi import FastAPI, File, Form, HTTPException, UploadFile
from fastapi.responses import FileResponse, HTMLResponse, Response
from fastapi.staticfiles import StaticFiles
from groq import Groq
from PIL import Image
from supabase import Client, create_client

app = FastAPI(title="Iman Étude")

DATA_DIR = Path("data")
PDF_DIR = DATA_DIR / "pdfs"
DATA_DIR.mkdir(exist_ok=True)
PDF_DIR.mkdir(exist_ok=True)
DB_FILE = DATA_DIR / "cours.json"

GEMINI_KEY = os.getenv("GEMINI_API_KEY", "")
GROQ_KEY = os.getenv("GROQ_API_KEY", "")
SUPABASE_URL = os.getenv("SUPABASE_URL", "")
SUPABASE_KEY = os.getenv("SUPABASE_KEY", "")

if GEMINI_KEY:
    genai.configure(api_key=GEMINI_KEY)

sb: Client | None = None
if SUPABASE_URL and SUPABASE_KEY:
    try:
        sb = create_client(SUPABASE_URL, SUPABASE_KEY)
    except Exception as e:
        print(f"Erreur init Supabase : {e}")
        sb = None


def load_cours():
    if sb:
        try:
            res = sb.table("cours").select("*").order("id", desc=True).execute()
            return res.data or []
        except Exception as e:
            print(f"Erreur lecture Supabase : {e}")
    if not DB_FILE.exists():
        return []
    try:
        return json.loads(DB_FILE.read_text(encoding="utf-8"))
    except Exception:
        return []


def save_cours_item(item: dict):
    if sb:
        try:
            sb.table("cours").insert(item).execute()
            return
        except Exception as e:
            print(f"Erreur écriture Supabase : {e}")
    items = load_cours()
    items.insert(0, item)
    DB_FILE.write_text(json.dumps(items, ensure_ascii=False, indent=2), encoding="utf-8")


def delete_cours_item(cours_id: int):
    if sb:
        try:
            sb.table("cours").delete().eq("id", cours_id).execute()
            sb.storage.from_("pdfs").remove([f"{cours_id}.pdf"])
        except Exception as e:
            print(f"Erreur suppression Supabase : {e}")
    if DB_FILE.exists():
        items = [c for c in json.loads(DB_FILE.read_text(encoding="utf-8")) if c["id"] != cours_id]
        DB_FILE.write_text(json.dumps(items, ensure_ascii=False, indent=2), encoding="utf-8")
    local_pdf = PDF_DIR / f"{cours_id}.pdf"
    if local_pdf.exists():
        local_pdf.unlink()


def get_pdf_bytes(cours_id: int) -> bytes:
    """Récupère le PDF depuis le cache local ou depuis Supabase Storage."""
    local_pdf = PDF_DIR / f"{cours_id}.pdf"
    if local_pdf.exists():
        return local_pdf.read_bytes()
    if sb:
        try:
            data = sb.storage.from_("pdfs").download(f"{cours_id}.pdf")
            local_pdf.write_bytes(data)
            return data
        except Exception as e:
            print(f"Erreur download Supabase Storage : {e}")
    raise HTTPException(status_code=404, detail="Fichier PDF introuvable.")


def save_pdf_bytes(cours_id: int, pdf_bytes: bytes) -> str:
    local_pdf = PDF_DIR / f"{cours_id}.pdf"
    local_pdf.write_bytes(pdf_bytes)
    if sb:
        try:
            sb.storage.from_("pdfs").upload(
                f"{cours_id}.pdf",
                pdf_bytes,
                file_options={"content-type": "application/pdf", "upsert": "true"},
            )
            return sb.storage.from_("pdfs").get_public_url(f"{cours_id}.pdf")
        except Exception as e:
            print(f"Erreur upload Supabase Storage : {e}")
    return f"/api/pdf/{cours_id}"


def _extract_real_formulas(text: str):
    """Filtre strictement les vraies formules mathématiques/physiques/chimiques."""
    formulas = []
    seen = set()
    bad_words = (
        "département", "université", "campus", "maître-assistant", "soutenance",
        "présentation", "année académique", "règlement", "projet", "table des matières",
    )
    for raw in text.split("\n"):
        line = raw.strip()
        if len(line) < 3 or len(line) > 120:
            continue
        if any(b in line.lower() for b in bad_words):
            continue
        has_math = bool(re.search(r"(=|≤|≥|≠|≈|√|∑|∫|→|Δ|λ|π|\^)", line)) or (
            bool(re.search(r"[+\-*/]", line)) and bool(re.search(r"\b[a-zA-Z0-9]\s*[+\-*/]\s*[a-zA-Z0-9]", line))
        )
        if has_math and line not in seen:
            seen.add(line)
            formulas.append(line)
    return formulas


def _build_styled_pdf(title: str, subtitle: str, sections: list, is_formula: bool = False) -> bytes:
    """Génère un PDF A4 aux couleurs Iman Étude (orange, rose, blanc) avec PyMuPDF."""
    doc = fitz.open()
    page = doc.new_page(width=595, height=842)

    def draw_header(p):
        p.draw_rect(fitz.Rect(0, 0, 595, 78), color=None, fill=(0.98, 0.45, 0.09))
        p.draw_rect(fitz.Rect(380, 0, 595, 78), color=None, fill=(0.93, 0.28, 0.60))
        p.insert_text((36, 36), "Iman Etude", fontsize=19, color=(1, 1, 1), fontname="helv")
        p.insert_text((36, 58), f"{subtitle} - {title[:55]}", fontsize=11, color=(1, 0.94, 0.92), fontname="helv")

    def draw_footer(p, num):
        p.draw_line((36, 804), (559, 804), color=(0.99, 0.85, 0.83), width=1.0)
        p.insert_text((36, 822), "Genere par Iman Etude", fontsize=9, color=(0.42, 0.45, 0.50), fontname="helv")
        p.insert_text((510, 822), f"Page {num}", fontsize=9, color=(0.42, 0.45, 0.50), fontname="helv")

    draw_header(page)
    page_num = 1
    y = 108

    for sec_title, items in sections:
        if y > 730:
            draw_footer(page, page_num)
            page = doc.new_page(width=595, height=842)
            page_num += 1
            draw_header(page)
            y = 108

        page.insert_text((36, y), sec_title[:75], fontsize=13, color=(0.93, 0.28, 0.60), fontname="helv")
        page.draw_line((36, y + 6), (559, y + 6), color=(0.98, 0.45, 0.09), width=1.6)
        y += 24

        for item in items:
            if y > 745:
                draw_footer(page, page_num)
                page = doc.new_page(width=595, height=842)
                page_num += 1
                draw_header(page)
                y = 108

            if is_formula:
                box = fitz.Rect(36, y - 4, 559, y + 26)
                page.draw_rect(box, color=(0.93, 0.28, 0.60), fill=(1, 0.96, 0.95), width=1.2)
                page.insert_text((48, y + 15), item[:92], fontsize=11, color=(0.76, 0.25, 0.05), fontname="cour")
                y += 36
            else:
                words = item.split()
                lines, cur = [], ""
                for w in words:
                    if len(cur) + len(w) + 1 <= 82:
                        cur = (cur + " " + w).strip()
                    else:
                        lines.append(cur)
                        cur = w
                if cur:
                    lines.append(cur)
                h = max(26, len(lines) * 14 + 12)
                box = fitz.Rect(36, y - 4, 559, y + h - 4)
                page.draw_rect(box, color=(0.99, 0.85, 0.83), fill=(1, 0.97, 0.96), width=1.0)
                page.draw_line((36, y - 4), (36, y + h - 4), color=(0.98, 0.45, 0.09), width=3)
                ty = y + 11
                for ln in lines:
                    page.insert_text((46, ty), ln, fontsize=10, color=(0.12, 0.16, 0.22), fontname="helv")
                    ty += 14
                y += h + 6

        y += 10

    draw_footer(page, page_num)
    out = doc.tobytes()
    doc.close()
    return out


def _generate_summary_text(titre: str, contenu: str) -> str:
    prompt = f"""Fais un VRAI résumé structuré, clair et court du cours "{titre}".
Ignore la page de garde, les noms de professeurs et la table des matières.
Présente le résultat avec des titres numérotés (1., 2., 3.) et des points essentiels à retenir.

Contenu :
{contenu[:6000]}"""
    if GEMINI_KEY:
        try:
            model = genai.GenerativeModel("gemini-2.5-flash")
            res = model.generate_content(prompt)
            if res and res.text:
                return res.text
        except Exception:
            pass
    if GROQ_KEY:
        try:
            client = Groq(api_key=GROQ_KEY)
            comp = client.chat.completions.create(
                model="llama-3.3-70b-versatile",
                messages=[{"role": "user", "content": prompt}],
                temperature=0.5,
            )
            return comp.choices[0].message.content
        except Exception:
            pass
    sents = re.split(r"(?<=[.!?])\s+", contenu.replace("\n", " "))
    good = [s.strip() for s in sents if len(s.strip()) > 35 and "table des matières" not in s.lower()]
    return "\n".join(good[:10]) or contenu[:800]


@app.get("/", response_class=HTMLResponse)
def index():
    return FileResponse("static/index.html")


@app.get("/api/cours")
def list_cours():
    return load_cours()


@app.get("/api/pdf/{cours_id}")
def get_pdf(cours_id: int):
    pdf_bytes = get_pdf_bytes(cours_id)
    return Response(content=pdf_bytes, media_type="application/pdf")


@app.get("/api/pdf-page/{cours_id}/{page_num}")
def get_pdf_page_image(cours_id: int, page_num: int, q: str = ""):
    """Rend la vraie page complète du PDF en PNG net, avec surlignage + cadre + badge 'C'est ici'."""
    pdf_bytes = get_pdf_bytes(cours_id)
    doc = fitz.open(stream=pdf_bytes, filetype="pdf")
    total = len(doc)
    page_num = max(0, min(page_num, total - 1))
    page = doc[page_num]

    if q.strip():
        words = [w for w in re.split(r"\W+", q.lower()) if len(w) > 3]
        hits = page.search_for(q.strip())
        if not hits and words:
            for w in words[:5]:
                hits.extend(page.search_for(w))

        first_rect = None
        for inst in hits[:10]:
            hl = page.add_highlight_annot(inst)
            hl.set_colors(stroke=(1.0, 0.72, 0.25))
            hl.update()
            rect = inst + (-4, -3, 4, 3)
            page.draw_rect(rect, color=(0.93, 0.28, 0.60), width=2.0, overlay=True)
            if first_rect is None:
                first_rect = rect

        # Petit badge "C'est ici" juste au-dessus du premier encadré
        if first_rect is not None:
            bx, by = max(8, first_rect.x0), max(12, first_rect.y0 - 18)
            badge = fitz.Rect(bx, by, bx + 78, by + 15)
            page.draw_rect(badge, color=None, fill=(0.93, 0.28, 0.60), overlay=True)
            page.insert_text((bx + 8, by + 11), "C'est ici", fontsize=9, color=(1, 1, 1), fontname="helv")

    pix = page.get_pixmap(matrix=fitz.Matrix(2, 2))
    img_bytes = pix.tobytes("png")
    doc.close()
    return Response(content=img_bytes, media_type="image/png")


@app.post("/api/upload")
async def upload_cours(
    titre: str = Form(...),
    matiere: str = Form("Général"),
    files: List[UploadFile] = File(...),
):
    if not files:
        raise HTTPException(status_code=400, detail="Aucun fichier envoyé.")

    cours_id = int(datetime.now().timestamp() * 1000)
    extracted_parts = []
    pil_images = []
    source_type = "PDF"
    nb_photos = 0
    pdf_bytes = b""

    try:
        if len(files) == 1 and files[0].filename.lower().endswith(".pdf"):
            pdf_bytes = await files[0].read()
            doc = fitz.open(stream=pdf_bytes, filetype="pdf")
            for page in doc:
                extracted_parts.append(page.get_text())
            doc.close()
            source_type = "PDF"
        else:
            for f in files:
                fname = f.filename.lower()
                if not fname.endswith((".png", ".jpg", ".jpeg", ".webp")):
                    continue
                content = await f.read()
                img = Image.open(io.BytesIO(content)).convert("RGB")
                pil_images.append(img)
                nb_photos += 1
                try:
                    text = pytesseract.image_to_string(img, lang="fra+eng").strip()
                    if text:
                        extracted_parts.append(text)
                except Exception:
                    pass

            if not pil_images:
                raise HTTPException(status_code=400, detail="Envoie un PDF ou des photos.")

            buf = io.BytesIO()
            pil_images[0].save(buf, save_all=True, append_images=pil_images[1:], format="PDF")
            pdf_bytes = buf.getvalue()
            source_type = f"{nb_photos} photo(s) -> PDF"

    except HTTPException:
        raise
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"Erreur : {str(e)}")

    pdf_url = save_pdf_bytes(cours_id, pdf_bytes)

    extracted_text = "\n\n".join(p.strip() for p in extracted_parts if p.strip()).strip()
    if not extracted_text:
        extracted_text = "(Aucun texte détecté automatiquement dans ce fichier.)"

    nouveau_cours = {
        "id": cours_id,
        "titre": titre.strip(),
        "matiere": matiere.strip() or "Général",
        "type": source_type,
        "nb_photos": nb_photos,
        "date": datetime.now().strftime("%d/%m/%Y à %H:%M"),
        "contenu": extracted_text,
        "pdf_url": pdf_url,
    }

    save_cours_item(nouveau_cours)
    return nouveau_cours


@app.delete("/api/cours/{cours_id}")
def delete_cours(cours_id: int):
    delete_cours_item(cours_id)
    return {"ok": True}


@app.post("/api/find-in-pdf")
async def find_in_pdf(cours_id: int = Form(...), query: str = Form(...)):
    pdf_bytes = get_pdf_bytes(cours_id)
    doc = fitz.open(stream=pdf_bytes, filetype="pdf")
    total_pages = len(doc)
    q_clean = query.strip()
    stop = {"explique", "montre", "partie", "comme", "dans", "pour", "avec", "cest", "quoi", "comment", "moi"}
    words = [w for w in re.split(r"\W+", q_clean.lower()) if len(w) > 3 and w not in stop]

    best_page = -1
    best_score = 0
    best_text = ""

    for p_num in range(total_pages):
        page = doc[p_num]
        text = page.get_text()
        t_low = text.lower()
        score = 0
        if page.search_for(q_clean):
            score += 10
        for w in words:
            score += t_low.count(w)
        if score > best_score:
            best_score = score
            best_page = p_num
            best_text = text

    if best_page < 0:
        best_page = 0
        best_text = doc[0].get_text()

    doc.close()

    return {
        "page_index": best_page,
        "page_total": total_pages,
        "found": best_score > 0,
        "text_context": best_text[:2000],
    }


@app.post("/api/ask-ai")
async def ask_ai(cours_id: int = Form(...), query: str = Form(...), context: str = Form("")):
    prompt = f"""Tu es l'assistant vocal d'Iman dans l'application "Iman Étude".
Réponds directement, naturellement et de façon pédagogique (comme à un élève de 15 ans curieux) en te basant UNIQUEMENT sur l'extrait du cours ci-dessous.
Si la question demande de montrer une partie, commence par "C'est ici, dans le passage encadré !" puis explique clairement.

Extrait de la page ciblée :
{context}

Question d'Iman :
"{query}"

Fais court, clair et agréable à écouter à voix haute."""

    # 1. Gemini
    if GEMINI_KEY:
        try:
            model = genai.GenerativeModel("gemini-2.5-flash")
            response = model.generate_content(prompt)
            if response and response.text:
                return {"reply": response.text, "provider": "gemini"}
        except Exception as e:
            print(f"Échec Gemini, bascule sur Groq : {e}")

    # 2. Groq
    if GROQ_KEY:
        try:
            client = Groq(api_key=GROQ_KEY)
            completion = client.chat.completions.create(
                model="llama-3.3-70b-versatile",
                messages=[{"role": "user", "content": prompt}],
                temperature=0.6,
            )
            return {"reply": completion.choices[0].message.content, "provider": "groq"}
        except Exception as e:
            print(f"Échec Groq : {e}")

    # 3. Secours Python ciblé sur les mots-clés de la question (pas juste le début du PDF)
    stop = {"explique", "montre", "partie", "comme", "dans", "pour", "avec", "quoi", "comment", "moi"}
    words = [w for w in re.split(r"\W+", query.lower()) if len(w) > 3 and w not in stop]
    lines = [l.strip() for l in context.split("\n") if l.strip()]
    matched = [l for l in lines if any(w in l.lower() for w in words)] if words else []
    extrait = "\n• ".join((matched or lines)[:4])
    return {
        "reply": f"C'est ici dans ton cours :\n\n• {extrait}",
        "provider": "python-fallback",
    }


@app.get("/api/export-resume/{cours_id}")
def export_resume_pdf(cours_id: int):
    cours = next((c for c in load_cours() if c["id"] == cours_id), None)
    if not cours:
        raise HTTPException(status_code=404, detail="Cours introuvable.")
    summary_text = _generate_summary_text(cours["titre"], cours["contenu"])
    lines = [l.strip(" -*#•") for l in summary_text.split("\n") if l.strip()]
    pdf_bytes = _build_styled_pdf(
        cours["titre"],
        "Fiche de Resume",
        [("Points essentiels a retenir", lines[:24])],
        is_formula=False,
    )
    return Response(
        content=pdf_bytes,
        media_type="application/pdf",
        headers={"Content-Disposition": f'attachment; filename="Resume_{cours_id}.pdf"'},
    )


@app.get("/api/export-formules/{cours_id}")
def export_formules_pdf(cours_id: int):
    cours = next((c for c in load_cours() if c["id"] == cours_id), None)
    if not cours:
        raise HTTPException(status_code=404, detail="Cours introuvable.")
    formulas = _extract_real_formulas(cours["contenu"])
    if not formulas:
        formulas = ["Aucune formule mathematique stricte detectee automatiquement."]
    pdf_bytes = _build_styled_pdf(
        cours["titre"],
        "Fiche de Formules",
        [(f"Formules extraites ({len(formulas)})", formulas)],
        is_formula=True,
    )
    return Response(
        content=pdf_bytes,
        media_type="application/pdf",
        headers={"Content-Disposition": f'attachment; filename="Formules_{cours_id}.pdf"'},
    )


app.mount("/static", StaticFiles(directory="static"), name="static")
