namespace OracleWindows;

internal readonly record struct LaunchOptions(int Port, bool Workspace)
{
    internal static bool TryParse(string[] args, out LaunchOptions result)
    {
        result = default;
        bool? workspace = null;
        int? port = null;
        for (int i = 0; i < args.Length; i++)
        {
            switch (args[i])
            {
                case "--port" when port == null && ++i < args.Length:
                    if (!int.TryParse(args[i], out var n) || n is < 1024 or > 65535) return false;
                    port = n;
                    break;
                case "--workspace" or "--direct" when workspace == null:
                    workspace = args[i] == "--workspace";
                    break;
                default: return false;
            }
        }
        result = new(port ?? OracleService.DefaultPort, workspace ?? port.HasValue);
        return true;
    }
}
