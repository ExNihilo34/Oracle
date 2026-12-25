using System.IO;

namespace OracleWindows;

internal static class OracleShortcuts
{
    static string Link(Environment.SpecialFolder folder, string relative = "Oracle.lnk") =>
        Path.Combine(Environment.GetFolderPath(folder), relative);

    internal static bool CreateDesktop(string? executable) =>
        SetTarget(Link(Environment.SpecialFolder.DesktopDirectory), executable, executable, true);

    internal static void Follow(string? current, string next)
    {
        if (current == null) return;
        string? parent = Directory.GetParent(current)?.Parent?.FullName;
        if (parent != null) SetTarget(Path.Combine(parent, "Oracle.lnk"), current, next, false);
        SetTarget(Link(Environment.SpecialFolder.DesktopDirectory), current, next, false);
        SetTarget(Link(Environment.SpecialFolder.Programs), current, next, false);
        SetTarget(Link(Environment.SpecialFolder.ApplicationData,
            @"Microsoft\Internet Explorer\Quick Launch\User Pinned\TaskBar\Oracle.lnk"), current, next, false);
    }

    // Leave shortcuts to other programs, other installations or custom arguments untouched.
    internal static bool SetTarget(string path, string? expected, string? next, bool create)
    {
        try
        {
            if (expected == null || next == null || !File.Exists(next) || !Path.IsPathFullyQualified(path) ||
                Path.GetFileName(path) != "Oracle.lnk" || !Directory.Exists(Path.GetDirectoryName(path))) return false;
            bool exists = Path.Exists(path);
            if (!exists && !create || exists &&
                (File.GetAttributes(path) & (FileAttributes.ReparsePoint | FileAttributes.Directory)) != 0) return false;
            dynamic shell = Activator.CreateInstance(Type.GetTypeFromProgID("WScript.Shell", true)!)!;
            dynamic link = shell.CreateShortcut(path);
            bool Matches(dynamic item, string exe) =>
                string.Equals((string)item.TargetPath, exe, StringComparison.OrdinalIgnoreCase) &&
                string.IsNullOrEmpty((string?)item.Arguments);
            if (exists && !Matches(link, expected)) return false;
            link.TargetPath = next;
            link.WorkingDirectory = Path.GetDirectoryName(next);
            link.IconLocation = next + ",0";
            link.Description = "Oracle for Windows";
            link.Save();
            return Matches(shell.CreateShortcut(path), next);
        }
        catch { return false; }
    }
}
