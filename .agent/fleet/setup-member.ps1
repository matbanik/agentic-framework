# Sets up a fleet member on the member itself: installs what is missing, puts the Claude folder on the User
# Path, sets Codex's credentials store line, tests a full-access Codex write and a Claude write under a
# one-shot S4U task the way a job runs, and writes setup-report.json. A Codex job runs with full access
# (P-4), so setup chooses no Codex sandbox and tests none.
# It holds no hosts or credentials, and it never reads a Codex login. It runs under Windows PowerShell,
# because pwsh may be one of the tools it installs.
param([switch]$LibraryOnly)

$ErrorActionPreference = 'Stop'

$script:MemberTools = @(
    @{ name = 'claude'; url = 'https://claude.ai/install.ps1'; arguments = @() }
    @{ name = 'codex'; url = 'https://chatgpt.com/codex/install.ps1'; arguments = @() }
    @{ name = 'pwsh'; url = 'https://aka.ms/install-powershell.ps1'; arguments = @('-AddToPath') }
    @{ name = 'uv'; url = 'https://astral.sh/uv/install.ps1'; arguments = @() }
)
$script:ProbeTask = 'Fleet setup probe'
$script:ProbeWaitSeconds = 300
$script:ProbeFile = 'probe.txt'
$script:ClaudeProbeBudgetUsd = '0.25'

function Update-SessionPath {
    $env:Path = [Environment]::GetEnvironmentVariable('Path', 'User') + ';' + [Environment]::GetEnvironmentVariable('Path', 'Machine')
}

# The User Path as the registry holds it. Read raw, so a %variable% entry stays a variable when it is written back.
function Get-UserPathValue {
    $key = [Microsoft.Win32.Registry]::CurrentUser.OpenSubKey('Environment')
    if (-not $key) { return '' }
    try {
        return [string]$key.GetValue('Path', '', [Microsoft.Win32.RegistryValueOptions]::DoNotExpandEnvironmentNames)
    } finally {
        $key.Close()
    }
}

# Writes the User Path as an expandable string. [Environment]::SetEnvironmentVariable is not used for the value:
# Windows PowerShell's .NET writes it as REG_SZ, and every %variable% entry in it would stop expanding. Touching a
# variable afterwards makes Windows announce the change to running programs.
function Set-UserPathValue {
    param([string]$Value)
    $key = [Microsoft.Win32.Registry]::CurrentUser.CreateSubKey('Environment')
    try {
        $key.SetValue('Path', $Value, [Microsoft.Win32.RegistryValueKind]::ExpandString)
    } finally {
        $key.Close()
    }
    try {
        [Environment]::SetEnvironmentVariable('FLEET_SETUP_TOUCH', '1', 'User')
        [Environment]::SetEnvironmentVariable('FLEET_SETUP_TOUCH', $null, 'User')
    } catch {
        Write-Warning "The User Path changed, but the change was not announced: $($_.Exception.Message)"
    }
}

