# Builds FFNx's FF7 packages (1998 and Steam) from an upstream source checkout, with 7thDroid's patches
# applied. The release CI runs it (.github/workflows/ffnx.yml); it also runs on a Windows PC.
#
#   powershell -File build.ps1 -Source <FFNx checkout at a release tag> [-OutDir <folder>] [-Patches <dir>]
#                              [-ToolsetVersion 14.44]
#
# Output, in OutDir: FFNx-FF7_1998-v<tag>.0.zip, FFNx-Steam-v<tag>.0.zip, build.json and SHA256SUMS.
#
# The checkout must be at an X.Y.Z release tag, with its submodules and full history (vcpkg's manifest
# pins ports to older versions). The DLL's version is the plain "<tag>.0", as upstream's stable builds
# have it: a "-" anywhere in it would make FFNx a development build.
#
# -ToolsetVersion builds with that MSVC toolset (compiler environment, CMake's generator toolset and vcpkg's
# triplet) instead of the newest installed one.
#
# Nothing is installed and no user-wide vcpkg integration is registered. Unless VCPKG_BINARY_SOURCES is
# already set (the CI sets it to a NuGet feed), vcpkg keeps its downloads, tools and binary cache in
# ".vcpkg-work" beside OutDir. Needs Visual Studio 2026 with the C++ desktop workload and Git.
param(
  [Parameter(Mandatory = $true)][string]$Source,
  [string]$OutDir,
  [string]$Patches,
  # An MSVC toolset to build with instead of the newest installed (for example "14.44"): used when the
  # newest one cannot build this FFNx release's dependencies.
  [string]$ToolsetVersion
)
Set-StrictMode -Version Latest
$ErrorActionPreference = "Continue"  # native commands are judged by their exit code (Run), not by stderr output
$here = Split-Path -Parent $MyInvocation.MyCommand.Path
if (-not $OutDir) { $OutDir = Join-Path $here "out" }
if (-not $Patches) { $Patches = Join-Path $here "patches" }

function Run($what, [scriptblock]$block) {
  & $block
  if ($LASTEXITCODE -ne 0) { throw "$what failed with exit code $LASTEXITCODE" }
}

function Capture($what, [scriptblock]$block) {
  $result = & $block
  if ($LASTEXITCODE -ne 0) { throw "$what failed with exit code $LASTEXITCODE" }
  return ($result | Out-String).Trim()
}

$Source = (Resolve-Path $Source).Path
New-Item -ItemType Directory -Force $OutDir | Out-Null
$OutDir = (Resolve-Path $OutDir).Path

# The release tag the checkout is at, and the DLL version derived from it.
$tag = Capture "git describe" { git -C $Source describe --tags --exact-match }
if ($tag -notmatch '^\d+\.\d+\.\d+$') { throw "the checkout is at '$tag', which is not a stable X.Y.Z release tag" }
$Version = "$tag.0"
$commit = Capture "git rev-parse" { git -C $Source rev-parse HEAD }
$baseline = (Get-Content (Join-Path $Source "vcpkg.json") -Raw | ConvertFrom-Json)."builtin-baseline"
if (-not $baseline) { throw "vcpkg.json has no builtin-baseline" }

# Patches: applied once; an already-applied patch (a rerun on the same checkout) is skipped, a patch that
# does not apply stops the build.
$patchList = @()
foreach ($patch in (Get-ChildItem -Path $Patches -Filter *.patch | Sort-Object Name)) {
  $hash = (Get-FileHash -Algorithm SHA256 $patch.FullName).Hash.ToLower()
  $patchList += [ordered]@{ name = $patch.Name; sha256 = $hash }
  & git -C $Source apply --check --reverse $patch.FullName 2>$null
  if ($LASTEXITCODE -eq 0) { Write-Output "patch already applied: $($patch.Name)"; continue }
  Run "patch check $($patch.Name) (does it still apply to FFNx ${tag}?)" { git -C $Source apply --check $patch.FullName }
  Run "patch $($patch.Name)" { git -C $Source apply $patch.FullName }
  Write-Output "patch applied: $($patch.Name)"
}
if ($patchList.Count -eq 0) { throw "no patches found in $Patches" }

