using System.Diagnostics;
using System.IO;
using System.Net;
using System.Net.Sockets;
using System.Text;
using System.Text.Json;
using System.Text.RegularExpressions;
using System.Windows;
using System.Windows.Automation;
using System.Windows.Controls;

namespace OracleWindows;

// The Mac helper accepts three fixed verbs. The endpoint file supplies only
// a destination. Authentication and host verification belong to OpenSSH.
internal sealed class DelphiAdmin : Sheet
{
    internal sealed record Flags(bool Awake, bool Login, bool OpenChat)
    {
        internal string Mode => !Awake || !Login ? "Custom settings" : OpenChat ? "Interactive" : "Server";
    }
    const string Unavailable = "Couldn’t verify Delphi. Check its connection, trusted SSH host, Oracle service and installed helper.";
    const string Missing = "Delphi is not configured. Check DelphiHost.txt in your Oracle-Windows-v4 profile.";
    readonly CancellationTokenSource lifetime = new();
    readonly TextBlock state, awake, login, open;
    readonly Button server, interactive;
    string? verifiedHost;
    bool busy, closed;

    internal DelphiAdmin(Window owner) : base(owner, "Delphi AI server", "Check status", 612)
    {
        Dismiss.Content = "Close";
        var summary = new StackPanel();
        summary.Children.Add(Note("MAC MINI   /   DELPHI", 12, "Mint"));
        state = Note("Not checked", 25, "Ink");
        state.FontFamily = (System.Windows.Media.FontFamily)FindResource("DisplayFace");
        AutomationProperties.SetLiveSetting(state, AutomationLiveSetting.Polite);
        summary.Children.Add(state);
        summary.Children.Add(Note("Read Oracle’s startup preferences over the existing SSH connection.", 14));
        Body.Children.Add(new Border
        {
            Background = ColorOf("InputSurface"), BorderBrush = ColorOf("InputEdge"),
            BorderThickness = new Thickness(1), CornerRadius = new CornerRadius(16),
            Padding = new Thickness(18, 11, 18, 13), Child = summary
        });
        TextBlock Row(string name)
        {
            var row = new DockPanel { Margin = new Thickness(3, 5, 3, 0) };
            var value = Note("—", 14, "Soft");
            DockPanel.SetDock(value, Dock.Right);
            row.Children.Add(value);
            var label = Note(name, 14, "Ink");
            AutomationProperties.SetLabeledBy(value, label);
            row.Children.Add(label);
            Body.Children.Add(row);
            return value;
        }
        login = Row("Start Oracle at login");
        awake = Row("Keep awake during remote access or lending");
        open = Row("Open chat on startup");
        var profiles = new WrapPanel { Margin = new Thickness(-8, 15, 0, 4) };
        server = ActionButton("Use server mode", (_, _) => Change(false));
        interactive = ActionButton("Use interactive mode", (_, _) => Change(true));
        profiles.Children.Add(server);
        profiles.Children.Add(interactive);
        Body.Children.Add(profiles);
        Body.Children.Add(Note("Both modes start Oracle at login and enable Keep awake. Server mode hides chat at startup. Interactive mode opens it."));
        Status.Text = "Check status first. Changing modes requires confirmation.";
        Present(null);
        Closed += (_, _) => { closed = true; lifetime.Cancel(); lifetime.Dispose(); };
    }

    internal void Present(Flags? value)
    {
        state.Text = value?.Mode ?? "Not checked";
        void Show(TextBlock field, bool? enabled)
        {
            field.Text = enabled switch { true => "On", false => "Off", null => "—" };
            field.Foreground = ColorOf(enabled == true ? "Mint" : "Soft");
        }
        Show(login, value?.Login);
        Show(awake, value?.Awake);
        Show(open, value?.OpenChat);
        server.IsEnabled = value != null && value != new Flags(true, true, false);
        interactive.IsEnabled = value != null && value != new Flags(true, true, true);
    }

    protected override void Commit() => _ = Run("status");

    void Change(bool openChat)
    {
        if (busy || closed || verifiedHost == null) return;
        string mode = openChat ? "interactive" : "server";
        string action = openChat ? "open" : "hide";
        if (Confirm(this, "Change Delphi’s startup settings?",
            $"On Delphi, start Oracle at login, enable Keep awake during remote access or lending, and {action} the chat window on startup. This leaves the current model and session running.",
            $"Use {mode} mode")) _ = Run(mode);
    }

    async Task Run(string verb)
    {
        if (busy || closed) return;
        busy = true;
        Apply.IsEnabled = false;
        Present(null);
        state.Text = verb == "status" ? "Checking Delphi…" : "Updating Delphi…";
        Status.Foreground = ColorOf("Soft");
        Status.Text = "Close to stop waiting. A change already submitted may still complete.";
        using var limit = CancellationTokenSource.CreateLinkedTokenSource(lifetime.Token);
        limit.CancelAfter(TimeSpan.FromSeconds(18));
        try
        {
            string host = ReadHost();
            if (verb != "status" && host != verifiedHost) throw new Notice("The connection changed. Check Delphi again first.");
            var value = await ReadRemote(host, verb, limit.Token);
            if (closed) return;
            if (verb != "status" && value != new Flags(true, true, verb == "interactive")) throw new Notice(Unavailable);
            verifiedHost = host;
            Present(value);
            Status.Text = verb == "status" ? "Settings verified on Delphi." : "Settings saved and verified. Oracle stayed running.";
            Status.Foreground = ColorOf("Mint");
        }
        catch (Exception error) when (error is Notice or IOException or UnauthorizedAccessException or
            InvalidOperationException or ArgumentException or OperationCanceledException or System.ComponentModel.Win32Exception or JsonException)
        {
            verifiedHost = null;
            if (!closed)
            {
                Present(null);
                Warn(error is Notice ? error.Message : Unavailable);
            }
        }
        finally
        {
            busy = false;
            if (!closed) Apply.IsEnabled = true;
        }
    }

