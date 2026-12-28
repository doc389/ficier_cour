# Mes fiches

## Supabase (à faire en premier)
1. Créer un projet gratuit sur supabase.com.
2. SQL Editor : coller tout `supabase.sql`, puis Run (crée la table et le bucket privé).
3. `SUPABASE_URL` : l'URL du projet. `SUPABASE_KEY` : une clé **secrète** `sb_secret_...`
   (Project Settings > API Keys). Jamais la clé publishable, et jamais dans GitHub.

## Tester sur PC (VS Code, Python 3.12)
1. Ouvrir le dossier, puis un terminal.
2. `python -m venv .venv`, puis `.venv\Scripts\activate` (Mac/Linux : `source .venv/bin/activate`).
3. `pip install -r requirements.txt` puis `playwright install chromium`.
4. Copier `.env.example` en `.env` et remplir les clés (aistudio.google.com et console.groq.com).
5. `uvicorn main:app --reload`, puis ouvrir http://localhost:8000.

## GitHub puis Render
1. Créer un dépôt **privé** vide sur GitHub.
2. `git init && git add . && git commit -m "v1" && git branch -M main`
3. `git remote add origin URL_DU_DEPOT && git push -u origin main` (vérifier que `.env` n'est pas envoyé).
4. Sur render.com : New > Web Service > choisir le dépôt > Runtime **Docker** > Instance **Free**.
5. Environment : ajouter `GEMINI_API_KEY`, `GROQ_API_KEY`, `SUPABASE_URL`, `SUPABASE_KEY`, `APP_PIN` (long de préférence). Déployer.

## Installer sur le téléphone
- Android (Chrome) : ouvrir l'URL Render > menu ⋮ > Installer l'application.
- iPhone (Safari) : Partager > Sur l'écran d'accueil.

## Limites à connaître
- Supabase gratuit **met le projet en pause après une semaine sans activité** : les cours sont conservés,
  il faut le réactiver depuis le tableau de bord. Offre : 500 Mo de base, 1 Go de fichiers.
- Voix : `TTS_VOICE=fr-FR-DeniseNeural` ou `fr-FR-HenriNeural`. edge-tts est un service non officiel.
- Les quotas gratuits Gemini et Groq sont limités : une erreur 429 signifie qu'il faut attendre.
- Relis les formules transcrites : une écriture difficile peut être mal lue.
- Photos en JPG ou PNG, 30 pages maximum, ajoutées dans l'ordre.
