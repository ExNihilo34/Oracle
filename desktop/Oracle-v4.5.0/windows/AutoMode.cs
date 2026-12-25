using System.Windows;
using System.Windows.Automation;
using System.Windows.Controls;

namespace OracleWindows;

// Ask or Auto: who answers when a reply asks before a folder change or a program. The rules and the
// decision live in the Oracle service (oracle/autopilot.py), so every device follows the same ones.
// This app shows the mode and changes it. It never answers a request by itself.
public partial class MainWindow
{
    internal static class AutoWords
    {
        internal const string Row = "Auto", Help = "Low-risk actions without asking", Title = "Turn on Auto?", Confirm = "Turn on Auto";
        internal const string Message = "Oracle will make small changes in folders you shared and run plain calculations without asking first. " +
            "It still asks before it deletes, sends or runs anything else, and about anything that looks like trading or money. " +
            "Auto can misjudge an action. You can undo folder changes for 7 days. This applies to all your devices.";
        internal const string Allowed = "Allowed by Auto";
        internal const string Update = "Update the Oracle service to 3.7 or later to use Auto.";
        internal static string Asking(string why) => $"Auto is asking because {why}.";
    }

    // From 3.7 on a request waits until it is answered or the reply is stopped.
    bool RequestsWait => toolsState is { Approvals: not "" };
    bool changingMode;
    bool AutoOn => toolsState?.Approvals == "auto";
    bool AutoAvailable => UsingService && connected && toolsState?.Approvals is "ask" or "auto";

    void ShowAutoMode()
    {
        AutoButton.Visibility = UsingService ? Visibility.Visible : Visibility.Collapsed;
        if (!UsingService) return;
        bool known = connected && toolsState != null, on = known && AutoOn;
        AutoButton.IsEnabled = !changingMode && AutoAvailable;
        AutoLabel.Text = on ? "Auto" : "Ask";
        AutoLabel.Foreground = AutoGlyph.Foreground = B(on ? "Mint" : "Soft");
        AutoButton.BorderBrush = B(on ? "Mint" : "Edge");
        string hint = !known ? "Connect to Oracle to see how it asks for permission." :
            toolsState!.Approvals == "" ? AutoWords.Update :
            on ? "Auto is on: " + AutoWords.Help.ToLowerInvariant() + ". Oracle still asks about the rest. Choose to turn it off." :
            "Oracle asks before every change and program. Choose to turn on Auto.";
        AutoButton.ToolTip = hint + "  ·  Ctrl+Shift+A";
        AutomationProperties.SetName(AutoButton, on ? "Permissions: Auto" : "Permissions: Ask");
        AutomationProperties.SetHelpText(AutoButton, hint);
    }
    void SwitchAuto(object? sender, RoutedEventArgs? e) => _ = SwitchAuto();
    async Task SwitchAuto()
    {
        if (!loaded || exiting || changingMode || !UsingService) return;
        if (!AutoAvailable) { SetStatus(toolsState?.Approvals == "" ? AutoWords.Update : "Press F5 to connect to Oracle first.", true); return; }
        bool on = !AutoOn;
        if (on && !Sheet.Confirm(this, AutoWords.Title, AutoWords.Message, AutoWords.Confirm)) return;
        await SetAuto(on);
    }
    internal async Task SetAuto(bool on)
    {
        if (exiting || changingMode) return;
        changingMode = true;
        ShowAutoMode();
        try
        {
            string mode = await modelTools.SetApprovals(on, lifetime.Token);
            if (exiting) return;
            if (toolsState != null) toolsState = toolsState with { Approvals = mode };
            SetStatus(mode == "auto" ? "Auto is on. Oracle still asks about deletions, messages, money and anything unusual."
                : "Oracle asks before every change and program.");
        }
        catch (Exception error) when (error is Notice or OperationCanceledException or ObjectDisposedException)
        { if (!exiting) SetStatus(error is Notice ? error.Message : "The permission mode was not changed.", true); }
        finally { changingMode = false; if (!exiting) ShowAutoMode(); }
    }
}
