using System.Windows;
using System.Windows.Controls;
using System.Windows.Input;
using System.Windows.Threading;

namespace OracleWindows;

public partial class MainWindow
{
    bool focusMode;
    int? savedTextSize;
    int reflow;
    void StageChanged(object sender, SizeChangedEventArgs e)
    {
        if (!e.WidthChanged) return;
        ArrangeTopBar();
        if (loaded) UpdateActions();
    }
    void ArrangeTopBar()
    {
        double width = Stage.ActualWidth;
        static Visibility Show(bool show) => show ? Visibility.Visible : Visibility.Collapsed;
        SidebarToggle.Visibility = HeaderDivider.Visibility = Actions.Visibility = Show(!focusMode);
        Refresh.Visibility = Show(!focusMode && width >= 565);
        WorkspaceButton.Visibility = Show(!focusMode && width >= 650);
        QuickLabel.Visibility = Show(!focusMode && width >= 890);
        FocusButton.Visibility = Show(!focusMode && width >= 570);
        LeaveFocus.Visibility = Show(focusMode);
    }
    void ApplyAtmosphere()
    {
        bool decorative = !focusMode && !SystemParameters.HighContrast;
        Ambient.Visibility = decorative ? Visibility.Visible : Visibility.Collapsed;
        Rain.Visibility = decorative && options.Rain && SystemParameters.ClientAreaAnimation
            ? Visibility.Visible : Visibility.Collapsed;
    }
    void ToggleFocus(object? sender, RoutedEventArgs? e)
    {
        if (!loaded) return;
        focusMode = !focusMode;
        SetPanel(!focusMode && !compact && wideSidebar);
        ApplyAtmosphere();
        ArrangeTopBar();
        UpdateActions();
        if (current.Archived || current.Earlier) ContinueHere.Focus();
        else if (!Busy && current.Turns.Count == 0) Draft.Focus();
    }
    internal bool HandleViewKey(Key key, ModifierKeys mods, bool repeat = false)
    {
        if (mods == ModifierKeys.None)
        {
            if (key == Key.Escape && focusMode && !Busy && speaking == null && !Models.IsDropDownOpen)
            {
                ToggleFocus(null, null);
                return true;
            }
            if (key == Key.F11)
            {
                if (!repeat) ToggleFocus(null, null);
                return true;
            }
        }
        if (mods == (ModifierKeys.Control | ModifierKeys.Shift) && key == Key.P)
        {
            if (!repeat) QuickActions(null, null);
            return true;
        }
        if (mods == ModifierKeys.Control || mods == (ModifierKeys.Control | ModifierKeys.Shift) && key == Key.OemPlus)
        {
            int? direction = key switch
            {
                Key.Add or Key.OemPlus => 1,
                Key.Subtract or Key.OemMinus => -1,
                Key.D0 or Key.NumPad0 => 0,
                _ => null
            };
            if (direction is int delta)
            {
                if (!repeat) AdjustReading(delta);
                return true;
            }
        }
        return false;
    }

    // Keep the top visible turn at the same offset when text wraps differently.
    // Restoring by percentage alone drifts significantly in very long messages.
    void AdjustReading(int delta)
    {
        if (Busy || !loaded) return;
        int size = delta == 0 ? 17 : Math.Clamp(options.TextSize + Math.Sign(delta), 13, 26);
        if (size == options.TextSize) { SetStatus($"Text size   ·   {size}"); return; }
        var next = options with { TextSize = size };
        if (current.Temporary) savedTextSize ??= options.TextSize;
        if (!current.Temporary && !SaveSettings(next)) return;
        double offset = Reader.VerticalOffset;
        var anchor = !follow ? Messages.Children.OfType<StackPanel>().FirstOrDefault(p =>
            p.IsArrangeValid && p.TranslatePoint(new Point(), Messages).Y + p.ActualHeight > offset) : null;
        var turn = anchor?.Tag;
        double within = anchor == null ? 0 : Math.Max(0, offset - anchor.TranslatePoint(new Point(), Messages).Y);
        int generation = ++reflow;
        options = next;
        RenderMessages(follow ? null : offset);
        if (turn != null)
        {
            var target = Messages.Children.OfType<StackPanel>().FirstOrDefault(p => ReferenceEquals(p.Tag, turn));
            if (target != null) Dispatcher.InvokeAsync(() =>
            {
                if (exiting || Busy || generation != reflow || !Messages.Children.Contains(target)) return;
                Reader.UpdateLayout();
                Reader.ScrollToVerticalOffset(target.TranslatePoint(new Point(), Messages).Y +
                    Math.Min(within, Math.Max(0, target.ActualHeight - 18)));
            }, DispatcherPriority.Loaded);
        }
        SetStatus($"Text size   ·   {size}     Ctrl+0 to reset");
    }
}
