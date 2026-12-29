import io
import json
import os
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

app = FastAPI(title="Iman Étude")

DATA_DIR = Path("data")
PDF_DIR = DATA_DIR / "pdfs"
DATA_DIR.mkdir(exist_ok=True)
PDF_DIR.mkdir(exist_ok=True)
DB_FILE = DATA_DIR / "cours.json"

GEMINI_KEY = os.getenv("GEMINI_API_KEY", "")
GROQ_KEY = os.getenv("GROQ_API_KEY", "")

if GEMINI_KEY:
    genai.configure(api_key=GEMINI_KEY)


def load_cours():
    if not DB_FILE.exists():
        return []
    try:
        return json.loads(DB_FILE.read_text(encoding="utf-8"))
    except Exception:
        return []


def save_cours(items):
    DB_FILE.write_text(json.dumps(items, ensure_ascii=False, indent=2), encoding="utf-8")


@app.get("/", response_class=HTMLResponse)
def index():
    return FileResponse("static/index.html")


@app.get("/api/cours")
def list_cours():
    return load_cours()


@app.get("/api/pdf/{cours_id}")
def get_pdf(cours_id: int):
    pdf_path = PDF_DIR / f"{cours_id}.pdf"
    if not pdf_path.exists():
        raise HTTPException(status_code=404, detail="Fichier PDF introuvable.")
    return FileResponse(pdf_path, media_type="application/pdf")


@app.get("/api/pdf-page/{cours_id}/{page_num}")
def get_pdf_page_image(cours_id: int, page_num: int, q: str = ""):
    """Rend une page du PDF en image PNG nette, avec surlignage + cadre orange/rose si q est fourni."""
    pdf_path = PDF_DIR / f"{cours_id}.pdf"
    if not pdf_path.exists():
        raise HTTPException(status_code=404, detail="PDF introuvable.")

    doc = fitz.open(pdf_path)
    total = len(doc)
    page_num = max(0, min(page_num, total - 1))
    page = doc[page_num]

    if q.strip():
        words = [w for w in q.lower().split() if len(w) > 3]
        hits = page.search_for(q.strip())
        if not hits and words:
            for w in words[:4]:
                hits.extend(page.search_for(w))

        for inst in hits[:8]:
            hl = page.add_highlight_annot(inst)
            hl.set_colors(stroke=(1.0, 0.72, 0.25))
            hl.update()
            rect = inst + (-4, -3, 4, 3)
            page.draw_rect(
                rect,
                color=(0.93, 0.28, 0.60),
                width=2.0,
                overlay=True,
            )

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
    pdf_path = PDF_DIR / f"{cours_id}.pdf"
    extracted_parts = []
    pil_images = []
    source_type = "PDF"
    nb_photos = 0

    try:
        if len(files) == 1 and files[0].filename.lower().endswith(".pdf"):
            content = await files[0].read()
            pdf_path.write_bytes(content)
            doc = fitz.open(stream=content, filetype="pdf")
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
                text = pytesseract.image_to_string(img, lang="fra+eng").strip()
                if text:
                    extracted_parts.append(text)

            if not pil_images:
                raise HTTPException(status_code=400, detail="Envoie un PDF ou des photos.")

            pil_images[0].save(
                pdf_path,
                save_all=True,
                append_images=pil_images[1:],
                format="PDF",
            )
            source_type = f"{nb_photos} photo(s) → PDF"

    except HTTPException:
        raise
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"Erreur : {str(e)}")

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
    }

    cours = load_cours()
    cours.insert(0, nouveau_cours)
    save_cours(cours)
    return nouveau_cours


@app.delete("/api/cours/{cours_id}")
def delete_cours(cours_id: int):
    cours = load_cours()
    cours = [c for c in cours if c["id"] != cours_id]
    save_cours(cours)
    pdf_path = PDF_DIR / f"{cours_id}.pdf"
    if pdf_path.exists():
        pdf_path.unlink()
    return {"ok": True}


@app.post("/api/find-in-pdf")
async def find_in_pdf(cours_id: int = Form(...), query: str = Form(...)):
    pdf_path = PDF_DIR / f"{cours_id}.pdf"
    if not pdf_path.exists():
        raise HTTPException(status_code=404, detail="PDF introuvable.")

    doc = fitz.open(pdf_path)
    total_pages = len(doc)
    q_clean = query.strip()
    words = [w for w in q_clean.lower().split() if len(w) > 3]
    found_page = -1
    found_text = ""

    for p_num in range(total_pages):
        page = doc[p_num]
        text = page.get_text()
        if page.search_for(q_clean) or (
            words and sum(1 for w in words if w in text.lower()) >= max(1, len(words) // 2)
        ):
            found_page = p_num
            found_text = text
            break

    doc.close()

    target_page = found_page if found_page >= 0 else 0
    return {
        "page_index": target_page,
        "page_total": total_pages,
        "found": found_page >= 0,
        "text_context": found_text[:1500],
        "page_url": (
            f"/api/pdf-page/{cours_id}/{target_page}?q={q_clean}"
            if found_page >= 0
            else f"/api/pdf-page/{cours_id}/{target_page}"
        ),
    }


@app.post("/api/ask-ai")
async def ask_ai(cours_id: int = Form(...), query: str = Form(...), context: str = Form("")):
    prompt = f"""Tu es l'assistant de révision d'Iman pour son application "Iman Étude".
Explique-lui le cours de manière pédagogique, simple, imagée (comme à un élève de 15 ans curieux), avec des exemples concrets et des émoticônes.

Contexte du cours extrait :
{context}

Question d'Iman :
"{query}"

Reste bienveillant, clair, structuré avec des puces, et concis."""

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
                temperature=0.7,
            )
            return {"reply": completion.choices[0].message.content, "provider": "groq"}
        except Exception as e:
            print(f"Échec Groq : {e}")

    # 3. Fallback Python
    q_lower = query.lower()
    fallback_lines = [l.strip() for l in context.split("\n") if l.strip() and q_lower in l.lower()]
    fallback_text = "\n• ".join(fallback_lines[:4]) if fallback_lines else context[:400]
    return {
        "reply": f"Voici les extraits trouvés directement dans ton cours par Python :\n\n• {fallback_text}",
        "provider": "python-fallback",
    }


app.mount("/static", StaticFiles(directory="static"), name="static")
