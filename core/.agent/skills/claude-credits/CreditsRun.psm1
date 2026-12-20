<#
.SYNOPSIS
    The job helper and the store helpers of the scheduled credits runs.

.DESCRIPTION
    A credits segment that carries messaging runs inside a named Windows job object,
    Local\{{PROJECT_NAME_UPPER}}Credits-<segment id>, created with JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE. Its
    supervisor (the launcher or the manual wrapper) holds the only handle, so when the supervisor
    dies the job closes and Windows ends every member. The child is created suspended and inside
    the job in one CreateProcess call (PROC_THREAD_ATTRIBUTE_JOB_LIST), so no instant exists in
    which it runs outside the job (report sections 4.4 and 7.2).

    Get-CreditsJobProof reads the job from another process and returns one of:
      live     the job exists and has members;
      empty    the job exists with no members, or the boot id changed (every process of the old
               boot is gone);
      gone     no job of that name in the launcher's Windows session, and every recorded process
               is dead (pid plus creation time);
      unknown  any other result: an open error, a recorded process that still lives, or a check
               from another Windows session, where a Local\ name is not visible (MX-30).

    Stop-CreditsJobByName ends every member of a live job that the monitor does not hold
    (report section 4.4: a dead launcher with a live job). Get-CreditsProcessState gives dead,
    alive or unknown for one recorded process.

    Invoke-CreditsState runs tools/credits_state.py with the repository's Python and returns its
    exit code and its JSON payload. Complete-CreditsSegment finalizes one segment and throws when
    the store refuses.
#>

Set-StrictMode -Version Latest

$script:RepoRoot = (Resolve-Path (Join-Path $PSScriptRoot '../../..')).Path
$script:StateTool = Join-Path $script:RepoRoot 'tools/credits_state.py'
$script:MsgTool = Join-Path $script:RepoRoot 'tools/credits_msg.py'
$script:QuotaTool = Join-Path $script:RepoRoot 'tools/orch_quota.py'
$script:StreamSignalsTool = Join-Path $script:RepoRoot 'tools/credits_stream.py'
$script:JobNamePrefix = 'Local\{{PROJECT_NAME_UPPER}}Credits-'
# Store times have second precision; a recorded creation time matches a process whose real
# creation time is less than this many seconds away.
$script:CreationToleranceSec = 2.0

if (-not ('ClaudeCredits.JobNative' -as [type])) {
    Add-Type -Language CSharp -TypeDefinition @'
using System;
using System.ComponentModel;
using System.Runtime.InteropServices;
using System.Text;

namespace ClaudeCredits
{
    /// <summary>A child created suspended inside a job. Resume or Abandon closes its handles.</summary>
    public sealed class JobChild
    {
        public int ProcessId { get; internal set; }
        public DateTime CreationUtc { get; internal set; }
        internal IntPtr ProcessHandle;
        internal IntPtr ThreadHandle;
    }

    public static class JobNative
    {
        const uint JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE = 0x2000;
        const int JobObjectBasicAccountingInformation = 1;
        const int JobObjectExtendedLimitInformation = 9;
        const uint JOB_OBJECT_QUERY = 0x0004;
        const int ERROR_ALREADY_EXISTS = 183;
        const int ERROR_INVALID_PARAMETER = 87;
        const uint EXTENDED_STARTUPINFO_PRESENT = 0x00080000;
        const uint CREATE_SUSPENDED = 0x00000004;
        const uint CREATE_UNICODE_ENVIRONMENT = 0x00000400;
        const uint CREATE_NO_WINDOW = 0x08000000;
        static readonly IntPtr PROC_THREAD_ATTRIBUTE_JOB_LIST = (IntPtr)0x0002000D;
        const uint PROCESS_QUERY_LIMITED_INFORMATION = 0x1000;
        const uint SYNCHRONIZE = 0x00100000;
        const uint WAIT_TIMEOUT = 0x102;
        const uint WAIT_OBJECT_0 = 0;

        [StructLayout(LayoutKind.Sequential)]
        struct JOBOBJECT_BASIC_LIMIT_INFORMATION
        {
            public long PerProcessUserTimeLimit;
            public long PerJobUserTimeLimit;
            public uint LimitFlags;
            public UIntPtr MinimumWorkingSetSize;
            public UIntPtr MaximumWorkingSetSize;
            public uint ActiveProcessLimit;
            public UIntPtr Affinity;
            public uint PriorityClass;
            public uint SchedulingClass;
        }

        [StructLayout(LayoutKind.Sequential)]
        struct IO_COUNTERS
        {
            public ulong ReadOperationCount, WriteOperationCount, OtherOperationCount;
            public ulong ReadTransferCount, WriteTransferCount, OtherTransferCount;
        }

        [StructLayout(LayoutKind.Sequential)]
        struct JOBOBJECT_EXTENDED_LIMIT_INFORMATION
        {
            public JOBOBJECT_BASIC_LIMIT_INFORMATION BasicLimitInformation;
            public IO_COUNTERS IoInfo;
            public UIntPtr ProcessMemoryLimit;
            public UIntPtr JobMemoryLimit;
            public UIntPtr PeakProcessMemoryUsed;
            public UIntPtr PeakJobMemoryUsed;
        }

        [StructLayout(LayoutKind.Sequential)]
        struct JOBOBJECT_BASIC_ACCOUNTING_INFORMATION
        {
            public long TotalUserTime, TotalKernelTime, ThisPeriodTotalUserTime, ThisPeriodTotalKernelTime;
            public uint TotalPageFaultCount, TotalProcesses, ActiveProcesses, TotalTerminatedProcesses;
        }

        [StructLayout(LayoutKind.Sequential)]
        struct STARTUPINFO
        {
            public int cb;
            public IntPtr lpReserved, lpDesktop, lpTitle;
            public int dwX, dwY, dwXSize, dwYSize, dwXCountChars, dwYCountChars, dwFillAttribute, dwFlags;
            public short wShowWindow, cbReserved2;
            public IntPtr lpReserved2, hStdInput, hStdOutput, hStdError;
        }

        [StructLayout(LayoutKind.Sequential)]
        struct STARTUPINFOEX
        {
            public STARTUPINFO StartupInfo;
            public IntPtr lpAttributeList;
        }

        [StructLayout(LayoutKind.Sequential)]
        struct PROCESS_INFORMATION
        {
            public IntPtr hProcess, hThread;
            public int dwProcessId, dwThreadId;
        }

        [DllImport("kernel32.dll", SetLastError = true, CharSet = CharSet.Unicode)]
        static extern IntPtr CreateJobObjectW(IntPtr attributes, string name);
        [DllImport("kernel32.dll", SetLastError = true, CharSet = CharSet.Unicode)]
        static extern IntPtr OpenJobObjectW(uint access, bool inherit, string name);
        [DllImport("kernel32.dll", SetLastError = true)]
        static extern bool SetInformationJobObject(IntPtr job, int infoClass, ref JOBOBJECT_EXTENDED_LIMIT_INFORMATION info, uint length);
        [DllImport("kernel32.dll", SetLastError = true)]
        static extern bool QueryInformationJobObject(IntPtr job, int infoClass, out JOBOBJECT_BASIC_ACCOUNTING_INFORMATION info, uint length, IntPtr returnLength);
        [DllImport("kernel32.dll", SetLastError = true)]
        static extern bool TerminateJobObject(IntPtr job, uint exitCode);
        [DllImport("kernel32.dll", SetLastError = true)]
        static extern bool CloseHandle(IntPtr handle);
        [DllImport("kernel32.dll", SetLastError = true)]
        static extern bool InitializeProcThreadAttributeList(IntPtr list, int count, int flags, ref IntPtr size);
        [DllImport("kernel32.dll", SetLastError = true)]
        static extern bool UpdateProcThreadAttribute(IntPtr list, uint flags, IntPtr attribute, IntPtr value, IntPtr size, IntPtr previous, IntPtr returnSize);
        [DllImport("kernel32.dll")]
        static extern void DeleteProcThreadAttributeList(IntPtr list);
        [DllImport("kernel32.dll", SetLastError = true, CharSet = CharSet.Unicode)]
        static extern bool CreateProcessW(string application, StringBuilder commandLine, IntPtr processAttributes, IntPtr threadAttributes,
            bool inheritHandles, uint flags, IntPtr environment, string currentDirectory, ref STARTUPINFOEX startupInfo, out PROCESS_INFORMATION info);
        [DllImport("kernel32.dll", SetLastError = true)]
        static extern uint ResumeThread(IntPtr thread);
        [DllImport("kernel32.dll", SetLastError = true)]
        static extern bool TerminateProcess(IntPtr process, uint exitCode);
        [DllImport("kernel32.dll", SetLastError = true)]
        static extern IntPtr OpenProcess(uint access, bool inherit, int processId);
        [DllImport("kernel32.dll", SetLastError = true)]
        static extern uint WaitForSingleObject(IntPtr handle, uint milliseconds);
        [DllImport("kernel32.dll", SetLastError = true)]
        static extern bool GetProcessTimes(IntPtr process, out long creation, out long exit, out long kernel, out long user);

        /// <summary>Create the named kill-on-close job. Throws when a job of that name exists.</summary>
        public static IntPtr CreateKillOnCloseJob(string name)
        {
            // No security attributes: the handle is not inheritable, so no child holds the job open.
            IntPtr job = CreateJobObjectW(IntPtr.Zero, name);
            int error = Marshal.GetLastWin32Error();
            if (job == IntPtr.Zero) throw new Win32Exception(error, "CreateJobObject failed for " + name);
            if (error == ERROR_ALREADY_EXISTS)
            {
                CloseHandle(job);
                throw new InvalidOperationException("job_exists: a job named " + name + " exists; its handle is never shared");
            }
            var info = new JOBOBJECT_EXTENDED_LIMIT_INFORMATION();
            info.BasicLimitInformation.LimitFlags = JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE;
            if (!SetInformationJobObject(job, JobObjectExtendedLimitInformation, ref info, (uint)Marshal.SizeOf(info)))
            {
                error = Marshal.GetLastWin32Error();
                CloseHandle(job);
                throw new Win32Exception(error, "SetInformationJobObject failed for " + name);
            }
            return job;
        }

        public static int ActiveProcesses(IntPtr job)
        {
            JOBOBJECT_BASIC_ACCOUNTING_INFORMATION info;
            if (!QueryInformationJobObject(job, JobObjectBasicAccountingInformation, out info, (uint)Marshal.SizeOf(typeof(JOBOBJECT_BASIC_ACCOUNTING_INFORMATION)), IntPtr.Zero))
                throw new Win32Exception(Marshal.GetLastWin32Error(), "QueryInformationJobObject failed");
            return (int)info.ActiveProcesses;
        }

        /// <summary>Open the job by name for a query. Returns 0 and the member count, or the Win32 error.</summary>
        public static int ObserveJob(string name, out int activeProcesses)
        {
            activeProcesses = -1;
            IntPtr job = OpenJobObjectW(JOB_OBJECT_QUERY, false, name);
            if (job == IntPtr.Zero) return Marshal.GetLastWin32Error();
            try
            {
                JOBOBJECT_BASIC_ACCOUNTING_INFORMATION info;
                if (!QueryInformationJobObject(job, JobObjectBasicAccountingInformation, out info, (uint)Marshal.SizeOf(typeof(JOBOBJECT_BASIC_ACCOUNTING_INFORMATION)), IntPtr.Zero))
                    return Marshal.GetLastWin32Error();
                activeProcesses = (int)info.ActiveProcesses;
                return 0;
            }
            finally { CloseHandle(job); }
        }

        public static void Terminate(IntPtr job, uint exitCode)
        {
            if (!TerminateJobObject(job, exitCode))
                throw new Win32Exception(Marshal.GetLastWin32Error(), "TerminateJobObject failed");
        }

        public static void Close(IntPtr handle)
        {
            if (handle != IntPtr.Zero && !CloseHandle(handle))
                throw new Win32Exception(Marshal.GetLastWin32Error(), "CloseHandle failed");
        }

        /// <summary>
        /// Create the process suspended and inside the job in one call, with no inherited handle.
        /// environmentBlock is null for this process's environment, else "k=v\0...\0".
        /// </summary>
        public static JobChild StartSuspendedInJob(IntPtr job, string application, string commandLine, string currentDirectory, string environmentBlock)
        {
            IntPtr size = IntPtr.Zero;
            InitializeProcThreadAttributeList(IntPtr.Zero, 1, 0, ref size);
            IntPtr list = Marshal.AllocHGlobal(size);
            IntPtr jobs = Marshal.AllocHGlobal(IntPtr.Size);
            IntPtr env = IntPtr.Zero;
            bool listReady = false;
            try
            {
                if (!InitializeProcThreadAttributeList(list, 1, 0, ref size))
                    throw new Win32Exception(Marshal.GetLastWin32Error(), "InitializeProcThreadAttributeList failed");
                listReady = true;
                Marshal.WriteIntPtr(jobs, job);
                if (!UpdateProcThreadAttribute(list, 0, PROC_THREAD_ATTRIBUTE_JOB_LIST, jobs, (IntPtr)IntPtr.Size, IntPtr.Zero, IntPtr.Zero))
                    throw new Win32Exception(Marshal.GetLastWin32Error(), "UpdateProcThreadAttribute(JOB_LIST) failed");
                var si = new STARTUPINFOEX();
                si.StartupInfo.cb = Marshal.SizeOf(typeof(STARTUPINFOEX));
                si.lpAttributeList = list;
                uint flags = EXTENDED_STARTUPINFO_PRESENT | CREATE_SUSPENDED | CREATE_NO_WINDOW;
                if (environmentBlock != null)
                {
                    env = Marshal.StringToHGlobalUni(environmentBlock + "\0");
                    flags |= CREATE_UNICODE_ENVIRONMENT;
                }
                PROCESS_INFORMATION pi;
                if (!CreateProcessW(application, new StringBuilder(commandLine), IntPtr.Zero, IntPtr.Zero, false, flags, env, currentDirectory, ref si, out pi))
                    throw new Win32Exception(Marshal.GetLastWin32Error(), "CreateProcess failed for " + application);
                long creation, exit, kernel, user;
                if (!GetProcessTimes(pi.hProcess, out creation, out exit, out kernel, out user))
                {
                    int error = Marshal.GetLastWin32Error();
                    TerminateProcess(pi.hProcess, 1);
                    CloseHandle(pi.hThread);
                    CloseHandle(pi.hProcess);
                    throw new Win32Exception(error, "GetProcessTimes failed for the new child");
                }
                return new JobChild
                {
                    ProcessId = pi.dwProcessId,
                    CreationUtc = DateTime.FromFileTimeUtc(creation),
                    ProcessHandle = pi.hProcess,
                    ThreadHandle = pi.hThread,
                };
            }
            finally
            {
                if (listReady) DeleteProcThreadAttributeList(list);
                Marshal.FreeHGlobal(list);
                Marshal.FreeHGlobal(jobs);
                if (env != IntPtr.Zero) Marshal.FreeHGlobal(env);
            }
        }

        public static void Resume(JobChild child)
        {
            if (child.ThreadHandle == IntPtr.Zero) throw new InvalidOperationException("the child was already resumed or abandoned");
            try
            {
                if (ResumeThread(child.ThreadHandle) == uint.MaxValue)
                    throw new Win32Exception(Marshal.GetLastWin32Error(), "ResumeThread failed");
            }
            finally { ReleaseHandles(child); }
        }

        /// <summary>End a child that was never resumed and close its handles.</summary>
        public static void Abandon(JobChild child)
        {
            if (child.ProcessHandle != IntPtr.Zero) TerminateProcess(child.ProcessHandle, 1);
            ReleaseHandles(child);
        }

        static void ReleaseHandles(JobChild child)
        {
            if (child.ThreadHandle != IntPtr.Zero) { CloseHandle(child.ThreadHandle); child.ThreadHandle = IntPtr.Zero; }
            if (child.ProcessHandle != IntPtr.Zero) { CloseHandle(child.ProcessHandle); child.ProcessHandle = IntPtr.Zero; }
        }

        /// <summary>
        /// 0: no such process, or it exited. 1: it runs; creationUtc is set. 2: it cannot be read
        /// (for example access denied), so it may run.
        /// </summary>
        public static int ProbeProcess(int processId, out DateTime creationUtc)
        {
            creationUtc = DateTime.MinValue;
            IntPtr process = OpenProcess(PROCESS_QUERY_LIMITED_INFORMATION | SYNCHRONIZE, false, processId);
            if (process == IntPtr.Zero)
                return Marshal.GetLastWin32Error() == ERROR_INVALID_PARAMETER ? 0 : 2;
            try
            {
                uint wait = WaitForSingleObject(process, 0);
                if (wait == WAIT_OBJECT_0) return 0;
                if (wait != WAIT_TIMEOUT) return 2;
                long creation, exit, kernel, user;
                if (!GetProcessTimes(process, out creation, out exit, out kernel, out user)) return 2;
                creationUtc = DateTime.FromFileTimeUtc(creation);
                return 1;
            }
            finally { CloseHandle(process); }
        }
    }
}
'@
}

