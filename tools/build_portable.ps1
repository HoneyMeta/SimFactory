# Windows portable zip of SimFactory: unzip and double-click start.cmd. No installer, no administrator rights,
# no Python on the PC. Runs on Windows PowerShell 5 (B machine or any Windows PC with Node for the web build).
#
#   powershell -ExecutionPolicy Bypass -File tools\build_portable.ps1 [-Out dist-portable] [-PyVersion 3.12.10]
#              [-SkipWeb] [-NoMes] [-Version x.y.z]
#
# -SkipWeb   use the existing web\dist (no vite build).
# -NoMes     leave out the teaching MES (vfmes\ and sqlalchemy).
# -Version   name the zip with another version (testing); the app still reports vfactory.__version__.
#
# Output (dist-portable\ is in .gitignore):
#   SimFactory-<version>-windows-x64.zip   one top folder SimFactory-<version>\ with
#       start.cmd, README.txt (English + Chinese), LICENSE, ADDITIONAL-PERMISSION.md, NOTICE, THIRD-PARTY-NOTICES.md
#       runtime\   official python.org embeddable Python + requirements.txt (tools\client\runtime.ps1, shared with
#                  the desktop client build; cached in dist-client\cache)
#       app\       vfactory, templates, web\dist, vfmes, launch.py (tools\portable\launch.py)
#   start.cmd runs app\launch.py: data in data\ next to start.cmd, web UI on 127.0.0.1 only, demo accounts
#   (admin / honey123), language of Windows, opens the browser when the server answers.
# Not packed: config\ (LLM keys), data\, plants\, tests\, docs\, node_modules.
param(
    [string]$Repo = '',
    [string]$Out = '',
    [string]$PyVersion = '3.12.10',
    [string]$Version = '',
    [switch]$SkipWeb,
    [switch]$NoMes
)
$ErrorActionPreference = 'Stop'
$ProgressPreference = 'SilentlyContinue'
Add-Type -AssemblyName System.IO.Compression, System.IO.Compression.FileSystem
if (-not $Repo) { $Repo = Split-Path -Parent $PSScriptRoot }
$Repo = (Resolve-Path $Repo).Path
if (-not $Out) { $Out = Join-Path $Repo 'dist-portable' }
$sw = [Diagnostics.Stopwatch]::StartNew()
function Step($m) { Write-Host ("[{0,5:n0}s] {1}" -f $sw.Elapsed.TotalSeconds, $m) }
function Check($what) { if ($LASTEXITCODE -ne 0) { throw "$what failed (exit code $LASTEXITCODE)" } }
function SizeMB($p) { if (Test-Path -LiteralPath $p -PathType Leaf) { return [math]::Round((Get-Item -LiteralPath $p).Length / 1MB, 1) }
    return [math]::Round((Get-ChildItem -LiteralPath $p -Recurse -File | Measure-Object -Property Length -Sum).Sum / 1MB, 1) }
function Mirror($src, $dst, [string[]]$xd = @(), [string[]]$xf = @()) {
    $a = @($src, $dst, '/MIR', '/NFL', '/NDL', '/NJH', '/NJS', '/NP', '/R:1', '/W:1')
    if ($xd.Count) { $a += '/XD'; $a += $xd }
    if ($xf.Count) { $a += '/XF'; $a += $xf }
    & robocopy @a | Out-Null
    if ($LASTEXITCODE -ge 8) { throw "copying $src failed (robocopy $LASTEXITCODE)" }
    $global:LASTEXITCODE = 0
}
if ($env:VF_NODE_DIR) { $env:Path = $env:VF_NODE_DIR + ';' + $env:Path }     # folder with node.exe / npm, if not on PATH

# ---------------------------------------------------------------- 0. version
$ver = ([regex]"__version__\s*=\s*'([^']+)'").Match([IO.File]::ReadAllText("$Repo\vfactory\__init__.py")).Groups[1].Value
if (-not $ver) { throw 'no __version__ in vfactory\__init__.py' }
if ($Version) { $ver = $Version }
$name = "SimFactory-$ver"
Step "SimFactory $ver portable -> $Out"

