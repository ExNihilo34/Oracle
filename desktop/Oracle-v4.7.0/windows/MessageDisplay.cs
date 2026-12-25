using System.Diagnostics;
using System.Text.RegularExpressions;
using System.Windows;
using System.Windows.Automation;
using System.Windows.Controls;
using System.Windows.Data;
using System.Windows.Documents;
using System.Windows.Media;

namespace OracleWindows;

public partial class MainWindow
{
    // Paint the small signature separately from selectable, copyable reply text.
    sealed class ReplyBody(Brush accent, FontFamily family) : StackPanel
    {
        protected override void OnRender(DrawingContext dc)
        {
            base.OnRender(dc);
            var centre = new Point(11, 11);
            dc.PushOpacity(.11);
            dc.DrawEllipse(accent, null, centre, 11, 11);
            dc.Pop();
            dc.DrawEllipse(null, new Pen(accent, 1.6), centre, 6.6, 6.6);
            dc.DrawEllipse(accent, null, new Point(15.6, 6.4), 1.9, 1.9);
            var name = new FormattedText("Oracle", System.Globalization.CultureInfo.CurrentUICulture,
                FlowDirection.LeftToRight, new Typeface(family, FontStyles.Normal, FontWeights.SemiBold, FontStretches.Normal),
                14, accent, VisualTreeHelper.GetDpi(this).PixelsPerDip);
            dc.DrawText(name, new Point(30, 11 - name.Height / 2));
        }
    }
    static LinearGradientBrush BubbleShade(Color start, Color end)
    {
        var brush = new LinearGradientBrush(start, end, 28);
        brush.Freeze();
        return brush;
    }
    static readonly Brush BubbleFill = BubbleShade(Color.FromRgb(18, 40, 49), Color.FromRgb(16, 53, 54));
    static readonly Brush BubbleEdge = BubbleShade(Color.FromArgb(56, 111, 199, 232), Color.FromArgb(114, 99, 255, 189));
    static readonly Brush BubbleInk = BubbleShade(Color.FromRgb(238, 249, 255), Color.FromRgb(244, 255, 251));

    void UpdateThreadTitle()
    {
        string title = current.Temporary ? "Temporary chat" : current.Turns.Count == 0 ? "Home" : current.Title;
        if (current.ProjectName.Length != 0)
        {
            if (current.Turns.Count == 0) title = current.ProjectName;
            else if (!title.StartsWith(current.ProjectName + " · ", StringComparison.CurrentCultureIgnoreCase))
                title = $"{current.ProjectName}   /   {current.Title}";
        }
        ThreadTitle.Text = title;
        ThreadTitle.ToolTip = title;
    }
    void RenderChat() => RenderMessages(null);
    void RenderMessages(double? readingOffset)
    {
        bool empty = current.Turns.Count == 0;
        GroupWelcome();
        Hero.Visibility = empty ? Visibility.Visible : Visibility.Collapsed;
        StopSpeech();
        ApplyAtmosphere();
        ThreadView.Visibility = empty ? Visibility.Collapsed : Visibility.Visible;
        UpdateActions();
        UpdateThreadTitle();
        ThreadTitle.Foreground = B(current.Temporary ? "Mint" : "Ink");

        Draft.FontSize = options.TextSize; Messages.Children.Clear();
        var end = Math.Min(current.Turns.Count, pageEnd);
        int start = Math.Max(0, end - PageSize);
        if (start > 0) Messages.Children.Add(EarlierMessages(start));
        for (int i = start; i < end; i++) Append(current.Turns[i]);
        if (end < current.Turns.Count)
            Messages.Children.Add(PageButton($"More recent messages   ·   {current.Turns.Count - end:N0}  ↓", end + PageSize, true));
        follow = !readingOffset.HasValue;
        Latest.Visibility = follow ? Visibility.Collapsed : Visibility.Visible;
        if (readingOffset is double offset) Reader.ScrollToVerticalOffset(offset);
        else Reader.ScrollToEnd();
    }
    Button EarlierMessages(int start) => PageButton($"↑  Earlier messages   ·   {start:N0}", start, false);

