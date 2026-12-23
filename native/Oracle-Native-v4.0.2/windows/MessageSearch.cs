using System.Windows;
using System.Windows.Controls;
using System.Windows.Input;
using System.Windows.Threading;

namespace OracleWindows;

internal sealed class MessageSearch : Sheet
{
    readonly TextBox query = new() { MaxLength = 180 };
    readonly ListBox results;
    readonly Conversation source;
    readonly DispatcherTimer delay = new() { Interval = TimeSpan.FromMilliseconds(125) };
    internal int Chosen => results.SelectedItem is Hit hit ? hit.Index : -1;
    sealed record Hit(int Index, string Preview)
    {
        public override string ToString() => Preview;
    }
    internal MessageSearch(Window owner, Conversation chat) : base(owner, "Find in this chat", "Show message", 588)
    {
        source = chat;
        results = new ListBox
        {
            Height = 255,
            Background = ColorOf("Panel"),
            Foreground = ColorOf("Ink"),
            BorderBrush = ColorOf("Edge"),
            FontSize = 15,
            Margin = new Thickness(0, 10, 0, 0)
        };
        ScrollViewer.SetHorizontalScrollBarVisibility(results, ScrollBarVisibility.Disabled);
        Field("Message text", query);
        System.Windows.Automation.AutomationProperties.SetName(results, "Matching messages");
        Body.Children.Add(results);
        delay.Tick += (_, _) => Search(query.Text);
        query.TextChanged += (_, _) => { Apply.IsEnabled = false; delay.Stop(); delay.Start(); };
        query.PreviewKeyDown += (_, e) =>
        {
            if (e.Key == Key.Down && results.Items.Count > 0) { results.Focus(); e.Handled = true; }
            if (e.Key == Key.Enter) { if (delay.IsEnabled) Search(query.Text); Commit(); e.Handled = true; }
        };
        results.MouseDoubleClick += (_, _) => Commit();
        results.PreviewKeyDown += (_, e) => { if (e.Key == Key.Enter) { Commit(); e.Handled = true; } };
        results.SelectionChanged += (_, _) => Apply.IsEnabled = Chosen >= 0;
        Loaded += (_, _) => query.Focus();
        Closed += (_, _) => delay.Stop();
        Search("");
    }
    internal void Search(string term)
    {
        delay.Stop();
        term = term.Trim();
        var hits = new List<Hit>();
        for (int i = source.Turns.Count - 1; i >= 0 && hits.Count < 100; i--)
        {
            var t = source.Turns[i];
            int offset = t.Text.IndexOf(term, StringComparison.OrdinalIgnoreCase);
            if (offset < 0) continue;
            int start = Math.Max(0, offset - 20);
            if (start > 0 && start < t.Text.Length && char.IsLowSurrogate(t.Text[start])) start--;
            var sample = t.Text.Substring(start, Math.Min(150, t.Text.Length - start));
            if (sample.Length > 0 && char.IsHighSurrogate(sample[^1])) sample = sample[..^1];
            var label = t.Role == "user" ? "You" : "Oracle";
            hits.Add(new(i, $"{i + 1}  ·  {label}    " + (start > 0 ? "…" : "") + Privacy.Short(sample, 50)));
        }
        results.ItemsSource = hits;
        results.SelectedIndex = hits.Count > 0 ? 0 : -1;
        Apply.IsEnabled = Chosen >= 0;
        Status.Text = hits.Count switch
        {
            0 => "No messages match.",
            100 => "Showing the 100 most recent matches. Narrow your search for older results.",
            1 => "1 match",
            _ => $"{hits.Count} matches, most recent first"
        };
    }
    protected override void Commit()
    {
        if (delay.IsEnabled) Search(query.Text);
        if (Chosen >= 0) base.Commit();
    }
}
public partial class MainWindow
{
    void FindInChat()
    {
        if (Busy || !loaded) return;
        if (current.Turns.Count == 0) { SetPanel(true); Filter.Focus(); Filter.SelectAll(); return; }
        var search = new MessageSearch(this, current);
        if (search.ShowDialog() == true) ShowMatch(search.Chosen);
    }
    internal void ShowMatch(int index)
    {
        if (index < 0 || index >= current.Turns.Count || Busy) return;
        if (compact) SetPanel(false);
        int count = current.Turns.Count;
        pageEnd = count - ((count - index - 1) / PageSize) * PageSize;
        RenderChat();
        var turn = current.Turns[index];
        var visual = Messages.Children.OfType<StackPanel>().First(p => ReferenceEquals(p.Tag, turn));
        var badge = new TextBlock { Text = $"Message {index + 1:N0} of {count:N0}", Foreground = B("Mint"), FontSize = 13, Margin = new Thickness(0, 0, 0, 5) };
        visual.Children.Insert(0, badge);
        follow = false;
        Latest.Visibility = Visibility.Visible;
        Dispatcher.InvokeAsync(() =>
        {
            if (exiting || !Messages.Children.Contains(visual)) return;
            Reader.UpdateLayout();
            Reader.ScrollToVerticalOffset(Math.Max(0, visual.TranslatePoint(new Point(), Messages).Y));
        }, DispatcherPriority.Loaded);
    }
}
