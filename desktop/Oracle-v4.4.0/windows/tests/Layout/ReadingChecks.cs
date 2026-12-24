using System.IO;
using System.Reflection;
using System.Windows;
using System.Windows.Controls;
using System.Windows.Documents;
using System.Windows.Input;
using System.Windows.Media;
using System.Windows.Media.Imaging;
using OracleWindows;

internal static class ReadingChecks
{
    internal static void Run(string? output)
    {
        if (Application.Current is not App { LayoutOnly: true }) throw new InvalidOperationException("Offscreen host required.");
        var folder = Directory.CreateTempSubdirectory("oracle-reading-");
        try
        {
            var db = new Workspace(folder.FullName);
            var w = new MainWindow(db);
            const BindingFlags flags = BindingFlags.Instance | BindingFlags.NonPublic;
            FieldInfo Field(string name) => typeof(MainWindow).GetField(name, flags)!;
            using var gateway = (Gateway)Field("api").GetValue(w)!;
            using var server = (LocalServer)Field("owned").GetValue(w)!;
            void Check(bool pass, string detail)
            {
                if (!pass) throw new Exception("Reading view failed: " + detail);
            }
            void Arrange(int width = 1280, int height = 800)
            {
                w.Surface.Measure(new Size(width, height));
                w.Surface.Arrange(new Rect(0, 0, width, height));
                w.Surface.UpdateLayout();
                Check(!w.IsLoaded && !w.IsVisible, "window stayed offscreen");
            }
            void Click(Button button) => button.RaiseEvent(new RoutedEventArgs(Button.ClickEvent, button));
            void Open(Conversation conversation) => typeof(MainWindow).GetMethod("OpenConversation", flags)!.Invoke(w, [conversation]);
            static bool Hidden(params UIElement[] controls) => controls.All(c => c.Visibility == Visibility.Collapsed);
            static bool Shown(params UIElement[] controls) => controls.All(c => c.Visibility == Visibility.Visible);
            const ModifierKeys ctrl = ModifierKeys.Control;
            const ModifierKeys none = ModifierKeys.None;
            const string draft = "How would you adapt this for a handheld shot?";
            const string model = "Gemma 4 E4B";
            var chat = new Conversation
            {
                Title = "Photographing the shoreline", Search = false, Draft = draft,
                Turns = [
                    new("user", "How do I capture the movement of a wave without losing its shape?"),
                    new("assistant", "## Leave a little texture in the water\n\n" +
                        "Start at **1/8 second** with your camera on a tripod. Look for a rock or a strip of wet sand to give the moving water a sharp edge to flow around.\n\n" +
                        "- Try **1/30 second** to keep individual drops visible.\n" +
                        "- Try **1/2 second** for longer ribbons of foam.\n\n" +
                        "Take one frame as the wave comes in and another as it recedes. The second often gives you cleaner lines.", model, Seconds: 2.4)]
            };
            db.Save(chat);
            w.Models.ItemsSource = new Model[] { new("sample", model) };
            w.Models.SelectedIndex = 0;
            Field("loaded").SetValue(w, true);
            // Formatting never runs markup from the network. Links have no
            // NavigateUri; only the application's confirmation path can open one.
            StackPanel ShowReply(string answer)
            {
                Open(new Conversation { Title = "Shoreline guide", Search = false,
                    Turns = [new("assistant", answer, model)] });
                return (StackPanel)((StackPanel)w.Messages.Children[^1]).Children[0];
            }
            var guide = ShowReply("## Choosing a shutter speed\n\n" +
                "| Light | Shutter | Result |\n| :--- | ---: | :---: |\n" +
                "| Bright | **1/30** | Details |\n| Shade | 1/8 | Soft \\| clear |\n\n" +
                "- Choose a focal point\n  - Include a rock\n    * Avoid spray\n\n" +
                "[Read the guide](https://example.org/guide) or see https://example.org/help.");
            Arrange();
            var prose = (RichTextBox)guide.Children[0];
            var table = prose.Document.Blocks.OfType<Table>().Single();
            Check(table.RowGroups.Count == 1, "one table row group");
            var tableRows = table.RowGroups[0].Rows;
            Check(table.Columns.Count == 3 && tableRows.Count == 3 && tableRows[2].Cells.Count == 3 &&
                ((Paragraph)tableRows[1].Cells[1].Blocks.FirstBlock).TextAlignment == TextAlignment.Right &&
                ((Paragraph)tableRows[1].Cells[2].Blocks.FirstBlock).TextAlignment == TextAlignment.Center &&
                new TextRange(tableRows[2].Cells[2].ContentStart, tableRows[2].Cells[2].ContentEnd).Text.Contains("Soft | clear"),
                "table headings, alignment and escaped separators");
            var paragraphs = prose.Document.Blocks.OfType<Paragraph>().ToArray();
            Check(paragraphs.Length == 5 && paragraphs[1].Margin.Left < paragraphs[2].Margin.Left &&
                paragraphs[2].Margin.Left < paragraphs[3].Margin.Left, "nested bullet indentation");
            var links = paragraphs[^1].Inlines.OfType<Hyperlink>().ToArray();
            Check(prose.IsReadOnly && prose.IsDocumentEnabled && links.Length == 2 && links.All(l => l.NavigateUri == null) &&
                (string)links[0].ToolTip == "https://example.org/guide" && (string)links[1].ToolTip == "https://example.org/help",
                "read-only WPF links use a separate confirmation path and trim punctuation");
            Layout.Save(w.Surface, 1280, 800, "reply-table", output);
            Arrange(486, 630);
            Check(prose.ActualWidth > 200 && prose.ActualWidth < 486 && prose.ActualHeight > 100, "compact table fits");
            Layout.Save(w.Surface, 486, 630, "reply-table", output);
            var inert = ShowReply("[Local](https://localhost/a) [Path](file:///example) [Host](https://local.example.local) " +
                "[User](https://user@example.org) [Address](https://10.0.0.1) [Port](https://example.org:9000/a) " +
                "[Unsafe](https://example.org/a%0D%0A) [Cleartext](http://example.org/) \x60https://example.org/code\x60");
            var plain = (RichTextBox)inert.Children[0];
            Check(!plain.IsDocumentEnabled && !plain.Document.Blocks.OfType<Paragraph>()
                .SelectMany(p => p.Inlines.OfType<Hyperlink>()).Any(), "unsafe links and inline code stay inert");
            string Blocks(int count) => string.Join("\n", Enumerable.Range(1, count)
                .Select(n => $"\u0060\u0060\u0060cs\nsample {n}\n\u0060\u0060\u0060"));
            var many = ShowReply(Blocks(25));
            Check(many.Children.OfType<Border>().Count() == 25, "format more than 22 fenced code blocks");
            var excess = ShowReply(Blocks(70));
            Check(excess.Children.OfType<Border>().Count() == 64 && excess.Children[^1] is TextBox rest &&
                rest.Text.Contains("sample 70"), "excess blocks keep their full text with bounded controls");
            var oversized = ShowReply(new string('A', 49000));
            Check(oversized.Children[0] is TextBox { Text.Length: 49000 }, "very long text stays selectable");
            Console.WriteLine("Reading view passed table, nested list, HTTPS link and fenced code checks.");
            Open(chat);
            Arrange();
            Check(Shown(w.SideBar, w.FocusButton, w.Actions, w.Rename, w.Retry) && Hidden(w.LeaveFocus), "initial wide view");
            Check(w.HandleViewKey(Key.F11, none) && w.HandleViewKey(Key.F11, none, true), "F11 handled without repeating");
            Arrange();
            Check(Hidden(w.SideBar, w.SidebarToggle, w.Actions, w.FocusButton, w.Refresh, w.HeaderDivider, w.Pin,
                w.Rename, w.Retry, w.WorkspaceButton, w.Rain, w.Ambient, w.QuickLabel), "focus removes distractions");
            Check(Shown(w.LeaveFocus, w.QuickButton, w.ComposeArea, w.ThreadView) && w.Stage.IsEnabled &&
                w.Send.IsEnabled && !w.Draft.IsReadOnly && w.Draft.Text == draft && w.Web.IsChecked == false,
                "focus keeps draft, search preference, message box and actions");
            if (output != null)
            {
                var bitmap = new RenderTargetBitmap(1280, 800, 96, 96, PixelFormats.Pbgra32);
                bitmap.Render(w.Surface);
                var png = new PngBitmapEncoder();
                png.Frames.Add(BitmapFrame.Create(bitmap));
                using var file = File.Create(Path.Combine(output, "focus-1280.png"));
                png.Save(file);
            }

            Arrange(530, 540);
            Arrange();
            Check(Hidden(w.SideBar) && w.HandleViewKey(Key.Escape, none) && Shown(w.SideBar) &&
                !w.HandleViewKey(Key.Escape, none), "resize preserves focus and Escape restores sidebar");
            Arrange();
            Click(w.SidebarToggle);
            Click(w.FocusButton);
            Check(Shown(w.LeaveFocus) && Hidden(w.SideBar), "enter focus from hidden sidebar");
            Click(w.LeaveFocus);
            Check(Hidden(w.SideBar, w.LeaveFocus) && Shown(w.SidebarToggle), "hidden sidebar stays hidden");
            Click(w.SidebarToggle);
            Check(w.HandleViewKey(Key.F11, none), "focus before zoom");
            w.Draft.Select(4, 5);
            void Zoom(Key key, int expected, ModifierKeys modifiers = ctrl)
            {
                Check(w.HandleViewKey(key, modifiers) && w.Draft.FontSize == expected, "zoom " + key);
                Check(chat.Draft == draft && w.Draft.Text == draft && w.Draft.SelectionStart == 4 &&
                    w.Draft.SelectionLength == 5 && w.Send.IsEnabled && Hidden(w.SideBar, w.Rain), "zoom preserves editing");
            }
            Check(!w.HandleViewKey(Key.OemPlus, none) && !w.HandleViewKey(Key.D0, ModifierKeys.Alt), "plain keys pass through");
            Zoom(Key.OemPlus, 18);
            Zoom(Key.OemPlus, 19, ctrl | ModifierKeys.Shift);
            Check(w.HandleViewKey(Key.Add, ctrl, true) && w.Draft.FontSize == 19, "held key does not repeat");
            Zoom(Key.OemMinus, 18);
            Zoom(Key.D0, 17);
            Zoom(Key.Add, 18);
            Zoom(Key.Subtract, 17);
            Zoom(Key.Subtract, 16);
            Check(db.Settings().TextSize == 16, "saved zoom preference");
            Zoom(Key.NumPad0, 17);
            Check(db.Settings().TextSize == 17 && db.History().Single().Draft == "", "default size restored without saving draft");
            using (var busy = new CancellationTokenSource())
            {
                Field("operation").SetValue(w, busy);
                Check(!w.HandleViewKey(Key.Escape, none) && Shown(w.LeaveFocus), "Escape reserved for active work");
                Zoom(Key.OemPlus, 17);
                Field("operation").SetValue(w, null);
            }

            var temporary = new Conversation { Temporary = true, Search = false };
            Open(temporary);
            for (int i = 0; i < 6; i++) w.HandleViewKey(Key.Subtract, ctrl);
            Check(w.Draft.FontSize == 13, "minimum font size");
            for (int i = 0; i < 15; i++) w.HandleViewKey(Key.Add, ctrl);
            Check(w.Draft.FontSize == 26 && db.Settings().TextSize == 17, "maximum size without persisting temporary zoom");
            w.HandleViewKey(Key.D0, ctrl);
            int max = w.Draft.MaxLength;
            w.Draft.Text = new string('x', max - 2001);
            Check(Hidden(w.DraftLength), "draft counter stays quiet");
            w.Draft.Text += "x";
            Check(Shown(w.DraftLength) && w.DraftLength.Text.Contains(2000.ToString("N0")), "counter threshold");
            w.Draft.Text = new string('x', max - 9);
            Check(w.DraftLength.Text.Contains('9') && w.DraftLength.Foreground == w.FindResource("Warn"), "near limit warning");
            w.Draft.Text += "123456789";
            Check(w.DraftLength.Text.Contains("full") && temporary.Draft.Length == max, "draft at capacity");
            w.Draft.Clear();
            Check(Hidden(w.DraftLength) && Shown(w.Placeholder) && !w.Send.IsEnabled, "empty composer reset");
            w.HandleViewKey(Key.Add, ctrl);
            Check(w.Draft.FontSize == 18, "temporary size was applied");
            Open(chat);
            Check(w.Draft.FontSize == 17 && db.Settings().TextSize == 17, "leaving temporary chat restores the saved text size");
            Check(w.Draft.Text == draft && w.Send.IsEnabled && w.Messages.Children.Count == 2, "return to saved draft");
            Console.WriteLine("Reading view passed focus, keyboard, zoom and composer checks.");
        }
        finally
        {
            foreach (var file in folder.GetFiles()) file.Delete();
            folder.Delete();
        }
    }
}