function Get-CreditsJobName {
    <# .SYNOPSIS The job name of a segment: Local\{{PROJECT_NAME_UPPER}}Credits-<segment id>. #>
    param([Parameter(Mandatory = $true)][ValidatePattern('^[A-Za-z0-9][A-Za-z0-9._-]{0,127}$')][string]$SegmentId)
    return $script:JobNamePrefix + $SegmentId
}

function New-CreditsJob {
    <#
    .SYNOPSIS
        Create the named kill-on-close job of a segment and return its only handle.
    .DESCRIPTION
        Throws when the job cannot be created, and when a job of that name exists: the caller never
        shares a handle that another supervisor holds.
    #>
    param([Parameter(Mandatory = $true)][ValidatePattern('^[A-Za-z0-9][A-Za-z0-9._-]{0,127}$')][string]$SegmentId)
    $name = Get-CreditsJobName -SegmentId $SegmentId
    $handle = [ClaudeCredits.JobNative]::CreateKillOnCloseJob($name)
    return [pscustomobject]@{ Name = $name; SegmentId = $SegmentId; Handle = $handle; Closed = $false }
}

function Assert-OpenJob($Job) {
    if ($null -eq $Job -or $Job.Closed -or $Job.Handle -eq [IntPtr]::Zero) { throw "the job handle is closed" }
}

function Get-CreditsJobActiveCount {
    <# .SYNOPSIS The number of live processes in the job. #>
    param([Parameter(Mandatory = $true)]$Job)
    Assert-OpenJob $Job
    return [ClaudeCredits.JobNative]::ActiveProcesses($Job.Handle)
}

function ConvertTo-CreditsEnvironmentBlock {
    param([Parameter(Mandatory = $true)][System.Collections.IDictionary]$Environment)
    $pairs = foreach ($key in $Environment.Keys) {
        $name = [string]$key
        if ([string]::IsNullOrEmpty($name) -or $name.Contains('=') -or $name.Contains("`0")) { throw "not a valid environment name: '$name'" }
        $value = [string]$Environment[$key]
        if ($value.Contains("`0")) { throw "the value of $name holds a NUL character" }
        [pscustomobject]@{ Name = $name; Text = "$name=$value" }
    }
    # Windows expects the block sorted by name, without regard to case.
    $sorted = @($pairs) | Sort-Object -Property @{ Expression = { $_.Name.ToUpperInvariant() } }
    return ((@($sorted | ForEach-Object { $_.Text }) -join "`0") + "`0")
}

