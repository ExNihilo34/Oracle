using System.IO;
using System.Reflection;
using System.Windows;
using System.Windows.Automation;
using System.Windows.Controls;
using System.Windows.Controls.Primitives;
using System.Windows.Input;
using System.Windows.Interop;
using System.Windows.Media;
using System.Windows.Media.Imaging;
using OracleWindows;

// Only in-memory fixtures and an empty temporary profile. Never show the
// window, resume monitoring, connect to a service or open a real chat.
internal static class UnifiedChecks
{
    const BindingFlags Private = BindingFlags.Instance | BindingFlags.NonPublic;
    static void Check(bool ok, string detail)
    {
        if (!ok) throw new InvalidOperationException("Unified window failed: " + detail);
    }
    static T Field<T>(object target, string name) => (T)target.GetType().GetField(name, Private)!.GetValue(target)!;
    static void Click(Button button) => button.RaiseEvent(new RoutedEventArgs(Button.ClickEvent, button));
    static IEnumerable<T> Children<T>(DependencyObject root) where T : DependencyObject
    {
        for (int i = 0; i < VisualTreeHelper.GetChildrenCount(root); i++)
        {
            var child = VisualTreeHelper.GetChild(root, i);
            if (child is T item) yield return item;
            foreach (var descendant in Children<T>(child)) yield return descendant;
        }
    }

