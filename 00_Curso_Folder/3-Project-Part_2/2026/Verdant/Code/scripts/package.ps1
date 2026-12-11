# =============================================================================
#  Monta o ZIP de entrega no formato exigido pelo enunciado:
#
#      team1_verdant_greenhouse_part2/
#      |-- Report/Team_1_Final_Report.pdf
#      |-- Report/Technical_Specifications.pdf
#      |-- Code/            (repositório completo)
#      |-- Video/           (o MP4 entra aqui)
#      |-- README.md
#
#  Uso (na raiz do repositório, Windows PowerShell):
#      powershell -NoProfile -ExecutionPolicy Bypass -File scripts\package.ps1
#      powershell -NoProfile -ExecutionPolicy Bypass -File scripts\package.ps1 -SkipZip
#
#  A flag -ExecutionPolicy Bypass é necessária porque o Windows bloqueia scripts
#  .ps1 por padrão. Alternativa sem script: clique com o botão direito na pasta
#  dist\team1_verdant_greenhouse_part2 e escolha "Compactar em arquivo ZIP".
# =============================================================================
[CmdletBinding()]
param(
    [string]$Team = "team1",
    [string]$Name = "verdant_greenhouse",
    [string]$OutDir = "",
    [switch]$SkipZip
)

$ErrorActionPreference = "Stop"
$root = Split-Path -Parent $PSScriptRoot
$folderName = "${Team}_${Name}_part2"
if (-not $OutDir) { $OutDir = Join-Path $root "dist" }
$stage = Join-Path $OutDir $folderName

Write-Host "==> Reconstruindo a area de entrega em $stage"
if (Test-Path $stage) { Remove-Item -Recurse -Force $stage }
New-Item -ItemType Directory -Force -Path (Join-Path $stage "Report") | Out-Null
New-Item -ItemType Directory -Force -Path (Join-Path $stage "Code")   | Out-Null
New-Item -ItemType Directory -Force -Path (Join-Path $stage "Video")  | Out-Null

# --- 1. relatórios ----------------------------------------------------------
$reportSources = @(
    @{ Path = "docs\Team_1_Final_Report.pdf";        Dest = "Report\Team_1_Final_Report.pdf" },
    @{ Path = "docs\Technical_Specifications.pdf";   Dest = "Report\Technical_Specifications.pdf" }
)
foreach ($item in $reportSources) {
    $source = Join-Path $root $item.Path
    if (Test-Path $source) {
        Copy-Item $source (Join-Path $stage $item.Dest)
        Write-Host "    + $($item.Dest)"
    } else {
        Write-Warning "faltando: $($item.Path) (gere antes de empacotar)"
    }
}

# --- 2. código --------------------------------------------------------------
# Copia o repositório sem lixo de execução, caches e material de entrega.
# /XF só aceita nomes/patterns, não caminhos: os artefatos em data\ são removidos
# logo abaixo, depois da cópia.
$excludeDirs = @("__pycache__", ".pytest_cache", "dist", ".git", ".tmp", "node_modules", ".vscode")
$codeStage = Join-Path $stage "Code"
robocopy $root $codeStage /E /NFL /NDL /NJH /NJS /NP `
    /XD $excludeDirs `
    /XF *.pyc test_out.txt sim_out.txt | Out-Null

# Remove os artefatos de execução que o robocopy possa ter trazido.
foreach ($pattern in @("data\telemetry.csv", "data\decisions.jsonl", "data\metrics.jsonl")) {
    $candidate = Join-Path $codeStage $pattern
    if (Test-Path $candidate) { Remove-Item $candidate -Force }
}
Get-ChildItem -Path $codeStage -Recurse -Include "sim_*" -File -ErrorAction SilentlyContinue |
    Remove-Item -Force -ErrorAction SilentlyContinue
Write-Host "    + Code\ (repositorio)"

# --- 3. README na raiz ------------------------------------------------------
$readme = Join-Path $root "README.md"
if (Test-Path $readme) {
    Copy-Item $readme (Join-Path $stage "README.md")
    Write-Host "    + README.md"
}

# --- 4. vídeo ---------------------------------------------------------------
$video = Get-ChildItem -Path (Join-Path $root "docs") -Filter "*.mp4" -ErrorAction SilentlyContinue |
    Select-Object -First 1
if ($video) {
    Copy-Item $video.FullName (Join-Path $stage "Video\Team_1_Demo_Video.mp4")
    Write-Host "    + Video\Team_1_Demo_Video.mp4 ($([math]::Round($video.Length/1MB,1)) MB)"
} else {
    # Texto SEM acentos de proposito: o Windows PowerShell 5.1 grava .ps1 em
    # ANSI e ``Set-Content -Encoding utf8`` insere BOM, o que corrompe acentos.
    # A nota e temporaria; ASCII evita o problema por completo.
    $note = @"
Coloque aqui o arquivo Team_1_Demo_Video.mp4 (10-15 min, 1080p).

Roteiro: docs/Video_Script.md
Checklist de gravacao: docs/Video_Script.pdf (secao de pre-producao)
Versao curta (8 min): docs/ROTEIRO_MINIMO.md

Este arquivo de aviso deve ser removido antes de enviar o ZIP.
"@
    $notePath = Join-Path $stage "Video\LEIA-ME.txt"
    [System.IO.File]::WriteAllText($notePath, $note, (New-Object System.Text.UTF8Encoding($false)))
    Write-Warning "Video nao encontrado em docs\*.mp4 - foi criado um LEIA-ME no lugar"
}

# --- 5. ZIP -----------------------------------------------------------------
if (-not $SkipZip) {
    $zipPath = Join-Path $OutDir "$folderName.zip"
    if (Test-Path $zipPath) { Remove-Item $zipPath -Force }
    Write-Host "==> Compactando em $zipPath"
    Compress-Archive -Path $stage -DestinationPath $zipPath -CompressionLevel Optimal
    $sizeMb = [math]::Round((Get-Item $zipPath).Length / 1MB, 2)
    Write-Host "==> OK: $zipPath ($sizeMb MB)"

    Write-Host "==> Testando o ZIP (listagem das primeiras entradas)"
    Add-Type -AssemblyName System.IO.Compression.FileSystem
    $archive = [System.IO.Compression.ZipFile]::OpenRead($zipPath)
    $archive.Entries | Select-Object -First 12 | ForEach-Object { "    $($_.FullName)" }
    $count = $archive.Entries.Count
    $archive.Dispose()
    Write-Host "    ($count entradas no total)"
    Write-Host ""
    Write-Host "Antes de enviar no Moodle:"
    Write-Host "  1. confira que Report/ tem os DOIS PDFs;"
    Write-Host "  2. confira que Video/ tem o MP4 (e nenhum LEIA-ME.txt);"
    Write-Host "  3. extraia o ZIP em outra pasta e abra o README para testar."
}