function Start-CreditsJobProcess {
    <#
    .SYNOPSIS
        Create a process suspended and inside the job, with no inherited handle.
    .DESCRIPTION
        -CommandLine holds the arguments only, as Windows parses them; the quoted -FilePath goes
        before them. -Environment replaces the environment block; without it the child gets this
        process's environment. Returns the child: ProcessId and CreationUtc. Call
        Resume-CreditsJobProcess to start it.
    #>
    param(
        [Parameter(Mandatory = $true)]$Job,
        [Parameter(Mandatory = $true)][string]$FilePath,
        [string]$CommandLine = '',
        [Parameter(Mandatory = $true)][string]$WorkingDirectory,
        [System.Collections.IDictionary]$Environment
    )
    Assert-OpenJob $Job
    if (-not [System.IO.Path]::IsPathRooted($FilePath)) {
        $found = Get-Command -Name $FilePath -CommandType Application -ErrorAction SilentlyContinue | Select-Object -First 1
        if ($null -eq $found) { throw "executable not found: $FilePath" }
        $FilePath = $found.Source
    }
    if (-not (Test-Path -LiteralPath $FilePath -PathType Leaf)) { throw "executable not found: $FilePath" }
    if (-not (Test-Path -LiteralPath $WorkingDirectory -PathType Container)) { throw "working directory not found: $WorkingDirectory" }
    $line = "`"$FilePath`""
    if (-not [string]::IsNullOrEmpty($CommandLine)) { $line += " $CommandLine" }
    $block = if ($PSBoundParameters.ContainsKey('Environment') -and $null -ne $Environment) { ConvertTo-CreditsEnvironmentBlock -Environment $Environment } else { $null }
    return [ClaudeCredits.JobNative]::StartSuspendedInJob($Job.Handle, $FilePath, $line, (Resolve-Path -LiteralPath $WorkingDirectory).ProviderPath, $block)
}

function Resume-CreditsJobProcess {
    <# .SYNOPSIS Resume a child that Start-CreditsJobProcess created, and close its handles. #>
    param([Parameter(Mandatory = $true)][ClaudeCredits.JobChild]$Child)
    [ClaudeCredits.JobNative]::Resume($Child)
}

function Stop-CreditsJob {
    <# .SYNOPSIS End every member of the job and wait until the job is empty. #>
    param([Parameter(Mandatory = $true)]$Job, [int]$TimeoutSec = 15)
    if ($null -eq $Job -or $Job.Closed) { return }
    [ClaudeCredits.JobNative]::Terminate($Job.Handle, 1)
    $deadline = (Get-Date).AddSeconds($TimeoutSec)
    while ((Get-CreditsJobActiveCount -Job $Job) -gt 0) {
        if ((Get-Date) -ge $deadline) { throw "the job $($Job.Name) still has members after $TimeoutSec s" }
        Start-Sleep -Milliseconds 100
    }
}

function Close-CreditsJob {
    <#
    .SYNOPSIS
        Close the job handle. When it is the last handle, Windows ends every member (kill on
        close) and the name goes away. A second call does nothing.
    #>
    param([Parameter(Mandatory = $true)]$Job)
    if ($null -eq $Job -or $Job.Closed) { return }
    $handle = $Job.Handle
    $Job.Handle = [IntPtr]::Zero
    $Job.Closed = $true
    [ClaudeCredits.JobNative]::Close($handle)
}

function Get-CreditsBootId {
    <#
    .SYNOPSIS
        The boot id, as "bootid:<n>", from the BootId value of the PrefetchParameters key: the same
        source as tools/Invoke-ClaudeDispatch.ps1. Throws when it cannot be read.
    #>
    $key = 'HKLM:\SYSTEM\CurrentControlSet\Control\Session Manager\Memory Management\PrefetchParameters'
    $value = (Get-ItemProperty -LiteralPath $key -Name BootId -ErrorAction Stop).BootId
    if ($null -eq $value) { throw "the BootId value is empty" }
    return "bootid:$value"
}

function ConvertTo-CreditsUtc($Value) {
    if ($null -eq $Value) { return $null }
    if ($Value -is [datetime]) {
        if ($Value.Kind -eq [System.DateTimeKind]::Unspecified) { return [datetime]::SpecifyKind($Value, [System.DateTimeKind]::Utc) }
        return $Value.ToUniversalTime()
    }
    if ($Value -is [System.DateTimeOffset]) { return $Value.UtcDateTime }
    $styles = [System.Globalization.DateTimeStyles]::AssumeUniversal -bor [System.Globalization.DateTimeStyles]::AdjustToUniversal
    $parsed = [datetime]::MinValue
    if ([datetime]::TryParse([string]$Value, [System.Globalization.CultureInfo]::InvariantCulture, $styles, [ref]$parsed)) { return $parsed }
    return $null
}

function Format-CreditsUtc {
    <# .SYNOPSIS A UTC time in the store format, yyyy-MM-ddTHH:mm:ssZ (seconds truncated). #>
    param([Parameter(Mandatory = $true)][datetime]$Value)
    return (ConvertTo-CreditsUtc $Value).ToString('yyyy-MM-ddTHH:mm:ssZ', [System.Globalization.CultureInfo]::InvariantCulture)
}

function Get-RecordedValue($Record, [string]$Name) {
    if ($Record -is [System.Collections.IDictionary]) { return $Record[$Name] }
    $prop = $Record.PSObject.Properties[$Name]
    if ($null -eq $prop) { return $null }
    return $prop.Value
}

function Test-CreditsProcessAlive {
    <#
    .SYNOPSIS
        'dead', 'alive' or 'unknown' for one recorded process. A live pid with another creation
        time is a reused pid, so it is dead. A creation time that cannot be read is unknown.
    #>
    param([Parameter(Mandatory = $true)][int]$ProcessId, $Created)
    $actual = [datetime]::MinValue
    $probe = [ClaudeCredits.JobNative]::ProbeProcess($ProcessId, [ref]$actual)
    if ($probe -eq 0) { return 'dead' }
    if ($probe -ne 1) { return 'unknown' }
    $recorded = ConvertTo-CreditsUtc $Created
    if ($null -eq $recorded) { return 'unknown' }
    if ([math]::Abs(($actual - $recorded).TotalSeconds) -lt $script:CreationToleranceSec) { return 'alive' }
    return 'dead'
}

function Get-CreditsJobProof {
    <#
    .SYNOPSIS
        The job proof of a segment: live, empty, gone or unknown (report section 4.4, R5-d).
    .DESCRIPTION
        -Processes lists the recorded identities (pid and created) of the supervisor and the child.
        -Observation replaces what this host reports, key by key, for tests: boot_id, open_error
        (0 for an open job), active_processes and current_session. A missing key is read from the
        host.
    #>
    param(
        [Parameter(Mandatory = $true)][string]$JobName,
        [Parameter(Mandatory = $true)][int]$LauncherSession,
        [Parameter(Mandatory = $true)][string]$BootId,
        [object[]]$Processes = @(),
        [hashtable]$Observation = @{}
    )
    $currentBoot = if ($Observation.ContainsKey('boot_id')) { [string]$Observation['boot_id'] } else { Get-CreditsBootId }
    if ($BootId -ne $currentBoot) {
        return [pscustomobject]@{ Result = 'empty'; Reason = 'boot_changed'; OpenError = $null; ActiveProcesses = $null }
    }

    $openError = 0
    $active = -1
    if ($Observation.ContainsKey('open_error')) {
        $openError = [int]$Observation['open_error']
        if ($openError -eq 0) {
            if ($Observation.ContainsKey('active_processes')) { $active = [int]$Observation['active_processes'] }
            else { $openError = [ClaudeCredits.JobNative]::ObserveJob($JobName, [ref]$active) }
        }
    } else {
        $openError = [ClaudeCredits.JobNative]::ObserveJob($JobName, [ref]$active)
        if ($openError -eq 0 -and $Observation.ContainsKey('active_processes')) { $active = [int]$Observation['active_processes'] }
    }

    if ($openError -eq 0) {
        $result = if ($active -gt 0) { 'live' } else { 'empty' }
        return [pscustomobject]@{ Result = $result; Reason = 'job_open'; OpenError = 0; ActiveProcesses = $active }
    }
    # 2 ERROR_FILE_NOT_FOUND: no job of that name in this session's Local\ namespace.
    if ($openError -ne 2) {
        return [pscustomobject]@{ Result = 'unknown'; Reason = 'open_error'; OpenError = $openError; ActiveProcesses = $null }
    }
    $session = if ($Observation.ContainsKey('current_session')) { [int]$Observation['current_session'] } else { [System.Diagnostics.Process]::GetCurrentProcess().SessionId }
    if ($session -ne $LauncherSession) {
        return [pscustomobject]@{ Result = 'unknown'; Reason = 'other_session'; OpenError = $openError; ActiveProcesses = $null }
    }
    foreach ($record in @($Processes)) {
        if ($null -eq $record) { continue }
        $pidValue = Get-RecordedValue $record 'pid'
        if ($null -eq $pidValue -or [string]::IsNullOrWhiteSpace([string]$pidValue)) { continue }
        $state = Test-CreditsProcessAlive -ProcessId ([int]$pidValue) -Created (Get-RecordedValue $record 'created')
        if ($state -ne 'dead') {
            return [pscustomobject]@{ Result = 'unknown'; Reason = "process_$state"; OpenError = $openError; ActiveProcesses = $null }
        }
    }
    return [pscustomobject]@{ Result = 'gone'; Reason = 'not_found_all_dead'; OpenError = $openError; ActiveProcesses = $null }
}

if (-not ('ClaudeCredits.JobControl' -as [type])) {
    Add-Type -Language CSharp -TypeDefinition @'
using System;
using System.Runtime.InteropServices;

namespace ClaudeCredits
{
    /// <summary>Terminate a named job from a process that does not hold it (report section 4.4).</summary>
    public static class JobControl
    {
        const uint JOB_OBJECT_QUERY = 0x0004;
        const uint JOB_OBJECT_TERMINATE = 0x0008;

        [DllImport("kernel32.dll", SetLastError = true, CharSet = CharSet.Unicode)]
        static extern IntPtr OpenJobObjectW(uint access, bool inherit, string name);
        [DllImport("kernel32.dll", SetLastError = true)]
        static extern bool TerminateJobObject(IntPtr job, uint exitCode);
        [DllImport("kernel32.dll", SetLastError = true)]
        static extern bool CloseHandle(IntPtr handle);

        /// <summary>Open the job by name and end every member. Returns 0, or the Win32 error.</summary>
        public static int TerminateByName(string name, uint exitCode)
        {
            IntPtr job = OpenJobObjectW(JOB_OBJECT_TERMINATE | JOB_OBJECT_QUERY, false, name);
            if (job == IntPtr.Zero) return Marshal.GetLastWin32Error();
            try
            {
                if (!TerminateJobObject(job, exitCode)) return Marshal.GetLastWin32Error();
                return 0;
            }
            finally { CloseHandle(job); }
        }
    }
}
'@
}

function Stop-CreditsJobByName {
    <#
    .SYNOPSIS
        End every member of the named job of a segment. Returns 0, or the Win32 error of the open
        or the terminate call (2: no job of that name). The caller does not finalize: a later pass
        reads the job proof again (report section 4.4, P-8b f).
    #>
    param(
        [Parameter(Mandatory = $true)][ValidatePattern('^Local\\{{PROJECT_NAME_UPPER}}Credits-[A-Za-z0-9][A-Za-z0-9._-]{0,127}$')][string]$JobName,
        [uint32]$ExitCode = 1
    )
    return [ClaudeCredits.JobControl]::TerminateByName($JobName, $ExitCode)
}

function Get-CreditsProcessState {
    <# .SYNOPSIS 'dead', 'alive' or 'unknown' for one recorded process (pid plus creation time). #>
    param([Parameter(Mandatory = $true)][int]$ProcessId, $Created)
    return Test-CreditsProcessAlive -ProcessId $ProcessId -Created $Created
}

function Get-CreditsPython {
    <# .SYNOPSIS The repository's virtual-environment Python, else python on PATH. #>
    $venv = Join-Path $script:RepoRoot '.venv/Scripts/python.exe'
    if (Test-Path -LiteralPath $venv -PathType Leaf) { return $venv }
    $found = Get-Command -Name python -CommandType Application -ErrorAction SilentlyContinue | Select-Object -First 1
    if ($null -eq $found) { throw 'python not found: no .venv in the repository and no python on PATH' }
    return $found.Source
}

# Run one Python tool of the store. Returns Code, Payload (the parsed JSON line, or $null), Out and
# Err. It throws only when the process does not end by its deadline. With $Console the child shares
# the caller's console: standard input stays with the human, and the child can open CONIN$. Each
# name of $Environment is set in the child's environment only (it starts from this process's).
function Invoke-CreditsPythonTool([string[]]$ToolArguments, [string]$Label, [int]$TimeoutSec, [bool]$Console, [hashtable]$Environment) {
    $psi = [System.Diagnostics.ProcessStartInfo]::new((Get-CreditsPython))
    foreach ($a in @('-X', 'utf8') + $ToolArguments) { $psi.ArgumentList.Add([string]$a) }
    if ($null -ne $Environment) {
        foreach ($key in $Environment.Keys) { $psi.Environment[[string]$key] = [string]$Environment[$key] }
    }
    $psi.UseShellExecute = $false
    $psi.CreateNoWindow = -not $Console
    $psi.RedirectStandardOutput = $true
    $psi.RedirectStandardError = $true
    $proc = [System.Diagnostics.Process]::Start($psi)
    try {
        $outTask = $proc.StandardOutput.ReadToEndAsync()
        $errTask = $proc.StandardError.ReadToEndAsync()
        if (-not $proc.WaitForExit($TimeoutSec * 1000)) {
            try { $proc.Kill($true) } catch { [Console]::Error.WriteLine("$Label kill failed: $($_.Exception.Message)") }
            throw "$Label did not end in $TimeoutSec s"
        }
        $proc.WaitForExit()
        $out = $outTask.Result
        $payload = $null
        $last = @($out -split "`r?`n" | Where-Object { -not [string]::IsNullOrWhiteSpace($_) }) | Select-Object -Last 1
        if ($last) {
            try { $payload = $last | ConvertFrom-Json -ErrorAction Stop } catch { $payload = $null }
        }
        return [pscustomobject]@{ Code = $proc.ExitCode; Payload = $payload; Out = $out; Err = $errTask.Result }
    } finally {
        $proc.Dispose()
    }
}

function Invoke-CreditsState {
    <#
    .SYNOPSIS
        Run one credits_state.py verb. Returns Code, Payload (the parsed JSON line, or $null), Out
        and Err. It does not throw on a non-zero exit; the caller reads Code.
    #>
    param(
        [Parameter(Mandatory = $true)][string]$StateDb,
        [Parameter(Mandatory = $true)][ValidatePattern('^[a-z_]+$')][string]$Verb,
        [string[]]$Arguments = @(),
        [ValidateRange(1, 3600)][int]$TimeoutSec = 180,
        # The store clock (--now-utc), for the verbs whose result depends on an age.
        [Nullable[datetime]]$NowUtc,
        # The verb reads the human's console: the console attestation of a human-command start.
        [switch]$Console
    )
    # PowerShell unwraps a [Nullable[datetime]] parameter to a plain [datetime]; it has no .Value.
    $clock = if ($null -ne $NowUtc) { @('--now-utc', (Format-CreditsUtc ([datetime]$NowUtc))) } else { @() }
    $toolArguments = @($script:StateTool, '--db', $StateDb) + $clock + @($Verb) + @($Arguments)
    return Invoke-CreditsPythonTool $toolArguments "credits_state.py $Verb" $TimeoutSec ([bool]$Console)
}

function Test-CreditsChainSource {
    <#
    .SYNOPSIS
        Check a chain block's quote against the typed message that it names (credits_msg.py
        chain_source). Reads the transcript only. Returns Code, Payload, Out and Err; exit 3 is a
        refusal, with chain_source_missing or chain_quote_mismatch in the payload.
    #>
    param(
        [Parameter(Mandatory = $true)][string]$Session,
        [Parameter(Mandatory = $true)][string]$Message,
        [Parameter(Mandatory = $true)][string]$Quote,
        [ValidateRange(1, 3600)][int]$TimeoutSec = 60
    )
    $toolArguments = @($script:MsgTool, 'chain_source', '--session', $Session, '--message', $Message, '--quote', $Quote)
    return Invoke-CreditsPythonTool $toolArguments 'credits_msg.py chain_source' $TimeoutSec $false
}

function Invoke-CreditsAuthority {
    <#
    .SYNOPSIS
        Run credits_msg.py authority for one segment (PE21-D4). Reads the store only.
    .DESCRIPTION
        The tool reads the run, the segment and the store from CREDITS_RUN_ID, CREDITS_SEGMENT and
        CREDITS_STATE_DB, which this call sets in the child environment only. With -Quote it also
        checks the words against the quote of the start request. Returns Code, Payload, Out and
        Err; exit 0 is the check passed, and any other exit is a refusal with the error in the
        payload. Throws when the tool does not end by its deadline.
    #>
    param(
        [Parameter(Mandatory = $true)][string]$StateDb,
        [Parameter(Mandatory = $true)][ValidatePattern('^[A-Za-z0-9][A-Za-z0-9._-]{0,127}$')][string]$RunId,
        [Parameter(Mandatory = $true)][ValidateNotNullOrEmpty()][string]$SegmentId,
        [AllowEmptyString()][string]$Quote = '',
        [ValidateRange(1, 3600)][int]$TimeoutSec = 180
    )
    $toolArguments = @($script:MsgTool, 'authority')
    if ($Quote) { $toolArguments += @('--quote', $Quote) }
    $environment = @{ CREDITS_RUN_ID = $RunId; CREDITS_SEGMENT = $SegmentId; CREDITS_STATE_DB = $StateDb }
    return Invoke-CreditsPythonTool $toolArguments 'credits_msg.py authority' $TimeoutSec $false $environment
}

function Format-CreditsStateError($Result) {
    $error_ = $null
    if ($null -ne $Result.Payload) {
        $prop = $Result.Payload.PSObject.Properties['error']
        if ($null -ne $prop) { $error_ = $prop.Value }
    }
    $text = if ($error_) { ($error_ | ConvertTo-Json -Compress -Depth 4) } else { ($Result.Out + ' ' + $Result.Err).Trim() }
    return "exit $($Result.Code): $text"
}

function Complete-CreditsSegment {
    <#
    .SYNOPSIS
        Finalize one segment (complete_segment). A second call returns no_change. Throws when the
        store refuses or fails, and returns the store payload otherwise.
    #>
    param(
        [Parameter(Mandatory = $true)][string]$StateDb,
        [Parameter(Mandatory = $true)][string]$SegmentId,
        [Parameter(Mandatory = $true)][ValidateSet('launcher', 'monitor', 'wrapper')][string]$FinalizedBy,
        [Parameter(Mandatory = $true)][ValidatePattern('^[a-z][a-z0-9_]{0,63}$')][string]$Class,
        [Nullable[double]]$SessionTotalUsd,
        [Nullable[int]]$ExitCode,
        [ValidateSet('absent', 'present')][string]$CliStart
    )
    $argsList = @('--segment-id', $SegmentId, '--finalized-by', $FinalizedBy, '--class', $Class)
    if ($CliStart) { $argsList += @('--cli-start', $CliStart) }
    if ($null -ne $SessionTotalUsd) { $argsList += @('--session-total-usd', ([double]$SessionTotalUsd).ToString('R', [System.Globalization.CultureInfo]::InvariantCulture)) }
    if ($null -ne $ExitCode) { $argsList += @('--exit-code', [string][int]$ExitCode) }
    $res = Invoke-CreditsState -StateDb $StateDb -Verb complete_segment -Arguments $argsList
    if ($res.Code -ne 0) { throw "complete_segment failed for ${SegmentId}: $(Format-CreditsStateError $res)" }
    return $res.Payload
}

function Start-CreditsManualChild {
    <#
    .SYNOPSIS
        Report section 7.2 steps 3 to 5 for a manual run: create the child suspended inside the
        job, store its identity (manual_identity), then resume it with CREDITS_RUN_ID,
        CREDITS_STATE_DB and CREDITS_SEGMENT. Returns the child as a Process.
    .DESCRIPTION
        $StartInfo is the dispatch wrapper's final start info: its file name, arguments, working
        directory and environment are used as they are, plus the three CREDITS_* names. A child
        whose identity the store refuses is ended before it runs, and the call throws.
    #>
    param(
        [Parameter(Mandatory = $true)][System.Diagnostics.ProcessStartInfo]$StartInfo,
        [Parameter(Mandatory = $true)][hashtable]$Context
    )
    $environment = [System.Collections.Generic.Dictionary[string, string]]::new([System.StringComparer]::OrdinalIgnoreCase)
    foreach ($key in @($StartInfo.Environment.Keys)) {
        if ($key -match '^CREDITS_') { continue }
        $environment[$key] = [string]$StartInfo.Environment[$key]
    }
    $environment['CREDITS_RUN_ID'] = $Context.RunId
    $environment['CREDITS_STATE_DB'] = $Context.StateDb
    $environment['CREDITS_SEGMENT'] = $Context.SegmentId

    $workDir = if ($StartInfo.WorkingDirectory) { $StartInfo.WorkingDirectory } else { (Get-Location).ProviderPath }
    $child = Start-CreditsJobProcess -Job $Context.Job -FilePath $StartInfo.FileName -CommandLine $StartInfo.Arguments `
        -WorkingDirectory $workDir -Environment $environment
    $process = $null
    try {
        # Open the Process while the child is suspended: it cannot exit before its handle is held,
        # so its exit code stays readable.
        $process = [System.Diagnostics.Process]::GetProcessById($child.ProcessId)
        $null = $process.Handle
        $res = Invoke-CreditsState -StateDb $Context.StateDb -Verb manual_identity -Arguments @(
            '--segment-id', $Context.SegmentId, '--pid', [string]$child.ProcessId, '--created', (Format-CreditsUtc $child.CreationUtc))
        if ($res.Code -ne 0) { throw "manual_identity failed for $($Context.SegmentId): $(Format-CreditsStateError $res)" }
    } catch {
        [ClaudeCredits.JobNative]::Abandon($child)
        if ($null -ne $process) { $process.Dispose() }
        throw
    }
    Resume-CreditsJobProcess -Child $child
    $Context.Resumed = $true
    return $process
}

