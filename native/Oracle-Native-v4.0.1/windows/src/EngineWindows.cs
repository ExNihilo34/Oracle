using Microsoft.Win32.SafeHandles;
using System.Runtime.InteropServices;

namespace OracleWindows;

// The app keeps the only handle to this private job. Windows closes it on an
// unexpected exit. No external model service or pre-existing process joins it.
internal static class EngineWindows
{
    [StructLayout(LayoutKind.Sequential)]
    struct JobLimits
    {
        public long ProcessTime, JobTime;
        public uint Flags;
        public nuint MinimumWorkingSet, MaximumWorkingSet;
        public uint ActiveProcesses;
        public nuint Affinity;
        public uint Priority, Scheduling;
    }
    [StructLayout(LayoutKind.Sequential)]
    struct ExtendedLimits
    {
        public JobLimits Basic;
        public ulong Reads, Writes, Other, ReadBytes, WrittenBytes, OtherBytes;
        public nuint ProcessMemory, JobMemory, PeakProcessMemory, PeakJobMemory;
    }
    [StructLayout(LayoutKind.Sequential)]
    struct MemoryStatus
    {
        public uint Length, Load;
        public ulong Total, Available, PageTotal, PageAvailable, VirtualTotal, VirtualAvailable, Extended;
    }
    [DllImport("kernel32.dll", ExactSpelling = true)]
    static extern SafeFileHandle CreateJobObjectW(nint attributes, nint name);
    [DllImport("kernel32.dll", ExactSpelling = true)]
    static extern bool SetInformationJobObject(SafeFileHandle job, int kind, ref ExtendedLimits limits, int size);
    [DllImport("kernel32.dll", ExactSpelling = true)]
    internal static extern bool AssignProcessToJobObject(SafeFileHandle job, SafeProcessHandle process);
    [DllImport("kernel32.dll", ExactSpelling = true)]
    static extern bool GlobalMemoryStatusEx(ref MemoryStatus status);

    internal static SafeFileHandle? CreateGuard()
    {
        if (!OperatingSystem.IsWindows()) return null;
        const int JobObjectExtendedLimitInformation = 9;
        const uint KillOnJobClose = 0x2000;
        var limits = new ExtendedLimits { Basic = new JobLimits { Flags = KillOnJobClose } };
        var job = CreateJobObjectW(0, 0);
        if (!job.IsInvalid && SetInformationJobObject(job, JobObjectExtendedLimitInformation,
            ref limits, Marshal.SizeOf<ExtendedLimits>())) return job;
        job.Dispose();
        return null;
    }
    internal static long? AvailableRam()
    {
        var status = new MemoryStatus { Length = (uint)Marshal.SizeOf<MemoryStatus>() };
        return OperatingSystem.IsWindows() && GlobalMemoryStatusEx(ref status) ? (long)status.Available : null;
    }
}
