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
from fastapi.responses import FileResponse, HTMLResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from groq import Groq
from PIL import Image

app = FastAPI(title="Iman Étude")

DATA_DIR = Path("data")
PDF_DIR = DATA_DIR / "pdfs"
DATA_DIR.mkdir(exist_ok=True)
PDF_DIR.mkdir(exist_ok=True)
DB_FILE = DATA_DIR / "cours.json"

# Configuration des API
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


# RECHERCHE ET SUR-ENCADREMENT DANS LE PDF
@app.post("/api/find-in-pdf")
async def find_in_pdf(cours_id: int = Form(...), query: str = Form(...)):
    pdf_path = PDF_DIR / f"{cours_id}.pdf"
    if not pdf_path.exists():
        raise HTTPException(status_code=404, detail="PDF introuvable.")

    doc = fitz.open(pdf_path)
    query_lower = query.lower().strip()
    found_page = 0
    found_text = ""

    # Recherche avec Python d'abord
    for p_num in range(len(doc)):
        page = doc[p_num]
        text_instances = page.search_for(query)
        if not text_instances:
            # Essai d'une recherche plus tolérante sur les mots clés
            words = query_lower.split()
            if len(words) > 1 and all(w in page.get_text().lower() for w in words[:2]):
                text_instances = page.search_for(words[0])

        if text_instances:
            found_page = p_num
            # Encadre la zone sur la page en orange/rose
            for inst in text_instances[:3]:
                # Dessiner un cadre autour de la zone
                rect = inst + (-4, -4, 4, 4)  # Marge
                page.draw_rect(
                    rect,
                    color=(0.98, 0.45, 0.09),  # Orange
                    fill=(1.0, 0.94, 0.93),    # Fond rose très clair
                    width=2,
                    overlay=True,
                )
            found_text = page.get_text()
            break

    # Sauvegarde temporaire pour l'affichage
    temp_pdf_name = f"temp_{cours_id}_{found_page}.pdf"
    temp_path = DATA_DIR / temp_pdf_name
    doc.save(temp_path)
    doc.close()

    return {
        "page_index": found_page,
        "page_total": len(doc),
        "found": found_page >= 0,
        "text_context": found_text[:1200],
        "temp_url": f"/api/temp-pdf/{temp_pdf_name}",
    }


@app.get("/api/temp-pdf/{filename}")
def get_temp_pdf(filename: str):
    temp_path = DATA_DIR / filename
    if not temp_path.exists():
        raise HTTPException(status_code=404)
    return FileResponse(temp_path, media_type="application/pdf")


# CASCADE IA : GEMINI -> GROQ EN SECOURS
@app.post("/api/ask-ai")
async def ask_ai(cours_id: int = Form(...), query: str = Form(...), context: str = Form("")):
    prompt = f"""Tu es l'assistant de révision d'Iman pour son application "Iman Étude".
Explique-lui le cours de manière pédagogique, simple, imagée (comme à un élève de 15 ans curieux), avec des exemples concrets et des émoticônes.

Contexte du cours extrait :
{context}

Question d'Iman :
"{query}"

Reste bienveillant, clair, structuré avec des puces, et concis."""

    # 1. Tentative avec Gemini
    if GEMINI_KEY:
        try:
            model = genai.GenerativeModel("gemini-2.5-flash")
            response = model.generate_content(prompt)
            if response and response.text:
                return {"reply": response.text, "provider": "gemini"}
        except Exception as e:
            print(f"Échec Gemini, bascule sur Groq : {e}")

    # 2. Secours automatique avec Groq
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

    # 3. Réponse locale Python si aucune API ne fonctionne
    fallback_lines = [l for l in context.split("\n") if query.lower() in l.lower()]
    fallback_text = "\n• ".join(fallback_lines[:4]) if fallback_lines else context[:400]
    return {
        "reply": f"Voici les extraits trouvés directement dans ton cours par Python :\n\n• {fallback_text}\n\n(Note : les API IA sont actuellement indisponibles, Python te montre l'extrait direct).",
        "provider": "python-fallback",
    }


app.mount("/static", StaticFiles(directory="static"), name="static")
