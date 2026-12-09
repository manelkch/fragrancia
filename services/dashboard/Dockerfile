# Image du service dashboard. Construite depuis services/ (contexte) pour inclure services/common.
FROM python:3.12-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1 \
    PIP_DISABLE_PIP_VERSION_CHECK=1

# Même disposition que sur le poste : le "-e ../common" de requirements.txt fonctionne tel quel.
COPY common /srv/common
WORKDIR /srv/dashboard
COPY dashboard/requirements.txt .
RUN pip install -r requirements.txt

COPY dashboard/app ./app

# Le service ne tourne pas en root (une faille dans le code ne donne pas les droits root du conteneur).
RUN useradd --system --no-create-home appuser
USER appuser

EXPOSE 8000
CMD ["uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8000"]