function Get-CreditsConstants {
    <#
    .SYNOPSIS
        The request limits of the store (tools/credits_state.py): a launcher accepts a request
        younger than REQUEST_ACCEPT_TIMEOUT_S, and the monitor ends a pending request older than
        ORPHAN_REQUEST_S (report section 4.2).
    #>
    return [pscustomobject]@{ REQUEST_ACCEPT_TIMEOUT_S = 120; ORPHAN_REQUEST_S = 150 }
}

# A task action runs its program through this host, so no console window opens.
$script:HeadlessHost = '%windir%\System32\conhost.exe'

function Get-CreditsTaskArgument([string]$PwshPath, [string]$ScriptPath, [string]$Tail) {
    $text = "--headless `"$PwshPath`" -NoProfile -NonInteractive -ExecutionPolicy Bypass -WindowStyle Hidden -File `"$ScriptPath`""
    if ($Tail) { $text += " $Tail" }
    return $text
}

function Assert-AbsolutePath([string]$Path, [string]$Name) {
    if ([string]::IsNullOrWhiteSpace($Path) -or -not [System.IO.Path]::IsPathRooted($Path)) { throw "$Name must be an absolute path: '$Path'" }
}

function New-CreditsTaskDefinition {
    <#
    .SYNOPSIS
        The expected definition of the run task \{{PROJECT_NAME_TITLE}}\Credits\<run id> (report section 4.2,
        step 3): no trigger, the current user, Interactive, Limited, and the launcher with -RunId
        only. -Subscription is the fleet member route, where nobody logs on: S4U in place of
        Interactive.
    .DESCRIPTION
        The scheduler adapter registers this object, and its read-back returns an object of the
        same shape, so Get-CreditsTaskDefinitionHash compares the two.
    #>
    param(
        [Parameter(Mandatory = $true)][ValidatePattern('^[A-Za-z0-9][A-Za-z0-9._-]{0,127}$')][string]$RunId,
        [Parameter(Mandatory = $true)][string]$ProjectRoot,
        [Parameter(Mandatory = $true)][string]$PwshPath,
        [Parameter(Mandatory = $true)][string]$LauncherPath,
        [Parameter(Mandatory = $true)][ValidateRange(1, 604800)][int]$TimeoutSec,
        [switch]$Subscription
    )
    Assert-AbsolutePath $ProjectRoot 'ProjectRoot'
    Assert-AbsolutePath $PwshPath 'PwshPath'
    Assert-AbsolutePath $LauncherPath 'LauncherPath'
    return [pscustomobject][ordered]@{
        TaskPath                   = '\{{PROJECT_NAME_TITLE}}\Credits\'
        TaskName                   = $RunId
        Execute                    = $script:HeadlessHost
        Argument                   = Get-CreditsTaskArgument $PwshPath $LauncherPath "-RunId $RunId"
        WorkingDirectory           = $ProjectRoot
        LogonType                  = if ($Subscription) { 'S4U' } else { 'Interactive' }
        RunLevel                   = 'Limited'
        AllowStartIfOnBatteries    = $true
        DontStopIfGoingOnBatteries = $true
        MultipleInstances          = 'IgnoreNew'
        # The task limit is the segment timeout plus 2 h, so the launcher always ends first.
        ExecutionTimeLimitSec      = $TimeoutSec + 7200
        Priority                   = 5
        Triggers                   = @()
        RestartCount               = 0
        WakeToRun                  = $false
    }
}

