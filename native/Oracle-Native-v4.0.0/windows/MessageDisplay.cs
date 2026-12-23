using System.Diagnostics;
using System.Text.RegularExpressions;
using System.Windows;
using System.Windows.Automation;
using System.Windows.Controls;
using System.Windows.Documents;
using System.Windows.Media;

namespace OracleWindows;

public partial class MainWindow
{
    void RenderChat() => RenderMessages(null);
    void RenderMessages(double? readingOffset)
    {
        bool empty = current.Turns.Count == 0;
        Hero.Visibility = empty ? Visibility.Visible : Visibility.Collapsed;
        StopSpeech();
        Rain.Visibility = options.Rain && SystemParameters.ClientAreaAnimation && !SystemParameters.HighContrast ? Visibility.Visible : Visibility.Collapsed;
        ThreadView.Visibility = empty ? Visibility.Collapsed : Visibility.Visible;
        UpdateActions();
        ThreadTitle.Text = current.Temporary ? "Temporary chat" : empty ? "Native chat" : current.Title;
        ThreadTitle.Foreground = B(current.Temporary ? "Mint" : "Ink");
        ThreadTitle.ToolTip = ThreadTitle.Text;
        Draft.FontSize = options.TextSize; Messages.Children.Clear();
        var end = Math.Min(current.Turns.Count, pageEnd);
        int start = Math.Max(0, end - PageSize);
        void PageButton(string label, int boundary)
        {
            var button = new Button { Content = label, Margin = new Thickness(0, 8, 0, 14), IsEnabled = !Busy };
            button.Click += (_, _) =>
            {
                if (Busy) return;
                pageEnd = boundary; RenderChat();
                if (boundary > end) { follow = false; Reader.ScrollToHome(); }
            };
            Messages.Children.Add(button);
        }
        if (start > 0) PageButton($"↑  Earlier messages   ·   {start:N0}", start);
        for (int i = start; i < end; i++) Append(current.Turns[i]);
        if (end < current.Turns.Count) PageButton($"More recent messages   ·   {current.Turns.Count - end:N0}  ↓", end + PageSize);
        follow = !readingOffset.HasValue;
        Latest.Visibility = follow ? Visibility.Collapsed : Visibility.Visible;
        if (readingOffset is double offset) Reader.ScrollToVerticalOffset(offset);
        else Reader.ScrollToEnd();
    }
    TextBox Selectable(string text, bool code = false)
    {
        return new TextBox
        {
            Text = text,
            IsReadOnly = true,
            IsReadOnlyCaretVisible = false,
            TextWrapping = TextWrapping.Wrap,
            FontSize = code ? Math.Max(13, options.TextSize - 1) : options.TextSize,
            Background = Brushes.Transparent,
            BorderThickness = new Thickness(0),
            Padding = new Thickness(0),
            FontFamily = (FontFamily)FindResource(code ? "Mono" : "Face"),
            Foreground = B("Ink"),
            HorizontalScrollBarVisibility = ScrollBarVisibility.Disabled,
            VerticalScrollBarVisibility = ScrollBarVisibility.Disabled
        };
    }
    static readonly Regex InlineMarkup = new(@"\*\*([^*\n]+)\*\*|\x60([^\x60\n]+)\x60|(?<!\w)\*([^*\n]+)\*(?!\w)", RegexOptions.CultureInvariant, TimeSpan.FromMilliseconds(75));
    // Plain text runs only. Never interpret model output as HTML, XAML or active links.
    FrameworkElement Prose(string text)
    {
        if (text.Length > 48_000 || text.Count(c => c == '\n') > 250) return Selectable(text);
        var doc = new FlowDocument
        {
            PagePadding = new Thickness(0),
            FontFamily = (FontFamily)FindResource("Face"),
            FontSize = options.TextSize,
            Foreground = B("Ink"),
            LineHeight = options.TextSize * 1.42
        };
        int runs = 0;
        try
        {
            bool gap = false;
            foreach (var raw in text.Replace("\r\n", "\n").Split('\n'))
            {
                var line = raw.TrimEnd();
                if (line.Length == 0) { gap = true; continue; }
                int heading = 0;
                while (heading < line.Length && line[heading] == '#') heading++;
                if (heading > 6 || heading == line.Length || line[heading] != ' ') heading = 0;
                var para = new Paragraph { Margin = new Thickness(0, doc.Blocks.Count == 0 ? 0 : gap ? 13 : heading > 0 ? 8 : 1, 0, 0) };
                gap = false;
                if (heading != 0)
                {
                    para.FontSize = options.TextSize + Math.Max(2, 7 - heading * 2);
                    para.FontWeight = FontWeights.SemiBold; para.LineHeight = para.FontSize * 1.4;
                    line = line[(heading + 1)..];
                }
                else if (line.StartsWith("- ") || line.StartsWith("* "))
                {
                    para.Margin = new Thickness(22, para.Margin.Top + 2, 0, 0);
                    para.TextIndent = -18;
                    para.Inlines.Add(new Run("•  ") { Foreground = B("Soft") }); line = line[2..];
                }
                else if (line.StartsWith("> "))
                {
                    para.BorderThickness = new Thickness(2, 0, 0, 0); para.BorderBrush = B("Edge");
                    para.Padding = new Thickness(12, 0, 0, 0); para.Foreground = B("Soft"); line = line[2..];
                }
                int pos = 0;
                foreach (Match m in InlineMarkup.Matches(line))
                {
                    if (++runs > 512) return Selectable(text);
                    if (m.Index > pos) para.Inlines.Add(new Run(line[pos..m.Index]));
                    if (m.Groups[1].Success) para.Inlines.Add(new Run(m.Groups[1].Value) { FontWeight = FontWeights.Bold });
                    else if (m.Groups[2].Success) para.Inlines.Add(new Run(m.Groups[2].Value)
                    {
                        FontFamily = (FontFamily)FindResource("Mono"),
                        Background = B("Raised")
                    });
                    else para.Inlines.Add(new Run(m.Groups[3].Value) { FontStyle = FontStyles.Italic });
                    pos = m.Index + m.Length;
                }
                if (pos < line.Length) para.Inlines.Add(new Run(line[pos..]));
                doc.Blocks.Add(para);
            }
        }
        catch (RegexMatchTimeoutException) { return Selectable(text); }
        return new RichTextBox(doc)
        {
            IsReadOnly = true,
            IsUndoEnabled = false,
            IsDocumentEnabled = false,
            IsReadOnlyCaretVisible = false,
            BorderThickness = new Thickness(0),
            Padding = new Thickness(0),
            Background = Brushes.Transparent,
            Foreground = B("Ink"),
            HorizontalScrollBarVisibility = ScrollBarVisibility.Disabled,
            VerticalScrollBarVisibility = ScrollBarVisibility.Disabled
        };
    }
    Button Copy(string text)
    {
        var copy = new Button { Content = "Copy", FontSize = 13, Style = (Style)FindResource("Quiet"), ToolTip = "Copy this message" };
        copy.Click += (_, _) => { try { Clipboard.SetText(text); SetStatus("Copied."); } catch { SetStatus("Clipboard is busy.", true); } };
        return copy;
    }
    Button ActionButton(string label, string hint, Action<Button> action)
    {
        var btn = new Button { Content = label, FontSize = 13, Style = (Style)FindResource("Quiet"), ToolTip = hint };
        btn.Click += (_, _) => action(btn);
        return btn;
    }
    void Reuse(Turn turn)
    {
        if (Busy) return;
        if ((Draft.Text.Length > 0 || current.PendingImage != null) &&
            !Sheet.Confirm(this, "Replace draft?", "This puts the message in the composer. Any unsent draft and photo will be replaced.", "Replace")) return;
        current.PendingImage = turn.Image;
        Draft.Text = turn.Text; Draft.CaretIndex = Draft.Text.Length;
        DisplayImage(); Controls(); Draft.Focus();
    }
    TextBox? Append(Turn turn, bool waiting = false)
    {
        bool mine = turn.Role == "user";
        var outer = new StackPanel { Margin = new Thickness(0, 6, 0, 14), Tag = turn };
        var content = new StackPanel();
        if (mine && turn.Image != null)
        {
            if (!pictures.TryGetValue(turn, out var src))
            {
                src = Picture(turn.Image, 400);
                if (src != null) pictures.Add(turn, src);
            }
            if (src != null)
            {
                var photo = new Image
                {
                    Source = src,
                    HorizontalAlignment = HorizontalAlignment.Right,
                    StretchDirection = StretchDirection.DownOnly,
                    MaxHeight = 170,
                    MaxWidth = 275,
                    Margin = new Thickness(0, 3, 0, 9)
                };
                AutomationProperties.SetName(photo, "Attached picture");
                content.Children.Add(photo);
            }
            else content.Children.Add(new TextBlock { Text = "Image unavailable", Foreground = B("Soft") });
        }
        TextBox? live = null;
        if (waiting)
        {
            live = Selectable("Working…"); live.Foreground = B("Soft"); content.Children.Add(live);
        }
        else if (mine) content.Children.Add(Selectable(turn.Text));
        else
        {
            string[] chunks = turn.Text.Split(new[] { "\x60\x60\x60" }, 45, StringSplitOptions.None);
            for (int i = 0; i < chunks.Length; i++)
            {
                if (i % 2 == 0)
                {
                    var part = chunks[i].Trim('\n', '\r');
                    if (part != "") content.Children.Add(Prose(part));
                }
                else
                {
                    string snippet = chunks[i];
                    int newline = snippet.IndexOf('\n');
                    if (newline is >= 0 and <= 25 && Regex.IsMatch(snippet[..newline], @"^[\w+.#-]*\s*$")) snippet = snippet[(newline + 1)..];
                    var panel = new StackPanel(); var copy = Copy(snippet); copy.HorizontalAlignment = HorizontalAlignment.Right;
                    panel.Children.Add(copy); panel.Children.Add(Selectable(snippet.TrimEnd('\r', '\n'), true));
                    content.Children.Add(new Border
                    {
                        Background = B("Panel"),
                        BorderBrush = B("Edge"),
                        BorderThickness = new Thickness(1),
                        CornerRadius = new CornerRadius(10),
                        Padding = new Thickness(14, 3, 14, 13),
                        Margin = new Thickness(0, 10, 0, 10),
                        Child = panel
                    });
                }
            }
        }
        if (turn.Sources is { Length: > 0 })
        {
            int number = 0;
            foreach (var source in turn.Sources)
            {
                if (!Uri.TryCreate(source.Address, UriKind.Absolute, out var uri) || uri.Scheme != "https" || uri.IsLoopback || uri.UserInfo != "") continue;
                var link = new Button
                {
                    Style = (Style)FindResource("Quiet"),
                    Content = new TextBlock { Text = $"[{++number}]   {uri.Host}   ·   {source.Title}", TextTrimming = TextTrimming.CharacterEllipsis },
                    HorizontalContentAlignment = HorizontalAlignment.Left,
                    Foreground = B("Mint"),
                    ToolTip = source.Address
                };
                link.Click += (_, _) =>
                {
                    if (Sheet.Confirm(this, "Open in your browser?", source.Address, "Open"))
                    {
                        try { System.Diagnostics.Process.Start(new System.Diagnostics.ProcessStartInfo(uri.AbsoluteUri) { UseShellExecute = true }); }
                        catch { SetStatus("Could not open your browser.", true); }
                    }
                };
                content.Children.Add(link);
            }
        }
        if (mine) outer.Children.Add(new Border
        {
            HorizontalAlignment = HorizontalAlignment.Right,
            Background = B("Panel"),
            MaxWidth = 575,
            CornerRadius = new CornerRadius(19),
            Padding = new Thickness(14, 11, 14, 12),
            Child = content
        });
        else outer.Children.Add(content);
        if (!waiting)
        {
            var actions = new WrapPanel
            {
                HorizontalAlignment = mine ? HorizontalAlignment.Right : HorizontalAlignment.Left,
                Margin = new Thickness(0, 4, 0, 1)
            };
            actions.Children.Add(Copy(turn.Text));
            if (mine && !current.Earlier && !current.Archived) actions.Children.Add(ActionButton("Reuse", "Edit this message and any photo in your draft", _ => Reuse(turn)));
            else if (!mine)
            {
                actions.Children.Add(ActionButton("Read aloud", "Read this answer using Windows speech  ·  Esc to stop", button => Speak(button, turn.Text)));
                if (!current.Earlier && !current.Archived && ReferenceEquals(turn, current.Turns.LastOrDefault()))
                    actions.Children.Add(ActionButton("Retry", "Replace this reply with a new answer", b => RetryReply(b, new RoutedEventArgs())));
                string timing = turn.Seconds > 0 ? $"{turn.Seconds:0.0}s   ·   " : "";
                actions.Children.Add(new TextBlock
                {
                    Text = timing + turn.Model + (turn.Truncated ? "   ·   Reply limit" : turn.Partial ? "   ·   Stopped" : ""),
                    ToolTip = turn.Model,
                    TextTrimming = TextTrimming.CharacterEllipsis,
                    MaxWidth = 265,
                    Margin = new Thickness(8, 0, 0, 0),
                    VerticalAlignment = VerticalAlignment.Center,
                    Foreground = B("Soft"),
                    FontSize = 12
                });
            }
            if (!current.Temporary) actions.Children.Add(ActionButton("Branch", "Start a separate chat up to this message", _ => Branch(current.Turns.FindIndex(t => ReferenceEquals(t, turn)))));
            outer.Children.Add(actions);
        }
        Messages.Children.Add(outer);
        return live;
    }
    void ToEnd(object sender, RoutedEventArgs e)
    {
        if (pageEnd < current.Turns.Count) { pageEnd = int.MaxValue; RenderChat(); }
        follow = true; Reader.ScrollToEnd();
    }
    void Scrolled(object sender, ScrollChangedEventArgs e)
    {
        if (e.ExtentHeightChange == 0) follow = Reader.ScrollableHeight - Reader.VerticalOffset < 46;
        else if (follow) Reader.ScrollToEnd();
        Latest.Visibility = pageEnd < current.Turns.Count || !follow && Reader.ScrollableHeight > 0 ? Visibility.Visible : Visibility.Collapsed;
    }
}
