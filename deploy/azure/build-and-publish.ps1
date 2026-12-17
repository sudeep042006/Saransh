param(
    [switch]$Push,
    [string]$Tag = (git rev-parse --short HEAD)
)

$ErrorActionPreference = "Stop"

Write-Host "Building linux/amd64 images for tag '$Tag'..."
docker build --platform linux/amd64 -f ocr_service/Dockerfile -t saransh-ocr:local .
docker build --platform linux/amd64 -f backend/Dockerfile -t saransh-backend:local .

$acrBackend = "acrsaransh.azurecr.io/saransh-backend:$Tag"
$acrOcr = "acrsaransh.azurecr.io/saransh-ocr:$Tag"

docker tag saransh-backend:local $acrBackend
docker tag saransh-ocr:local $acrOcr

Write-Host "Tagged:"
Write-Host "  $acrBackend"
Write-Host "  $acrOcr"

if ($Push) {
    Write-Host "Authenticating with ACR acrsaransh..."
    az acr login --name acrsaransh
    docker push $acrOcr
    docker push $acrBackend
    az acr repository show-tags --name acrsaransh --repository saransh-ocr --output table
    az acr repository show-tags --name acrsaransh --repository saransh-backend --output table
} else {
    Write-Host "Local build complete. Re-run with -Push after verification to upload to acrsaransh.azurecr.io."
}

