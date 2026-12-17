# Saransh — Docker & Azure Production Deployment Guide

## 1. Existing Azure Infrastructure (`rg-saransh-prod`, `uaenorth`)

- Container Registry: `acrsaransh.azurecr.io` (Basic SKU, admin disabled — use `az acr login` or managed identity `AcrPull`)
- Container Apps Environment: `cae-saransh-prod`
- Backend App: `ca-saransh-backend` (external ingress, port `8000`, `2.0` vCPU / `4.0 GiB`, `minReplicas=1, maxReplicas=1`)
- OCR App: `ca-saransh-ocr` (internal ingress, port `8001`, `1.0` vCPU / `2.0 GiB`)
- Frontend App: `ca-saransh-frontend` (external ingress, port `8080`, `0.25` vCPU / `0.5 GiB`, `minReplicas=0, maxReplicas=1`, managed identity `id-saransh-prod`)

## 2. Local Docker Build (`linux/amd64`)

Run from the repository root:

```powershell
docker build --platform linux/amd64 -f ocr_service/Dockerfile -t saransh-ocr:local .
docker build --platform linux/amd64 -f backend/Dockerfile -t saransh-backend:local .
docker build --platform linux/amd64 --build-arg VITE_API_BASE_URL=https://ca-saransh-backend.purpledesert-db38426d.uaenorth.azurecontainerapps.io -f frontend/Dockerfile -t saransh-frontend:local frontend
```

## 3. Local Integration Testing

```powershell
docker compose up -d
```

Verify health:

```powershell
curl.exe -fsS http://127.0.0.1:8001/health
curl.exe -fsS http://127.0.0.1:8000/health
```

## 4. Publish to Azure Container Registry (`acrsaransh.azurecr.io`)

```powershell
$SHA = git rev-parse --short HEAD
az acr login --name acrsaransh
docker tag saransh-ocr:local acrsaransh.azurecr.io/saransh-ocr:$SHA
docker tag saransh-backend:local acrsaransh.azurecr.io/saransh-backend:$SHA
docker push acrsaransh.azurecr.io/saransh-ocr:$SHA
docker push acrsaransh.azurecr.io/saransh-backend:$SHA
az acr repository show-tags --name acrsaransh --repository saransh-ocr --output table
az acr repository show-tags --name acrsaransh --repository saransh-backend --output table
```

## 5. Production Environment Variables

- **Backend secrets:** `SUPABASE_URL`, `SUPABASE_PUBLISHABLE_KEY`, `SUPABASE_SECRET_KEY`, `AZURE_OPENAI_ENDPOINT`, `AZURE_OPENAI_API_KEY`, `GEMINI_API_KEY`, `OPENROUTER_API`.
- **Backend config:** `SUPABASE_JWKS_URL`, `SUPABASE_STORAGE_BUCKET=saransh`, `OCR_SERVICE_URL=http://ca-saransh-ocr`, `CORS_ORIGINS=["https://<swa-host>.azurestaticapps.net"]`, `AZURE_OPENAI_DEPLOYMENT=gpt-4.1-mini`, `AZURE_OPENAI_TPM=200000`, `AZURE_OPENAI_RPM=200`, `DOCUMENT_CONCURRENCY=2`, `OCR_CONCURRENCY=2`, `EMBEDDING_BATCH_SIZE=16`, `DB_WRITE_BATCH_SIZE=150`, `FACT_BATCH_SIZE=8`, `FACT_MAX_BATCH_CHARS=6000`, `LLM_MAX_CONCURRENCY=4`, `SUMMARY_SINGLE_PASS_MAX_CHARS=80000`.
- **Frontend build-time arg:** `VITE_API_BASE_URL=https://ca-saransh-backend.purpledesert-db38426d.uaenorth.azurecontainerapps.io` (public URL only; update backend `CORS_ORIGINS` to include the `ca-saransh-frontend` HTTPS origin).

