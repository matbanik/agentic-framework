# AC-2 to AC-4 of the fleet agents plan: what setup-member.ps1 publishes, that it is idempotent, and that
# a real write under S4U decides whether Codex can work. A Codex job runs with full access (P-4), so setup
# tests full access only and chooses no sandbox.
BeforeDiscovery {
    # The fleet's machine names: this machine and the members its hub knows. They are read here, never written
    # in this file, so the public repository carries no machine name.
    $hubDb = Join-Path $HOME '.agent/fleet/hub/hub.db'
    $members = @()
    if (Test-Path -LiteralPath $hubDb) {
        $members = @(& python -c "import pathlib, sqlite3, sys; c = sqlite3.connect(pathlib.Path(sys.argv[1]).as_uri() + '?mode=ro', uri=True); print('\n'.join(r[0] for r in c.execute('SELECT name FROM members')))" $hubDb 2>$null)
    }
    $hostNames = @(@($env:COMPUTERNAME) + $members | Where-Object { $_ } | Sort-Object -Unique)
    $hostCases = @($hostNames | ForEach-Object { @{ label = 'a fleet machine''s name'; line = '$h = "' + $_ + '"'; rule = 'host name'; names = $hostNames } })
}

BeforeAll {
    $script:SetupPath = Join-Path $PSScriptRoot '../../.agent/fleet/setup-member.ps1'
    . $script:SetupPath -LibraryOnly

    function script:Get-SetupProblems {
        param([string]$Text, [string[]]$HostNames)
        $rules = [ordered]@{
            'ipv4 literal' = '(?<![\d.])\d{1,3}(\.\d{1,3}){3}(?![\d.])'
            'drive path' = '(?<![A-Za-z0-9_])[A-Za-z]:[\\/]'
            'token command' = 'setup-token'
            'login file' = 'auth\.json|\.credentials\.json'
        }
        if ($HostNames) { $rules['host name'] = '(?i)\b(' + (($HostNames | ForEach-Object { [regex]::Escape($_) }) -join '|') + ')\b' }
        foreach ($name in $rules.Keys) {
            if ($Text -match $rules[$name]) { $name }
        }
    }

    # The User Path that the existing tests see: it holds the real Claude folder, so a claude.exe there (or its
    # absence) never changes what they assert. The registry itself is never read or written.
    $script:HomeBinPath = Join-Path $HOME '.local\bin'
}

Describe 'setup-member.ps1 publishes no host or credential' {
    It 'AC-2: the clean file has no problems' -ForEach @(@{ names = $hostNames }) {
        @(Get-SetupProblems (Get-Content $script:SetupPath -Raw) $names) | Should -BeNullOrEmpty
    }

    It 'AC-2: a copy with <label> fails' -ForEach @(
        @{ label = 'an IPv4 literal'; line = '$h = "192.0.2.10"'; rule = 'ipv4 literal'; names = $hostNames }
        $hostCases
        @{ label = 'a drive-letter path'; line = '$h = "P:\x"'; rule = 'drive path'; names = $hostNames }
        @{ label = 'the token command'; line = 'claude setup-token'; rule = 'token command'; names = $hostNames }
        @{ label = 'a read of the Codex login'; line = 'Get-Content "$HOME\.codex\auth.json"'; rule = 'login file'; names = $hostNames }
        @{ label = 'a read of the Claude login'; line = 'Get-Content "$HOME\.claude\.credentials.json"'; rule = 'login file'; names = $hostNames }
    ) {
        $text = (Get-Content $script:SetupPath -Raw) + "`n" + $line + "`n"
        @(Get-SetupProblems $text $names) | Should -Contain $rule
    }
}