# The 32-bit MSVC environment, for this process only.
$vs = & "${env:ProgramFiles(x86)}\Microsoft Visual Studio\Installer\vswhere.exe" -prerelease -latest -property installationPath
if (-not $vs) { throw "Visual Studio was not found" }
$vcvars = Join-Path $env:TEMP "ffnx-vcvars.txt"
$vcvarsVer = if ($ToolsetVersion) { "-vcvars_ver=$ToolsetVersion" } else { "" }
cmd.exe /c "call `"$vs\VC\Auxiliary\Build\vcvarsall.bat`" x86 $vcvarsVer && set > `"$vcvars`""
Get-Content $vcvars | ForEach-Object {
  if ($_ -match "^(.*?)=(.*)$") { Set-Item -Path "env:\$($matches[1])" -Value $matches[2] }
}
Remove-Item $vcvars
# Visual Studio's own CMake (4.2 or newer is required).
$env:PATH = "$vs\Common7\IDE\CommonExtensions\Microsoft\CMake\CMake\bin;$vs\Common7\IDE\CommonExtensions\Microsoft\CMake\Ninja;$env:PATH"
$msvc = $env:VCToolsVersion  # set by vcvarsall

# Fail early, with the reason, when the tag's CMake preset needs a generator or CMake this machine lacks.
$presets = Get-Content (Join-Path $Source "CMakePresets.json") -Raw | ConvertFrom-Json
$generator = ($presets.configurePresets | Where-Object { $_.name -eq "base" }).generator
$cmakeMin = $presets.cmakeMinimumRequired
$cmakeHave = [version]((cmake --version | Select-Object -First 1) -replace '^cmake version ', '' -replace '[^0-9.].*$', '')
$cmakeNeed = [version]("{0}.{1}.{2}" -f $cmakeMin.major, $cmakeMin.minor, $cmakeMin.patch)
$hint = "Compare upstream's .github/workflows/main-*.yml and build.ps1 at tag $tag with this machine's tools."
if ($cmakeHave -lt $cmakeNeed) { throw "FFNx $tag needs CMake $cmakeNeed or newer; this has $cmakeHave. $hint" }
if (-not ((cmake --help | Out-String) -match [regex]::Escape($generator))) {
  throw "FFNx $tag builds with the CMake generator '$generator', which this CMake ($cmakeHave) does not have. $hint"
}

# vcpkg: downloads and tools stay in a work folder; the binary cache is local unless the caller chose one.
$work = Join-Path (Split-Path $OutDir -Parent) ".vcpkg-work"
$env:VCPKG_ROOT = ""
$env:VCPKG_DOWNLOADS = Join-Path $work "downloads"
$env:VCPKG_DEFAULT_BINARY_CACHE = Join-Path $work "cache"
if (-not $env:VCPKG_BINARY_SOURCES) {
  $env:VCPKG_BINARY_SOURCES = "clear;files,$($env:VCPKG_DEFAULT_BINARY_CACHE),readwrite"
}
$env:VCPKG_DISABLE_METRICS = "1"
$env:NUGET_CLI_LANGUAGE = "en-us"
New-Item -ItemType Directory -Force $env:VCPKG_DOWNLOADS, $env:VCPKG_DEFAULT_BINARY_CACHE | Out-Null

# A chosen toolset has to reach three places: the compiler environment (vcvarsall, above), CMake's Visual
# Studio generator (-T) and vcpkg's own builds (an overlay of the preset's triplet).
$cmakeToolset = @()
if ($ToolsetVersion) {
  $platformToolset = if ([version]$ToolsetVersion -ge [version]"14.50") { "v145" } elseif ([version]$ToolsetVersion -ge [version]"14.30") { "v143" } else { "v142" }
  $cmakeToolset = @("-T", "$platformToolset,host=x86,version=$ToolsetVersion")
  $tripletDir = Join-Path $work "triplets"
  New-Item -ItemType Directory -Force $tripletDir | Out-Null
  $triplet = Get-Content (Join-Path $Source "vcpkg\triplets\community\x86-windows-static.cmake") -Raw
  Set-Content -Encoding ascii (Join-Path $tripletDir "x86-windows-static.cmake") ($triplet + "`nset(VCPKG_PLATFORM_TOOLSET $platformToolset)`nset(VCPKG_PLATFORM_TOOLSET_VERSION $ToolsetVersion)`n")
  $env:VCPKG_OVERLAY_TRIPLETS = $tripletDir
  Write-Output "building with MSVC toolset $platformToolset $ToolsetVersion (VCToolsVersion $env:VCToolsVersion)"
}