# ---------------------------------------------------------------- 1. web UI
if (-not $SkipWeb) {
    Step 'web build (vite build)'
    Push-Location (Join-Path $Repo 'web')
    try {
        if (-not (Test-Path node_modules)) { npm ci; Check 'npm ci' }
        $env:VF_KEEP_BUILDS = '1'                     # only this build's files (see web/vite.config.ts)
        npm run build; Check 'npm run build'
        Remove-Item Env:VF_KEEP_BUILDS -ErrorAction SilentlyContinue
    } finally { Pop-Location }
}
if (-not (Test-Path (Join-Path $Repo 'web\dist\index.html'))) { throw 'no web\dist\index.html (web UI not built)' }
if (-not $NoMes -and -not (Test-Path (Join-Path $Repo 'vfmes\__main__.py'))) { throw "no teaching MES in $Repo\vfmes (or use -NoMes)" }

# ---------------------------------------------------------------- 2. Python runtime (same cache as the desktop client)
$cache = Join-Path $Repo 'dist-client\cache'
$rt = Join-Path $cache "runtime-$PyVersion"
$extraReq = @()
if (-not $NoMes) {
    $rt = Join-Path $cache "runtime-$PyVersion-mes"
    $extraReq = @((Join-Path $PSScriptRoot 'client\mes-requirements.txt'))
}
. (Join-Path $PSScriptRoot 'client\runtime.ps1')
Build-VfRuntime -Repo $Repo -Cache $cache -Rt $rt -PyVersion $PyVersion -Log { param($m) Step $m } -ExtraReq $extraReq

# ---------------------------------------------------------------- 3. folder: runtime\, app\, start.cmd, README.txt, licences
$work = Join-Path $Out 'work'
$dir = Join-Path $work $name
if (Test-Path $work) { Remove-Item $work -Recurse -Force }
New-Item -ItemType Directory -Force -Path "$dir\app\web" | Out-Null
Step 'copy runtime and app'
Mirror $rt "$dir\runtime" @() @('.vf-stamp')
Mirror "$Repo\vfactory" "$dir\app\vfactory" @('__pycache__') @('*.pyc', '*.log')
Mirror "$Repo\templates" "$dir\app\templates"
Mirror "$Repo\web\dist" "$dir\app\web\dist"
if (-not $NoMes) {
    Mirror "$Repo\vfmes" "$dir\app\vfmes" @('__pycache__') @('*.pyc', '*.log', 'llm*.json', '*.db', '*.db-*', 'secret.key', '.env')
}
$pd = Join-Path $PSScriptRoot 'portable'
Copy-Item "$pd\launch.py" "$dir\app\launch.py"
Copy-Item "$pd\start.cmd" "$dir\start.cmd"
$readme = [IO.File]::ReadAllText("$pd\README.txt", [Text.Encoding]::UTF8).Replace('{version}', $ver)
[IO.File]::WriteAllText("$dir\README.txt", $readme, (New-Object Text.UTF8Encoding $true))
foreach ($f in 'LICENSE', 'ADDITIONAL-PERMISSION.md', 'NOTICE', 'THIRD-PARTY-NOTICES.md') {
    if (Test-Path "$Repo\$f") { Copy-Item "$Repo\$f" "$dir\$f" }
}
Set-Content -Path "$dir\app\version.txt" -Value $ver -Encoding ASCII

# ---------------------------------------------------------------- 4. zip
$zip = Join-Path $Out "$name-windows-x64.zip"
if (Test-Path $zip) { Remove-Item $zip -Force }
Step 'zip'
[IO.Compression.ZipFile]::CreateFromDirectory($dir, $zip, [IO.Compression.CompressionLevel]::Optimal, $true)
Step ("done: {0}  {1} MB (unpacked {2} MB)" -f $zip, (SizeMB $zip), (SizeMB $dir))