    Button PageButton(string label, int boundary, bool newer)
    {
        var button = new Button { Content = label, Margin = new Thickness(0, 8, 0, 14) };
        // Turning pages and the model library share the busy gate (New chat may leave a reply).
        // Finish() re-enables both even when cancellation or a network error leaves the last page intact.
        button.SetBinding(IsEnabledProperty, new Binding(nameof(Button.IsEnabled)) { Source = LibraryButton });
        button.Click += (_, _) =>
        {
            if (Busy) return;
            pageEnd = boundary;
            RenderChat();
            if (newer) { follow = false; Reader.ScrollToHome(); }
        };
        return button;
    }

    // Only the visible page needs reconciliation. Reuse each unchanged turn
    // along with its visual so that actions, selections and photo caches keep
    // referring to the exact object in current.Turns. Array equality in the
    // record alone would treat freshly decoded but identical citations as new.
    internal static bool SameMessage(Turn old, Turn incoming)
    {
        if (old == incoming) return true;
        if (!old.Sources.AsSpan().SequenceEqual(incoming.Sources)) return false;
        if (old.Activity != incoming.Activity)
        {
            if (old.Activity is not { } left || incoming.Activity is not { } right ||
                !left.Steps.AsSpan().SequenceEqual(right.Steps) || (left with { Steps = right.Steps }) != right) return false;
        }
        if (!old.MorePhotos.AsSpan().SequenceEqual(incoming.MorePhotos) || !old.Notes.AsSpan().SequenceEqual(incoming.Notes) ||
            !old.Made.AsSpan().SequenceEqual(incoming.Made)) return false;
        return (old with { Sources = incoming.Sources, Activity = incoming.Activity, MorePhotos = incoming.MorePhotos, Notes = incoming.Notes, Made = incoming.Made }) == incoming;
    }

    void ShowSharedSnapshot(OracleChat snapshot, bool first, ref LiveReply? live)
    {
        int previousEnd = Math.Min(pageEnd, current.Turns.Count);
        int previousStart = Math.Max(0, previousEnd - PageSize);
        bool jump = previousEnd < current.Turns.Count;
        ApplyChat(current, snapshot);
        HearReply(snapshot);
        pageEnd = int.MaxValue;
        var rows = Messages.Children;
        int end = current.Turns.Count, start = Math.Max(0, end - PageSize);
        if (first || jump || start < previousStart || start >= previousEnd)
        {
            // A receipt is the first safe point to leave a historical page.
            // A rejected submission must leave that page and the draft alone.
            live = null;
            RenderMessages(jump || follow ? null : Reader.VerticalOffset);
            return;
        }

        UpdateThreadTitle();
        if (start != previousStart)
        {
            // The new reply may push the oldest row off a full page.
            rows.RemoveRange(0, start - previousStart + (previousStart > 0 ? 1 : 0));
            rows.Insert(0, EarlierMessages(start));
        }
        int index = start > 0 ? 1 : 0;
        for (int i = start; i < end; i++, index++)
        {
            var next = current.Turns[i];
            bool streaming = snapshot.Pending && i == end - 1 && next is { Role: "assistant", Partial: true };
            if (index < rows.Count && rows[index] is StackPanel { Tag: Turn old } row)
            {
                if (live != null && live.IsDescendantOf(row))
                {
                    if (streaming)
                    {
                        row.Tag = next;
                        ShowProgress(live, snapshot, next.Text);
                        continue;
                    }
                    if (live.Behind && next.Text.StartsWith(live.Shown, StringComparison.Ordinal))
                    {
                        row.Tag = next;
                        FinishRow(row, live, next);
                        live = null;
                        continue;
                    }
                }
                else if (!streaming && SameMessage(old, next))
                {
                    current.Turns[i] = old;
                    continue;
                }
                if (speaking != null && speaking.IsDescendantOf(row)) StopSpeech();
            }

            // The common case appends a single live row and later replaces
            // just that row with the formatted, actionable final answer.
            if (index < rows.Count) rows.RemoveRange(index, rows.Count - index);
            live = Append(next, streaming);
            if (live != null)
            {
                live.Begin(snapshot.PendingMessageId, snapshot.PendingSince);
                ShowProgress(live, snapshot, next.Text);
                live.SkipToEnd(); // What was written before this chat opened isn't typed again.
            }
        }
        if (index < rows.Count) rows.RemoveRange(index, rows.Count - index);
        if (follow) Reader.ScrollToEnd();
    }

