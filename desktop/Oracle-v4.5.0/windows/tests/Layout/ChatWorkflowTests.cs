using System.IO;
using System.Reflection;
using System.Windows;
using System.Windows.Controls;
using System.Windows.Media;
using System.Windows.Media.Imaging;
using System.Windows.Threading;
using OracleWindows;

// Run only on the layout harness STA. Never start the app, open a popup,
// use a real profile, connect to a server or invoke a model.
internal static class ChatWorkflowTests
{
    const BindingFlags Hidden = BindingFlags.Instance | BindingFlags.NonPublic;
    static IEnumerable<T> Descendants<T>(DependencyObject parent) where T : DependencyObject
    {
        for (int i = 0; i < VisualTreeHelper.GetChildrenCount(parent); i++)
        {
            var child = VisualTreeHelper.GetChild(parent, i);
            if (child is T match) yield return match;
            foreach (var nested in Descendants<T>(child)) yield return nested;
        }
    }
    static string Picture()
    {
        var image = BitmapSource.Create(8, 8, 96, 96, PixelFormats.Bgr24, null, new byte[8 * 8 * 3], 8 * 3);
        var jpeg = new JpegBitmapEncoder();
        jpeg.Frames.Add(BitmapFrame.Create(image));
        using var stream = new MemoryStream();
        jpeg.Save(stream);
        return Privacy.ImagePrefix + Convert.ToBase64String(stream.ToArray());
    }
    internal static void Run(string? output)
    {
        if (Application.Current is not App { LayoutOnly: true }) throw new InvalidOperationException("Isolated layout host required.");
        int checks = 0;
        void Check(bool condition, string test)
        {
            if (!condition) throw new Exception("Chat workflow failed: " + test);
            checks++;
        }
        var root = Directory.CreateTempSubdirectory("oracle-chat-workflow-");
        var previous = root.CreateSubdirectory("Earlier");
        var native = root.CreateSubdirectory("Native");
        try
        {
            var photo = Picture();
            var original = new Conversation
            {
                Title = "Earlier notebook",
                Search = false,
                Turns = [
                new("user","Which part of this image is darkest?",Image:photo),
                new("assistant","All pixels are dark.","Old model"),
                new("user","Can you give it a title?"),
                new("assistant","Midnight.","Old model")]
            };
            // Build the original single-file format independently. The current
            // writer would externalize the photo and no longer exercise migration.
            var source = Path.Combine(previous.FullName, original.Id.ToString("N") + ".json");
            File.WriteAllBytes(source, System.Text.Json.JsonSerializer.SerializeToUtf8Bytes(original));
            var sourceBytes = File.ReadAllBytes(source);
            var db = new Workspace(native.FullName, previous.FullName);
            var first = new Conversation
            {
                Title = "Garden",
                Search = false,
                Turns = [
                new("user","When do I sow carrots?"),new("assistant","After the last frost.","Seedling")]
            };
            var second = new Conversation
            {
                Title = "Evening walk",
                Search = true,
                Turns = [
                new("user","Suggest a walking route."),new("assistant","Try the riverside path.","Trail model")]
            };
            db.Save(first);
            db.Save(second);
            var w = new MainWindow(db);
            T Field<T>(string name) => (T)typeof(MainWindow).GetField(name, Hidden)!.GetValue(w)!;
            void Call(string name, params object[] values) => typeof(MainWindow).GetMethod(name, Hidden)!.Invoke(w, values);
            using var gateway = Field<Gateway>("api");
            using var server = Field<LocalServer>("owned");
            var history = Field<List<Conversation>>("history");
            history.AddRange(db.History());
            history.AddRange(db.Previous());
            typeof(MainWindow).GetField("loaded", Hidden)!.SetValue(w, true);
            w.Models.ItemsSource = new Model[] { new("fixture", "Offline fixture") };
            w.Models.SelectedIndex = 0;
            Conversation Current() => Field<Conversation>("current");
            HistoryRow[] Rows() => w.History.Items.Cast<HistoryRow>().ToArray();
            void Arrange()
            {
                w.Surface.Measure(new Size(1320, 900));
                w.Surface.Arrange(new Rect(0, 0, 1320, 900));
                w.Surface.UpdateLayout();
                if (w.IsVisible || w.IsLoaded) throw new Exception("Workflow test cannot display a window.");
            }
            void Click(Button button)
            {
                if (!button.IsEnabled || button.Visibility != Visibility.Visible)
                    throw new Exception("Expected an available command: " + button.Name + " " + button.Content);
                button.RaiseEvent(new RoutedEventArgs(Button.ClickEvent, button));
            }
            void OpenRow(Guid id)
            {
                Arrange();
                var row = Rows().Single(r => r.Chat.Id == id);
                var item = w.History.ItemContainerGenerator.ContainerFromItem(row) as ListBoxItem;
                if (item == null) throw new Exception("Expected a visible synthetic history item.");
                var link = Descendants<Button>(item).Single(b => b.DataContext is HistoryRow);
                Click(link);
                Check(Current().Id == id && Rows().Single(r => r.Active).Chat.Id == id, "history button opens the selected conversation");
            }
            void Scope(HistoryScope scope)
            {
                w.Scope.SelectedIndex = (int)scope;
                Check(w.Scope.SelectedIndex == (int)scope, "collection switch");
            }
            void Filter(string text)
            {
                w.Filter.Text = text;
                // Finish the actual debounced action synchronously, without a sleep or a dispatcher pump.
                if (text.Length > 0)
                {
                    Check(Field<DispatcherTimer>("filterDelay").IsEnabled, "typing schedules a history search");
                    Call("RenderHistory");
                }
            }
            Button TurnAction(int index, string caption) => Descendants<Button>(w.Messages.Children[index])
                .Single(button => Equals(button.Content, caption));
            Call("OpenConversation", new Conversation());
            Arrange();
            Check(Rows().Length == 3 && Rows().Single(row => row.Chat.Earlier).Chat.Id == original.Id, "earlier history is visible in General chats");
            OpenRow(first.Id);
            Check(w.Web.IsChecked == false, "chat-specific search opt-out");
            const string draft = "Keep this unsent note.";
            w.Draft.Text = draft;
            Click(w.Pin);
            Check(Current().Pinned && Rows()[0].Chat.Id == first.Id && Rows()[0].Draft, "pin and draft indicator");
            Check(db.History().Single(c => c.Id == first.Id) is { Pinned: true, Draft: "" }, "pin persisted without draft");
            Scope(HistoryScope.Pinned);
            Check(Rows().Single().Chat.Id == first.Id, "pinned collection");
            Filter("riverside");
            Check(Rows().Length == 0 && w.EmptyHistory.Visibility == Visibility.Visible, "search stays in the selected collection");
            Scope(HistoryScope.Chats);
            Check(Rows().Single().Chat.Id == second.Id, "search inside a reply");
            Filter("  TRAIL MODEL  ");
            Check(Rows().Single().Chat.Id == second.Id, "model search ignores case and surrounding whitespace");
            Filter("Evening");
            Check(Rows().Single().Chat.Id == second.Id, "title search");
            OpenRow(second.Id);
            Check(w.Draft.Text == "" && w.Web.IsChecked == true, "a draft stays with its chat");
            Filter("");
            OpenRow(first.Id);
            Check(w.Draft.Text == draft && w.Web.IsChecked == false, "switching back restores draft and search preference");
            // Invoke the menu action directly. Opening the context menu creates a native popup.
            Call("ToggleArchive");
            Check(Current().Archived && db.History().Single(c => c.Id == first.Id).Archived &&
                w.Scope.SelectedIndex == (int)HistoryScope.Archive && Rows().Single().Chat.Id == first.Id,
                "archive updates the collection and disk");
            Check(w.ComposeArea.Visibility == Visibility.Collapsed && w.Pin.Visibility == Visibility.Collapsed &&
                w.Retry.Visibility == Visibility.Collapsed, "archived chat is read only");
            Scope(HistoryScope.Pinned);
            Check(Rows().Length == 0, "archive is excluded from pins");
            Scope(HistoryScope.Archive);
            Click(w.ContinueHere);
            Check(!Current().Archived && !db.History().Single(c => c.Id == first.Id).Archived &&
                w.Scope.SelectedIndex == (int)HistoryScope.Chats && w.Draft.Text == draft &&
                w.ComposeArea.Visibility == Visibility.Visible, "restore preserves the unsent note");
            Click(w.Pin);
            Check(!Current().Pinned && !db.History().Single(c => c.Id == first.Id).Pinned, "unpin is durable");
            Scope(HistoryScope.Earlier);
            OpenRow(original.Id);
            var earlier = Current();
            Check(earlier.Earlier && w.ComposeArea.Visibility == Visibility.Collapsed &&
                w.Rename.Visibility == Visibility.Collapsed && w.Retry.Visibility == Visibility.Collapsed &&
                w.Pin.Visibility == Visibility.Collapsed, "earlier chat cannot be edited directly");
            Call("ToggleArchive");
            Check(!earlier.Archived && db.History().Count == 2, "earlier archive command is inert");
            try { db.Save(earlier); throw new Exception("Earlier save accepted."); } catch (Notice) { checks++; }
            try { db.Delete(earlier); throw new Exception("Earlier delete accepted."); } catch (Notice) { checks++; }
            Click(TurnAction(1, "Branch"));
            var branch = Current();
            Check(!branch.Earlier && branch.Id != original.Id && branch.Turns.SequenceEqual(earlier.Turns.Take(2)) &&
                branch.Search == false && w.ComposeArea.Visibility == Visibility.Visible, "branch stops at the selected answer");
            Check(db.History().Single(c => c.Id == branch.Id).Turns.Count == 2 && earlier.Turns.Count == 4,
                "partial branch saved independently");
            Click(TurnAction(0, "Reuse"));
            Check(w.Draft.Text == branch.Turns[0].Text && branch.PendingImage == photo && w.Thumbnail.Source != null &&
                !w.Web.IsEnabled && w.Send.IsEnabled, "reuse restores both the prompt and its image without sending");
            w.Draft.Text = "Edited, still unsent.";
            OpenRow(first.Id);
            Check(w.Draft.Text == draft && Current().PendingImage == null, "branch photo does not cross chats");
            OpenRow(branch.Id);
            Check(w.Draft.Text == "Edited, still unsent." && Current().PendingImage == photo &&
                db.History().Single(c => c.Id == branch.Id) is { PendingImage: null, Draft: "" }, "photo draft remains only in memory");
            Click(w.Remove);
            Check(branch.PendingImage == null && w.Web.IsEnabled && w.Web.IsChecked == false, "remove preserves prior web preference");
            Scope(HistoryScope.Earlier);
            OpenRow(original.Id);
            Click(w.ContinueHere);
            var full = Current();
            Check(!full.Earlier && full.Id != branch.Id && full.Id != original.Id &&
                full.Turns.SequenceEqual(earlier.Turns) && db.History().Count == 4, "continue creates a separate complete branch");
            Check(previous.GetFiles().Length == 1 && previous.GetDirectories().Length == 0 &&
                File.ReadAllBytes(source).SequenceEqual(sourceBytes) &&
                db.Previous().Single().Turns.Count == 4, "earlier source remains byte-for-byte unchanged");

            // Keep stress rows in memory only. Check what WPF actually materialized,
            // in addition to the intended virtualization settings on the ListBox.
            int needed = 2500 - Rows().Length;
            for (int i = 0; i < needed; i++) history.Add(new Conversation
            {
                Title = $"Scale fixture {i:D4}",
                Updated = DateTimeOffset.UtcNow.AddDays(-30).AddMinutes(-i),
                Turns = [new("user", "Synthetic history row.")]
            });
            Call("RenderHistory");
            Arrange();
            int realized = Enumerable.Range(0, w.History.Items.Count)
                .Count(i => w.History.ItemContainerGenerator.ContainerFromIndex(i) != null);
            Check(w.History.Items.Count == 2500 && VirtualizingPanel.GetIsVirtualizing(w.History) &&
                VirtualizingPanel.GetVirtualizationMode(w.History) == VirtualizationMode.Recycling &&
                realized > 0 && realized < 250 && w.History.ItemContainerGenerator.ContainerFromIndex(2499) == null,
                $"2,500-row history must virtualize, materialized {realized} rows");
            var last = Rows()[^1].Chat;
            Filter(last.Title);
            Check(Rows().Single().Chat.Id == last.Id, "search reaches an unrealized row");
            OpenRow(last.Id);
            Filter("");
            Arrange();
            Check(Rows().Length == 2500 && Rows().Single(r => r.Active).Chat.Id == last.Id &&
                !Field<DispatcherTimer>("filterDelay").IsEnabled, "clearing search preserves selection and stops the debounce timer");
            Console.WriteLine($"Passed {checks} offscreen chat workflow checks. WPF materialized {realized} of 2500 rows.");
        }
        finally
        {
            foreach (var directory in new[] { previous, native })
            {
                foreach (var file in directory.GetFiles()) file.Delete();
                directory.Delete();
            }
            root.Delete();
        }
    }
}