# FFNx's CMake copies every build into the FF7 and FF8 installs it finds: through the registry, and through
# utils/FindSteamGamePath for the Steam copies. That would overwrite a real install, so the lookups are
# pointed at keys that do not exist and at nothing: the build then only produces the packages below. This
# edits the checkout's CMakeLists.txt for this build only; it is not part of the shipped patch.
$cmakeLists = Join-Path $Source "CMakeLists.txt"
$text = [IO.File]::ReadAllText($cmakeLists)
foreach ($key in "HKLM/SOFTWARE/Square Soft, Inc./Final Fantasy VII", "HKLM/SOFTWARE/Square Soft, Inc/FINAL FANTASY VIII/1.00") {
  if ($text.Contains($key)) { $text = $text.Replace($key, "HKLM/SOFTWARE/7thDroid-build-no-install") }
}
$text = [regex]::Replace($text, 'COMMAND \$\{CMAKE_CURRENT_SOURCE_DIR\}/utils/FindSteamGamePath \d+', 'COMMAND ${CMAKE_COMMAND} -E echo_append ""')
if ($text -match "Square Soft" -or $text -match "FindSteamGamePath") { throw "the CMake dev-install lookups were not all disabled" }
[IO.File]::WriteAllText($cmakeLists, $text)

Push-Location $Source
try {
  Run "bootstrap-vcpkg" { cmd.exe /c "call vcpkg\bootstrap-vcpkg.bat -disableMetrics" }
  Run "configure" { cmake --preset Release -D_DLL_VERSION="$Version" @cmakeToolset }
  Run "build" { cmake --build --preset Release }

  $bin = Join-Path $Source ".build\bin"
  foreach ($old in "pkg", "*.zip", "build.json", "SHA256SUMS") {
    Remove-Item -Recurse -Force (Join-Path $OutDir $old) -ErrorAction SilentlyContinue
  }
  $stage = Join-Path $OutDir "pkg"
  foreach ($name in "FF7_1998", "FFNx_Steam") {
    New-Item -ItemType Directory -Force (Join-Path $stage $name) | Out-Null
    Copy-Item -Recurse "$bin\*" (Join-Path $stage $name)
  }
  # Upstream's packaging: the FF7 1998 zip drops the FF8 files and renames its registry file; the Steam
  # zip's driver is the AF3DN.P that the Steam game loads.
  $ff7 = Join-Path $stage "FF7_1998"
  Remove-Item "$ff7\FF8.reg", "$ff7\AF4DN.P"
  Move-Item "$ff7\FF7.reg" "$ff7\FFNx.reg"
  $steam = Join-Path $stage "FFNx_Steam"
  Remove-Item "$steam\FF7.reg", "$steam\FF8.reg", "$steam\AF4DN.P" -ErrorAction SilentlyContinue
  Move-Item "$steam\FFNx.dll" "$steam\AF3DN.P"
  # 7-Zip writes the zip entries the way upstream's packages have them (forward slashes; PowerShell 5.1's
  # Compress-Archive writes backslashes). A 7z on the PATH is used if there is one (GitHub's Windows
  # runners have it); otherwise the one vcpkg downloaded.
  $sevenZip = Get-Command 7z -ErrorAction SilentlyContinue | Select-Object -First 1 -ExpandProperty Source
  if (-not $sevenZip) { $sevenZip = & ".\vcpkg\vcpkg.exe" fetch 7zip --vcpkg-root="$Source\vcpkg" | Select-Object -Last 1 }
  if (-not $sevenZip -or -not (Test-Path $sevenZip)) { throw "7-Zip was not found" }
  Run "7z FF7_1998" { & $sevenZip a -tzip -bso0 -bsp0 (Join-Path $OutDir "FFNx-FF7_1998-v$Version.zip") "$ff7\*" }
  Run "7z Steam" { & $sevenZip a -tzip -bso0 -bsp0 (Join-Path $OutDir "FFNx-Steam-v$Version.zip") "$steam\*" }
  Remove-Item -Recurse -Force $stage

  [ordered]@{
    tag = $tag
    version = $Version
    upstream_commit = $commit
    vcpkg_baseline = $baseline
    patches = $patchList
    msvc = $msvc
  } | ConvertTo-Json -Depth 4 | Set-Content -Encoding ascii (Join-Path $OutDir "build.json")

  Get-FileHash -Algorithm SHA256 (Join-Path $OutDir "*.zip") | ForEach-Object { "{0}  {1}" -f $_.Hash.ToLower(), (Split-Path $_.Path -Leaf) } |
    Set-Content -Encoding ascii (Join-Path $OutDir "SHA256SUMS")
  Get-Content (Join-Path $OutDir "SHA256SUMS")
} finally {
  Pop-Location
}