    static void ShowProgress(LiveReply live, OracleChat snapshot, string text)
    {
        live.Show(text);
        live.Doing(snapshot.ToolStatus, snapshot.NeedsApproval);
        live.Together(snapshot.Turns.LastOrDefault()?.Council);
    }

    // The last letters of a complete reply still appear in order. Then the row becomes
    // the finished message with its actions, in the same place.
    async void FinishRow(StackPanel row, LiveReply live, Turn turn)
    {
        await live.Finish(turn.Text);
        var rows = Messages.Children;
        int at = rows.IndexOf(row);
        if (exiting || at < 0 || !ReferenceEquals(row.Tag, turn)) return;
        Append(turn);
        var finished = rows[^1];
        rows.RemoveAt(rows.Count - 1);
        rows.RemoveAt(at);
        rows.Insert(at, finished);
        if (follow) Reader.ScrollToEnd();
    }

    // If polling ends before a final snapshot, keep the visible partial
    // reply and restore message actions without disturbing older rows.
    void EndSharedProgress(LiveReply? live)
    {
        if (live == null || live.Finishing || Messages.Children.Count == 0 || current.Turns.Count == 0) return;
        int last = Messages.Children.Count - 1;
        if (!live.IsDescendantOf(Messages.Children[last])) return;
        Messages.Children.RemoveAt(last);
        Append(current.Turns[^1]);
        if (follow) Reader.ScrollToEnd();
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
    static readonly Regex InlineMarkup = new(
        @"\*\*([^*\n]+)\*\*|\x60([^\x60\n]+)\x60|(?<!\w)\*([^*\n]+)\*(?!\w)" +
        @"|(?<!!)\[(?<title>[^\]\n]{1,300})\]\((?<link>(?i:https://)[^\s<>""()]{1,2048})\)" +
        @"|(?<![\w@/])(?<!\]\()(?<bare>(?i:https://)[^\s<>""\[\]()]{1,2048})(?![^\s<>""\[\]()])",
        RegexOptions.CultureInvariant, TimeSpan.FromMilliseconds(75));

    // No navigation URI on the document. Only the shared confirmation below
    // can open a link, and it shows the address, not a model-generated title.
    static bool LinkTarget(string address, out string destination)
    {
        destination = "";
        if (!OracleService.External(address) || address.Contains('\\') ||
            address.Any(char.IsWhiteSpace) || !address.StartsWith("https://", StringComparison.OrdinalIgnoreCase))
            return false;
        try
        {
            string decoded = Uri.UnescapeDataString(address);
            if (Privacy.Secret(address) || Privacy.Secret(decoded) || decoded.Any(ch =>
                char.IsControl(ch) || ch is '\u2028' or '\u2029' ||
                char.GetUnicodeCategory(ch) == System.Globalization.UnicodeCategory.Format)) return false;
            var uri = new Uri(address);
            string host = uri.IdnHost.TrimEnd('.');
            if (!host.Contains('.') || host.EndsWith(".local", StringComparison.OrdinalIgnoreCase) ||
                host.EndsWith(".localhost", StringComparison.OrdinalIgnoreCase) ||
                host.EndsWith(".internal", StringComparison.OrdinalIgnoreCase) ||
                host.EndsWith(".home.arpa", StringComparison.OrdinalIgnoreCase)) return false;
            destination = new UriBuilder(uri) { Host = host }.Uri.AbsoluteUri;
            return OracleService.External(destination);
        }
        catch (UriFormatException) { return false; }
    }

    void OpenReference(string address) => OpenReference(address, this);
    void OpenReference(string address, Window over)
    {
        if (exiting || !LinkTarget(address, out string target) ||
            !Sheet.Confirm(over, "Open in your browser?", target, "Open")) return;
        try { Process.Start(new ProcessStartInfo(target) { UseShellExecute = true }); }
        catch { SetStatus("Could not open your browser.", true); }
    }

    // Bound work per answer. After the budget is used up, keep the original
    // text selectable, including any remaining fences.
    sealed class FormatBudget
    {
        internal int Lines = 250, Marks = 512, Cells = 192, Links = 32;
    }

    static string[]? RowCells(string row)
    {
        string text = row.Trim();
        if (!text.Contains('|')) return null;
        int start = text.StartsWith('|') ? 1 : 0;
        List<string> cells = [];
        bool inCode = false;
        for (int i = start; i < text.Length; i++)
        {
            if (text[i] == '\\') { i++; continue; }
            if (text[i] == '\x60') inCode = !inCode;
            if (inCode || text[i] != '|') continue;
            cells.Add(text[start..i].Trim().Replace("\\|", "|"));
            if (cells.Count > 8) return null;
            start = i + 1;
        }
        if (start < text.Length) cells.Add(text[start..].Trim().Replace("\\|", "|"));
        return cells.Count is >= 2 and <= 8 && !inCode ? cells.ToArray() : null;
    }

    static TextAlignment[]? AlignmentRow(string row, int columns)
    {
        if (RowCells(row) is not { } cells || cells.Length != columns) return null;
        var result = new TextAlignment[columns];
        for (int i = 0; i < cells.Length; i++)
        {
            var value = cells[i].AsSpan();
            bool left = value.StartsWith(":"), right = value.EndsWith(":");
            if (left) value = value[1..];
            if (right && !value.IsEmpty) value = value[..^1];
            if (value.Length < 3 || value.IndexOfAnyExcept('-') >= 0) return null;
            result[i] = !right ? TextAlignment.Left : left ? TextAlignment.Center : TextAlignment.Right;
        }
        return result;
    }

    FrameworkElement Prose(string text, FormatBudget budget)
    {
        if (text.Length > 48_000 || (budget.Lines -= text.Count(c => c == '\n') + 1) < 0) return Selectable(text);
        var doc = new FlowDocument
        {
            PagePadding = new Thickness(0),
            FontFamily = (FontFamily)FindResource("Face"),
            FontSize = options.TextSize,
            Foreground = B("Ink"),
            LineHeight = options.TextSize * 1.5
        };
        bool interactive = false;
        bool Inlines(Paragraph para, string line)
        {
            int pos = 0;
            foreach (Match m in InlineMarkup.Matches(line))
            {
                if (--budget.Marks < 0) return false;
                if (m.Index > pos) para.Inlines.Add(new Run(line[pos..m.Index]));
                if (m.Groups[1].Success) para.Inlines.Add(new Run(m.Groups[1].Value) { FontWeight = FontWeights.Bold });
                else if (m.Groups[2].Success) para.Inlines.Add(new Run(m.Groups[2].Value)
                {
                    FontFamily = (FontFamily)FindResource("Mono"),
                    Foreground = B("Mint"),
                    Background = B("Raised")
                });
                else if (m.Groups[3].Success) para.Inlines.Add(new Run(m.Groups[3].Value) { FontStyle = FontStyles.Italic });
                else
                {
                    bool bare = m.Groups["bare"].Success;
                    string address = bare ? m.Value.TrimEnd('.', ',', ';', ':', '!', '?') : m.Groups["link"].Value;
                    if (budget.Links > 0 && LinkTarget(address, out string url))
                    {
                        budget.Links--;
                        interactive = true;
                        var link = new Hyperlink(new Run(bare ? address : m.Groups["title"].Value))
                        {
                            Foreground = B("Mint"), ToolTip = url, Focusable = true,
                            TextDecorations = TextDecorations.Underline
                        };
                        AutomationProperties.SetHelpText(link, url);
                        link.Click += (_, _) => OpenReference(url);
                        para.Inlines.Add(link);
                        if (bare && m.Length > address.Length) para.Inlines.Add(new Run(m.Value[address.Length..]));
                    }
                    else para.Inlines.Add(new Run(m.Value));
                }
                pos = m.Index + m.Length;
            }
            if (pos < line.Length) para.Inlines.Add(new Run(line[pos..]));
            return true;
        }

        try
        {
            bool gap = false;
            var lines = text.Replace("\r\n", "\n").Split('\n');
            for (int index = 0; index < lines.Length; index++)
            {
                var line = lines[index].TrimEnd();
                if (line.Length == 0) { gap = true; continue; }
                if (index + 1 < lines.Length && RowCells(line) is { } heads &&
                    AlignmentRow(lines[index + 1], heads.Length) is { } align)
                {
                    var table = new Table { CellSpacing = 0, Margin = new Thickness(0, gap ? 12 : 5, 0, 7) };
                    var rows = new TableRowGroup();
                    table.RowGroups.Add(rows);
                    foreach (var _ in heads) table.Columns.Add(new TableColumn { Width = new GridLength(1, GridUnitType.Star) });
                    index++; // Skip the separator row.
                    string[] fields = heads;
                    while (true)
                    {
                        if ((budget.Cells -= fields.Length) < 0) return Selectable(text);
                        bool header = rows.Rows.Count == 0;
                        var row = new TableRow { Background = B(header ? "Raised" : "Panel") };
                        rows.Rows.Add(row);
                        for (int j = 0; j < fields.Length; j++)
                        {
                            var p = new Paragraph { Margin = new Thickness(0), TextAlignment = align[j] };
                            if (header) { p.FontWeight = FontWeights.SemiBold; p.Foreground = B("Mint"); }
                            if (!Inlines(p, fields[j])) return Selectable(text);
                            row.Cells.Add(new TableCell(p)
                            {
                                BorderBrush = B("Edge"), Padding = new Thickness(8, 5, 8, 5),
                                BorderThickness = new Thickness(j == 0 ? 1 : 0, header ? 1 : 0, 1, 1)
                            });
                        }
                        if (index + 1 >= lines.Length || RowCells(lines[index + 1]) is not { } next ||
                            next.Length != heads.Length) break;
                        index++;
                        fields = next;
                    }
                    gap = false;
                    doc.Blocks.Add(table);
                    continue;
                }
                int heading = 0;
                while (heading < line.Length && line[heading] == '#') heading++;
                if (heading > 6 || heading == line.Length || line[heading] != ' ') heading = 0;
                var para = new Paragraph { Margin = new Thickness(0, doc.Blocks.Count == 0 ? 0 : gap ? 13 : heading > 0 ? 8 : 1, 0, 0) };
                gap = false;
                var item = line.TrimStart(' ', '\t');
                if (heading != 0)
                {
                    para.FontSize = options.TextSize + Math.Max(2, 7 - heading * 2);
                    para.FontWeight = FontWeights.SemiBold; para.LineHeight = para.FontSize * 1.4;
                    line = line[(heading + 1)..];
                }
                else if (item.Length >= 2 && item[0] is '-' or '*' or '+' && item[1] == ' ')
                {
                    int spaces = 0;
                    for (int k = 0; k < line.Length - item.Length; k++) spaces += line[k] == '\t' ? 4 : 1;
                    int depth = Math.Min(5, (spaces + 1) / 2);
                    para.Margin = new Thickness(22 + depth * 18, para.Margin.Top + 2, 0, 0);
                    para.TextIndent = -18;
                    para.Inlines.Add(new Run(depth % 2 == 0 ? "•  " : "◦  ") { Foreground = B("Mint") });
                    line = item[2..];
                }
                else if (line.StartsWith("> "))
                {
                    para.BorderThickness = new Thickness(2, 0, 0, 0); para.BorderBrush = B("Mint");
                    para.Padding = new Thickness(12, 0, 0, 0); para.Foreground = B("Soft"); line = line[2..];
                }
                if (!Inlines(para, line)) return Selectable(text);
                doc.Blocks.Add(para);
            }
        }
        catch (RegexMatchTimeoutException) { return Selectable(text); }
        return new RichTextBox(doc)
        {
            IsReadOnly = true,
            IsUndoEnabled = false,
            IsDocumentEnabled = interactive,
            IsReadOnlyCaretVisible = false,
            BorderThickness = new Thickness(0),
            Padding = new Thickness(0),
            Background = Brushes.Transparent,
            Foreground = B("Ink"),
            HorizontalScrollBarVisibility = ScrollBarVisibility.Disabled,
            VerticalScrollBarVisibility = ScrollBarVisibility.Disabled
        };
    }
    // Keep the action name as Content. The template tracks Read aloud / Stop
    // reading automatically and the same label is available to screen readers.
    static DataTemplate MessageGlyphs()
    {
        var glyph = new FrameworkElementFactory(typeof(TextBlock));
        glyph.SetValue(TextBlock.FontFamilyProperty, new FontFamily("Segoe Fluent Icons, Segoe MDL2 Assets"));
        glyph.SetValue(TextBlock.FontSizeProperty, 15d);
        var style = new Style(typeof(TextBlock));
        foreach (var (name, character) in new[] {
            ("Copy", "\uE8C8"), ("Reuse", "\uE70F"), ("Branch", "\uE8AD"),
            ("Read aloud", "\uE767"), ("Stop reading", "\uE71A"), ("Retry", "\uE72C"), ("Older version", "\uE76B"), ("Newer version", "\uE76C") })
        {
            var trigger = new DataTrigger { Binding = new Binding(), Value = name };
            trigger.Setters.Add(new Setter(TextBlock.TextProperty, character));
            style.Triggers.Add(trigger);
        }
        glyph.SetValue(StyleProperty, style);
        return new DataTemplate { VisualTree = glyph };
    }
    readonly DataTemplate messageGlyphs = MessageGlyphs();
    Button Copy(string text, bool code = false) => ActionButton("Copy", code ? "Copy code" : "Copy message", _ =>
    {
        try { Clipboard.SetText(text); SetStatus("Copied."); }
        catch { SetStatus("Clipboard is busy.", true); }
    });
    Button ActionButton(string label, string hint, Action<Button> action)
    {
        var btn = new Button
        {
            Content = label, ContentTemplate = messageGlyphs, Style = (Style)FindResource("Quiet"),
            Width = 34, Height = 32, MinHeight = 32, Padding = new Thickness(0), Margin = new Thickness(0, 0, 2, 0),
            HorizontalContentAlignment = HorizontalAlignment.Center, Focusable = true, IsTabStop = true,
            BorderThickness = new Thickness(1), BorderBrush = Brushes.Transparent,
            ToolTip = new ToolTip
            {
                Content = hint, Foreground = B("Ink"), Background = B("Raised"), BorderBrush = B("Edge"),
                FontSize = 13, Padding = new Thickness(10, 6, 10, 6)
            }
        };
        btn.SetBinding(AutomationProperties.NameProperty, new Binding(nameof(Button.Content)) { Source = btn });
        AutomationProperties.SetHelpText(btn, hint);
        ToolTipService.SetInitialShowDelay(btn, 300);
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
        if (turn.MorePhotos.Length > 0) SetStatus("Only the first photo is in your draft. A message from here takes one.", true);
    }
    // The same formatting for a finished reply and for each finished part of one being written.
    void AddFormatted(Panel content, string text, FormatBudget budget)
    {
        const int MaxCards = 64;
        string[] chunks = text.Split(new[] { "\x60\x60\x60" }, MaxCards * 2 + 1, StringSplitOptions.None);
        for (int i = 0; i < chunks.Length; i++)
        {
            if (i % 2 == 0)
            {
                var part = chunks[i].Trim('\n', '\r');
                if (part != "") content.Children.Add(i == MaxCards * 2 ? Selectable(part) : Prose(part, budget));
            }
            else
            {
                string snippet = chunks[i];
                int newline = snippet.IndexOf('\n');
                string language = "";
                if (newline is >= 0 and <= 25 && Regex.IsMatch(snippet[..newline], @"^[\w+.#-]*\s*$"))
                {
                    language = snippet[..newline].Trim();
                    snippet = snippet[(newline + 1)..];
                }
                var panel = new StackPanel();
                var header = new DockPanel();
                var copy = Copy(snippet, true);
                DockPanel.SetDock(copy, Dock.Right);
                header.Children.Add(copy);
                header.Children.Add(new TextBlock
                {
                    Text = language.Length == 0 ? "Code" : language, Foreground = B("Mint"),
                    VerticalAlignment = VerticalAlignment.Center, TextTrimming = TextTrimming.CharacterEllipsis,
                    FontSize = 13, FontWeight = FontWeights.SemiBold
                });
                panel.Children.Add(new Border
                {
                    Background = B("Raised"), Padding = new Thickness(16, 2, 4, 2),
                    CornerRadius = new CornerRadius(12, 12, 0, 0), Child = header
                });
                var code = Selectable(snippet.TrimEnd('\r', '\n'), true);
                code.Margin = new Thickness(15, 12, 15, 15);
                panel.Children.Add(code);
                content.Children.Add(new Border
                {
                    Background = B("Panel"),
                    BorderBrush = B("Edge"),
                    BorderThickness = new Thickness(1),
                    CornerRadius = new CornerRadius(13),
                    Margin = new Thickness(0, 12, 0, 12),
                    Child = panel
                });
            }
        }
    }
    LiveReply? Append(Turn turn, bool waiting = false)
    {
        bool mine = turn.Role == "user";
        var outer = new StackPanel { Margin = new Thickness(0, 5, 0, mine ? 12 : 19), Tag = turn };
        StackPanel content = mine ? new StackPanel() : new ReplyBody(B("Mint"), (FontFamily)FindResource("Face"));
        AutomationProperties.SetName(content, mine ? "Your message" : "Oracle reply");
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
        if (mine && turn.MorePhotos.Length > 0)
        {
            // From a phone or Mac: the others, small, below the first.
            var others = new WrapPanel { HorizontalAlignment = HorizontalAlignment.Right, Margin = new Thickness(0, 0, 0, 9), MaxWidth = 290 };
            for (int i = 0; i < turn.MorePhotos.Length; i++)
            {
                if (Picture(turn.MorePhotos[i], 190) is not { } small) continue;
                var photo = new Image
                {
                    Source = small, StretchDirection = StretchDirection.DownOnly, MaxHeight = 84, MaxWidth = 90, Margin = new Thickness(5, 0, 0, 5)
                };
                AutomationProperties.SetName(photo, $"Attached picture {i + 2} of {turn.MorePhotos.Length + 1}");
                others.Children.Add(photo);
            }
            content.Children.Add(others);
        }
        LiveReply? live = null;
        if (waiting)
        {
            live = new LiveReply(this);
            content.Children.Add(live);
        }
        else if (mine)
        {
            var message = Selectable(turn.Text);
            message.Foreground = SystemParameters.HighContrast ? B("Ink") : BubbleInk;
            content.Children.Add(message);
        }
        else
        {
            AddReply(content, turn);
        }
        if (turn.Sources is { Length: > 0 })
        {
            int number = 0;
            foreach (var source in turn.Sources)
            {
                if (!LinkTarget(source.Address, out string url)) continue;
                var uri = new Uri(url);
                var link = new Button
                {
                    Style = (Style)FindResource("Quiet"),
                    Content = new TextBlock { Text = $"[{++number}]   {uri.Host}   ·   {source.Title}", TextTrimming = TextTrimming.CharacterEllipsis },
                    HorizontalContentAlignment = HorizontalAlignment.Left,
                    Foreground = B("Mint"),
                    ToolTip = url
                };
                link.Click += (_, _) => OpenReference(url);
                content.Children.Add(link);
            }
        }
        if (mine) outer.Children.Add(new Border
        {
            HorizontalAlignment = HorizontalAlignment.Right,
            Background = SystemParameters.HighContrast ? B("Panel") : BubbleFill,
            BorderBrush = SystemParameters.HighContrast ? B("Ink") : BubbleEdge,
            BorderThickness = new Thickness(1),
            MaxWidth = 575,
            CornerRadius = new CornerRadius(19, 19, 5, 19),
            Padding = new Thickness(16, 11, 16, 13),
            Child = content
        });
        else
        {
            content.MinHeight = 32;
            if (content.Children.Count > 0 && content.Children[0] is FrameworkElement first)
                first.Margin = new Thickness(first.Margin.Left, 31, first.Margin.Right, first.Margin.Bottom);
            outer.Children.Add(content);
        }
        if (!waiting)
        {
            if (!mine && !UsingService && (turn.Omitted > 0 || turn.Partial && !string.IsNullOrWhiteSpace(turn.Reason)))
            {
                string omitted = turn.Omitted == 1 ? "One older message was left out to fit the model." :
                    turn.Omitted > 1 ? $"{turn.Omitted:N0} older messages were left out to fit the model." : "";
                outer.Children.Add(new TextBlock
                {
                    Text = string.Join("  ", new[] { turn.Partial ? turn.Reason : "", omitted }.Where(s => !string.IsNullOrEmpty(s))),
                    Foreground = B(turn.Partial ? "Warn" : "Soft"), TextWrapping = TextWrapping.Wrap,
                    Margin = new Thickness(4, 8, 4, 1), FontSize = 13, MaxWidth = 710
                });
            }
            if (!mine && UsingService && !turn.InProgress)
                foreach (var note in ReplyNotes(turn)) outer.Children.Add(note);
            if (!mine && UsingService && turn.Council != null) outer.Children.Add(new CouncilView(this, turn.Council));
            if (!mine && UsingService && !turn.InProgress && (turn.Activity != null || turn.Partial && turn.Council == null))
                outer.Children.Add(ActivityView(turn.Activity ?? new ReplyActivity([], 0, 0, 0), turn.Partial));
            var actions = new WrapPanel
            {
                HorizontalAlignment = mine ? HorizontalAlignment.Right : HorizontalAlignment.Left,
                Margin = new Thickness(0, 4, 0, 1)
            };
            if (turn.Version is { } version && UsingService)
            {
                var older = ActionButton("Older version", "Older version", _ => ChangeVersion(version, -1));
                var newer = ActionButton("Newer version", "Newer version", _ => ChangeVersion(version, 1));
                older.IsEnabled = version.Index > 0; newer.IsEnabled = version.Index < version.Count - 1;
                var place = new TextBlock
                {
                    Text = $"{version.Index + 1} / {version.Count}", Foreground = B("Soft"), FontSize = 13,
                    VerticalAlignment = VerticalAlignment.Center, Margin = new Thickness(1, 0, 3, 0)
                };
                AutomationProperties.SetName(place, $"Version {version.Index + 1} of {version.Count}");
                actions.Children.Add(older); actions.Children.Add(place); actions.Children.Add(newer);
            }
            actions.Children.Add(Copy(turn.Text));
            if (mine && !current.Earlier && !current.Archived) actions.Children.Add(ActionButton("Reuse", "Edit this message and any photo in your draft", _ => Reuse(turn)));
            else if (!mine)
            {
                actions.Children.Add(ActionButton("Read aloud", "Read aloud  ·  Esc to stop", button => Speak(button, turn.Text)));
                if ((!UsingService || current.ServiceId is { Length: > 0 }) && !current.Earlier && !current.Archived && ReferenceEquals(turn, current.Turns.LastOrDefault()))
                    actions.Children.Add(ActionButton("Retry", "Replace this reply with a new answer", b => RetryReply(b, new RoutedEventArgs())));
            }
            if (!current.Temporary) actions.Children.Add(ActionButton("Branch", "Branch into a new chat from this message", _ => Branch(current.Turns.FindIndex(t => ReferenceEquals(t, turn)))));
            if (!mine)
            {
                string timing = turn.Seconds > 0 ? $"{turn.Seconds:0.0}s   ·   " : "";
                string state = turn.InProgress && UsingService ? "In progress" : turn.Truncated ? "Reply limit" :
                    turn.Partial ? (UsingService || !string.IsNullOrEmpty(turn.Reason) ? "Incomplete" : "Stopped") : "";
                actions.Children.Add(new TextBlock
                {
                    Text = timing + turn.Model + (turn.Model.Length > 0 && state.Length > 0 ? "   ·   " : "") + state,
                    ToolTip = turn.Model,
                    TextTrimming = TextTrimming.CharacterEllipsis,
                    MaxWidth = 265,
                    Margin = new Thickness(8, 0, 0, 0),
                    VerticalAlignment = VerticalAlignment.Center,
                    Foreground = B(turn.InProgress && UsingService ? "Mint" : turn.Truncated || turn.Partial ? "Warn" : "Soft"),
                    FontSize = 12
                });
            }
            outer.Children.Add(actions);
        }
        Messages.Children.Add(outer);
        return live;
    }
    // Why a reply ended early and what Oracle itself says about it, under the reply on every device.
    internal TextBlock[] ReplyNotes(Turn turn) =>
        new[] { turn.Ended }.Concat(turn.Notes).Where(line => line.Length > 0).Select(line =>
        {
            var note = new TextBlock
            {
                Text = line, Foreground = B(line == "You stopped this reply." ? "Soft" : "Warn"), TextWrapping = TextWrapping.Wrap,
                Margin = new Thickness(4, 8, 4, 1), FontSize = 14, MaxWidth = 710, HorizontalAlignment = HorizontalAlignment.Left
            };
            AutomationProperties.SetAutomationId(note, "ReplyNote");
            return note;
        }).ToArray();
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
