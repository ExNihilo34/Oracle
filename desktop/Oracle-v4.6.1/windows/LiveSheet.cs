using System.Windows;
using System.Windows.Automation;
using System.Windows.Controls;
using System.Windows.Media;

namespace OracleWindows;

// A window about what the Oracle service has. Changes count at once, as on the other devices, and
// the window then shows how things are now.
internal abstract class LiveSheet : Sheet
{
    protected readonly OracleChats? chats;
    protected readonly CancellationTokenSource lifetime = new();
    protected readonly StackPanel page = new();
    protected bool busy, closed;

    protected LiveSheet(Window owner, OracleChats? chats, string title, string action, int height) : base(owner, title, action, height)
    {
        this.chats = chats;
        Width = Math.Min(680, SystemParameters.WorkArea.Width - 30);
        Dismiss.Content = "Close";
        AutomationProperties.SetName(page, title);
        Closed += (_, _) => { closed = true; lifetime.Cancel(); };
    }

    // Asks the service and shows what it has.
    protected abstract Task Load(CancellationToken token);
    protected virtual void Enable() => page.IsEnabled = !busy;
    protected void Say(string text) { Status.Foreground = ColorOf("Soft"); Status.Text = text; }

    // One thing at a time. What went wrong is said in this window.
    protected async Task Run(Func<CancellationToken, Task> work)
    {
        if (busy || closed || chats == null) return;
        busy = true;
        Enable();
        try { await work(lifetime.Token); }
        catch (Notice reason) { if (!closed) Warn(reason.Message); }
        catch (Exception error) when (error is OperationCanceledException or ObjectDisposedException) { }
        finally { busy = false; if (!closed) Enable(); }
    }

    // The first look: "Loading…" until it is there.
    protected async Task First()
    {
        page.Children.Clear();
        page.Children.Add(Note("Loading…"));
        bool shown = false;
        await Run(async token => { await Load(token); shown = true; });
        if (!shown && !closed) page.Children.Clear();
    }

    // Does it, says so, and shows how things are now.
    protected async void Change(string done, Func<CancellationToken, Task> work)
    {
        bool worked = false;
        string focused = Focused();
        await Run(async token =>
        {
            Say("Saving…");
            await work(token);
            worked = true;
        });
        if (closed) return;
        string problem = worked ? "" : Status.Text;
        await Run(async token => { await Load(token); if (closed) return; if (worked) Say(done); else if (problem.Length > 0) Warn(problem); });
        Refocus(focused);
    }
    // The rows are drawn anew. The keyboard stays on the button with the same name, if it is still there.
    string Focused() => Keyboard() is Button { IsVisible: true } button && page.IsAncestorOf(button) ? NameOf(button) : "";
    void Refocus(string focused)
    {
        if (closed || Keyboard() is { IsVisible: true }) return;
        if (focused.Length == 0 || Buttons(page).FirstOrDefault(b => NameOf(b) == focused)?.Focus() != true) Dismiss.Focus();
    }
    protected void KeepFocus(Action draw) { string focused = Focused(); draw(); Refocus(focused); }
    static string NameOf(Button button) => AutomationProperties.GetName(button) is { Length: > 0 } name ? name : button.Content as string ?? "";
    internal static IEnumerable<Button> Buttons(DependencyObject root) => LogicalTreeHelper.GetChildren(root).OfType<DependencyObject>()
        .SelectMany(child => child is Button button ? [button] : Buttons(child));
    static UIElement? Keyboard() => System.Windows.Input.Keyboard.FocusedElement as UIElement;

    protected TextBlock Heading(string text)
    {
        var line = Note(text, 15, "Ink");
        line.FontWeight = FontWeights.SemiBold;
        line.Margin = new Thickness(0, 16, 0, 3);
        return line;
    }
    protected Button Link(string text, Action run)
    {
        var button = ActionButton(text, (_, _) => run());
        button.Style = (Style)FindResource("Quiet");
        button.Foreground = ColorOf("Mint");
        button.Margin = new Thickness(0);
        button.HorizontalAlignment = HorizontalAlignment.Left;
        return button;
    }
    protected CheckBox Switch(string text, bool on, Action<bool> run)
    {
        var box = new CheckBox { Content = text, IsChecked = on, Margin = new Thickness(0, 10, 0, 0) };
        box.Click += (_, _) => run(box.IsChecked == true);
        return box;
    }
    protected Border Row(string title, string line, string color, params (string Text, string Name, Action Run)[] tools)
    {
        var row = new DockPanel();
        var buttons = new StackPanel { Orientation = Orientation.Horizontal, VerticalAlignment = VerticalAlignment.Center };
        foreach (var (text, name, run) in tools)
        {
            bool icon = text.Length == 1;
            var button = new Button
            {
                Style = (Style)FindResource("Quiet"), Content = text, FontSize = icon ? 14 : 13, MinWidth = 34, MinHeight = 32,
                Padding = new Thickness(icon ? 7 : 9, 4, icon ? 7 : 9, 4), Foreground = ColorOf(icon ? "Soft" : "Mint")
            };
            if (icon) { button.FontFamily = new FontFamily("Segoe Fluent Icons, Segoe MDL2 Assets"); button.ToolTip = name; }
            AutomationProperties.SetName(button, name + ": " + title);
            button.Click += (_, _) => run();
            buttons.Children.Add(button);
        }
        DockPanel.SetDock(buttons, Dock.Right);
        row.Children.Add(buttons);
        var texts = new StackPanel { VerticalAlignment = VerticalAlignment.Center, Margin = new Thickness(0, 0, 8, 0) };
        foreach (var part in new[] { Note(title, 14, "Ink"), line.Length > 0 ? Note(line, 12, color) : null })
        {
            if (part == null) continue;
            part.Margin = new Thickness(0);
            texts.Children.Add(part);
        }
        row.Children.Add(texts);
        return new Border
        {
            Child = row, Background = ColorOf("Panel"), BorderBrush = ColorOf("Subtle"), BorderThickness = new Thickness(1),
            CornerRadius = new CornerRadius(10), Padding = new Thickness(13, 8, 7, 8), Margin = new Thickness(0, 4, 0, 3)
        };
    }
}
