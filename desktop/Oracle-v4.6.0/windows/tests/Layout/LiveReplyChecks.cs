using System.IO;
using System.Reflection;
using System.Windows;
using System.Windows.Controls;
using System.Windows.Documents;
using System.Windows.Interop;
using System.Windows.Media;
using System.Windows.Threading;

namespace OracleWindows;

// A reply while it is written: the changing words and the clock, letters at an even pace, and the
// choice between Ask, Auto and Bypass. The moving part runs in a window that is never shown.
internal static class LiveReplyChecks
{
    const BindingFlags Private = BindingFlags.Instance | BindingFlags.NonPublic;
    const string Text = "## Lighthouses\n\nThe **first** one stands at the south end.\n\n- One light\n- Two keepers\n\n" +
        "```python\nprint('light')\n```\n\n| Place | Height |\n|---|---|\n| South | 31 m |\n| North | 28 m |\n\nBoth are open in summer 👩‍🚀.";
    static void Check(bool valid, string what) { if (!valid) throw new Exception("Live reply check failed: " + what); }

    static string Plain(DependencyObject node)
    {
        if (node is UIElement { Visibility: not Visibility.Visible }) return "";
        string own = node switch
        {
            TextBox box => box.Text,
            RichTextBox rich => new TextRange(rich.Document.ContentStart, rich.Document.ContentEnd).Text,
            TextBlock block => new TextRange(block.ContentStart, block.ContentEnd).Text,
            _ => ""
        };
        if (own != "" || node is TextBox or RichTextBox or TextBlock) return own;
        foreach (var child in LogicalTreeHelper.GetChildren(node).OfType<DependencyObject>()) own += Plain(child);
        return own;
    }
    static string Letters(string text) => string.Concat(text.Where(c => !char.IsWhiteSpace(c)));

    internal static void Run(string? output)
    {
        var frame = new DispatcherFrame();
        Exception? failure = null;
        Dispatcher.CurrentDispatcher.BeginInvoke(new Action(async () =>
        {
            try { await Exercise(output); }
            catch (Exception error) { failure = error; }
            finally { MainWindow.LiveReply.Motion = null; frame.Continue = false; }
        }));
        Dispatcher.PushFrame(frame);
        if (failure != null) throw failure;
    }

    static async Task Exercise(string? output)
    {
        var directory = Directory.CreateTempSubdirectory("oracle-live-");
        try
        {
            var w = new MainWindow(new Workspace(directory.FullName));
            void Set(string name, object? value) => typeof(MainWindow).GetField(name, Private)!.SetValue(w, value);
            Set("loaded", true);
            Still(w);
            await Moving(w);
            Auto(w, Set, output);
            Waiting(w, Set, output);
            Photos(w, output);
            Draw(w, output);
        }
        finally { directory.Delete(true); }
    }

    // Windows animations off: everything received is shown at once and the words don't change.
    static void Still(MainWindow w)
    {
        MainWindow.LiveReply.Motion = false;
        var live = new MainWindow.LiveReply(w);
        live.Begin("m0000001", DateTimeOffset.UtcNow.AddSeconds(-65).ToString("O"));
        Check(live.Words == "Thinking…" && live.Clock is "1 m 5 s" or "1 m 6 s", "a still readout has a clock: " + live.Words + " " + live.Clock);
        live.Doing("Searching the web", false);
        Check(live.Words == "Searching the web" && live.Clock != "", "the current step");
        live.Doing("Waiting for you", true);
        Check(live.Words == "Waiting for you" && live.Clock == "", "no clock while waiting for the person");
        live.Doing("", false);
        foreach (int length in new[] { 1, 9, 14, 30, 60, 90, 120, 150, Text.Length })
        {
            live.Show(Text[..length]);
            Check(live.Shown == Text[..length] && !live.Behind, "no motion shows everything at " + length);
        }
        var finish = live.Finish(Text);
        Check(finish.IsCompletedSuccessfully && live.Words == "", "the end of a still reply");
        string plain = Letters(Plain(live));
        foreach (var part in new[] { "Lighthouses", "Thefirstonestandsatthesouthend.", "Onelight", "Twokeepers", "print('light')", "Height", "28m", "Bothareopeninsummer👩‍🚀." })
            Check(plain.Contains(part) && plain.IndexOf(part, StringComparison.Ordinal) == plain.LastIndexOf(part, StringComparison.Ordinal), "formatted once: " + part);
        Check(!plain.Contains("**") && !plain.Contains("```") && !plain.Contains("##"), "the marks are gone");
        // A retry replaces the text: nothing of the old one stays.
        var again = new MainWindow.LiveReply(w);
        again.Show("First draft.\n\nOld ending");
        again.Show("Second draft.");
        Check(Letters(Plain(again)) == "Seconddraft.", "replaced text: " + Plain(again));
        again.Show("Another text.");
        Check(Letters(Plain(again)) == "Anothertext.", "replaced by text of the same length: " + Plain(again));
    }