function New-CreditsMonitorTaskDefinition {
    <#
    .SYNOPSIS
        The expected definition of \{{PROJECT_NAME_TITLE}}\Credits\Monitor (report section 4.2, step 4): an
        AtLogOn trigger plus a Once trigger that repeats every 5 minutes with no duration.
        -Subscription is the fleet member route, where nobody logs on: S4U, and the repeat alone.
    #>
    param(
        [Parameter(Mandatory = $true)][string]$PwshPath,
        [Parameter(Mandatory = $true)][string]$MonitorPath,
        [Parameter(Mandatory = $true)][string]$WorkingDirectory,
        [switch]$Subscription
    )
    Assert-AbsolutePath $PwshPath 'PwshPath'
    Assert-AbsolutePath $MonitorPath 'MonitorPath'
    Assert-AbsolutePath $WorkingDirectory 'WorkingDirectory'
    $triggers = @([pscustomobject][ordered]@{ Kind = 'Once'; RepetitionInterval = 'PT5M' })
    if (-not $Subscription) { $triggers = @([pscustomobject][ordered]@{ Kind = 'AtLogOn'; RepetitionInterval = $null }) + $triggers }
    return [pscustomobject][ordered]@{
        TaskPath                   = '\{{PROJECT_NAME_TITLE}}\Credits\'
        TaskName                   = 'Monitor'
        Execute                    = $script:HeadlessHost
        Argument                   = Get-CreditsTaskArgument $PwshPath $MonitorPath ''
        WorkingDirectory           = $WorkingDirectory
        LogonType                  = if ($Subscription) { 'S4U' } else { 'Interactive' }
        RunLevel                   = 'Limited'
        AllowStartIfOnBatteries    = $true
        DontStopIfGoingOnBatteries = $true
        MultipleInstances          = 'IgnoreNew'
        ExecutionTimeLimitSec      = 600
        Priority                   = 7
        Triggers                   = $triggers
        RestartCount               = 0
        WakeToRun                  = $false
    }
}

function ConvertTo-CreditsCanonical($Value) {
    if ($null -eq $Value) { return $null }
    if ($Value -is [string] -or $Value -is [bool] -or $Value -is [ValueType]) { return $Value }
    if ($Value -is [System.Collections.IDictionary]) {
        $out = [ordered]@{}
        foreach ($k in @($Value.Keys | ForEach-Object { [string]$_ } | Sort-Object -CaseSensitive)) { $out[$k] = ConvertTo-CreditsCanonical $Value[$k] }
        return $out
    }
    if ($Value -is [System.Collections.IEnumerable]) {
        return , @(foreach ($item in $Value) { ConvertTo-CreditsCanonical $item })
    }
    $out = [ordered]@{}
    foreach ($name in @($Value.PSObject.Properties | Where-Object { $_.MemberType -in 'NoteProperty', 'Property' } | ForEach-Object { $_.Name } | Sort-Object -CaseSensitive)) {
        $out[$name] = ConvertTo-CreditsCanonical $Value.PSObject.Properties[$name].Value
    }
    return $out
}

function Get-CreditsTaskDefinitionHash {
    <# .SYNOPSIS The SHA-256 (hex) of a task definition as canonical JSON (keys sorted). #>
    param([Parameter(Mandatory = $true)]$Definition)
    $json = ConvertTo-Json -InputObject (ConvertTo-CreditsCanonical $Definition) -Depth 8 -Compress
    $bytes = [System.Text.Encoding]::UTF8.GetBytes($json)
    return [System.Convert]::ToHexString([System.Security.Cryptography.SHA256]::HashData($bytes)).ToLowerInvariant()
}

function ConvertFrom-CreditsScheduledTask($Task) {
    # The read-back of a real task, in the shape of New-CreditsTaskDefinition.
    $action = @($Task.Actions)[0]
    $settings = $Task.Settings
    # A run task has no trigger: Get-ScheduledTask gives Triggers = $null, and @($null) holds one
    # $null item that Set-StrictMode does not let us read (EA-88).
    $triggers = @(foreach ($t in @($Task.Triggers | Where-Object { $null -ne $_ })) {
            $kind = switch ($t.CimClass.CimClassName) {
                'MSFT_TaskLogonTrigger' { 'AtLogOn' }
                'MSFT_TaskTimeTrigger' { 'Once' }
                default { [string]$t.CimClass.CimClassName }
            }
            $interval = if ($null -ne $t.Repetition -and $t.Repetition.Interval) { [string]$t.Repetition.Interval } else { $null }
            [pscustomobject][ordered]@{ Kind = $kind; RepetitionInterval = $interval }
        })
    $limit = if ($settings.ExecutionTimeLimit) { [int][System.Xml.XmlConvert]::ToTimeSpan($settings.ExecutionTimeLimit).TotalSeconds } else { 0 }
    return [pscustomobject][ordered]@{
        TaskPath                   = [string]$Task.TaskPath
        TaskName                   = [string]$Task.TaskName
        Execute                    = [string]$action.Execute
        Argument                   = [string]$action.Arguments
        WorkingDirectory           = [string]$action.WorkingDirectory
        LogonType                  = [string]$Task.Principal.LogonType
        RunLevel                   = [string]$Task.Principal.RunLevel
        AllowStartIfOnBatteries    = -not [bool]$settings.DisallowStartIfOnBatteries
        DontStopIfGoingOnBatteries = -not [bool]$settings.StopIfGoingOnBatteries
        MultipleInstances          = [string]$settings.MultipleInstances
        ExecutionTimeLimitSec      = $limit
        Priority                   = [int]$settings.Priority
        Triggers                   = $triggers
        RestartCount               = [int]$settings.RestartCount
        WakeToRun                  = [bool]$settings.WakeToRun
    }
}

function Read-CreditsLauncherEnv {
    <#
    .SYNOPSIS
        The launcher environment file (framework-template-scope.md, Port plan 5): a Task Scheduler
        task starts the launcher with the logon environment, so a session-scoped name such as
        AGENT_MODEL_REGISTRY_HOME (.agent/INSTANTIATE.md section 1) reaches a scheduled run only
        through this file. Returns Env (an ordered name → value map) and PathPrepend (the folders
        to put first in PATH). A missing file returns both empty.
    .DESCRIPTION
        The file is {"env": {"NAME": "value"}, "path_prepend": ["<absolute folder>"]}; both keys
        are optional and no other key is allowed. A name is [A-Za-z_][A-Za-z0-9_]*, used once (the
        Windows environment ignores case). The file may not set PATH (use path_prepend), a name
        the launcher sets or removes itself (CREDITS_*, CLAUDECODE, CLAUDE_CODE_*,
        ELECTRON_RUN_AS_NODE, DISABLE_PROMPT_CACHING, DISABLE_AUTOUPDATER, BASH_*_TIMEOUT_MS), or
        ANTHROPIC_* (the API key comes only from the key file). A file that is not valid throws
        "launcher_env_invalid: <reason>".
    #>
    param([Parameter(Mandatory = $true)][string]$Path)
    $result = [pscustomobject]@{ Env = [ordered]@{}; PathPrepend = [string[]]@() }
    if (-not (Test-Path -LiteralPath $Path -PathType Leaf)) { return $result }
    $fail = { param([string]$Reason) throw "launcher_env_invalid: ${Reason} ($Path)" }
    try {
        $doc = [System.IO.File]::ReadAllText($Path, [System.Text.Encoding]::UTF8) | ConvertFrom-Json -AsHashtable -ErrorAction Stop
    } catch {
        & $fail "not JSON: $($_.Exception.Message)"
    }
    if ($doc -isnot [System.Collections.IDictionary]) { & $fail 'the top level is not an object' }
    foreach ($key in @($doc.Keys)) {
        if ([string]$key -cnotin @('env', 'path_prepend')) { & $fail "unknown key '$key'" }
    }
    $reserved = '^(?i)(PATH|CLAUDECODE|ELECTRON_RUN_AS_NODE|DISABLE_PROMPT_CACHING|DISABLE_AUTOUPDATER|BASH_DEFAULT_TIMEOUT_MS|BASH_MAX_TIMEOUT_MS)$|^(?i)(CREDITS_|CLAUDE_CODE_|ANTHROPIC_)'
    if ($doc.Contains('env')) {
        $envMap = $doc['env']
        if ($envMap -isnot [System.Collections.IDictionary]) { & $fail 'env is not an object' }
        $seen = [System.Collections.Generic.HashSet[string]]::new([System.StringComparer]::OrdinalIgnoreCase)
        foreach ($name in @($envMap.Keys)) {
            $name = [string]$name
            if ($name -cnotmatch '^[A-Za-z_][A-Za-z0-9_]*$') { & $fail "'$name' is not a variable name" }
            if (-not $seen.Add($name)) { & $fail "'$name' is set two times (names ignore case)" }
            if ($name -match $reserved) { & $fail "'$name' may not be set here" }
            $value = $envMap[$name]
            if ($value -isnot [string]) { & $fail "the value of '$name' is not a string" }
            if ($value.Contains([char]0)) { & $fail "the value of '$name' holds a NUL character" }
            $result.Env[$name] = $value
        }
    }
    if ($doc.Contains('path_prepend')) {
        $folders = $doc['path_prepend']
        if ($folders -is [string] -or $folders -isnot [System.Collections.IList]) { & $fail 'path_prepend is not a list' }
        $list = [System.Collections.Generic.List[string]]::new()
        foreach ($folder in $folders) {
            if ($folder -isnot [string]) { & $fail 'a path_prepend folder is not a string' }
            if ($folder.Contains(';') -or $folder.Contains([char]0)) { & $fail "the path_prepend folder '$folder' holds a list separator" }
            if (-not [System.IO.Path]::IsPathFullyQualified($folder)) { & $fail "the path_prepend folder '$folder' is not an absolute path" }
            $list.Add($folder)
        }
        $result.PathPrepend = $list.ToArray()
    }
    return $result
}

