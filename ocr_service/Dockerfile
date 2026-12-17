# syntax=docker/dockerfile:1
FROM python:3.11-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1

WORKDIR /app

RUN apt-get update && apt-get install -y --no-install-recommends \
    curl \
    ca-certificates \
    libgl1 \
    libglib2.0-0 \
    libgomp1 \
    && rm -rf /var/lib/apt/lists/*

COPY ocr_service/requirements.txt /app/ocr_service/requirements.txt
RUN pip install --upgrade pip && pip install -r /app/ocr_service/requirements.txt

# Pre-download RapidOCR ONNX models into image layers
RUN python -c "from rapidocr import RapidOCR; RapidOCR()"

COPY ocr_service /app/ocr_service

EXPOSE 8001

HEALTHCHECK --interval=30s --timeout=5s --start-period=25s --retries=3 \
    CMD curl -fsS http://127.0.0.1:8001/health || exit 1

CMD ["uvicorn", "ocr_service.app:app", "--host", "0.0.0.0", "--port", "8001", "--workers", "1"]