    internal static void Run(string? output)
    {
        Check(Application.Current is App { LayoutOnly: true }, "offscreen application required");
        var directory = Directory.CreateTempSubdirectory("oracle-unified-");
        try
        {
            var w = new MainWindow(new Workspace(directory.FullName));
            using var api = Field<Gateway>(w, "api");
            using var server = Field<LocalServer>(w, "owned");
            using var chats = Field<OracleChats>(w, "chats");
            using var toolApi = Field<ServiceToolsApi>(w, "modelTools");
            using var lifetime = Field<CancellationTokenSource>(w, "lifetime");
            void Set(string name, object value) => typeof(MainWindow).GetField(name, Private)!.SetValue(w, value);
            void Call(string name, params object[] args) => typeof(MainWindow).GetMethod(name, Private)!.Invoke(w, args);
            void Capture(string name, int width = 1440, int height = 900)
            {
                var visual = w.Surface;
                visual.Measure(new Size(width, height));
                visual.Arrange(new Rect(0, 0, width, height));
                visual.UpdateLayout();
                Check(!w.IsVisible && !w.IsLoaded && visual.ActualWidth == width, "offscreen " + name);
                if (output == null) return;
                var image = new RenderTargetBitmap(width, height, 96, 96, PixelFormats.Pbgra32);
                image.Render(visual);
                var encoder = new PngBitmapEncoder();
                encoder.Frames.Add(BitmapFrame.Create(image));
                using var file = File.Create(Path.Combine(output, name + ".png"));
                encoder.Save(file);
            }
            void Sheet(Window sheet, string name, int width, int height)
            {
                var visual = (FrameworkElement)sheet.Content;
                visual.Measure(new Size(width, height));
                visual.Arrange(new Rect(0, 0, width, height));
                visual.UpdateLayout();
                Check(!sheet.IsVisible && !sheet.IsLoaded, "offscreen " + name);
                if (output == null) return;
                var image = new RenderTargetBitmap(width, height, 96, 96, PixelFormats.Pbgra32);
                image.Render(visual);
                var encoder = new PngBitmapEncoder();
                encoder.Frames.Add(BitmapFrame.Create(image));
                using var file = File.Create(Path.Combine(output, name + ".png"));
                encoder.Save(file);
            }
            var now = DateTimeOffset.Now;
            OracleProject Project(int index, string name, string description, int files) =>
                new(index.ToString("x16"), name, description, files, 2, now.AddHours(-index), index <= 2);
            OracleProject[] projects =
            [
                Project(1, "Night sky atlas", "A field guide to the stars, planets and meteor showers visible this winter.", 6),
                Project(2, "Coastal railway", "A slow trip by train along the Pacific, with stops for sketching.", 4),
                Project(3, "Studio acoustics", "Measure reflections and compare two layouts for the listening room.", 3),
                Project(4, "Pocket observatory", "From a rough instrument sketch to a working lens assembly.", 8),
                Project(5, "The herb garden", "A seasonal plan for growing basil, thyme and mint indoors.", 2),
                Project(6, "Field recordings", "Organize the sound archive and prepare a short documentary.", 5)
            ];
            string[] titles = ["A map of Orion", "Jupiter at dusk", "Stops near the ocean", "Packing light",
                "Listening room layout", "First reflection points", "Designing a lens mount", "Lens size comparison",
                "An indoor planting calendar", "Light for young plants", "Wind and water", "Editing the opening scene"];
            var summaries = titles.Select((title, i) => new OracleChatSummary((i + 100).ToString("x16"), title,
                projects[i / 2].Id, now.AddMinutes(-15 - i * 45), i is 0 or 2, "chat")).ToArray();
            string[] general = ["Preparing a talk", "A better reading list", "Weekend routes", "Notes on fieldwork"];
            summaries = [.. summaries, .. general.Select((title, i) => new OracleChatSummary((500 + i).ToString("x16"),
                title, "", now.AddHours(-2 - i * 16), false, "chat"))];
            var model = new ServiceModel("gemma@0123456789ab", "Gemma 4", "Delphi", "loaded",
                true, true, 32768, 131072, true, true, "Q4_K_M");
            Set("loaded", true);
            Set("connected", true);
            Set("projects", projects);
            Set("summaries", summaries);
            // (as with a current service: the pictures in the guides show every button)
            using var voice = System.Text.Json.JsonDocument.Parse(
                """{"features":["voice","talk"],"voice":{"state":"ready"},"speech":{"state":"ready"}}""");
            Set("toolsState", new ServiceToolsState(model, [model], true, false, false, false, "", true, false)
            {
                Voice = VoiceStatus.Read(voice.RootElement), Approvals = "auto", Council = true
            });
            Call("IndexChats");
            Call("OpenConversation", new Conversation { ServiceId = "", Search = false });
            w.Activity.Text = "Ready";
            Capture("unified");
            Check(w.VersionHelp.Content as string == App.Build && w.VersionHelp.Focusable &&
                AutomationProperties.GetAcceleratorKey(w.VersionHelp) == "F1" &&
                w.VersionHelp.ActualWidth >= 40, "Help shows the running assembly version");
            Check(w.Scope.SelectedIndex == (int)HistoryScope.Chats && w.History.Items.Count == general.Length &&
                w.History.Items.Cast<HistoryRow>().All(row => row.Chat.ProjectId == "") &&
                w.ChatCount.Text == "4" && w.ProjectCount.Text == "6", "default history hides all project members");
            Check(w.ActiveReplies.Visibility == Visibility.Collapsed, "no banner for idle chats");
            summaries[0] = summaries[0] with { Generating = true };
            summaries[^1] = summaries[^1] with { Generating = true };
            Call("IndexChats"); Call("RenderHistory");
            Check(w.ActiveReplies.Visibility == Visibility.Visible && w.ActiveReplyLabel.Text.StartsWith("2") &&
                w.History.Items.Count == general.Length, "active project count is separate from General");
            Capture("activity-home", 1280, 800);
            Click(w.ActiveReplies);
            Check(w.Scope.SelectedIndex == (int)HistoryScope.InProgress && w.History.Items.Count == 2 &&
                w.History.Items.Cast<HistoryRow>().All(row => row.Chat.Generating) &&
                w.History.Items.Cast<HistoryRow>().Any(row => row.ProjectLabel == projects[0].Name),
                "active list includes a project chat and a general chat");
            Capture("activity-list", 1280, 800);
            Capture("activity-compact-start", 488, 610);
            Call("SetPanel", true);
            Capture("activity-list-small", 488, 610);
            Check(w.History.ActualHeight >= 90 && w.ActiveReplies.ActualHeight >= 30, "compact active results remain visible");
            Call("SetPanel", false);
            summaries[0] = summaries[0] with { Generating = false };
            summaries[^1] = summaries[^1] with { Generating = false };
            Call("IndexChats"); Call("RenderHistory");
            Check(w.History.Items.Count == 0 && w.ActiveReplies.Visibility == Visibility.Visible &&
                w.EmptyHistory.Text.Contains("No replies"), "last active chat finished");
            Click(w.ActiveReplies);
            Check(w.Scope.SelectedIndex == (int)HistoryScope.Chats && w.ActiveReplies.Visibility == Visibility.Collapsed &&
                w.History.Items.Count == general.Length, "back restores General chats");
            Capture("activity-return", 1280, 800);
            w.Scope.SelectedIndex = (int)HistoryScope.All;
            Check(w.History.Items.Count == summaries.Length, "all chats includes project conversations");
            Check(w.ProjectShelf.IsVisible == false && w.ProjectShelf.Visibility == Visibility.Visible && w.RecentProjects.Items.Count == 3, "main project shortcuts");
            // A screen reader read out "OracleProject { Id = ..." and "HistoryRow { Chat = ..." (Dec 25, 2026).
            string[] Spoken(System.Windows.Controls.ItemsControl list) =>
                (System.Windows.Automation.Peers.UIElementAutomationPeer.CreatePeerForElement(list)?.GetChildren() ?? [])
                    .Select(peer => peer.GetName()).ToArray();
            Check(w.RecentProjects.Items.Cast<OracleProject>().All(p => p.ToString() == p.Name) &&
                w.History.Items.Cast<HistoryRow>().All(r => r.ToString() == r.Title) &&
                !Spoken(w.RecentProjects).Concat(Spoken(w.History)).Any(name => name.Contains(" { ")),
                "screen readers hear the names of projects and chats");
            Check(w.History.Items[0] is HistoryRow { Chat.Pinned: true, Chat.ProjectName: "Night sky atlas" }, "pinned project chat");
            w.Scope.SelectedIndex = (int)HistoryScope.Pinned;
            Check(w.History.Items.Count == 2, "pinned project chats stay reachable");
            w.Scope.SelectedIndex = (int)HistoryScope.Chats;
            w.Filter.Text = "night sky atlas";
            Call("RenderHistory");
            Check(w.History.Items.Count == 2 && w.History.Items.Cast<HistoryRow>().All(row => row.Chat.ProjectId == projects[0].Id),
                "global search by project from general chats");
            w.Filter.Text = "Jupiter";
            Call("RenderHistory");
            Check(w.History.Items.Count == 1, "global title search from general chats");
            w.Filter.Clear();
            Call("IndexChats"); Call("RenderHistory");
            Check(w.History.Items.Count == general.Length, "clear and refresh restore general only");
            Check(w.ServiceChoice.Visibility == Visibility.Visible && w.Models.Visibility == Visibility.Collapsed &&
                w.ServiceLabel.Text.Contains(model.Name) && w.Hero.Visibility == Visibility.Visible, "service home");
            Check(w.Web.IsChecked == false && !w.Draft.IsReadOnly && !w.Send.IsEnabled, "empty service composer");
            var initialTools = Field<ServiceToolsState>(w, "toolsState");
            MenuItem ScreenMenu() => w.ComposerCommands().Items.OfType<MenuItem>()
                .Single(i => i.Header is string text && text.Contains("screen control"));
            Check(ScreenMenu() is { Header: "Check screen control…", IsEnabled: true }, "test path from empty composer");
            var passed = initialTools with { Checked = true, Verdict = "pass", ScreenEnabled = true };
            Set("toolsState", passed);
            Check(ScreenMenu() is { Header: "Send with screen control…", IsEnabled: false }, "no empty screen send");
            w.Draft.Text = "Select a test target";
            Check(ScreenMenu() is { Header: "Send with screen control…", IsEnabled: true }, "review offered after both tests");
            Set("toolsState", initialTools);
            Check(ScreenMenu().Header as string == "Check screen control…", "lost readiness prevents send");
            w.Draft.Clear();
            void CheckPicker(bool compact, string destination)
            {
                double Left(FrameworkElement control) => control.TranslatePoint(new Point(), w.ComposerTools).X;
                double Right(FrameworkElement control) => Left(control) + control.ActualWidth;
                Check(w.ModelPicker.ActualHeight >= 38 && w.ReplyDestination.Text == destination &&
                    w.ReplyDestination.ActualWidth > 20 && w.ModelTitle.ActualWidth > 32 &&
                    (Grid.GetRow(w.ModeBadge) == 1) == compact, "readable route and model at " + w.Surface.ActualWidth);
                var row = new FrameworkElement[] { w.Web, w.PermissionButton, w.ModelPicker, w.SearchButton, w.MicButton, w.TalkButton, w.Send }
                    .Where(c => c.Visibility == Visibility.Visible).ToArray();
                Check(row.Zip(row.Skip(1)).All(p => Right(p.First) <= Left(p.Second) + 1), "separate composer targets at " + w.Surface.ActualWidth);
                Check(compact || w.ModelTitle.ActualWidth >= 50, "a short model name is not cut off at " + w.Surface.ActualWidth + ": " + w.ModelTitle.ActualWidth);
                Check(AutomationProperties.GetName(w.SearchButton) == "Separate search" && w.SearchButton.Tag as string == "search" &&
                    AutomationProperties.GetName(w.Web) == "Web for this reply" && w.Web.Content as string == (compact ? "Web" : "Web for this reply") &&
                    (w.SeparateSearchLabel.Visibility == Visibility.Visible) == w.ComposerTools.ActualWidth >= 900, "search intent remains accessible");
            }
            CheckPicker(false, model.Destination);
            Check(w.Connection.Text == model.Destination && w.ConnectionCaption.Text.Contains("Oracle service") &&
                w.Endpoint.Visibility == Visibility.Collapsed && w.Endpoint.Text.StartsWith("127.0.0.1:"),
                "local endpoint remains available without labeling Delphi as localhost");
            Capture("unified-ultrawide", 3440, 1440);
            CheckPicker(false, model.Destination);
            Call("Begin", "Waiting for a reply", false);
            Capture("unified-compact-busy", 470, 510);
            CheckPicker(true, model.Destination);
            Check(w.ReplyDestination.ActualWidth >= 40 && w.Working.Width <= 28 && w.Draft.MinHeight < 45,
                "compact busy mode leaves space for the destination");
            // (With the voice buttons there, search moves to the menus in the narrowest window.)
            bool SearchOffered() => w.SearchButton is { IsEnabled: true, Visibility: Visibility.Visible, ActualWidth: > 20 } ||
                w.PaletteActions().Any(a => a.Title == "Parallel search");
            Check(!w.ServiceChoice.IsEnabled && !w.Web.IsEnabled && SearchOffered(), "separate search remains usable during a reply");
            Call("Finish");
            Call("ServiceReady", true);
            Capture("unified-compact", 488, 610);
            CheckPicker(true, model.Destination);
            Check(w.SideBar.Visibility == Visibility.Collapsed && w.ServiceChoice.ActualWidth > 30 &&
                SearchOffered() && w.TalkButton.Visibility == Visibility.Visible && w.Send.ActualWidth > 30, "compact service controls");
            Call("SetPanel", true);
            Capture("unified-sidebar", 488, 610);
            Check(w.SmallTools.Visibility == Visibility.Visible && w.History.ActualHeight > 65, "compact history");
            Call("SetPanel", false);

            string action = "";
            var library = new ProjectPage(projects, summaries, "", () => action = "back", () => action = "create",
                id => action = "open-" + id, id => action = "new-" + id, () => action = "refresh", id => action = "manage-" + id);
            Call("ShowContent", library);
            Capture("projects");
            var results = Field<UniformGrid>(library, "results");
            Check(results.Children.Count == projects.Length && w.Pages.Visibility == Visibility.Visible &&
                w.Stage.Visibility == Visibility.Collapsed, "all six project cards");
            Check(results.Columns == 3, "wide project grid");
            Capture("projects-compact", 488, 610);
            Check(results.Columns == 1, "compact project grid");
            var filter = Field<TextBox>(library, "filter");
            filter.Text = "coastal";
            Check(results.Children.Count == 1, "project filter");
            Click((Button)results.Children[0]);
            Check(results.Children.Count == 2, "chats in selected project");
            Click(Field<Button>(library, "start"));
            Check(action == "new-" + projects[1].Id, "new chat belongs to selected project");
            var manage = Field<Button>(library, "manage");
            Click(manage);
            Check(manage.Visibility == Visibility.Visible && action == "manage-" + projects[1].Id, "files and instructions of the open project");
            action = "";
            Call("NewChatShortcut", true);
            Check(action == "", "holding Ctrl+N cannot duplicate a new project chat");
            Call("Begin", "Opening chat…", false);
            Call("NewChatShortcut", false);
            Call("Finish");
            Check(action == "" && w.Pages.Content == library, "Ctrl+N respects a busy window");
            Call("NewChatShortcut", false);
            Check(action == "new-" + projects[1].Id &&
                AutomationProperties.GetAcceleratorKey(Field<Button>(library, "start")) == "Ctrl+N",
                "Ctrl+N uses the open project even when the sidebar is on general chats");
            Click((Button)results.Children[0]);
            Check(action == "open-" + summaries[2].Id, "open a project's pinned chat");
            Click(Field<Button>(library, "returnButton"));
            Check(filter.Text == "coastal" && results.Children.Count == 1, "restore project filter");

            var start = Field<Button>(library, "start");
            var retry = Field<Button>(library, "retry");
            var notice = Field<TextBlock>(library, "notice");
            var empty = Field<TextBlock>(library, "empty");
            var clear = Field<Button>(library, "clear");
            Check(AutomationProperties.GetAcceleratorKey(start) == "", "New project does not advertise Ctrl+N");
            Check(AutomationProperties.GetLabeledBy(filter) != null &&
                AutomationProperties.GetName((Button)results.Children[0]).Contains("Coastal railway"),
                "project filter label and card name");
            Click((Button)results.Children[0]);
            filter.Text = "stops";
            action = "";
            library.RefreshData(projects, summaries, true, true, true);
            Check(!retry.IsEnabled && !start.IsEnabled && notice.Visibility == Visibility.Visible &&
                filter.Text == "stops" && library.SelectedId == projects[1].Id, "refresh keeps the project and filter");
            Click(retry);
            Click(start);
            Call("NewChatShortcut", false);
            Check(action == "" && w.Pages.Content == library, "refresh blocks both project and general chat shortcuts");
            library.RefreshData(projects, summaries, true, false, false);
            Capture("projects-outdated", 488, 610);
            Check(retry.IsEnabled && (string)retry.Content == "Retry" && !start.IsEnabled &&
                results.Children.Count == 1 && !results.Children[0].IsEnabled &&
                notice.Text.Contains("earlier"), "cached titles are marked and cannot be opened while offline");
            Click((Button)results.Children[0]);
            Call("NewChatShortcut", false);
            Check(action == "" && w.Pages.Content == library, "no stale chat launch or fallback to general chats");
            Click(retry);
            Check(action == "refresh", "retry reaches the refresh callback");
            library.RefreshData(projects, [], true, false, false);
            Click(clear);
            Check(filter.Text == "" && results.Children.Count == 0 && empty.Text.Contains("available") &&
                !empty.Text.Contains("no conversations yet"), "missing chat response is not empty history");
            library.RefreshData(projects, [], true, true, false);
            Check(notice.Text.Contains("differs") && !empty.Text.Contains("no conversations yet"),
                "project count mismatch avoids false empty state");
            library.RefreshData([], summaries, false, true, false);
            Check(!start.IsEnabled && results.Children.Count == 2 &&
                library.SelectedId == projects[1].Id, "project metadata outage preserves matching chats only");
            Click((Button)results.Children[0]);
            Check(action == "open-" + summaries[2].Id, "current chat is accessible during project outage");
            Click(Field<Button>(library, "returnButton"));
            Check(filter.Text == "coastal", "return restores the library query after failures");
            Click(clear);
            Check(results.Children.Count == projects.Length && !start.IsEnabled, "missing metadata groups exclude general chats");
            library.RefreshData([], [], false, false, false);
            Capture("projects-unavailable", 488, 610);
            Check(notice.Visibility == Visibility.Visible && !start.IsEnabled && results.Children.Count == 0 &&
                !empty.Text.Contains("first project") && Field<TextBlock>(library, "details").Text == "",
                "offline project list never reports a confirmed zero");
            library.RefreshData([], [], true, true, false);
            Check(start.IsEnabled && empty.Text.Contains("first project"), "confirmed empty library");
            Click(start);
            Check(action == "create", "create project callback");

            var coast = projects[1] with { Name = "Coastal notes", Chats = 48 };
            var routeChats = Enumerable.Range(1, coast.Chats).Select(i => new OracleChatSummary(
                (i + 2000).ToString("x16"), $"Route {i} by train", coast.Id, now.AddHours(-i), false, "chat")).ToArray();
            library.RefreshData([], routeChats, true, true, false);
            Check(results.Children.Count == 1, "orphan chat group is discoverable");
            Click((Button)results.Children[0]);
            Check(!start.IsEnabled && library.SelectedId == coast.Id && results.Children.Count == 36,
                "unknown project cannot receive new chats");
            action = "";
            Call("NewChatShortcut", false);
            Check(action == "" && w.Pages.Content == library, "Ctrl+N cannot redirect a chat from an unknown project");
            filter.Text = "Route";
            Click(Field<Button>(library, "more"));
            Capture("projects-unlisted", 488, 610);
            Check(results.Children.Count == 48, "show more retains its filter");
            var scroll = Field<ScrollViewer>(library, "scroll");
            scroll.ScrollToVerticalOffset(240);
            library.UpdateLayout();
            double offset = scroll.VerticalOffset;
            var row = results.Children[3];
            library.ShowOpenFailure("Opening stopped.");
            library.UpdateLayout();
            Check(notice.Visibility == Visibility.Visible && notice.Text.Contains("Opening stopped.") &&
                notice.Text.Contains("F5") && notice.Text.Contains("missing") && results.Children[3] == row &&
                Math.Abs(scroll.VerticalOffset - offset) < 1 && filter.Text == "Route" && results.Children.Count == 48,
                "stopping preserves the missing-project notice, rows, filter and reading position");
            library.ShowOpenFailure("Couldn’t open the chat.");
            Check(notice.Text.Contains("Couldn’t open") && !notice.Text.Contains("Opening stopped.") &&
                notice.Text.Contains("F5") && library.SelectedId == coast.Id, "failed opens replace prior instructions");
            library.RefreshData([coast], routeChats, true, true, false);
            Capture("projects-restored", 488, 610);
            Check(start.IsEnabled && notice.Visibility == Visibility.Collapsed &&
                Field<TextBlock>(library, "heading").Text == coast.Name && library.SelectedId == coast.Id &&
                filter.Text == "Route" && results.Children.Count == 48, "recover metadata without losing page or filter");
            Check(offset > 0 && Math.Abs(scroll.VerticalOffset - offset) < 1, "restore project scroll position");
            Click(start);
            Check(action == "new-" + coast.Id, "recovered project is the exact chat destination");

            using var tools = new ServiceTools(new OracleService(8484), () => { }, () => { }, () => { }, () => { });
            Call("ShowContent", tools);
            typeof(ServiceTools).GetMethod("Display", Private)!.Invoke(tools, [Field<ServiceToolsState>(w, "toolsState")]);
            Capture("tools");
            Capture("tools-compact", 488, 610);
            void DisplayChecks(ServiceToolsState state, string name, string expected)
            {
                typeof(ServiceTools).GetMethod("Display", Private)!.Invoke(tools, [state]);
                Capture(name, 1366, 768);
                Check(Field<TextBlock>(tools, "readiness").Text.Contains(expected) &&
                    Field<WrapPanel>(tools, "checks").Children.Count == 2, "explain each test " + name);
            }
            DisplayChecks(initialTools with { Checked = true }, "tools-test-needed", "Test model");
            DisplayChecks(passed with { Verdict = "fail" }, "tools-test-failed", "7 of 9");
            DisplayChecks(passed, "tools-ready", "Send with screen control");
            // Unloading and the context size: only what the service confirmed is shown, and only the open list changes it.
            var sizing = Field<StackPanel>(tools, "sizing");
            var sizes = Field<ComboBox>(tools, "size");
            var unload = Field<Button>(tools, "unload");
            var show = typeof(ServiceTools).GetMethod("Display", Private)!;
            show.Invoke(tools, [passed with { Current = passed.Current! with { Setting = null, State = "unloaded" } }]);
            Check(sizing.Visibility == Visibility.Collapsed && unload.Visibility == Visibility.Collapsed, "nothing to unload, and no size for another machine's model");
            show.Invoke(tools, [passed with { Current = passed.Current! with { Setting = 40960, Maximum = 131072, State = "loaded" } }]);
            Capture("tools-context", 1366, 768);
            Capture("tools-context-compact", 488, 610);
            Check(sizing.Visibility == Visibility.Visible && unload is { Visibility: Visibility.Visible, IsEnabled: true } &&
                sizes.Text.StartsWith("40K", StringComparison.Ordinal) && sizes.Items.Count == 7, "the chosen size, and unloading");
            Check(sizes.ActualWidth is > 200 and <= 380, "room for the words of a size: " + sizes.ActualWidth);
            var status = Field<TextBlock>(tools, "status");
            string said = status.Text;
            sizes.RaiseEvent(new MouseWheelEventArgs(Mouse.PrimaryDevice, 0, -120) { RoutedEvent = UIElement.PreviewMouseWheelEvent });
            using var source = new HwndSource(0, 0, 0, 0, 0, "never shown", IntPtr.Zero);
            foreach (var key in new[] { Key.Right, Key.End, Key.PageDown })
                sizes.RaiseEvent(new KeyEventArgs(Keyboard.PrimaryDevice, source, 0, key) { RoutedEvent = UIElement.PreviewKeyDownEvent });
            Check(sizes.Text.StartsWith("40K", StringComparison.Ordinal) && !sizes.IsDropDownOpen && status.Text == said, "passing over the size changes nothing");
            // (Busy: nothing is sent. A choice is shown only once the service has it.)
            typeof(ServiceTools).GetField("busy", Private)!.SetValue(tools, true);
            sizes.SelectedIndex = 1;
            Check(sizes.Text.StartsWith("40K", StringComparison.Ordinal) && status.Text == said, "a choice is not shown before it is confirmed");
            typeof(ServiceTools).GetField("busy", Private)!.SetValue(tools, false);
            show.Invoke(tools, [passed with { Current = passed.Current! with { Setting = -1, Maximum = 131072 } }]);
            Check(sizes.Text.StartsWith("Max (128K)", StringComparison.Ordinal) && sizes.Items.Count == 6 && status.Text == said, "a size chosen on another device");
            show.Invoke(tools, [passed]);
            using var panel = new MachinePage(new OracleService(8484), () => action = "back", () => action = "models",
                () => action = "chat", () => action = "server");
            var reading = new MachineSnapshot("ok", "Connected to Delphi", 21.4, "Apple M5 Pro", 63.5,
                31L << 30, 64L << 30, "Gemma 4", 1, 1, 32.4, 31, null,
                [
                    new("Gemma 4", "Q4_K_M", true, true, 32768, true, true, null),
                    new("Qwen 3.5", "Q5_K_M", true, true, 65536, false, false, null),
                    new("Mistral Small", "Q4_K_M", false, true, 32768, false, false, null)
                ])
            { Version = "3.6.0", Phase = "writing", ReplyTokens = 324, ReplySeconds = 10 };
            PairedMachine[] three = [
                new("Delphi", "macos", "ok") { Key = new('a', 32) }, new("Travel MacBook Air", "macos", "ok") { Key = new('b', 32) },
                new("Studio PC", "windows", "offline") { Key = new('c', 32) }];
            reading = reading with { Machine = three[0], Machines = three };
            panel.ShowSnapshot(reading);
            Call("ShowContent", panel);
            Capture("machines");
            Check(Field<TextBlock>(panel, "running").Text == "Gemma 4" &&
                Field<StackPanel>(panel, "catalog").Children.Count == 3, "paired Mac readings");
            foreach (var (label, expected) in new[] { ("Models", "models"), ("New chat", "chat"), ("Server mode", "server"), ("Back", "back") })
            {
                Click(Children<Button>(panel).Single(b => AutomationProperties.GetName(b) == label));
                Check(action == expected, "Delphi " + label);
            }
            Capture("machines-compact", 488, 610);
            var chips = Field<WrapPanel>(panel, "machines");
            Check(chips.Children.Count == 3 && Field<TextBlock>(panel, "title").Text == "Delphi" &&
                Field<Button>(panel, "admin").Visibility == Visibility.Visible, "every paired machine is offered");
            panel.ShowSnapshot(reading with { Machine = three[1], Version = "3.7.0" });
            Capture("machines-macbook");
            Check(Field<TextBlock>(panel, "title").Text == "Travel MacBook Air" &&
                Field<TextBlock>(panel, "machine").Text.StartsWith("MacBook") &&
                Field<TextBlock>(panel, "heading").Text == "Models on Travel MacBook Air" &&
                Field<Button>(panel, "admin").Visibility == Visibility.Collapsed &&
                chips.Children.OfType<Button>().Count(b => AutomationProperties.GetItemStatus(b) == "Shown") == 1, "MacBook beside the Mac mini");
            panel.ShowSnapshot(new("unavailable", "No answer.", null, "", null, null, null, "", null, null, null, null, null, []));
            Check(chips.Children.Count == 3 && Field<TextBlock>(panel, "title").Text == "Travel MacBook Air", "a failed reading keeps the list");
            panel.ShowSnapshot(new("paused", "Paused.", null, "", null, null, null, "", null, null, null, null, null, [])
                { Machine = three[2] with { State = "paused" }, Machines = three });
            Capture("machines-pc");
            Check(AutomationProperties.GetName(Field<Button>(panel, "pause")) == "Use again", "a paused machine can be used again");
            panel.ShowSnapshot(new("missing", "No other machine is connected yet. Choose Add a machine.", null, "", null, null, null, "", null, null, null, null, null, []));
            Capture("machines-none");
            Check(chips.Children.Count == 0 && Field<Button>(panel, "remove").Visibility == Visibility.Collapsed &&
                Children<Button>(panel).Any(b => AutomationProperties.GetName(b) == "Add a machine"), "adding the first machine");
            using (var links = new MachineLinks(new OracleService(8484)))
            {
                var adding = new AddMachineSheet(w, links);
                adding.Present([new("Travel MacBook Air", "macos", "192.168.1.21", true), new("Studio PC", "windows", "192.168.1.22", false)]);
                Sheet(adding, "machine-add", 580, 690);
                Click(Children<Button>((DependencyObject)adding.Content).Single(b => AutomationProperties.GetName(b) == "Choose Travel MacBook Air"));
                Check(Field<TextBox>(adding, "address").Text == "192.168.1.21" && !adding.IsVisible, "choose a found machine");
                var sharing = new ShareMachineSheet(w, links);
                sharing.Present(new("My PC", true, "", "123456", 590, ["Travel MacBook Air"]));
                Sheet(sharing, "machine-share", 580, 470);
                Check(Field<TextBlock>(sharing, "number").Text == "123 456", "readable pairing code");
                sharing.Present(new("My PC", true, "", "", 0, []));
                Check(Field<TextBlock>(sharing, "number").Text == "", "an expired code leaves the screen");
            }
            panel.ShowSnapshot(new("offline", "Delphi is offline.", null, "", null, null, null, "", null, null, null, null, null, []));
            Check(Field<TextBlock>(panel, "running").Text == "—" && Field<StackPanel>(panel, "catalog").Children.Count == 0 &&
                !Field<bool>(panel, "resumed"), "no stale models or live polling");
            Call("Back");
            Check(w.Pages.Content == null && w.Stage.Visibility == Visibility.Visible && w.Draft.Text == "", "return to service home");

            // Exercise the actual background result handler with a long, scrollable
            // library. A new chat must not interrupt work in the open conversation.
            var pulse = Field<System.Windows.Threading.DispatcherTimer>(w, "libraryPulse");
            Check(pulse.Interval == TimeSpan.FromSeconds(30) && !pulse.IsEnabled, "no polling in a hidden window");
            var conversations = Enumerable.Range(1, 65).Select(i => new OracleChatSummary(
                (i + 3100).ToString("x16"), $"Observing notes {i}", "", now.AddMinutes(-i), false, "chat")).ToArray();
            Call("ApplyChatIndex", conversations, true);
            var readingChat = Field<Dictionary<string, Conversation>>(w, "shared")[conversations[10].Id];
            for (int i = 1; i <= 20; i++)
                readingChat.Turns.Add(new(i % 2 == 1 ? "user" : "assistant", $"Entry {i} in the observation log."));
            Call("OpenConversation", readingChat);
            w.Draft.Text = "Compare the last three observations.";
            w.Draft.Select(12, 4);
            w.History.SelectedItem = w.History.Items.Cast<HistoryRow>().Single(r => r.Active);
            Capture("library-reading", 1280, 800);
            var sidebarScroll = Children<ScrollViewer>(w.History).First();
            sidebarScroll.ScrollToVerticalOffset(190);
            w.Reader.ScrollToVerticalOffset(300);
            w.Surface.UpdateLayout();
            double sidebarOffset = sidebarScroll.VerticalOffset, readerOffset = w.Reader.VerticalOffset;
            Check(sidebarOffset > 0 && readerOffset > 0 && readerOffset < w.Reader.ScrollableHeight,
                "both reading positions were set before refresh");
            var originalRows = w.History.ItemsSource;
            Call("ApplyChatIndex", conversations.ToArray(), true);
            Check(ReferenceEquals(originalRows, w.History.ItemsSource), "an unchanged quiet index skips repainting");
            OracleChatSummary[] updated = [new("000000000000ff01", "From another device", "", now, false, "chat"), .. conversations];
            updated[11] = updated[11] with { Title = "Revised observing notes" };
            Call("ApplyChatIndex", updated, true);
            Capture("library-refreshed", 1280, 800);
            Check(w.History.Items.Count == updated.Length && w.History.Items[0] is HistoryRow { Title: "From another device" } &&
                w.ThreadTitle.Text == "Revised observing notes", "quiet refresh displays new chats and title changes");
            Check(Field<Conversation>(w, "current") == readingChat && w.History.SelectedItem is HistoryRow { Active: true } chosen &&
                chosen.Chat == readingChat && w.Draft.Text == "Compare the last three observations." &&
                readingChat.Draft == w.Draft.Text && w.Draft.SelectedText == "last", "selection and draft survive refresh");
            Check(Math.Abs(sidebarScroll.VerticalOffset - sidebarOffset) < 1 && Math.Abs(w.Reader.VerticalOffset - readerOffset) < 1,
                "quiet refresh keeps sidebar and conversation scroll positions");
            w.Draft.Clear();
            var direct = new Model("fixture", "Example model with a very long display name and quantization details");
            Set("readingModels", true);
            w.Models.ItemsSource = new[] { direct };
            w.Models.SelectedIndex = 0;
            Set("readingModels", false);
            Call("OpenConversation", new Conversation());
            Capture("direct-long", 1280, 800);
            Check(w.DirectLabel.Text == direct.Label && w.ChatMode.Text == "DIRECT" &&
                w.Web.Content as string == "Web in replies" && w.ConnectionCaption.Text.Contains("Direct chat") &&
                w.ReplyDestination.Text == w.Connection.Text && w.Models.ToolTip?.ToString()?.Contains(direct.Label) == true,
                "direct mode preserves model details and explains its persistent search setting");
            Capture("direct-long-compact", 470, 510);
            Check(w.Hero.ScrollableHeight < 1 && w.Starters.ActualHeight <= 55, "all three prompts fit without scrolling");
            Check(w.Web.Content as string == "Web" && AutomationProperties.GetName(w.Web) == "Web in replies" &&
                w.ReplyDestination.ActualWidth > 30 && w.DirectLabel.ActualWidth > 40 &&
                w.ModelPicker.TranslatePoint(new Point(w.ModelPicker.ActualWidth, 0), w.ComposerTools).X <=
                    (w.SearchButton.Visibility == Visibility.Visible ? w.SearchButton : w.MicButton).TranslatePoint(new Point(), w.ComposerTools).X + 1,
                "long names fit beside search and send in the smallest composer");
            Check(!directory.EnumerateFileSystemInfos().Any(), "fixture stayed in memory");
            Console.WriteLine("Unified home, project library and machine views passed offscreen checks.");
        }
        finally { directory.Delete(); }
    }
}