    static async Task Moving(MainWindow w)
    {
        MainWindow.LiveReply.Motion = true;
        var live = new MainWindow.LiveReply(w);
        live.Begin("m0000001", DateTimeOffset.UtcNow.ToString("O"));
        using var host = new HwndSource(new HwndSourceParameters("Oracle live reply test") { Width = 700, Height = 500, WindowStyle = unchecked((int)0x80000000) })
        { RootVisual = live };
        for (int i = 0; i < 100 && !live.IsLoaded; i++) await Task.Delay(10);
        Check(live.IsLoaded && live.Words == "Thinking…", "the first word is whole");
        var words = new HashSet<string>();
        var time = System.Diagnostics.Stopwatch.StartNew();
        while (time.ElapsedMilliseconds < 5400) { words.Add(live.Words); await Task.Delay(15); }
        Check(words.Contains("Looking closer…") && words.Count(word => "Looking closer".StartsWith(word.TrimEnd('…')) && word != "") >= 5,
            "the next word is typed: " + string.Join("|", words));
        Check(live.Clock is "5 s" or "6 s", "the clock runs: " + live.Clock);

        // Words arrive in lumps, twelve letters every 80 ms. They appear in small, steady steps.
        var lengths = new List<int>();
        for (int at = 12; at < Text.Length; at += 12)
        {
            live.Show(Text[..at]);
            for (int i = 0; i < 5; i++) { await Task.Delay(16); lengths.Add(live.Shown.Length); }
        }
        var steps = lengths.Distinct().ToList();
        Check(steps.Count >= Text.Length / 12 * 2, $"letters roll out in {steps.Count} steps for {Text.Length / 12} pieces");
        time.Restart();
        await live.Finish(Text).WaitAsync(TimeSpan.FromSeconds(3));
        Check(live.Shown == Text && time.ElapsedMilliseconds < 1000, $"the last letters took {time.ElapsedMilliseconds} ms");
        Check(live.Words == "" && Letters(Plain(live)).EndsWith("👩‍🚀."), "the end");

        // Closing the chat in the middle never leaves the send waiting.
        var closed = new MainWindow.LiveReply(w);
        host.RootVisual = closed;
        for (int i = 0; i < 100 && !closed.IsLoaded; i++) await Task.Delay(10);
        closed.Show(Text);
        var ending = closed.Finish(Text + Text);
        host.RootVisual = null;
        await ending.WaitAsync(TimeSpan.FromSeconds(3));
    }

    static void Auto(MainWindow w, Action<string, object?> set, string? output)
    {
        void Show() => typeof(MainWindow).GetMethod("ShowPermissions", Private)!.Invoke(w, []);
        ServiceModel model = new("fixture", "Fixture", "This PC", "loaded", true, true, 32768, 32768, true, false, "Q4");
        var state = new ServiceToolsState(model, [model], false, false, false, false, "", true, false);
        Show();
        Check(w.PermissionButton.Visibility == Visibility.Collapsed, "a direct chat has no permission mode");
        var chat = new Conversation { Title = "Tidy my notes", ServiceId = "c0ffee00" };
        chat.Turns.Add(new("user", "Sort the notes in my shared folder."));
        chat.Turns.Add(new("assistant", "Done. The notes are in one folder for each month."));
        typeof(MainWindow).GetMethod("OpenConversation", Private)!.Invoke(w, [chat]);
        set("connected", true);
        set("toolsState", state);
        Show();
        Check(w.PermissionButton.Visibility == Visibility.Visible && !w.PermissionButton.IsEnabled &&
            w.PermissionButton.ToolTip is string old && old.Contains("3.7"), "an older service says what it needs");
        foreach (var (mode, label) in new[] { ("ask", "Ask"), ("auto", "Auto"), ("bypass", "Bypass") })
        {
            set("toolsState", state with { Approvals = mode });
            Show();
            Check(w.PermissionButton.IsEnabled && w.PermissionLabel.Text == label, "mode " + mode);
            foreach (int width in new[] { 478, 1280 })
            {
                w.Surface.Measure(new Size(width, 800));
                w.Surface.Arrange(new Rect(0, 0, width, 800));
                w.Surface.UpdateLayout();
                var at = w.PermissionButton.TranslatePoint(new Point(), w.Surface);
                Check(w.PermissionButton.ActualWidth >= 30 && at.X >= 0 && at.X + w.PermissionButton.ActualWidth <= width &&
                    w.Send.TranslatePoint(new Point(), w.Surface).X >= at.X + w.PermissionButton.ActualWidth, $"{label} fits at {width}");
                Layout.Save(w.Surface, width, 800, "permission-" + mode, output);
            }
        }
        Check(w.PaletteActions().Any(action => action.Title == "Permissions: Bypass…"), "the mode is in quick actions");
        set("connected", false);
        Show();
        Check(!w.PermissionButton.IsEnabled && w.PermissionLabel.Text == "Ask", "offline never claims Auto or Bypass");
        set("connected", true);
    }

