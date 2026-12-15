FROM python:3.12-slim

# libgomp1: OpenMP runtime needed by LightGBM; git: /version fallback when GIT_SHA is unset
RUN apt-get update && apt-get install -y --no-install-recommends libgomp1 git \
    && rm -rf /var/lib/apt/lists/*

WORKDIR /app
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

COPY . .
ARG GIT_SHA=unknown
ENV GIT_SHA=${GIT_SHA} PYTHONUNBUFFERED=1

RUN useradd --create-home anvaya && chown -R anvaya /app
USER anvaya

EXPOSE 8000
CMD ["uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8000"]
