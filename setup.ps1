# Instala o Jarvis: ambiente virtual, dependencias e modelo de voz offline em portugues (~31 MB)
$ErrorActionPreference = "Stop"
Set-Location $PSScriptRoot

if (-not (Test-Path ".venv")) {
    Write-Host "Criando ambiente virtual..." -ForegroundColor Cyan
    py -3 -m venv .venv
}
& .\.venv\Scripts\python.exe -m pip install --upgrade pip
& .\.venv\Scripts\python.exe -m pip install -r requirements.txt

$modelo = "models\vosk-model-small-pt-0.3"
if (-not (Test-Path $modelo)) {
    Write-Host "Baixando modelo de voz pt-BR (Vosk)..." -ForegroundColor Cyan
    New-Item -ItemType Directory -Force -Path models | Out-Null
    $zip = "models\modelo-pt.zip"
    Invoke-WebRequest -Uri "https://alphacephei.com/vosk/models/vosk-model-small-pt-0.3.zip" -OutFile $zip
    Expand-Archive -Path $zip -DestinationPath models -Force
    Remove-Item $zip
}
$voz = "models\piper\pt_BR-faber-medium.onnx"
if (-not (Test-Path $voz)) {
    Write-Host "Baixando voz do Jarvis (Piper pt-BR, ~60 MB)..." -ForegroundColor Cyan
    New-Item -ItemType Directory -Force -Path models\piper | Out-Null
    $url = "https://huggingface.co/rhasspy/piper-voices/resolve/main/pt/pt_BR/faber/medium/pt_BR-faber-medium.onnx"
    Invoke-WebRequest -Uri $url -OutFile $voz
    Invoke-WebRequest -Uri "$url.json" -OutFile "$voz.json"
}
Write-Host "Pronto! Rode: .\jarvis.bat" -ForegroundColor Green
