FROM python:3.12-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1 \
    DJANGO_SETTINGS_MODULE=bigstore.settings.dev

WORKDIR /app

COPY requirements.txt requirements-dev.txt ./
ARG REQUIREMENTS=requirements-dev.txt
RUN pip install -r ${REQUIREMENTS}

COPY . .

RUN useradd --create-home bigstore && chown -R bigstore /app
USER bigstore

EXPOSE 8000
CMD ["gunicorn", "bigstore.wsgi:application", "--bind", "0.0.0.0:8000", "--workers", "3"]