    internal static bool ValidHost(string? value)
    {
        if (value is not { Length: >= 9 and <= 48 }) return false;
        int at = value.IndexOf('@');
        if (at < 1 || !Regex.IsMatch(value[..at], @"\A[A-Za-z_][A-Za-z0-9._-]{0,31}\z", RegexOptions.CultureInvariant) ||
            value[..at].Equals("root", StringComparison.OrdinalIgnoreCase)) return false;
        var address = value[(at + 1)..];
        if (!IPAddress.TryParse(address, out var ip) || ip.AddressFamily != AddressFamily.InterNetwork ||
            address != ip.ToString()) return false;
        byte[] b = ip.GetAddressBytes();
        return b[0] == 10 || b[0] == 172 && b[1] is >= 16 and <= 31 || b[0] == 192 && b[1] == 168;
    }

    static string ReadHost()
    {
        var root = Environment.GetFolderPath(Environment.SpecialFolder.LocalApplicationData);
        if (!Path.IsPathFullyQualified(root) || !char.IsAsciiLetter(root[0])) throw new Notice(Missing);
        var directory = Path.Combine(root, "Oracle-Windows-v4");
        var file = Path.Combine(directory, "DelphiHost.txt");
        if (!File.Exists(file) || File.GetAttributes(directory).HasFlag(FileAttributes.ReparsePoint) ||
            File.GetAttributes(file).HasFlag(FileAttributes.ReparsePoint)) throw new Notice(Missing);
        using var input = File.OpenRead(file);
        if (input.Length is < 1 or > 128) throw new Notice(Missing);
        byte[] bytes = new byte[input.Length];
        input.ReadExactly(bytes);
        var host = new UTF8Encoding(false, true).GetString(bytes).TrimStart('\uFEFF').TrimEnd('\r', '\n');
        if (!ValidHost(host)) throw new Notice(Missing);
        return host;
    }

    internal static ProcessStartInfo Command(string host, string verb)
    {
        if (!ValidHost(host) || verb is not ("status" or "server" or "interactive")) throw new Notice(Missing);
        var start = new ProcessStartInfo(Path.Combine(Environment.SystemDirectory, "OpenSSH", "ssh.exe"))
        {
            WorkingDirectory = Environment.SystemDirectory, UseShellExecute = false,
            CreateNoWindow = true, WindowStyle = ProcessWindowStyle.Hidden,
            RedirectStandardOutput = true, RedirectStandardError = true
        };
        foreach (var arg in new[] { "-F", "none", "-T", "-n", "-o", "BatchMode=yes",
            "-o", "StrictHostKeyChecking=yes", "-o", "UpdateHostKeys=no", "-o", "ForwardAgent=no",
            "-o", "ClearAllForwardings=yes", "-o", "ConnectTimeout=4", host,
            "/usr/bin/python3 -I \"$HOME/Library/Application Support/Oracle/Control-v4.1.0/DelphiHost.py\" " + verb })
            start.ArgumentList.Add(arg);
        return start;
    }

    internal static Flags Parse(ReadOnlyMemory<byte> data)
    {
        if (data.Length is 0 or > 512) throw new Notice(Unavailable);
        using var doc = JsonDocument.Parse(data, new JsonDocumentOptions { MaxDepth = 2, AllowDuplicateProperties = false });
        var value = doc.RootElement;
        bool Flag(string key) => value.TryGetProperty(key, out var v) ? v.GetBoolean() : throw new Notice(Unavailable);
        if (value.ValueKind != JsonValueKind.Object || value.EnumerateObject().Count() != 3) throw new Notice(Unavailable);
        return new Flags(Flag("keepAwake"), Flag("startAtLogin"), Flag("openChatOnStartup"));
    }

    static async Task<Flags> ReadRemote(string host, string verb, CancellationToken token)
    {
        token.ThrowIfCancellationRequested();
        using var child = Process.Start(Command(host, verb)) ?? throw new Notice(Unavailable);
        // Windows may implement redirected pipes with a blocking ReadFile.
        // End only our SSH process on timeout so an idle pipe also unblocks.
        void StopClient()
        {
            try { if (!child.HasExited) child.Kill(); }
            catch (Exception e) when (e is InvalidOperationException or System.ComponentModel.Win32Exception) { }
        }
        using var stop = token.Register(StopClient);
        try
        {
            // Discard diagnostics. Neither process output nor configuration is logged.
            var discard = child.StandardError.BaseStream.CopyToAsync(Stream.Null, token);
            var output = new byte[513];
            int used = 0;
            while (used < output.Length)
            {
                int n = await child.StandardOutput.BaseStream.ReadAsync(output.AsMemory(used), token).ConfigureAwait(false);
                if (n == 0) break;
                used += n;
            }
            if (used > 512) throw new Notice(Unavailable);
            await child.WaitForExitAsync(token).ConfigureAwait(false);
            await discard.ConfigureAwait(false);
            token.ThrowIfCancellationRequested();
            if (child.ExitCode != 0) throw new Notice(Unavailable);
            return Parse(output.AsMemory(0, used));
        }
        finally { StopClient(); }
    }
}
