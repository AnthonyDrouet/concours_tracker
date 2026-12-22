# Concours Tracker : un seul conteneur (FastAPI + planificateur + modules collector / gmail_sorter).
# Image multi-architecture (amd64 + arm64) : aucune dépendance native lourde.
#   docker buildx build --platform linux/amd64,linux/arm64 -t concours-tracker .
FROM python:3.12-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1 \
    PIP_DISABLE_PIP_VERSION_CHECK=1 \
    DATA_DIR=/data \
    DB_PATH=/data/concours.db \
    TZ=Europe/Paris

WORKDIR /srv

# Dépendances d'abord (meilleur cache de build). pytest reste dans requirements.txt : léger, utile pour diagnostiquer.
COPY requirements.txt .
RUN pip install -r requirements.txt

# Code applicatif : app/, collector/, gmail_sorter/, shared/ (schéma SQL)
COPY app/ ./app/
COPY collector/ ./collector/
COPY gmail_sorter/ ./gmail_sorter/
COPY shared/ ./shared/

# Utilisateur non-root ; /data est le volume (base SQLite, profil, jetons Gmail)
RUN useradd --system --uid 1000 --create-home concours \
    && mkdir -p /data && chown -R concours:concours /data
USER concours
VOLUME ["/data"]
EXPOSE 8080

# L'API exige la clé : le contrôle réutilise la même logique que l'application (variable ou fichier /data/api_key).
HEALTHCHECK --interval=30s --timeout=5s --start-period=20s --retries=3 \
  CMD ["python", "-c", "import urllib.request as u; from app.config import api_key; u.urlopen(u.Request('http://127.0.0.1:8080/api/health', headers={'X-API-Key': api_key()}), timeout=4)"]

# Un seul worker : le planificateur vit dans le process.
CMD ["uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8080", "--workers", "1"]
