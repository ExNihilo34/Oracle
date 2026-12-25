using System.Diagnostics;
using System.IO;

internal static class SessionEndurance
{
    // Use one WPF dispatcher throughout. Each round opens isolated windows
    // offscreen and closes them with the same data and outstanding work tests.
    internal static void Run(int minutes)
    {
        var clock = Stopwatch.StartNew();
        var next = TimeSpan.FromSeconds(20);
        var log = Console.Out;
        int cycles = 0, samples = 0, elevated = 0;
        long baseline = 0, privateBaseline = 0;
        const long mib = 1L << 20;
        Console.WriteLine($"Starting {minutes} min of search, tool decisions and reply delivery.");
        do
        {
            try
            {
                Console.SetOut(TextWriter.Null);
                SearchWorkflow.Run(null);
                ApprovalWorkflow.Run(null);
                ExchangeChecks.Run();
                cycles++;
            }
            finally { Console.SetOut(log); }
            if (clock.Elapsed < next && clock.Elapsed < TimeSpan.FromMinutes(minutes)) continue;
            long used = GC.GetTotalMemory(true);
            using var process = Process.GetCurrentProcess();
            long owned = process.PrivateMemorySize64;
            if (samples++ == 0) { baseline = used; privateBaseline = owned; }
            if (owned <= 0) throw new Exception("Memory sample unavailable");
            elevated = used > baseline + 64 * mib || owned > privateBaseline + 256 * mib ? elevated + 1 : 0;
            Console.WriteLine($"{cycles} sessions, {clock.Elapsed:g}, managed {used / mib} MiB, private {owned / mib} MiB.");
            if (elevated >= 3) throw new Exception("Sustained memory growth across three readings.");
            next = clock.Elapsed + TimeSpan.FromMinutes(2);
        }
        while (clock.Elapsed < TimeSpan.FromMinutes(minutes));
        if (minutes >= 10 && (samples < 4 || elevated > 0)) throw new Exception("Insufficient stable measurements.");
        Console.WriteLine($"Passed {cycles} complete sessions and {samples} memory samples.");
    }
}