Describe 'setup is idempotent' {
    BeforeEach {
        $script:fleetHome = Join-Path $TestDrive ([guid]::NewGuid().ToString('N'))
        $script:config = Join-Path $script:fleetHome 'codex\config.toml'
        $script:present = @('claude', 'codex', 'pwsh', 'uv')
        $script:userPath = $script:HomeBinPath
        Mock Test-MemberTool { $script:present -contains $Name }
        Mock Invoke-Installer { $script:present += $Name }
        Mock Get-ToolVersion { "$Name 1.0" }
        Mock Update-SessionPath {}
        Mock Get-UserPathValue { $script:userPath }
        Mock Set-UserPathValue { $script:userPath = $Value }
        Mock Test-CodexWrite { $true }
        Mock Test-ClaudeWrite { $true }
    }

    It 'AC-3: a second run with every tool present installs nothing and changes no byte' {
        Invoke-MemberSetup -FleetHome $script:fleetHome -CodexConfig $script:config | Out-Null
        $before = [IO.File]::ReadAllBytes($script:config)
        $second = Invoke-MemberSetup -FleetHome $script:fleetHome -CodexConfig $script:config

        Should -Invoke Invoke-Installer -Times 0 -Exactly
        @($second.changed) | Should -BeNullOrEmpty
        [IO.File]::ReadAllBytes($script:config) | Should -Be $before
    }

    It 'AC-3: with codex absent the installer runs exactly once, for codex' {
        $script:present = @('claude', 'pwsh', 'uv')
        $report = Invoke-MemberSetup -FleetHome $script:fleetHome -CodexConfig $script:config

        Should -Invoke Invoke-Installer -Times 1 -Exactly
        Should -Invoke Invoke-Installer -Times 1 -Exactly -ParameterFilter { $Name -eq 'codex' }
        @($report.changed) | Should -Contain 'codex'
    }

    It 'AC-3: a tool still missing after its installer stops the run' {
        $script:present = @('claude', 'pwsh', 'uv')
        Mock Invoke-Installer {}
        { Invoke-MemberSetup -FleetHome $script:fleetHome -CodexConfig $script:config } |
            Should -Throw '*tool_install_failed:codex*'
    }

    It 'AC-3: a config.toml with other lines keeps them byte-identical, and only the credentials store line is added' {
        New-Item -ItemType Directory -Force (Split-Path $script:config) | Out-Null
        $others = [Text.Encoding]::GetEncoding(28591).GetBytes("# caf$([char]0xE9)`r`nmodel = `"x`"`n`n[projects.'a']`r`ntrust_level = `"trusted`"`n")
        [IO.File]::WriteAllBytes($script:config, $others)
        Invoke-MemberSetup -FleetHome $script:fleetHome -CodexConfig $script:config | Out-Null

        $after = [IO.File]::ReadAllBytes($script:config)
        $text = [Text.Encoding]::GetEncoding(28591).GetString($after)
        $kept = [Text.Encoding]::GetEncoding(28591).GetString($others)
        $text.EndsWith($kept) | Should -BeTrue
        $text.Substring(0, $text.Length - $kept.Length) | Should -Be "cli_auth_credentials_store = `"file`"`n"
    }

    It 'AC-3: an existing key is replaced in place and its line ending stays' {
        New-Item -ItemType Directory -Force (Split-Path $script:config) | Out-Null
        [IO.File]::WriteAllText($script:config, "a = 1`r`ncli_auth_credentials_store = `"keyring`"`r`nb = 2`r`n")
        Set-CodexConfigLine -Path $script:config -Key 'cli_auth_credentials_store' -Value '"file"' | Should -BeTrue
        [IO.File]::ReadAllText($script:config) | Should -BeExactly "a = 1`r`ncli_auth_credentials_store = `"file`"`r`nb = 2`r`n"
    }

    It 'P-4: a [windows] table and a windows.sandbox line are left byte-identical, the file still parses and a second run changes nothing' {
        New-Item -ItemType Directory -Force (Split-Path $script:config) | Out-Null
        $theirs = "[windows]`r`nsandbox = `"unelevated`"`r`n[projects.'a']`r`nsandbox = `"keep`"`r`n"
        [IO.File]::WriteAllText($script:config, $theirs)
        $first = Invoke-MemberSetup -FleetHome $script:fleetHome -CodexConfig $script:config
        $before = [IO.File]::ReadAllBytes($script:config)
        $second = Invoke-MemberSetup -FleetHome $script:fleetHome -CodexConfig $script:config

        @($first.changed) | Should -Be @('cli_auth_credentials_store')
        @($second.changed) | Should -BeNullOrEmpty
        [IO.File]::ReadAllText($script:config) | Should -BeExactly ("cli_auth_credentials_store = `"file`"`n" + $theirs)
        [IO.File]::ReadAllBytes($script:config) | Should -Be $before
        python -c "import sys, tomllib; c = tomllib.load(open(sys.argv[1], 'rb')); print(c['windows']['sandbox'], c['cli_auth_credentials_store'])" $script:config |
            Should -Be 'unelevated file'
    }

    It 'P-4: a top-level windows.sandbox line is left as it is' {
        New-Item -ItemType Directory -Force (Split-Path $script:config) | Out-Null
        [IO.File]::WriteAllText($script:config, "windows.sandbox = `"elevated`"`n")
        Invoke-MemberSetup -FleetHome $script:fleetHome -CodexConfig $script:config | Out-Null
        [IO.File]::ReadAllText($script:config) | Should -BeExactly "cli_auth_credentials_store = `"file`"`nwindows.sandbox = `"elevated`"`n"
    }

    It 'AC-3: the report carries the fields the live check reads, and no sandbox field' {
        $registry = Join-Path $script:fleetHome 'registry.json'
        New-Item -ItemType Directory -Force $script:fleetHome | Out-Null
        Set-Content $registry '{"classes":{"isolated_worker":{"bindings":{"codex-cli":{"slug":"m-1"}}}}}'
        Invoke-MemberSetup -FleetHome $script:fleetHome -CodexConfig $script:config -Registry $registry | Out-Null

        $report = Get-Content (Join-Path $script:fleetHome 'setup-report.json') -Raw | ConvertFrom-Json
        $report.isolated_worker_slug | Should -Be 'm-1'
        $report.versions.pwsh | Should -Be 'pwsh 1.0'
        $report.write_tests.claude | Should -Be 'pass'
        $report.write_tests.codex | Should -Be 'pass'
        @($report.PSObject.Properties.Name) | Should -Be @('changed', 'versions', 'write_tests', 'isolated_worker_slug', 'reason')
        @($report.write_tests.PSObject.Properties.Name) | Should -Be @('claude', 'codex')
    }

    It 'P-4: a report from an older setup with sandbox fields is replaced by one without them' {
        New-Item -ItemType Directory -Force $script:fleetHome | Out-Null
        $old = '{"changed":[],"sandbox":"elevated","elevated_tried":true,"write_tests":{"claude":"pass","codex":"pass","codex_sandbox":"fail"},"reason":null}'
        Set-Content (Join-Path $script:fleetHome 'setup-report.json') $old
        Invoke-MemberSetup -FleetHome $script:fleetHome -CodexConfig $script:config | Out-Null

        $text = Get-Content (Join-Path $script:fleetHome 'setup-report.json') -Raw
        $text | Should -Not -Match 'sandbox|elevated_tried'
    }
}

Describe 'Codex is tested with full access only' {
    BeforeEach {
        $script:root = Join-Path $TestDrive ([guid]::NewGuid().ToString('N'))
        New-Item -ItemType Directory -Force $script:root | Out-Null
        $script:config = Join-Path $script:root 'config.toml'
        $script:writes = $true
        $script:userPath = $script:HomeBinPath
        Mock Get-UserPathValue { $script:userPath }
        Mock Set-UserPathValue { $script:userPath = $Value }
        # Stands in for the S4U run, and always reports success: only the file can tell.
        Mock Invoke-S4uWrite {
            if ($script:writes) { Set-Content (Join-Path $Dir $FileName) $Contents -NoNewline }
            0
        }
    }

    It 'P-4: the Codex write test runs the probe with full access' {
        Test-CodexWrite -ProbeRoot $script:root | Should -BeTrue
        Should -Invoke Invoke-S4uWrite -Times 1 -Exactly -ParameterFilter { $Cli -eq 'codex' }
    }

    It 'P-4: the probe script runs codex exec with danger-full-access, and nothing else chooses the sandbox' {
        $dir = New-ProbeDir -ProbeRoot $script:root -Cli 'codex'
        $probe = New-ProbeScript -Cli codex -Dir $dir -FileName 'probe.txt' -Contents 'x' -TokenPath ''
        $text = Get-Content $probe -Raw
        $text | Should -Match "codex exec --skip-git-repo-check --sandbox danger-full-access '"
        $text | Should -Not -Match 'workspace-write'
        (Get-Command New-ProbeScript).Parameters.Keys | Should -Not -Contain 'Sandbox'
        (Get-Command Test-CliWrite).Parameters.Keys | Should -Not -Contain 'Sandbox'
        (Get-Command Test-CodexWrite).Parameters.Keys | Should -Not -Contain 'FullAccess'
    }

    It 'P-4: no sandbox selection is left: <name> is gone' -ForEach @(
        @{ name = 'Select-CodexSandbox' }
        @{ name = 'Invoke-AdminCodexExec' }
        @{ name = 'Invoke-CodexSandboxUninstall' }
        @{ name = 'Read-SetupReport' }
    ) {
        Get-Command $name -CommandType Function -ErrorAction SilentlyContinue | Should -BeNullOrEmpty
    }

    It 'P-4: the script never sets windows.sandbox, never uninstalls a sandbox and never names workspace-write' {
        $text = Get-Content $script:SetupPath -Raw
        $text | Should -Not -Match 'windows\.sandbox'
        $text | Should -Not -Match 'sandbox uninstall'
        $text | Should -Not -Match 'workspace-write'
        $text | Should -Not -Match 'elevated_tried|codex_sandbox'
    }

    It 'AC-4: exit 0 with no file is a fail' {
        Mock Invoke-S4uWrite { 0 }
        Test-CodexWrite -ProbeRoot $script:root | Should -BeFalse
    }

    It 'AC-4: the wrong contents are a fail' {
        Mock Invoke-S4uWrite { Set-Content (Join-Path $Dir $FileName) 'something else'; 0 }
        Test-CodexWrite -ProbeRoot $script:root | Should -BeFalse
    }

    It 'AC-4: the expected file passes' {
        Mock Invoke-S4uWrite { Set-Content (Join-Path $Dir $FileName) $Contents; 0 }
        Test-CodexWrite -ProbeRoot $script:root | Should -BeTrue
    }

    It 'P-4: a full-access write that passes exits 0, with one Codex write test in the run' {
        Mock Test-MemberTool { $true }
        Mock Get-ToolVersion { '1.0' }
        Mock Update-SessionPath {}
        Mock Test-ClaudeWrite { $true }
        $report = Invoke-MemberSetup -FleetHome (Join-Path $script:root 'home') -CodexConfig $script:config

        $report.reason | Should -BeNullOrEmpty
        $report.write_tests.codex | Should -Be 'pass'
        Get-SetupExitCode -Report $report | Should -Be 0
        Should -Invoke Invoke-S4uWrite -Times 1 -Exactly -ParameterFilter { $Cli -eq 'codex' }
    }

    It 'P-4: a full-access write that fails reports codex_no_write, and the run exits 1' {
        $script:writes = $false
        Mock Test-MemberTool { $true }
        Mock Get-ToolVersion { '1.0' }
        Mock Update-SessionPath {}
        Mock Test-ClaudeWrite { $true }
        $report = Invoke-MemberSetup -FleetHome (Join-Path $script:root 'home') -CodexConfig $script:config

        $report.reason | Should -Be 'codex_no_write'
        $report.write_tests.codex | Should -Be 'fail'
        Get-SetupExitCode -Report $report | Should -Be 1
    }

    It 'AC-4: a clean run exits 0' {
        Get-SetupExitCode -Report @{ reason = $null } | Should -Be 0
    }
}

# The Claude installer puts claude.exe in .local\bin and may leave that folder off the User Path. A job runs under
# S4U with a PATH built from the registry, so setup puts the folder there. The registry is mocked: the fake User
# Path is $script:userPath, and the fake Claude folder is in TestDrive.
Describe 'the Claude folder on the User Path' {
    BeforeEach {
        $script:fleetHome = Join-Path $TestDrive ([guid]::NewGuid().ToString('N'))
        $script:config = Join-Path $script:fleetHome 'codex\config.toml'
        $script:bin = Join-Path $TestDrive ("bin-" + [guid]::NewGuid().ToString('N').Substring(0, 8))
        New-Item -ItemType Directory -Force $script:bin | Out-Null
        $script:userPath = '%SystemRoot%\fake;C:\Tools'
        $script:present = @('claude', 'codex', 'pwsh', 'uv')
        Mock Get-UserPathValue { $script:userPath }
        Mock Set-UserPathValue { $script:userPath = $Value }
        Mock Test-MemberTool { $script:present -contains $Name }
        Mock Invoke-Installer { $script:present += $Name }
        Mock Get-ToolVersion { "$Name 1.0" }
        Mock Update-SessionPath {}
        Mock Test-CodexWrite { $true }
        Mock Test-ClaudeWrite { $true }
    }

    It 'a claude.exe in the folder with the folder off the User Path adds it once at the end, keeps the old value and reports user_path' {
        New-Item -ItemType File (Join-Path $script:bin 'claude.exe') | Out-Null
        $report = Invoke-MemberSetup -FleetHome $script:fleetHome -CodexConfig $script:config -ClaudeBin $script:bin

        $script:userPath | Should -BeExactly "%SystemRoot%\fake;C:\Tools;$script:bin"
        @($report.changed) | Should -Contain 'user_path'
        Should -Invoke Set-UserPathValue -Times 1 -Exactly
        Should -Invoke Update-SessionPath -ParameterFilter { $true }
    }

    It 'two runs leave one entry, and the second run reports no change' {
        New-Item -ItemType File (Join-Path $script:bin 'claude.exe') | Out-Null
        Invoke-MemberSetup -FleetHome $script:fleetHome -CodexConfig $script:config -ClaudeBin $script:bin | Out-Null
        $second = Invoke-MemberSetup -FleetHome $script:fleetHome -CodexConfig $script:config -ClaudeBin $script:bin

        @($script:userPath -split ';' | Where-Object { $_ -ieq $script:bin }).Count | Should -Be 1
        @($second.changed) | Should -BeNullOrEmpty
        Should -Invoke Set-UserPathValue -Times 1 -Exactly
    }

    It 'the folder already there as <label> is not added again' -ForEach @(
        @{ label = 'other letter case with a trailing backslash'; form = 'upper' }
        @{ label = 'an %variable% form'; form = 'variable' }
    ) {
        New-Item -ItemType File (Join-Path $script:bin 'claude.exe') | Out-Null
        $entry = if ($form -eq 'upper') { $script:bin.ToUpperInvariant() + '\' } else {
            $env:FLEET_TEST_CLAUDE_BIN = $script:bin
            '%FLEET_TEST_CLAUDE_BIN%'
        }
        $script:userPath = "C:\Tools;$entry"
        try {
            $report = Invoke-MemberSetup -FleetHome $script:fleetHome -CodexConfig $script:config -ClaudeBin $script:bin
        } finally {
            Remove-Item Env:\FLEET_TEST_CLAUDE_BIN -ErrorAction SilentlyContinue
        }
        Should -Invoke Set-UserPathValue -Times 0 -Exactly
        @($report.changed) | Should -Not -Contain 'user_path'
        $script:userPath | Should -BeExactly "C:\Tools;$entry"
    }

    It 'no claude.exe in the folder writes nothing' {
        $report = Invoke-MemberSetup -FleetHome $script:fleetHome -CodexConfig $script:config -ClaudeBin $script:bin
        Should -Invoke Set-UserPathValue -Times 0 -Exactly
        @($report.changed) | Should -Not -Contain 'user_path'
    }

    It 'an empty User Path gets the folder alone, and a value that ends in ; gets no second ;' {
        New-Item -ItemType File (Join-Path $script:bin 'claude.exe') | Out-Null
        $script:userPath = ''
        Add-ClaudeUserPath -Folder $script:bin | Should -BeTrue
        $script:userPath | Should -BeExactly $script:bin
        $script:userPath = 'C:\Tools;'
        Add-ClaudeUserPath -Folder $script:bin | Should -BeTrue
        $script:userPath | Should -BeExactly "C:\Tools;$script:bin"
    }

    It 'a claude install that leaves claude.exe off PATH puts its folder on the User Path, and the run goes on' {
        $script:present = @('codex', 'pwsh', 'uv')
        # The installer puts claude.exe in the folder and leaves the PATH alone, as the member saw.
        Mock Invoke-Installer { New-Item -ItemType File -Force (Join-Path $script:bin 'claude.exe') | Out-Null }
        Mock Test-MemberTool {
            if ($Name -eq 'claude') { return [bool](@($script:userPath -split ';') -contains $script:bin) }
            $script:present -contains $Name
        }
        $report = Invoke-MemberSetup -FleetHome $script:fleetHome -CodexConfig $script:config -ClaudeBin $script:bin

        @($report.changed) | Should -Contain 'claude'
        @($report.changed) | Should -Contain 'user_path'
        @($script:userPath -split ';' | Where-Object { $_ -ieq $script:bin }).Count | Should -Be 1
        $report.reason | Should -BeNullOrEmpty
    }

    It 'a claude install that leaves no claude.exe still stops the run with tool_install_failed' {
        $script:present = @('codex', 'pwsh', 'uv')
        Mock Invoke-Installer {}
        { Invoke-MemberSetup -FleetHome $script:fleetHome -CodexConfig $script:config -ClaudeBin $script:bin } |
            Should -Throw '*tool_install_failed:claude*'
        Should -Invoke Set-UserPathValue -Times 0 -Exactly
    }

    It 'the registry is read raw and written as an expandable string, so %variables% stay' {
        $text = Get-Content $script:SetupPath -Raw
        $text | Should -Match 'DoNotExpandEnvironmentNames'
        $text | Should -Match 'RegistryValueKind\]::ExpandString'
    }
}

Describe 'fleet-tasks.ps1 holds the Codex job tasks' {
    BeforeAll {
        $script:TasksPath = Join-Path $PSScriptRoot '../../.agent/fleet/fleet-tasks.ps1'
        . $script:TasksPath -LibraryOnly
        $script:Named = @{
            Run = 'run-1'; Brief = 'C:/home/receipts/fleet-briefs/run-1/brief-1.md'; Slot = 'C:/home/agent/run-1/slot'; DispatchId = 'run-1-1'
        }
    }

    Context 'the file on disk' {
        It 'AC-29: it publishes no host or credential' {
            @(Get-SetupProblems (Get-Content $script:TasksPath -Raw)) | Should -BeNullOrEmpty
        }


        It 'AC-29: <label> is a binding error' -ForEach @(
            @{ label = 'an unknown action'; extra = @('-Action', 'Nope', '-Run', 'run-1') }
            @{ label = 'a run name with an underscore'; extra = @('-Action', 'CodexState', '-Run', 'bad_name', '-DispatchId', 'd') }
            @{ label = 'a run name in upper case'; extra = @('-Action', 'CodexState', '-Run', 'BAD', '-DispatchId', 'd') }
            @{ label = 'a parameter it does not have'; extra = @('-Action', 'CodexState', '-Run', 'run-1', '-Other', 'x') }
        ) {
            & pwsh -NoProfile -NonInteractive -File $script:TasksPath @extra *> $null
            $LASTEXITCODE | Should -Not -Be 0
        }
    }

    Context 'CodexStart' {
        BeforeEach {
            Mock Register-ScheduledTask {}
            Mock Start-ScheduledTask {}
        }

        It 'AC-29: registers the one-shot S4U task under the run''s path and starts it' {
            Start-CodexTask @script:Named
            Should -Invoke Register-ScheduledTask -Times 1 -Exactly -ParameterFilter {
                $TaskPath -eq '\Fleet\Codex\' -and $TaskName -eq 'run-1' -and $Force -and $Principal.LogonType -eq 'S4U'
            }
            Should -Invoke Start-ScheduledTask -Times 1 -Exactly -ParameterFilter { $TaskPath -eq '\Fleet\Codex\' -and $TaskName -eq 'run-1' }
        }

        It 'AC-29: the task''s action is this script with CodexRun' {
            Start-CodexTask @script:Named
            Should -Invoke Register-ScheduledTask -Times 1 -Exactly -ParameterFilter {
                $Action.Execute -eq 'pwsh' -and
                $Action.Arguments -match '-File "[^"]*fleet-tasks\.ps1"' -and
                $Action.Arguments -match '-Action CodexRun -Run run-1 ' -and
                $Action.Arguments -match '-Brief "C:/home/receipts/fleet-briefs/run-1/brief-1\.md"' -and
                $Action.Arguments -match '-Slot "C:/home/agent/run-1/slot"' -and
                $Action.Arguments -match '-DispatchId run-1-1' -and
                $Action.Arguments -notmatch 'ResumeDispatchId'
            }
        }

        It 'AC-29: a resume adds the prior dispatch to the task''s action' {
            Start-CodexTask @script:Named -ResumeDispatchId 'run-1-0'
            Should -Invoke Register-ScheduledTask -Times 1 -Exactly -ParameterFilter { $Action.Arguments -match '-ResumeDispatchId run-1-0' }
        }

        # Read from the command, because a real call without one would wait at a prompt.
        It 'AC-29: <name> is required' -ForEach @(@{ name = 'Brief' }, @{ name = 'Slot' }, @{ name = 'DispatchId' }) {
            (Get-Command Start-CodexTask).Parameters[$name].Attributes.Mandatory | Should -Contain $true
        }
    }

    Context 'CodexRun' {
        It 'AC-29: the wrapper gets the fleet class, the full-access mode and the non-review switch' {
            $wrapper = Get-CodexWrapperArguments -Kit 'C:/home/kit' -Brief 'b.md' -Slot 'C:/home/agent/run-1/slot' -DispatchId 'run-1-1'
            $wrapper[0..3] | Should -Be @('-NoProfile', '-NonInteractive', '-File', 'C:/home/kit/tools/Invoke-CodexDispatch.ps1')
            $wrapper | Should -Contain '-NonReviewDispatch'
            $wrapper[$wrapper.IndexOf('-ModelClass') + 1] | Should -Be 'isolated_worker'
            $wrapper[$wrapper.IndexOf('-Mode') + 1] | Should -Be 'FullAccess'
            $wrapper[$wrapper.IndexOf('-PromptFile') + 1] | Should -Be 'b.md'
            $wrapper[$wrapper.IndexOf('-DispatchId') + 1] | Should -Be 'run-1-1'
            $wrapper[$wrapper.IndexOf('-WorkingDirectory') + 1] | Should -Be 'C:/home/agent/run-1/slot'
            $wrapper | Should -Not -Contain '-ResumeDispatchId'
        }

        It 'P-4: full access carries a justification the wrapper accepts' {
            $wrapper = Get-CodexWrapperArguments -Kit 'k' -Brief 'b.md' -Slot 's' -DispatchId 'd'
            $why = $wrapper[$wrapper.IndexOf('-FullAccessJustification') + 1]
            ($why -replace '\s', '').Length | Should -BeGreaterOrEqual 20
            $why | Should -Match 'P-4'
        }

        It 'AC-29: a resume passes the prior id with the same class' {
            $wrapper = Get-CodexWrapperArguments -Kit 'k' -Brief 'b.md' -Slot 's' -DispatchId 'run-1-2' -ResumeDispatchId 'run-1-1'
            $wrapper[$wrapper.IndexOf('-ResumeDispatchId') + 1] | Should -Be 'run-1-1'
            $wrapper[$wrapper.IndexOf('-ModelClass') + 1] | Should -Be 'isolated_worker'
        }

        It 'AC-29: the manifest''s options reach the wrapper' {
            $options = [pscustomobject]@{ model = 'gpt-test'; effort = 'xhigh'; timeout_sec = 600 }
            $wrapper = Get-CodexWrapperArguments -Kit 'k' -Brief 'b.md' -Slot 's' -DispatchId 'd' -Options $options
            $wrapper[$wrapper.IndexOf('-Model') + 1] | Should -Be 'gpt-test'
            $wrapper[$wrapper.IndexOf('-ReasoningEffort') + 1] | Should -Be 'xhigh'
            $wrapper[$wrapper.IndexOf('-TimeoutSec') + 1] | Should -Be '600'
        }

        It 'AC-29: with no options the wrapper keeps its own defaults' {
            $wrapper = Get-CodexWrapperArguments -Kit 'k' -Brief 'b.md' -Slot 's' -DispatchId 'd' -Options ([pscustomobject]@{ cli = 'codex' })
            foreach ($name in '-Model', '-ReasoningEffort', '-TimeoutSec') { $wrapper | Should -Not -Contain $name }
        }
    }

    Context 'CodexState' {
        BeforeEach {
            $script:StateHome = Join-Path $TestDrive ([guid]::NewGuid().ToString('N'))
            $script:Dispatch = Join-Path $script:StateHome 'receipts/dispatch/run-1-1'
            New-Item -ItemType Directory -Path $script:Dispatch -Force | Out-Null
            Mock Get-ScheduledTask { [pscustomobject]@{ State = 'Ready' } }
            Mock Get-ScheduledTaskInfo { [pscustomobject]@{ LastTaskResult = 0 } }
        }

        It 'AC-29: it prints one JSON line' {
            $out = @(Get-CodexState -FleetHome $script:StateHome -Run 'run-1' -DispatchId 'run-1-1')
            $out.Count | Should -Be 1
            ($out[0] | ConvertFrom-Json).running | Should -BeFalse
        }

        It 'AC-29: a task in state <state> is running: <running>' -ForEach @(
            @{ state = 'Running'; running = $true }
            @{ state = 'Queued'; running = $true }
            @{ state = 'Ready'; running = $false }
            @{ state = 'Disabled'; running = $false }
        ) {
            Mock Get-ScheduledTask { [pscustomobject]@{ State = $state } }
            (Get-CodexState -FleetHome $script:StateHome -Run 'run-1' -DispatchId 'run-1-1' | ConvertFrom-Json).running | Should -Be $running
        }

        It 'AC-29: no task is not running' {
            Mock Get-ScheduledTask {}
            $state = Get-CodexState -FleetHome $script:StateHome -Run 'run-1' -DispatchId 'run-1-1' | ConvertFrom-Json
            $state.running | Should -BeFalse
            $state.task_result | Should -BeNullOrEmpty
        }

        It 'AC-29: the task result is reported for the busy check' {
            Mock Get-ScheduledTaskInfo { [pscustomobject]@{ LastTaskResult = 11 } }
            (Get-CodexState -FleetHome $script:StateHome -Run 'run-1' -DispatchId 'run-1-1' | ConvertFrom-Json).task_result | Should -Be 11
        }

        It 'AC-29: <label> gives <expected>' -ForEach @(
            @{ label = 'the last of two lines'; text = "Status: STOPPED:decision`nmore`nStatus: DONE`n"; expected = 'DONE' }
            @{ label = 'CRLF endings'; text = "text`r`nStatus: STOPPED:decision`r`n"; expected = 'STOPPED:decision' }
            @{ label = 'the wrong case kept as written'; text = "Status: done`n"; expected = 'done' }
        ) {
            [IO.File]::WriteAllText((Join-Path $script:Dispatch 'final.md'), $text)
            (Get-CodexState -FleetHome $script:StateHome -Run 'run-1' -DispatchId 'run-1-1' | ConvertFrom-Json).status_line | Should -BeExactly $expected
        }

        It 'AC-29: <label> has no status line' -ForEach @(
            @{ label = 'text with none'; text = "All good.`n" }
            @{ label = 'a lower-case key'; text = "status: DONE`n" }
            @{ label = 'an indented line'; text = "  Status: DONE`n" }
            @{ label = 'no space after the colon'; text = "Status:DONE`n" }
            @{ label = 'a line that only starts alike'; text = "Status report: DONE`n" }
        ) {
            [IO.File]::WriteAllText((Join-Path $script:Dispatch 'final.md'), $text)
            (Get-CodexState -FleetHome $script:StateHome -Run 'run-1' -DispatchId 'run-1-1' | ConvertFrom-Json).status_line | Should -BeNullOrEmpty
        }

        It 'AC-29: no final.md has no status line' {
            (Get-CodexState -FleetHome $script:StateHome -Run 'run-1' -DispatchId 'run-1-1' | ConvertFrom-Json).status_line | Should -BeNullOrEmpty
        }
    }

    Context 'CodexStop and Remove' {
        BeforeEach {
            Mock Stop-ScheduledTask {}
            Mock Unregister-ScheduledTask {}
        }

        It 'AC-29: CodexStop stops this run''s task' {
            Mock Get-ScheduledTask { [pscustomobject]@{ State = 'Running' } }
            Stop-CodexTask -Run 'run-1'
            Should -Invoke Stop-ScheduledTask -Times 1 -Exactly -ParameterFilter { $TaskPath -eq '\Fleet\Codex\' -and $TaskName -eq 'run-1' }
        }

        It 'AC-29: Remove unregisters this run''s Codex and credits tasks' {
            Mock Get-ScheduledTask { [pscustomobject]@{ State = 'Ready' } }
            Remove-RunTasks -Run 'run-1'
            Should -Invoke Unregister-ScheduledTask -Times 1 -Exactly -ParameterFilter { $TaskPath -eq '\Fleet\Codex\' -and $TaskName -eq 'run-1' -and -not $Confirm }
            Should -Invoke Unregister-ScheduledTask -Times 1 -Exactly -ParameterFilter { $TaskPath -eq '\Fleet\Credits\' -and $TaskName -eq 'run-1' -and -not $Confirm }
        }

        It 'AC-29: Remove with no tasks is fine' {
            Mock Get-ScheduledTask {}
            Remove-RunTasks -Run 'run-1'
            Should -Invoke Unregister-ScheduledTask -Times 0 -Exactly
        }
    }
}