    // Messages that wait for the reply to end, and what can be done with them.
    static IEnumerable<Image> Pictures(DependencyObject root) => Inside<Image>(root);
    static IEnumerable<Button> Buttons(DependencyObject root) => Inside<Button>(root);
    static IEnumerable<T> Inside<T>(DependencyObject root) where T : DependencyObject
    {
        for (int i = 0; i < VisualTreeHelper.GetChildrenCount(root); i++)
        {
            var child = VisualTreeHelper.GetChild(root, i);
            if (child is T item) yield return item;
            foreach (var nested in Inside<T>(child)) yield return nested;
        }
    }

    static void Photos(MainWindow w, string? output)
    {
        var bitmap = new System.Windows.Media.Imaging.RenderTargetBitmap(240, 180, 96, 96, System.Windows.Media.PixelFormats.Pbgra32);
        var encoder = new System.Windows.Media.Imaging.JpegBitmapEncoder();
        encoder.Frames.Add(System.Windows.Media.Imaging.BitmapFrame.Create(bitmap));
        using var bytes = new System.IO.MemoryStream();
        encoder.Save(bytes);
        string picture = Privacy.ImagePrefix + Convert.ToBase64String(bytes.ToArray());
        var chat = new Conversation { Title = "Holiday photos", ServiceId = "c0ffee01", Turns =
            [new Turn("user", "Which one is the lighthouse?", Image: picture) { MorePhotos = [picture, picture, picture, "broken"] },
             new Turn("assistant", "The second one.") { Version = new("a0000001", 0, 2) }] };
        typeof(MainWindow).GetMethod("OpenConversation", Private)!.Invoke(w, [chat]);
        foreach (int width in new[] { 478, 1280 })
        {
            w.Surface.Measure(new Size(width, 800));
            w.Surface.Arrange(new Rect(0, 0, width, 800));
            w.Surface.UpdateLayout();
            var small = Pictures(w.Messages).Where(i => System.Windows.Automation.AutomationProperties.GetName(i).StartsWith("Attached picture ")).ToArray();
            Check(small.Length == 3 && small.All(i => i.ActualWidth is > 40 and <= 90), "the other photos are small, at " + width);
            var switches = Buttons(w.Messages).Where(b => b.Content is "Older version" or "Newer version").ToArray();
            Check(switches is [{ IsEnabled: false }, { IsEnabled: true }], "two versions, the older one shown, at " + width);
            Layout.Save(w.Surface, width, 800, "message-photos", output);
        }
    }

    static void Waiting(MainWindow w, Action<string, object?> set, string? output)
    {
        var chat = (Conversation)typeof(MainWindow).GetField("current", Private)!.GetValue(w)!;
        void Show() => typeof(MainWindow).GetMethod("ShowWaiting", Private)!.Invoke(w, []);
        Show();
        Check(w.WaitingBar.Visibility == Visibility.Collapsed, "nothing waits");
        chat.Waiting = [new("q0000001", "Then sort the photos by year, and leave out the ones that are already in an album", false)];
        Show();
        Check(w.WaitingBar.Visibility == Visibility.Visible && w.WaitingSend.Visibility == Visibility.Visible &&
            w.WaitingTitle.Text == "1 message is waiting", "after Stop the message can be sent");
        chat.Waiting = [.. chat.Waiting, new("q0000002", "", true)];
        set("sharedPending", true);
        Show();
        Check(w.WaitingSend.Visibility == Visibility.Collapsed && w.WaitingEdit.Visibility == Visibility.Visible &&
            w.WaitingTitle.Text == "2 messages go out after this reply", "during a reply they go out by themselves");
        foreach (int width in new[] { 478, 1280 })
        {
            w.Surface.Measure(new Size(width, 800));
            w.Surface.Arrange(new Rect(0, 0, width, 800));
            w.Surface.UpdateLayout();
            var at = w.WaitingRemove.TranslatePoint(new Point(), w.Surface);
            Check(w.WaitingText.ActualWidth > 60 && at.X + w.WaitingRemove.ActualWidth <= width, "the waiting message fits at " + width);
            Layout.Save(w.Surface, width, 800, "waiting-message", output);
        }
        chat.Waiting = [new("q0000002", "", true)];
        Show();
        Check(w.WaitingText.Text == "Photo" && w.WaitingEdit.Visibility == Visibility.Collapsed, "a photo is not moved back into the draft");
        chat.Waiting = [];
        set("sharedPending", false);
        Show();
    }

    static void Draw(MainWindow w, string? output)
    {
        MainWindow.LiveReply.Motion = false;
        var panel = new StackPanel { Background = (Brush)Application.Current.FindResource("Base"), Width = 720 };
        void Add(string label, bool waiting, string text)
        {
            var live = new MainWindow.LiveReply(w) { Margin = new Thickness(24, 14, 24, 14) };
            live.Begin("m0000001", DateTimeOffset.UtcNow.AddSeconds(-42).ToString("O"));
            live.Doing(label, waiting);
            live.Show(text);
            panel.Children.Add(live);
        }
        Add("", false, "");
        Add("Searching the web", false, "");
        Add("Waiting for you", true, "I can sort these files.");
        Add("", false, Text);
        panel.Measure(new Size(720, 760));
        panel.Arrange(new Rect(0, 0, 720, 760));
        panel.UpdateLayout();
        Layout.Save(panel, 720, 760, "live-reply", output);
    }
}
