# Installs or updates pm on Windows, then starts its guided setup.
#   powershell -ExecutionPolicy ByPass -c "irm https://raw.githubusercontent.com/Krishnasai2008/prod-max/main/install.ps1 | iex"
# Needs no git and no administrator. Settings, for special cases:
#   $env:PM_VERSION  a version to install instead of the latest one, like 0.18.0; "main" is the newest code, untested
#   $env:PM_SOURCE   what to install instead: a folder or an address
#   $env:PM_SETUP    "yes" takes the defaults without asking, "no" skips the setup

# In a function, and without `exit`: run through iex, that would close the person's own window.
function Install-Pm {
    $ErrorActionPreference = 'Stop'
    if ($PSVersionTable.PSEdition -eq 'Core' -and -not $IsWindows) {
        throw 'this installer is for Windows; on Linux and macOS use install.sh'
    }
    # Windows PowerShell on older Windows 10 still offers TLS 1.0 first, which GitHub refuses
    [Net.ServicePointManager]::SecurityProtocol = [Net.ServicePointManager]::SecurityProtocol -bor [Net.SecurityProtocolType]::Tls12

    $repo = 'https://github.com/Krishnasai2008/prod-max'
    if ($env:PM_SOURCE) { $source = $env:PM_SOURCE }
    else {
        $version = $env:PM_VERSION
        if (-not $version) {
            # The latest release, from where GitHub's "latest" page leads
            try {
                $page = (Invoke-WebRequest -UseBasicParsing "$repo/releases/latest").BaseResponse
                $url = if ($page.ResponseUri) { $page.ResponseUri } else { $page.RequestMessage.RequestUri }
                # v0.17.0 is older than this installer
                if ("$url" -match '/releases/tag/v([0-9.]+)$' -and $Matches[1] -ne '0.17.0') { $version = $Matches[1] }
            } catch { $version = '' }
        }
        $version = "$version" -replace '^v', ''
        if ($version -in '', 'main') { $source = "$repo/archive/refs/heads/main.zip" }
        elseif ($version -match '^[0-9.]+$') { $source = "$repo/archive/refs/tags/v$version.zip" }
        else { throw 'PM_VERSION should look like 0.18.0' }
    }
    if ($source -notmatch '://') { $source = ([Uri](Resolve-Path -LiteralPath $source).ProviderPath).AbsoluteUri }
    $hadPath = $env:Path

    $env:Path = "$HOME\.local\bin;$env:Path"
    if (-not (Get-Command uv -ErrorAction SilentlyContinue)) {
        Write-Host 'Installing uv, which gives pm its own Python (https://docs.astral.sh/uv/)...'
        Invoke-RestMethod https://astral.sh/uv/install.ps1 | Invoke-Expression
        if (-not (Get-Command uv -ErrorAction SilentlyContinue)) {
            throw "uv was installed but isn't on PATH; open a new terminal and run this again"
        }
    }

    # Native commands write progress to stderr, which 'Stop' would take for a failure in Windows PowerShell
    $ErrorActionPreference = 'Continue'
    $bin = (& uv tool dir --bin | Out-String).Trim()
    $pm = Join-Path $bin 'pm.exe'
    # A running pm holds its files open, and Windows refuses to replace them
    if (Test-Path -LiteralPath $pm) { & $pm service stop *> $null }

    Write-Host 'Installing pm...'
    # --reinstall: the address stays the same between versions, so uv would keep its cached copy
    & uv tool install --force --reinstall --python '>=3.12' "prod-max @ $source"
    if ($LASTEXITCODE -ne 0) {
        throw "uv couldn't install pm. If it says a file is in use, close every pm window and run this again."
    }
    if (-not (Test-Path -LiteralPath $pm)) { throw "pm.exe isn't in $bin" }
    & uv tool update-shell *> $null
    Write-Host "$(& $pm --version) is installed."

    & $pm service restart *> $null   # an update: start what was running, on the new code

    if ($env:PM_SETUP -eq 'yes') { & $pm setup --yes }
    elseif ($env:PM_SETUP -ne 'no') {
        if ([Environment]::UserInteractive -and -not [Console]::IsInputRedirected) { & $pm setup }
        else { Write-Host 'Next: pm setup' }
    }
    if (($hadPath -split ';') -notcontains $bin) {
        Write-Host "Open a new terminal so it finds pm (it is in $bin)."
    }
}

Install-Pm
