using System.Windows;
using System.Windows.Automation;
using System.Windows.Controls;

namespace OracleWindows;

// The three choices, what the chosen one means and the person's own list. Nothing changes before
// the button. This app shows the mode and changes it. It never answers a request by itself.
internal sealed class PermissionsSheet : Sheet
{
    readonly string was;
    readonly TextBlock meaning;
    readonly TextBox list = new() { MaxLength = PermissionChoice.ListLimit };
    internal string Mode { get; private set; }
    // Stays null when the service has no list (before 3.8).
    internal string? AlwaysAsk { get; private set; }

    internal PermissionsSheet(Window? owner, string mode, string? alwaysAsk) : base(owner, PermissionChoice.Title, PermissionChoice.Confirm(""), alwaysAsk == null ? 460 : 640)
    {
        was = Mode = mode;
        AlwaysAsk = alwaysAsk;
        foreach (string choice in alwaysAsk == null ? new[] { PermissionChoice.Ask, PermissionChoice.Auto } : [PermissionChoice.Ask, PermissionChoice.Auto, PermissionChoice.Bypass])
        {
            var text = new StackPanel();
            var name = Note(PermissionChoice.Name(choice), 15, "Ink");
            var about = Note(PermissionChoice.Help(choice), 13);
            name.Margin = about.Margin = new Thickness(0);
            text.Children.Add(name); text.Children.Add(about);
            var option = new RadioButton
            {
                Style = (Style)FindResource("DestinationChoice"), GroupName = "Permissions", Tag = choice, Content = text, IsChecked = choice == mode,
                HorizontalContentAlignment = HorizontalAlignment.Stretch, Margin = new Thickness(0, 6, 0, 2)
            };
            AutomationProperties.SetName(option, PermissionChoice.Name(choice) + ". " + PermissionChoice.Help(choice));
            option.Checked += (_, _) => { Mode = choice; Explain(); };
            Body.Children.Add(option);
            if (choice == mode) Loaded += (_, _) => option.Focus();
        }
        meaning = Note("", 13);
        meaning.Margin = new Thickness(0, 10, 0, 4);
        AutomationProperties.SetLiveSetting(meaning, AutomationLiveSetting.Polite);
        Body.Children.Add(meaning);
        if (alwaysAsk != null)
        {
            list.Text = alwaysAsk;
            Field(PermissionChoice.List, list);
            AutomationProperties.SetHelpText(list, PermissionChoice.ListHelp);
            Body.Children.Add(Note(PermissionChoice.ListHelp, 13));
        }
        Explain();
    }

    void Explain()
    {
        meaning.Text = PermissionChoice.Note(Mode);
        meaning.Visibility = meaning.Text == "" ? Visibility.Collapsed : Visibility.Visible;
        meaning.Foreground = ColorOf(Mode == PermissionChoice.Bypass ? "Warn" : "Soft");
        Apply.Content = PermissionChoice.Confirm(Mode == was ? "" : Mode);
    }

    protected override void Commit()
    {
        if (AlwaysAsk != null)
        {
            string words = list.Text.Trim();
            if (Privacy.Secret(words)) { Warn("Write names here, never a password or a key."); return; }
            AlwaysAsk = words;
        }
        base.Commit();
    }
}

public partial class MainWindow
{
    // From 3.7 on a request waits until it is answered or the reply is stopped.
    bool RequestsWait => toolsState is { Approvals: not "" };
    bool changingMode;
    string PermissionMode => toolsState?.Approvals is { Length: > 0 } mode ? mode : PermissionChoice.Ask;
    bool PermissionsAvailable => UsingService && connected && toolsState is { Approvals: not "" };

    void ShowPermissions()
    {
        PermissionButton.Visibility = UsingService ? Visibility.Visible : Visibility.Collapsed;
        if (!UsingService) return;
        bool known = connected && toolsState != null;
        string mode = known ? PermissionMode : PermissionChoice.Ask, name = PermissionChoice.Name(mode);
        string tone = mode switch { PermissionChoice.Bypass => "Warn", PermissionChoice.Auto => "Mint", _ => "Soft" };
        PermissionButton.IsEnabled = !changingMode && PermissionsAvailable;
        PermissionLabel.Text = name;
        PermissionLabel.Foreground = PermissionGlyph.Foreground = B(tone);
        PermissionButton.BorderBrush = B(tone == "Soft" ? "Edge" : tone);
        string hint = !known ? "Connect to Oracle to see how it asks for permission." :
            toolsState!.Approvals == "" ? PermissionChoice.Update : $"{name}: {PermissionChoice.Help(mode)} Choose to change it.";
        PermissionButton.ToolTip = hint + "  ·  Ctrl+Shift+A";
        AutomationProperties.SetName(PermissionButton, "Permissions: " + name);
        AutomationProperties.SetHelpText(PermissionButton, hint);
    }
    void ChoosePermissions(object? sender, RoutedEventArgs? e) => _ = ChoosePermissions();
    async Task ChoosePermissions()
    {
        if (!loaded || exiting || changingMode || !UsingService) return;
        if (!PermissionsAvailable) { SetStatus(toolsState?.Approvals == "" ? PermissionChoice.Update : "Press F5 to connect to Oracle first.", true); return; }
        string mode = PermissionMode;
        string? list = toolsState!.AlwaysAsk;
        var sheet = new PermissionsSheet(this, mode, list);
        if (sheet.ShowDialog() != true || exiting) return;
        await SetPermissions(sheet.Mode == mode ? null : sheet.Mode, sheet.AlwaysAsk == list ? null : sheet.AlwaysAsk);
    }
    // null keeps what is there.
    internal async Task SetPermissions(string? mode, string? alwaysAsk)
    {
        if (exiting || changingMode || mode == null && alwaysAsk == null) return;
        changingMode = true;
        ShowPermissions();
        try
        {
            var (now, list) = await modelTools.SetApprovals(mode, alwaysAsk, lifetime.Token);
            if (exiting) return;
            if (toolsState != null) toolsState = toolsState with { Approvals = now, AlwaysAsk = list };
            SetStatus(mode == null ? "Oracle always asks about what is on your list." : $"{PermissionChoice.Name(now)}: {PermissionChoice.Help(now)}");
        }
        catch (Exception error) when (error is Notice or OperationCanceledException or ObjectDisposedException)
        { if (!exiting) SetStatus(error is Notice ? error.Message : "The permission mode was not changed.", true); }
        finally { changingMode = false; if (!exiting) ShowPermissions(); }
    }
}
