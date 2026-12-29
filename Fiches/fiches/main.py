import io
import json
import os
from datetime import datetime
from pathlib import Path

import fitz  # PyMuPDF pour lire les PDF
import pytesseract
from fastapi import FastAPI, File, Form, HTTPException, UploadFile
from fastapi.responses import FileResponse, HTMLResponse
from fastapi.staticfiles import StaticFiles
from PIL import Image

app = FastAPI(title="StudyFlow - Mes Fiches")

DATA_DIR = Path("data")
DATA_DIR.mkdir(exist_ok=True)
DB_FILE = DATA_DIR / "cours.json"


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


@app.post("/api/upload")
async def upload_cours(
    titre: str = Form(...),
    matiere: str = Form("Général"),
    file: UploadFile = File(...),
):
    filename = file.filename.lower()
    content = await file.read()
    extracted_text = ""

    try:
        if filename.endswith(".pdf"):
            doc = fitz.open(stream=content, filetype="pdf")
            pages = [page.get_text() for page in doc]
            extracted_text = "\n\n".join(pages).strip()
            source_type = "PDF"
        elif filename.endswith((".png", ".jpg", ".jpeg", ".webp")):
            image = Image.open(io.BytesIO(content))
            extracted_text = pytesseract.image_to_string(image, lang="fra+eng").strip()
            source_type = "Image (OCR)"
        else:
            raise HTTPException(
                status_code=400,
                detail="Format non supporté. Envoie un fichier PDF, PNG ou JPG.",
            )
    except HTTPException:
        raise
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"Erreur de lecture : {str(e)}")

    if not extracted_text:
        extracted_text = "(Aucun texte détecté automatiquement dans ce fichier.)"

    nouveau_cours = {
        "id": int(datetime.now().timestamp() * 1000),
        "titre": titre.strip(),
        "matiere": matiere.strip() or "Général",
        "type": source_type,
        "fichier": file.filename,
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
    return {"ok": True}


app.mount("/static", StaticFiles(directory="static"), name="static")