function New-CreditsSchedulerAdapter {
    <#
    .SYNOPSIS
        The real Task Scheduler adapter: a hashtable of Register($Definition),
        Get($TaskPath, $TaskName) and Start($TaskPath, $TaskName) script blocks. Tests inject a
        fake with the same keys (AC-D.6).
    .DESCRIPTION
        Register always registers the whole task again (-Force): Set-ScheduledTask with a new
        settings set resets every setting it does not pass (report section 4.2, traps). Get
        returns $null for a missing task, else the read-back in the shape of the definition.
    #>
    $register = {
        param($Definition)
        $action = New-ScheduledTaskAction -Execute $Definition.Execute -Argument $Definition.Argument -WorkingDirectory $Definition.WorkingDirectory
        $userId = [System.Security.Principal.WindowsIdentity]::GetCurrent().Name
        $principal = New-ScheduledTaskPrincipal -UserId $userId -LogonType $Definition.LogonType -RunLevel $Definition.RunLevel
        $settingsArgs = @{
            MultipleInstances  = $Definition.MultipleInstances
            ExecutionTimeLimit = [timespan]::FromSeconds([int]$Definition.ExecutionTimeLimitSec)
            Priority           = [int]$Definition.Priority
        }
        if ($Definition.AllowStartIfOnBatteries) { $settingsArgs['AllowStartIfOnBatteries'] = $true }
        if ($Definition.DontStopIfGoingOnBatteries) { $settingsArgs['DontStopIfGoingOnBatteries'] = $true }
        if ($Definition.WakeToRun) { $settingsArgs['WakeToRun'] = $true }
        $settings = New-ScheduledTaskSettingsSet @settingsArgs
        $triggers = @(foreach ($t in @($Definition.Triggers)) {
                switch ($t.Kind) {
                    'AtLogOn' { New-ScheduledTaskTrigger -AtLogOn -User $userId }
                    'Once' {
                        $interval = [System.Xml.XmlConvert]::ToTimeSpan([string]$t.RepetitionInterval)
                        New-ScheduledTaskTrigger -Once -At (Get-Date) -RepetitionInterval $interval
                    }
                    default { throw "unknown trigger kind: $($t.Kind)" }
                }
            })
        $taskArgs = @{
            TaskPath = $Definition.TaskPath; TaskName = $Definition.TaskName; Action = $action
            Principal = $principal; Settings = $settings; Force = $true; ErrorAction = 'Stop'
        }
        if ($triggers.Count -gt 0) { $taskArgs['Trigger'] = $triggers }
        $null = Register-ScheduledTask @taskArgs
    }
    $get = {
        param($TaskPath, $TaskName)
        $task = Get-ScheduledTask -TaskPath $TaskPath -TaskName $TaskName -ErrorAction SilentlyContinue
        if ($null -eq $task) { return $null }
        return ConvertFrom-CreditsScheduledTask $task
    }
    $start = {
        param($TaskPath, $TaskName)
        Start-ScheduledTask -TaskPath $TaskPath -TaskName $TaskName -ErrorAction Stop
    }
    return @{ Register = $register; Get = $get; Start = $start }
}

if (-not ('ClaudeCredits.PowerNative' -as [type])) {
    Add-Type -Language CSharp -TypeDefinition @'
using System;
using System.ComponentModel;
using System.Runtime.InteropServices;

namespace ClaudeCredits
{
    /// <summary>Keep-awake: a PowerRequestSystemRequired power request (report section 4.3, step 5).</summary>
    public static class PowerNative
    {
        const uint POWER_REQUEST_CONTEXT_VERSION = 0;
        const uint POWER_REQUEST_CONTEXT_SIMPLE_STRING = 0x1;
        const int PowerRequestSystemRequired = 1;
        static readonly IntPtr INVALID_HANDLE_VALUE = new IntPtr(-1);

        [StructLayout(LayoutKind.Sequential, CharSet = CharSet.Unicode)]
        struct REASON_CONTEXT
        {
            public uint Version;
            public uint Flags;
            [MarshalAs(UnmanagedType.LPWStr)] public string SimpleReasonString;
        }

        [DllImport("kernel32.dll", SetLastError = true)]
        static extern IntPtr PowerCreateRequest(ref REASON_CONTEXT context);
        [DllImport("kernel32.dll", SetLastError = true)]
        static extern bool PowerSetRequest(IntPtr request, int requestType);
        [DllImport("kernel32.dll", SetLastError = true)]
        static extern bool PowerClearRequest(IntPtr request, int requestType);
        [DllImport("kernel32.dll", SetLastError = true)]
        static extern bool CloseHandle(IntPtr handle);

        /// <summary>Create and set the request. Throws on an error; the caller holds the handle.</summary>
        public static IntPtr Acquire(string reason)
        {
            var context = new REASON_CONTEXT { Version = POWER_REQUEST_CONTEXT_VERSION, Flags = POWER_REQUEST_CONTEXT_SIMPLE_STRING, SimpleReasonString = reason };
            IntPtr handle = PowerCreateRequest(ref context);
            if (handle == IntPtr.Zero || handle == INVALID_HANDLE_VALUE) throw new Win32Exception(Marshal.GetLastWin32Error(), "PowerCreateRequest failed");
            if (!PowerSetRequest(handle, PowerRequestSystemRequired))
            {
                int error = Marshal.GetLastWin32Error();
                CloseHandle(handle);
                throw new Win32Exception(error, "PowerSetRequest failed");
            }
            return handle;
        }

        /// <summary>Clear the request and close its handle. Throws when the clear fails.</summary>
        public static void Release(IntPtr handle)
        {
            if (handle == IntPtr.Zero) return;
            bool cleared = PowerClearRequest(handle, PowerRequestSystemRequired);
            int error = Marshal.GetLastWin32Error();
            CloseHandle(handle);
            if (!cleared) throw new Win32Exception(error, "PowerClearRequest failed");
        }
    }
}
'@
}

function Enter-CreditsKeepAwake {
    <#
    .SYNOPSIS
        Ask Windows to stay awake while a segment runs. Returns a handle object for
        Exit-CreditsKeepAwake. It does not stop an explicit sleep or an update reboot.
    #>
    param([Parameter(Mandatory = $true)][string]$Reason)
    return [pscustomobject]@{ Handle = [ClaudeCredits.PowerNative]::Acquire($Reason); Released = $false }
}

function Exit-CreditsKeepAwake {
    <# .SYNOPSIS Release the keep-awake request. A second call does nothing. #>
    param($KeepAwake)
    if ($null -eq $KeepAwake -or $KeepAwake.Released) { return }
    $handle = $KeepAwake.Handle
    $KeepAwake.Handle = [IntPtr]::Zero
    $KeepAwake.Released = $true
    [ClaudeCredits.PowerNative]::Release($handle)
}