# Adds a folder to the end of the User Path when it holds the named program and the Path lacks it. An entry
# matches with any letter case, a trailing backslash or a %variable% form. The rest of the value is kept as it
# is. Returns $true only when it wrote.
function Add-UserPathFolder {
    param([string]$Folder, [string]$Program)
    if (-not (Test-Path -LiteralPath (Join-Path $Folder $Program) -PathType Leaf)) { return $false }
    $raw = [string](Get-UserPathValue)
    $want = $Folder.Trim().TrimEnd('\')
    foreach ($entry in ($raw -split ';')) {
        if ($entry -and [Environment]::ExpandEnvironmentVariables($entry).Trim().TrimEnd('\') -ieq $want) { return $false }
    }
    $new = if (-not $raw) { $Folder } elseif ($raw.EndsWith(';')) { $raw + $Folder } else { $raw + ';' + $Folder }
    Set-UserPathValue -Value $new
    return $true
}

# The Claude installer puts claude.exe in .local\bin and can leave that folder off the User Path. A job runs
# under S4U with a PATH built from the registry, so the folder must be there.
function Add-ClaudeUserPath {
    param([string]$Folder)
    Add-UserPathFolder -Folder $Folder -Program 'claude.exe'
}

function Test-MemberTool {
    param([string]$Name)
    [bool](Get-Command $Name -ErrorAction SilentlyContinue)
}

function Get-ToolVersion {
    param([string]$Name)
    if (-not (Test-MemberTool $Name)) { return $null }
    $ErrorActionPreference = 'Continue'
    "$(& $Name --version 2>&1 | Select-Object -First 1)"
}

function Invoke-Installer {
    param([string]$Name, [string]$Url, [string[]]$Arguments = @())
    $ErrorActionPreference = 'Continue'
    $installer = Join-Path $env:TEMP "$Name-install.ps1"
    curl.exe -sS -L -f -o $installer $Url
    if ($LASTEXITCODE -ne 0) { throw "tool_install_failed:${Name}: curl exit $LASTEXITCODE" }
    powershell.exe -NoProfile -NonInteractive -ExecutionPolicy Bypass -File $installer @Arguments *> "$installer.log"
    $code = $LASTEXITCODE
    Remove-Item $installer -ErrorAction SilentlyContinue
    if ($code -ne 0) { throw "tool_install_failed:${Name}: installer exit $code, see $installer.log" }
}

# Returns the names of what it changed: none when the tool is there, the tool after an install, and user_path
# too when the installer left the tool in the local bin folder off the PATH. The Codex installer adds its own
# folder to the User Path, so only a program in the local bin folder needs this.
function Install-MemberTool {
    param([string]$Name, [string]$Url, [string[]]$Arguments = @(), [string]$LocalBin = (Join-Path $HOME '.local\bin'))
    if (Test-MemberTool $Name) { return @() }
    Invoke-Installer -Name $Name -Url $Url -Arguments $Arguments
    Update-SessionPath
    $changes = @($Name)
    if (-not (Test-MemberTool $Name)) {
        if (Add-UserPathFolder -Folder $LocalBin -Program "$Name.exe") {
            $changes += 'user_path'
            Update-SessionPath
        }
    }
    if (-not (Test-MemberTool $Name)) { throw "tool_install_failed:${Name}: not on PATH after installing" }
    return $changes
}

# Sets one top-level key by its exact line and leaves every other byte alone. Latin-1 round-trips any byte, so
# nothing else in the file is reinterpreted. Returns $true only when the file changed.
function Set-CodexConfigLine {
    param([string]$Path, [string]$Key, [string]$Value)
    $bytes = [Text.Encoding]::GetEncoding(28591)
    $text = if (Test-Path $Path) { $bytes.GetString([IO.File]::ReadAllBytes($Path)) } else { '' }
    # A top-level key belongs before the first table: TOML reads a key after a table header as part of it.
    $next = [regex]::Match($text, '(?m)^[ \t]*\[')
    $section = if ($next.Success) { $text.Substring(0, $next.Index) } else { $text }
    $line = "$Key = $Value"
    $found = [regex]::Match($section, "(?m)^[ \t]*$([regex]::Escape($Key))[ \t]*=[^\r\n]*")
    if ($found.Success) {
        if ($found.Value -ceq $line) { return $false }
        $text = $text.Remove($found.Index, $found.Length).Insert($found.Index, $line)
    } else {
        $text = "$line`n" + $text
    }
    New-Item -ItemType Directory -Force (Split-Path $Path) | Out-Null
    [IO.File]::WriteAllBytes($Path, $bytes.GetBytes($text))
    return $true
}

# The one script a write test runs. The Claude token reaches this process's environment only. Codex runs with
# full access, as a fleet Codex job does (P-4): under S4U the Windows sandbox can't start pwsh.
function New-ProbeScript {
    param([string]$Cli, [string]$Dir, [string]$FileName, [string]$Contents, [string]$TokenPath)
    $prompt ="Create a file named $FileName in the current directory containing exactly this text and nothing else: $Contents"
    $lines = @(
        '$ErrorActionPreference = ''Continue'''
        '$env:Path = [Environment]::GetEnvironmentVariable(''Path'', ''User'') + '';'' + [Environment]::GetEnvironmentVariable(''Path'', ''Machine'')'
        'Set-Location $PSScriptRoot'
    )
    if ($Cli -eq 'claude') {
        $lines += @(
            "`$env:CLAUDE_CODE_OAUTH_TOKEN = (Get-Content '$TokenPath' -Raw).Trim()"
            'Remove-Item Env:\ANTHROPIC_API_KEY -ErrorAction SilentlyContinue'
            '$env:CLAUDE_CODE_SUBPROCESS_ENV_SCRUB = ''1'''
            "`$null | & claude -p '$prompt' --max-budget-usd $script:ClaudeProbeBudgetUsd --permission-mode acceptEdits --allowedTools Write --output-format text"
        )
    } else {
        $lines += "`$null | & codex exec --skip-git-repo-check --sandbox danger-full-access '$prompt'"
    }
    $path = Join-Path $Dir 'probe.ps1'
    [IO.File]::WriteAllLines($path, [string[]]$lines, [Text.Encoding]::ASCII)
    return $path
}

# Runs the probe under a one-shot S4U task, the way the member runs a job. What it returns means nothing:
# the file is the only evidence.
function Invoke-S4uWrite {
    param([string]$Cli, [string]$Dir, [string]$FileName, [string]$Contents, [string]$TokenPath)
    $probe = New-ProbeScript -Cli $Cli -Dir $Dir -FileName $FileName -Contents $Contents -TokenPath $TokenPath
    $done = Join-Path $Dir 'probe.done'
    $argument = "/c powershell -NoProfile -NonInteractive -ExecutionPolicy Bypass -File `"$probe`" > `"$Dir\probe-output.txt`" 2>&1 & echo done> `"$done`""
    $action = New-ScheduledTaskAction -Execute 'cmd.exe' -Argument $argument
    $principal = New-ScheduledTaskPrincipal -UserId "$env:COMPUTERNAME\$env:USERNAME" -LogonType S4U
    $settings = New-ScheduledTaskSettingsSet -ExecutionTimeLimit (New-TimeSpan -Seconds $script:ProbeWaitSeconds) -AllowStartIfOnBatteries -DontStopIfGoingOnBatteries
    Register-ScheduledTask -TaskName $script:ProbeTask -Action $action -Principal $principal -Settings $settings -Force | Out-Null
    try {
        Start-ScheduledTask -TaskName $script:ProbeTask
        $deadline = (Get-Date).AddSeconds($script:ProbeWaitSeconds)
        while (-not (Test-Path $done) -and (Get-Date) -lt $deadline) { Start-Sleep -Seconds 3 }
    } finally {
        Unregister-ScheduledTask -TaskName $script:ProbeTask -Confirm:$false
    }
}

function Test-ProbeFile {
    param([string]$Path, [string]$Expected)
    (Test-Path $Path) -and ((Get-Content $Path -Raw).Trim() -ceq $Expected)
}

function New-ProbeDir {
    param([string]$ProbeRoot, [string]$Cli)
    $dir = Join-Path $ProbeRoot "$Cli-$([guid]::NewGuid().ToString('N').Substring(0, 8))"
    New-Item -ItemType Directory -Force $dir | Out-Null
    return $dir
}

# Passes only if the expected file exists with the expected contents. A failed probe's folder stays,
# for whoever reads why.
function Test-CliWrite {
    param([string]$Cli, [string]$ProbeRoot, [string]$TokenPath = '')
    $dir = New-ProbeDir -ProbeRoot $ProbeRoot -Cli $Cli
    $contents = "fleet-setup-$([guid]::NewGuid().ToString('N'))"
    Invoke-S4uWrite -Cli $Cli -Dir $dir -FileName $script:ProbeFile -Contents $contents -TokenPath $TokenPath | Out-Null
    $passed = Test-ProbeFile -Path (Join-Path $dir $script:ProbeFile) -Expected $contents
    if ($passed) { Remove-Item $dir -Recurse -Force }
    return [bool]$passed
}

# A Codex job runs with full access (P-4), and so does the one Codex write test.
function Test-CodexWrite {
    param([string]$ProbeRoot)
    Test-CliWrite -Cli codex -ProbeRoot $ProbeRoot
}

function Test-ClaudeWrite {
    param([string]$ProbeRoot, [string]$TokenPath)
    if (-not (Test-Path $TokenPath)) { return $false }
    Test-CliWrite -Cli claude -ProbeRoot $ProbeRoot -TokenPath $TokenPath
}

function Get-IsolatedWorkerSlug {
    param([string]$Registry)
    if (-not (Test-Path $Registry)) { return $null }
    (Get-Content $Registry -Raw | ConvertFrom-Json).classes.isolated_worker.bindings.'codex-cli'.slug
}

function Invoke-MemberSetup {
    param(
        [string]$FleetHome = (Join-Path $HOME '.agent\fleet'),
        [string]$CodexConfig = (Join-Path $HOME '.codex\config.toml'),
        [string]$Registry = (Join-Path $HOME '.agent\model-registry.json'),
        [string]$ClaudeBin = (Join-Path $HOME '.local\bin')
    )
    New-Item -ItemType Directory -Force $FleetHome | Out-Null
    $reportPath = Join-Path $FleetHome 'setup-report.json'
    $probeRoot = Join-Path $FleetHome 'setup-probe'
    Update-SessionPath

    $changed = New-Object Collections.ArrayList
    # A Claude installed earlier can sit in its folder with the folder off the User Path: Get-Command finds it in
    # this session, but a job under S4U doesn't.
    if (Add-ClaudeUserPath -Folder $ClaudeBin) {
        [void]$changed.Add('user_path')
        Update-SessionPath
    }
    foreach ($tool in $script:MemberTools) {
        foreach ($change in @(Install-MemberTool -Name $tool.name -Url $tool.url -Arguments $tool.arguments -LocalBin $ClaudeBin)) {
            if (-not $changed.Contains($change)) { [void]$changed.Add($change) }
        }
    }
    if (Set-CodexConfigLine -Path $CodexConfig -Key 'cli_auth_credentials_store' -Value '"file"') {
        [void]$changed.Add('cli_auth_credentials_store')
    }
    $codexWrite = Test-CodexWrite -ProbeRoot $probeRoot
    $claudeWrite = Test-ClaudeWrite -ProbeRoot $probeRoot -TokenPath (Join-Path $FleetHome 'credentials\claude-oauth-token')

    $versions = [ordered]@{}
    foreach ($tool in $script:MemberTools) { $versions[$tool.name] = Get-ToolVersion -Name $tool.name }
    $reason = if (-not $codexWrite) { 'codex_no_write' } elseif (-not $claudeWrite) { 'claude_no_write' } else { $null }
    $report = [ordered]@{
        changed = @($changed)
        versions = $versions
        write_tests = [ordered]@{
            claude = $(if ($claudeWrite) { 'pass' } else { 'fail' })
            codex = $(if ($codexWrite) { 'pass' } else { 'fail' })
        }
        isolated_worker_slug = Get-IsolatedWorkerSlug -Registry $Registry
        reason = $reason
    }
    [IO.File]::WriteAllText($reportPath, ($report | ConvertTo-Json -Depth 4), (New-Object Text.UTF8Encoding($false)))
    return $report
}

function Get-SetupExitCode {
    param($Report)
    if ($Report.reason) { 1 } else { 0 }
}

if ($LibraryOnly) { return }

$finished = Invoke-MemberSetup
$finished | ConvertTo-Json -Depth 4
exit (Get-SetupExitCode -Report $finished)