function Resolve-CreditsPhysicalPath {
    <#
    .SYNOPSIS
        The physical path of an existing file or directory, or $null.
    .DESCRIPTION
        Each name is looked up on disk, so the result has the on-disk case and no trailing
        separator, and a trailing dot or space drops as Windows drops it. Each junction or
        symbolic link on the way is followed to its target. $null when a name does not exist,
        the path is not valid, or links nest more than 32 deep.
    #>
    param([Parameter(Mandatory = $true)][AllowEmptyString()][string]$Path, [int]$Depth = 0)
    if ($Depth -gt 32 -or [string]::IsNullOrWhiteSpace($Path)) { return $null }
    try { $full = [System.IO.Path]::GetFullPath($Path) } catch { return $null }
    $root = [System.IO.Path]::GetPathRoot($full)
    if (-not $root) { return $null }
    $current = $root.ToUpperInvariant().Replace('/', '\')
    foreach ($raw in @($full.Substring($root.Length) -split '[\\/]+' | Where-Object { $_ })) {
        $name = $raw.TrimEnd('.', ' ')
        if (-not $name -or $name.IndexOfAny([char[]]'*?') -ge 0) { return $null }
        $entry = $null
        try { $entry = @([System.IO.DirectoryInfo]::new($current).EnumerateFileSystemInfos($name)) | Select-Object -First 1 } catch { return $null }
        if ($null -eq $entry) { return $null }
        $target = if ($entry.Attributes -band [System.IO.FileAttributes]::ReparsePoint) { [string]$entry.LinkTarget } else { '' }
        if ($target) {
            # A junction or a symbolic link: go on from its target. A relative target is
            # relative to the folder that holds the link.
            $target = $target -replace '^\\\?\?\\', '' -replace '^\\\\\?\\', ''
            if (-not [System.IO.Path]::IsPathRooted($target)) { $target = Join-Path $current $target }
            $current = Resolve-CreditsPhysicalPath -Path $target -Depth ($Depth + 1)
            if ($null -eq $current) { return $null }
        } else {
            $current = $entry.FullName
        }
    }
    return $current
}

function Test-CreditsSameDirectory {
    <#
    .SYNOPSIS
        True when both paths are existing directories with one physical path (case, junctions,
        symbolic links, trailing separators, dots and spaces resolved).
    #>
    param([AllowEmptyString()][string]$Left, [AllowEmptyString()][string]$Right)
    $a = Resolve-CreditsPhysicalPath -Path $Left
    $b = Resolve-CreditsPhysicalPath -Path $Right
    if ($null -eq $a -or $null -eq $b) { return $false }
    if (-not (Test-Path -LiteralPath $a -PathType Container)) { return $false }
    return [string]::Equals($a, $b, [System.StringComparison]::OrdinalIgnoreCase)
}

# PE21-D15 (MEU-895 Constant Classification): the launch.env channel of a manifest. A name is
# allowed when it is AGENT_MODEL_REGISTRY_HOME or {{PROJECT_NAME_UPPER}}_[A-Z0-9_]+, and not a refused name.
$script:EnvMaxNames = 32
$script:EnvMaxValue = 1024
$script:EnvNameAllow = '^(AGENT_MODEL_REGISTRY_HOME|{{PROJECT_NAME_UPPER}}_[A-Z0-9_]+)$'
$script:EnvNameRefused = @(
    '(?i)^({{PROJECT_NAME_UPPER}}_DISPATCH_|{{PROJECT_NAME_UPPER}}_CREDITS_|CREDITS_|ANTHROPIC_|CLAUDE|DISABLE_PROMPT_CACHING)',
    '(?i)^PATH$',
    '(?i)KEY|TOKEN|SECRET|PASSWORD'
)

function Get-CreditsLaunchEnvRefusal {
    <#
    .SYNOPSIS
        The refusal of a manifest launch.env as Reason and Message, or $null when the map is
        absent or allowed (PE21-D15).
    .DESCRIPTION
        launch.env is an object of string to string with at most 32 names. Each name matches
        $script:EnvNameAllow (case-sensitive) and no pattern of $script:EnvNameRefused. Each value
        is a string of at most 1024 characters with no NUL, CR or LF. A name that fails is
        env_name_refused, and a value that fails is env_value_refused. Register-CreditsRun.ps1 and
        Start-CreditsRun.ps1 both call this check. The message names the name and never the value.
    #>
    param($LaunchEnv)
    if ($null -eq $LaunchEnv) { return $null }
    $pairs = [System.Collections.Generic.List[object[]]]::new()
    if ($LaunchEnv -is [System.Collections.IDictionary]) {
        foreach ($key in $LaunchEnv.Keys) { $pairs.Add(@([string]$key, $LaunchEnv[$key])) }
    } elseif ($LaunchEnv -is [System.Management.Automation.PSCustomObject]) {
        foreach ($prop in $LaunchEnv.PSObject.Properties) { $pairs.Add(@([string]$prop.Name, $prop.Value)) }
    } else {
        return [pscustomobject]@{ Reason = 'env_name_refused'; Message = 'launch.env must be an object of string to string' }
    }
    if ($pairs.Count -gt $script:EnvMaxNames) {
        return [pscustomobject]@{ Reason = 'env_name_refused'; Message = "launch.env has $($pairs.Count) names; at most $($script:EnvMaxNames)" }
    }
    foreach ($pair in $pairs) {
        $name = [string]$pair[0]
        $allowed = $name -cmatch $script:EnvNameAllow
        foreach ($pattern in $script:EnvNameRefused) {
            if ($name -match $pattern) { $allowed = $false }
        }
        if (-not $allowed) { return [pscustomobject]@{ Reason = 'env_name_refused'; Message = "launch.env name refused: $name" } }
        $value = $pair[1]
        if ($value -isnot [string] -or $value.Length -gt $script:EnvMaxValue -or $value -match '[\x00\r\n]') {
            return [pscustomobject]@{ Reason = 'env_value_refused'; Message = "launch.env value refused for $name (a string of at most $($script:EnvMaxValue) characters, no NUL, CR or LF)" }
        }
    }
    return $null
}

function Get-CreditsTranscriptPath {
    <#
    .SYNOPSIS
        The CLI transcript of a session (credits_state.py transcript_path, report section 4.6.3
        step 2): <CLAUDE_CONFIG_DIR, else ~/.claude>/projects/<project root with each character
        other than A-Z, a-z and 0-9 as '-'>/<session>.jsonl. $null when either input is empty.
    #>
    param([AllowEmptyString()][string]$ProjectRoot, [AllowEmptyString()][string]$SessionId)
    if (-not $ProjectRoot -or -not $SessionId) { return $null }
    $base = if ($env:CLAUDE_CONFIG_DIR) { $env:CLAUDE_CONFIG_DIR } else {
        $homeDir = if ($env:USERPROFILE) { $env:USERPROFILE } else { $env:HOME }
        Join-Path $homeDir '.claude'
    }
    return Join-Path (Join-Path (Join-Path $base 'projects') ($ProjectRoot -replace '[^A-Za-z0-9]', '-')) "$SessionId.jsonl"
}

function Get-CreditsModelRegistryPath {
    <#
    .SYNOPSIS
        The model registry that prices a cost estimate, in the locate order of
        .agent/INSTANTIATE.md section 1 (LOCATE_ORDER): AGENT_MODEL_REGISTRY, then
        $AGENT_MODEL_REGISTRY_HOME/model-registry.json, then ~/.agent/model-registry.json. $null
        when none exists. An AGENT_MODEL_REGISTRY or AGENT_MODEL_REGISTRY_HOME that is set but
        names no file gives $null: no fall back to another registry (fail-closed).
    #>
    if ($env:AGENT_MODEL_REGISTRY) {
        if (Test-Path -LiteralPath $env:AGENT_MODEL_REGISTRY -PathType Leaf) { return $env:AGENT_MODEL_REGISTRY }
        return $null
    }
    if ($env:AGENT_MODEL_REGISTRY_HOME) {
        $candidate = Join-Path $env:AGENT_MODEL_REGISTRY_HOME 'model-registry.json'
        if (Test-Path -LiteralPath $candidate -PathType Leaf) { return $candidate }
        return $null
    }
    $homeDir = if ($env:USERPROFILE) { $env:USERPROFILE } else { $env:HOME }
    if ($homeDir) {
        $candidate = Join-Path $homeDir '.agent/model-registry.json'
        if (Test-Path -LiteralPath $candidate -PathType Leaf) { return $candidate }
    }
    return $null
}

function Update-CreditsCostEstimate {
    <#
    .SYNOPSIS
        Run cost_reconcile for a finalized segment with no trusted total (PE21-D11). Returns the
        store payload: cost_estimate_usd when the transcript was priced, else cost_unknown.
        Throws when the store refuses or fails.
    .DESCRIPTION
        The estimate is information only: the exposure stays open at its full reservation and the
        cap check does not read it (report section 4.1). A missing transcript files the notice
        cost_unknown once. With no -Registry and no registry on the locate path the call throws
        registry_not_found, and the store is not called.
    #>
    param(
        [Parameter(Mandatory = $true)][string]$StateDb,
        [Parameter(Mandatory = $true)][string]$SegmentId,
        [Parameter(Mandatory = $true)][string]$Transcript,
        [string]$Registry,
        [Nullable[datetime]]$NowUtc
    )
    if (-not $Registry) { $Registry = Get-CreditsModelRegistryPath }
    if (-not $Registry) { throw "cost_reconcile failed for ${SegmentId}: registry_not_found: no model registry on the locate path" }
    $stateArgs = @{ StateDb = $StateDb; Verb = 'cost_reconcile'; Arguments = @('--segment-id', $SegmentId, '--transcript', $Transcript, '--registry', $Registry) }
    if ($null -ne $NowUtc) { $stateArgs.NowUtc = $NowUtc }
    $res = Invoke-CreditsState @stateArgs
    if ($res.Code -ne 0) { throw "cost_reconcile failed for ${SegmentId}: $(Format-CreditsStateError $res)" }
    return $res.Payload
}

# --- the subscription login of a preflight or probe call

# The token file is read into memory only: no function here writes, prints or logs the value. The
# launch hook of Invoke-ClaudeCredits.ps1 reads the token of a segment with the same rule.
function Get-CreditsTokenFile {
    <# .SYNOPSIS The subscription token file: CLAUDE_CREDITS_TOKEN_FILE, else the launcher's default. #>
    if ($env:CLAUDE_CREDITS_TOKEN_FILE) { return $env:CLAUDE_CREDITS_TOKEN_FILE }
    return '{{PROJECT_ROOT}}/credentials/claude-oauth-token'
}

function Set-CreditsSubscriptionEnvFromFile {
    <#
    .SYNOPSIS
        Put one child environment on the subscription: the OAuth token, no API name, and no
        Anthropic name in the subprocesses of the CLI. Throws token_missing when the file holds no token.
    #>
    param(
        [Parameter(Mandatory = $true)][System.Collections.Generic.IDictionary[string, string]]$Environment,
        [Parameter(Mandatory = $true)][string]$Path
    )
    try {
        $token = [System.IO.File]::ReadAllText([System.IO.Path]::GetFullPath($Path)).Trim()
    } catch {
        throw "token_missing: the token file '$Path' is not readable ($($_.Exception.GetBaseException().GetType().Name))"
    }
    if (-not $token) { throw "token_missing: the token file is blank: $Path" }
    $Environment['CLAUDE_CODE_OAUTH_TOKEN'] = $token
    $Environment['CLAUDE_CODE_SUBPROCESS_ENV_SCRUB'] = '1'
    foreach ($name in @('ANTHROPIC_API_KEY', 'ANTHROPIC_AUTH_TOKEN')) { $null = $Environment.Remove($name) }
}

function Resolve-CreditsClaudeProgram([string]$ClaudeExe, [System.Collections.IDictionary]$Environment) {
    <# .SYNOPSIS The program that starts $ClaudeExe: the .cmd next to a .ps1, and the PATH entry of a bare name. #>
    $program = $ClaudeExe
    if ([System.IO.Path]::GetExtension($program) -eq '.ps1') { $program = [System.IO.Path]::ChangeExtension($program, '.cmd') }
    if ([System.IO.Path]::IsPathRooted($program)) { return $program }
    $folders = @(([string]$Environment['PATH']).Split(';') | Where-Object { $_ })
    foreach ($folder in $folders) {
        foreach ($extension in @('', '.exe', '.cmd')) {
            $candidate = Join-Path $folder "$program$extension"
            if ([System.IO.Path]::GetExtension($candidate) -in @('.exe', '.cmd') -and (Test-Path -LiteralPath $candidate -PathType Leaf)) { return $candidate }
        }
    }
    return $program
}

# --- the subscription quota

function Invoke-CreditsQuota {
    <#
    .SYNOPSIS
        Run one orch_quota.py command. Returns Code, Payload, Out and Err, like Invoke-CreditsState.
    #>
    param(
        [Parameter(Mandatory = $true)][string]$StateDb,
        [Parameter(Mandatory = $true)][string[]]$Arguments,
        [ValidateRange(1, 3600)][int]$TimeoutSec = 180,
        # The store clock of a test store; the tool refuses it for the production store.
        [Nullable[datetime]]$NowUtc
    )
    $clock = if ($null -ne $NowUtc) { @('--now-utc', (Format-CreditsUtc ([datetime]$NowUtc))) } else { @() }
    $toolArguments = @($script:QuotaTool, '--db', $StateDb) + $clock + @($Arguments)
    return Invoke-CreditsPythonTool $toolArguments "orch_quota.py $($Arguments[0])" $TimeoutSec $false
}

# One CLI call of the probe, with its standard output in $StreamFile. Returns Reason ($null when the
# CLI ended) and WaitedS.
function Invoke-CreditsProbeCall([string]$Program, [string]$Folder, [string]$StreamFile, [int]$TimeoutMs) {
    $info = [System.Diagnostics.ProcessStartInfo]::new()
    $info.FileName = $Program
    foreach ($word in @('-p', 'Reply with the word OK.', '--output-format', 'stream-json', '--verbose', '--max-turns', '1', '--permission-mode', 'dontAsk')) {
        $info.ArgumentList.Add($word)
    }
    $info.WorkingDirectory = $Folder
    $info.UseShellExecute = $false
    $info.CreateNoWindow = $true
    $info.RedirectStandardInput = $true
    $info.RedirectStandardOutput = $true
    $info.RedirectStandardError = $true
    foreach ($name in @($info.Environment.Keys)) {
        if ($name -in @('CLAUDECODE', 'CLAUDE_CODE_ENTRYPOINT') -or $name -like 'CREDITS_*' -or $name -like 'CLAUDE_CREDITS_*') { $null = $info.Environment.Remove($name) }
    }
    try {
        Set-CreditsSubscriptionEnvFromFile -Environment $info.Environment -Path (Get-CreditsTokenFile)
    } catch {
        return [pscustomobject]@{ Reason = [string]$_.Exception.Message; WaitedS = $null }
    }
    $clock = [System.Diagnostics.Stopwatch]::StartNew()
    $file = [System.IO.File]::Open($StreamFile, 'CreateNew', 'Write', 'Read')
    try {
        try { $process = [System.Diagnostics.Process]::Start($info) }
        catch { return [pscustomobject]@{ Reason = "start_failed $($_.Exception.GetBaseException().GetType().Name)"; WaitedS = $null } }
        try {
            $process.StandardInput.Close()
            $copy = $process.StandardOutput.BaseStream.CopyToAsync($file)
            $errors = $process.StandardError.ReadToEndAsync()
            $ended = $process.WaitForExit($TimeoutMs)
            # A grandchild can hold the pipes open after the CLI ends; the same limit covers the read.
            if ($ended) { $ended = [System.Threading.Tasks.Task]::WaitAll(@($copy, $errors), [math]::Max(1, $TimeoutMs - [int]$clock.ElapsedMilliseconds)) }
            $waited = [math]::Round($clock.Elapsed.TotalSeconds, 3)
            if (-not $ended) {
                try { $process.Kill($true); $null = $process.WaitForExit(10000) }
                catch { [Console]::Error.WriteLine("quota probe kill failed: $($_.Exception.Message)") }
                # The copy must end before the file closes.
                try { $null = $copy.Wait(10000) } catch { [Console]::Error.WriteLine("quota probe read failed: $($_.Exception.Message)") }
                return [pscustomobject]@{ Reason = 'timeout'; WaitedS = $waited }
            }
            return [pscustomobject]@{ Reason = $null; WaitedS = $waited }
        } finally {
            $process.Dispose()
        }
    } finally {
        $file.Dispose()
    }
}

# The reason that a probe stream is not good, or $null.
function Get-CreditsProbeRefusal([string]$StreamFile) {
    $read = Invoke-CreditsPythonTool @($script:StreamSignalsTool, 'signals', '--stream', $StreamFile) 'credits_stream.py signals' 60 $false
    if ($read.Code -ne 0 -or $null -eq $read.Payload) { return 'stream_unreadable' }
    if ($read.Payload.rejected) { return 'rejected' }
    if ($null -eq $read.Payload.result) { return 'no_result' }
    if ($read.Payload.result.is_error -isnot [bool] -or $read.Payload.result.is_error) { return 'is_error' }
    return $null
}

function Invoke-CreditsQuotaProbe {
    <#
    .SYNOPSIS
        Ask the subscription for one word and record probe_ok or probe_fail. Returns Outcome
        (probe_ok, probe_fail or probe_refused), Reason, WaitedS, LimitS and StreamFile.

    .DESCRIPTION
        It reads the quota again first: an open breaker, or a limit that has ended or has a reset
        time, refuses the probe without a start. The CLI runs in a new empty folder below the store
        folder, so it loads no project. It never throws for a CLI, token or stream failure; that is
        a probe_fail, and the limit stays. It throws when the store does not answer.
    #>
    param(
        [Parameter(Mandatory = $true)][string]$StateDb,
        # 0: CREDITS_TEST_PROBE_TIMEOUT_MS, else the limit of the store.
        [ValidateRange(0, 3600000)][int]$TimeoutMs = 0,
        [Nullable[datetime]]$NowUtc
    )
    $view = Invoke-CreditsState -StateDb $StateDb -Verb quota_view -NowUtc $NowUtc
    if ($view.Code -ne 0 -or $null -eq $view.Payload) { throw "credits_state.py quota_view failed: $(Format-CreditsStateError $view)" }
    $state = $view.Payload.state
    $refusal = if ($state.breaker.open) { 'breaker_open' }
    elseif (-not $state.limited) { 'not_limited' }
    elseif ($null -ne $state.resets_at_utc) { 'reset_known' }
    else { $null }
    if ($null -ne $refusal) {
        return [pscustomobject]@{ Outcome = 'probe_refused'; Reason = "probe_refused $refusal"; WaitedS = $null; LimitS = $null; StreamFile = $null }
    }
    if ($TimeoutMs -eq 0) {
        $TimeoutMs = 1000 * [int]$view.Payload.probe_timeout_s
        if ($env:CREDITS_TEST_PROBE_TIMEOUT_MS -match '^[1-9][0-9]{0,5}\z') { $TimeoutMs = [int]$env:CREDITS_TEST_PROBE_TIMEOUT_MS }
    }
    $call = [pscustomobject]@{ Reason = $null; WaitedS = $null }
    $streamFile = $null
    $claudeExe = [string]$view.Payload.probe_claude_exe
    if (-not $claudeExe) {
        $call.Reason = 'cli_unknown'
    } else {
        $name = [guid]::NewGuid().ToString('n')
        $parent = Join-Path (Split-Path -Parent ([System.IO.Path]::GetFullPath($StateDb))) 'quota-probe'
        $folder = Join-Path $parent $name
        $null = [System.IO.Directory]::CreateDirectory($folder)
        $streamFile = Join-Path $parent "$name.jsonl"
        $program = Resolve-CreditsClaudeProgram $claudeExe @{ PATH = $env:PATH }
        try {
            $call = Invoke-CreditsProbeCall $program $folder $streamFile $TimeoutMs
            if ($null -eq $call.Reason) { $call.Reason = Get-CreditsProbeRefusal $streamFile }
        } catch {
            $call = [pscustomobject]@{ Reason = "probe_error $($_.Exception.GetBaseException().GetType().Name)"; WaitedS = $null }
        }
    }
    $outcome = if ($null -eq $call.Reason) { 'probe_ok' } else { 'probe_fail' }
    $words = @('--kind', $outcome)
    if ($view.Payload.probe_run_id) { $words += @('--run-id', [string]$view.Payload.probe_run_id) }
    if ($null -ne $call.Reason) { $words += "--detail=$($call.Reason)" }
    $added = Invoke-CreditsState -StateDb $StateDb -Verb quota_event -Arguments $words -NowUtc $NowUtc
    if ($added.Code -ne 0) { throw "credits_state.py quota_event failed: $(Format-CreditsStateError $added)" }
    return [pscustomobject]@{ Outcome = $outcome; Reason = $call.Reason; WaitedS = $call.WaitedS; LimitS = $TimeoutMs / 1000; StreamFile = $streamFile }
}

# --- the stream route of each launch

function Set-CreditsStreamRoute {
    <#
    .SYNOPSIS
        Change the dispatcher's command line so that the CLI prints stream-json into the stream
        file; then the splitter (tools/credits_stream.py) writes the dispatcher's output file.

    .DESCRIPTION
        The command line must have the dispatcher's form: one `--output-format` `json` pair, one
        standard input, one standard output and one standard error redirect. Any other form
        throws stream_inject_failed and changes nothing. With -StdinCheckedLater (the operator
        policy hook checks the standard input marker itself) a wrong marker count is left to it.
        There is no pipe: cmd.exe would run a .cmd CLI in a second cmd.exe, and the dispatcher
        would then record that shell as the CLI process.
    #>
    param(
        [Parameter(Mandatory = $true)][System.Diagnostics.ProcessStartInfo]$StartInfo,
        [Parameter(Mandatory = $true)][string]$StreamFile,
        [Parameter(Mandatory = $true)][string]$StreamTool,
        [Parameter(Mandatory = $true)][string]$Python,
        [string]$Tools,
        [switch]$StdinCheckedLater
    )
    $words = ' --verbose'
    if ($Tools) {
        foreach ($name in $Tools.Split(',')) {
            if ($name -cnotmatch '^[A-Za-z][A-Za-z0-9_]*\z') { throw "tools_inject_failed: '$name' is not a tool name" }
        }
        $words += " --tools $Tools --strict-mcp-config"
    }
    if (-not (Test-Path -LiteralPath $StreamTool -PathType Leaf)) { throw "stream_inject_failed: no stream tool at '$StreamTool'" }
    $line = $StartInfo.Arguments
    $inMark = ' < "%{{PROJECT_NAME_UPPER}}_DISPATCH_STDIN%"'
    $outMark = ' > "%{{PROJECT_NAME_UPPER}}_DISPATCH_STDOUT%"'
    $errMark = ' 2> "%{{PROJECT_NAME_UPPER}}_DISPATCH_STDERR%"'
    $counts = [ordered]@{ stdin = $inMark; stdout = $outMark; stderr = $errMark }
    foreach ($name in $counts.Keys) {
        $count = [regex]::Matches($line, [regex]::Escape($counts[$name])).Count
        if ($count -ne 1 -and -not ($name -eq 'stdin' -and $StdinCheckedLater)) { throw "stream_inject_failed: $count $name redirects" }
    }
    $formats = [System.Collections.Generic.List[int]]::new()
    $numbers = @([regex]::Matches($line, '%{{PROJECT_NAME_UPPER}}_DISPATCH_ARG([0-9]+)%') | ForEach-Object { [int]$_.Groups[1].Value } | Select-Object -Unique)
    foreach ($number in $numbers) {
        if ($StartInfo.Environment["{{PROJECT_NAME_UPPER}}_DISPATCH_ARG$number"] -ceq '--output-format') { $formats.Add($number) }
    }
    if ($formats.Count -ne 1) { throw "stream_inject_failed: $($formats.Count) --output-format words" }
    $valueName = "{{PROJECT_NAME_UPPER}}_DISPATCH_ARG$($formats[0] + 1)"
    if ($line -notmatch "%$valueName%" -or $StartInfo.Environment[$valueName] -cne 'json') { throw 'stream_inject_failed: --output-format is not json' }
    $StartInfo.Environment[$valueName] = 'stream-json'
    $null = $StartInfo.Environment.Remove('{{PROJECT_NAME_UPPER}}_CREDITS_CLI_EXIT')
    $StartInfo.Environment['{{PROJECT_NAME_UPPER}}_CREDITS_PY'] = $Python
    $StartInfo.Environment['{{PROJECT_NAME_UPPER}}_CREDITS_STREAM_TOOL'] = $StreamTool
    $StartInfo.Environment['{{PROJECT_NAME_UPPER}}_CREDITS_STREAM_FILE'] = $StreamFile
    # A failed CLI stays a failed dispatch: `call` expands %ERRORLEVEL% after the CLI ended, and the
    # splitter returns that code. The split runs in both cases, so a failed run keeps its result.
    $split = ' || call set {{PROJECT_NAME_UPPER}}_CREDITS_CLI_EXIT=%^ERRORLEVEL%& "%{{PROJECT_NAME_UPPER}}_CREDITS_PY%" -I "%{{PROJECT_NAME_UPPER}}_CREDITS_STREAM_TOOL%" split --from-stream --out "%{{PROJECT_NAME_UPPER}}_DISPATCH_STDOUT%" --stream "%{{PROJECT_NAME_UPPER}}_CREDITS_STREAM_FILE%"'
    $StartInfo.Arguments = $line.Replace($outMark, ' > "%{{PROJECT_NAME_UPPER}}_CREDITS_STREAM_FILE%"').Replace($errMark, $errMark + $split).Replace($inMark, $words + $inMark)
}

Export-ModuleMember -Function @(
    'Get-CreditsLaunchEnvRefusal', 'Get-CreditsTranscriptPath', 'Get-CreditsModelRegistryPath', 'Update-CreditsCostEstimate',
    'Get-CreditsJobName', 'New-CreditsJob', 'Get-CreditsJobActiveCount', 'Start-CreditsJobProcess', 'Resume-CreditsJobProcess',
    'Stop-CreditsJob', 'Close-CreditsJob', 'Get-CreditsBootId', 'Format-CreditsUtc', 'Get-CreditsJobProof',
    'Stop-CreditsJobByName', 'Get-CreditsProcessState',
    'Get-CreditsPython', 'Invoke-CreditsState', 'Test-CreditsChainSource', 'Invoke-CreditsAuthority', 'Format-CreditsStateError', 'Complete-CreditsSegment', 'Start-CreditsManualChild',
    'Get-CreditsConstants', 'New-CreditsTaskDefinition', 'New-CreditsMonitorTaskDefinition', 'Get-CreditsTaskDefinitionHash',
    'New-CreditsSchedulerAdapter', 'Enter-CreditsKeepAwake', 'Exit-CreditsKeepAwake', 'Read-CreditsLauncherEnv',
    'Resolve-CreditsPhysicalPath', 'Test-CreditsSameDirectory',
    'Get-CreditsTokenFile', 'Set-CreditsSubscriptionEnvFromFile', 'Set-CreditsStreamRoute', 'Resolve-CreditsClaudeProgram',
    'Invoke-CreditsQuota', 'Invoke-CreditsQuotaProbe'
)
