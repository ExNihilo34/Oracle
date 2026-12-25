using System.IO;
using System.Windows;
using System.Windows.Controls;
using System.Windows.Media;
using System.Windows.Media.Imaging;
using System.Reflection;
using OracleWindows;

// No desktop surfaces or servers. Never call Application.Run, Window.Show, or the real startup.
static class Layout
{
    static void Draw(MainWindow window, int width, int height, string name, string? output)
    {
        var visual = (FrameworkElement)window.Content;
        visual.Measure(new Size(width, height)); visual.Arrange(new Rect(0, 0, width, height)); visual.UpdateLayout();
        if (window.IsVisible || window.IsLoaded) throw new Exception("The test must stay offscreen");
        foreach (var c in new FrameworkElement[] { window.Draft, window.Send, window.Models, window.Web, window.SideBar, window.Plus, window.Preview, window.Remove })
        {
            if (c.Visibility == Visibility.Collapsed || c == window.Remove && window.Preview.Visibility == Visibility.Collapsed) continue;
            var p = c.TranslatePoint(new Point(), visual);
            if (c.ActualWidth < 35 || c.ActualHeight < 12 || p.X < 0 || p.Y < 0 || p.X + c.ActualWidth > width + 1 || p.Y + c.ActualHeight > height + 1)
                throw new Exception("Layout overflow in " + c.Name + " at " + width + ", position " + p + " size " + c.RenderSize);
        }
        Save(visual, width, height, name, output);
    }
    static string SampleImage(string folder)
    {
        string path = Path.Combine(folder, "fixture.png");
        var png = new PngBitmapEncoder();
        const int width = 2048, height = 1024;
        byte[] pixels = new byte[width * height * 4];
        for (int y = 0; y < height; y++) for (int x = 0; x < width; x++)
        {
            int i = 4 * (y * width + x);
            pixels[i] = (byte)(140 + x * 100 / width);
            pixels[i + 1] = (byte)(40 + y * 200 / height);
            pixels[i + 2] = (byte)(200 - x * 140 / width); pixels[i + 3] = 255;
        }
        png.Frames.Add(BitmapFrame.Create(BitmapSource.Create(width, height, 96, 96, PixelFormats.Bgra32, null, pixels, width * 4)));
        using (var file = File.Create(path)) png.Save(file);
        var data = Task.Run(() => MainWindow.EncodePicture(path)).GetAwaiter().GetResult();
        if (!Privacy.Image(data) || MainWindow.Picture(data, 320) is not { PixelWidth: 320, PixelHeight: 160 } ||
            MainWindow.Picture("https://example.org/", 100) != null) throw new Exception("Local photo conversion failed.");
        using var stream = new MemoryStream(Convert.FromBase64String(data[Privacy.ImagePrefix.Length..]));
        var frame = new JpegBitmapDecoder(stream, BitmapCreateOptions.None, BitmapCacheOption.OnLoad).Frames[0];
        if (frame.PixelWidth != 1536 || frame.PixelHeight != 768) throw new Exception("Wrong photo bound.");
        File.WriteAllText(path, "This is a file, not a picture");
        try { MainWindow.EncodePicture(path); throw new Exception("Expected invalid picture rejection."); }
        catch (Notice) { }
        return data;
    }
    static void SheetLayout(Window window, int width, int height, string name, string? output)
    {
        var visual = (FrameworkElement)window.Content;
        visual.Measure(new Size(width, height)); visual.Arrange(new Rect(0, 0, width, height)); visual.UpdateLayout();
        if (window.IsVisible || window.IsLoaded || visual.ActualWidth < 380 || visual.ActualHeight < 250)
            throw new Exception("Offscreen sheet failed: " + name);
        Save(visual, width, height, name, output);
    }
    internal static void Save(FrameworkElement visual, int width, int height, string name, string? output)
    {
        if (output == null) return;
        var bitmap = new RenderTargetBitmap(width, height, 96, 96, PixelFormats.Pbgra32);
        bitmap.Render(visual);
        var png = new PngBitmapEncoder(); png.Frames.Add(BitmapFrame.Create(bitmap));
        using var file = File.Create(Path.Combine(output, name + "-" + width + ".png"));
        png.Save(file);
    }
    static void Review44(MainWindow w, string root, string? output)
    {
        using var client = new WindowsUpdates();
        var update = new WindowsUpdateSheet(w, client, null, () => false);
        SheetLayout(update, 530, 490, "updates", output);
        var release = new WindowsRelease(new Version(4, 5, 1), new("fixture", 1, null), new("sum", 1, null));
        var ready = new WindowsUpdateSheet(w, client, release, () => false);
        SheetLayout(ready, 475, 455, "updates-ready", output);
        var exit = new ExitReplySheet(w, true);
        var tools = new ExitReplySheet(w, false);
        SheetLayout(exit, 530, 340, "close-reply", output);
        SheetLayout(tools, 475, 340, "close-tools", output);
        static Button Primary(Sheet sheet) => (Button)typeof(Sheet)
            .GetField("Apply", BindingFlags.NonPublic | BindingFlags.Instance)!.GetValue(sheet)!;
        if (Primary(update).Visibility != Visibility.Collapsed || Primary(ready).Visibility != Visibility.Visible ||
            !Equals(Primary(exit).Content, "Close, let Oracle finish") || !Equals(Primary(tools).Content, "Stop and close"))
            throw new Exception("Wrong release or close action.");
        Primary(ready).RaiseEvent(new RoutedEventArgs(Button.ClickEvent));
        if (ready.Chosen != null) throw new Exception("Restart allowed during a pending reply.");
        App.WriteFailureReport(root, new IOException("example conversation text"));
        string log = File.ReadAllText(Path.Combine(root, "last-error.log"));
        if (!log.EndsWith("  storage") || log.Contains("example conversation text")) throw new Exception("Unsafe report.");
        if (OracleService.Incompatible("{\"app\":\"oracle\",\"version\":\"3.4.0\"}"u8.ToArray()) == null ||
            OracleService.Incompatible("{\"app\":\"oracle\",\"version\":\"3.5.1\"}"u8.ToArray()) != null ||
            OracleService.Incompatible("unrelated"u8.ToArray()) != null) throw new Exception("Service version advice.");
        string path = Path.Combine(root, "Oracle.lnk");
        string one = Path.Combine(root, "first.exe"), two = Path.Combine(root, "second.exe");
        File.WriteAllText(one, "fixture");
        File.WriteAllText(two, "fixture");
        if (OracleShortcuts.SetTarget(path, one, two, false) || !OracleShortcuts.SetTarget(path, one, one, true) ||
            OracleShortcuts.SetTarget(path, two, two, true) || !OracleShortcuts.SetTarget(path, one, two, false))
            throw new Exception("Shortcut did not follow only its own installation.");
    }
    [STAThread]
    static void Main(string[] args)
    {
        var host = new App { LayoutOnly = true }; host.InitializeComponent();
        if (args is ["--voice-live", ..]) { VoiceLive.Run(args.Contains("--devices")); return; }
        if (args is ["--voice", var pictures]) { VoiceWorkflow.Run(pictures); return; }
        if (args is ["--render-brand"]) { BrandAssets.Render(); return; }
        if (args is ["--endurance", var duration] && int.TryParse(duration, out int minutes) && minutes is >= 0 and <= 300)
        {
            Endurance.Run(minutes);
            return;
        }
        if (args is ["--session-endurance", var length] && int.TryParse(length, out int sessions) && sessions is >= 0 and <= 120)
        {
            // Between exercises the last unshown fixture window closes.
            host.ShutdownMode = ShutdownMode.OnExplicitShutdown;
            SessionEndurance.Run(sessions);
            return;
        }
        if (args is ["--approval-endurance"]) { ApprovalWorkflow.Run(null, endurance: true); return; }
        if (args is ["--live-speed-qwen"]) { LiveSpeed.Run(qwen: true); return; }
        if (args is ["--live-speed"]) { LiveSpeed.Run(); return; }
        if (args is ["--live-gemma"]) { Live.Run(); return; }
        var root = Directory.CreateTempSubdirectory("oracle-layout-");
        try
        {
            var w = new MainWindow(new Workspace(root.FullName));
            if (w.Title != "Home – Oracle") throw new Exception("Oracle needs the screen control exclusion suffix.");
            var flags = BindingFlags.Instance | BindingFlags.NonPublic;
            typeof(MainWindow).GetField("loaded", flags)!.SetValue(w, true);
            LocalModel fixture = new(@"E:\Models\Gemma-4-E4B-it-Q4_K_M.gguf", 4977171584, @"E:\Models\mmproj-BF16.gguf");
            var library = new ModelLibrary(@"C:\Local\Oracle\engine\b13560-cuda\llama-server.exe", [fixture]);
            typeof(MainWindow).GetField("library", flags)!.SetValue(w, library);
            w.Models.ItemsSource = new Model[] { new("sample", "Example local model") };
            w.Models.SelectedIndex = 0;
            w.Intro.Text = "Ready to chat";
            w.Endpoint.Text = "127.0.0.1:8080";
            w.Connection.Text = "Local server";
            w.Activity.Text = "Idle   ·   App CPU 0.3%";
            w.Status.Text = "Saved locally   ·   Enter to send   ·   Shift+Enter for a new line";
            string? output = args.Length > 0 ? args[0] : null;
            var render = typeof(MainWindow).GetMethod("OpenConversation", flags)!;
            render.Invoke(w, [new Conversation()]);
            if (w.Web.IsChecked != true) throw new Exception("Default web search requires visible review");
            Draw(w, 790, 540, "home", output); Draw(w, 1280, 800, "home", output);
            Draw(w, 3440, 1400, "home", output); Draw(w, 3440, 1440, "home-full", output);
            if (w.WelcomeSpace.Height <= 0) throw new Exception("Tall welcome layout did not group the composer.");
            Draw(w, 1520, 1010, "home", output);
            var chat = new Conversation { Title = "Exploring the evening sky", Search = false };
            chat.Turns.Add(new("user", "How do I spot the brightest planets tonight?"));
            chat.Turns.Add(new("assistant", "Start just after sunset. Look west for a bright, steady point of light. Planets usually twinkle less than stars.\n\nIf you have binoculars, try Jupiter. Its four brightest moons often appear in a line beside it.", "Example local model"));
            ((List<Conversation>)typeof(MainWindow).GetField("history", flags)!.GetValue(w)!).Add(chat);
            render.Invoke(w, [chat]);
            if (w.Web.IsChecked != false) throw new Exception("Must honor a chat's search opt out.");
            Draw(w, 790, 540, "chat", output); Draw(w, 1280, 800, "chat", output); Draw(w, 3440, 1400, "chat", output);
            if (w.WelcomeSpace.Height != 0) throw new Exception("Message view lost reading space.");
            var commands = w.ChatCommands();
            if (commands.IsOpen || commands.Items.OfType<MenuItem>().Any(item => item.Icon == null)) throw new Exception("Missing command glyph.");
            var surface = (FrameworkElement)commands.Template.LoadContent();
            surface.Measure(new Size(320, 580));
            if (surface is not Border) throw new Exception("Command surface missing.");
            Draw(w, 478, 495, "chat", output);
            w.Filter.Text = "";
            typeof(MainWindow).GetMethod("SetPanel", flags)!.Invoke(w, [true]);
            Draw(w, 478, 495, "sidebar", output);
            if (w.History.ActualHeight < 108 || w.SmallTools.Visibility != Visibility.Visible ||
                w.FullTools.Visibility != Visibility.Collapsed || w.SmallTools.Children.Count != 4 ||
                w.SmallTools.Children.OfType<Button>().Any(b => b.ActualWidth < 42 || b.ActualHeight < 36))
                throw new Exception("Compact controls crowd chat history.");
            typeof(MainWindow).GetMethod("SetPanel", flags)!.Invoke(w, [false]);
            var snippet = new Conversation { Title = "A short example", Search = false };
            snippet.Turns.Add(new("user", "How do I count the words in a short note?"));
            snippet.Turns.Add(new("assistant", "Split the note into words and count the pieces.\n\n```python\nnote = 'Watch the night sky'\nprint(len(note.split()))\n```\n\nThis prints **4**.", "Example local model", Seconds: 1.4));
            render.Invoke(w, [snippet]);
            Draw(w, 1280, 800, "code", output);
            if (w.WelcomeSpace.Height != 0 || w.FullTools.Visibility != Visibility.Visible)
                throw new Exception("Tool list failed to recover after compact view.");
            var photo = SampleImage(root.FullName);
            var vision = new Conversation { Title = "Review a picture", PendingImage = photo };
            vision.Turns.Add(new("user", "Where is the brightest part?", Image: photo));
            vision.Turns.Add(new("assistant", "## Colour and light\n\nThe **brightest region** is in the lower right.\n\n- Green increases vertically.\n- Blue increases horizontally.", "Example vision model", Seconds: 1.2));
            render.Invoke(w, [vision]);
            var reply = (StackPanel)w.Messages.Children[1];
            var parts = (StackPanel)reply.Children[0];
            if (parts.Children[0] is not RichTextBox prose || !prose.IsReadOnly || prose.Document.Blocks.Count != 4)
                throw new Exception("Expected selectable, inert formatted answer.");
            if (w.Web.IsEnabled || w.Web.Visibility != Visibility.Collapsed || !w.Send.IsEnabled || w.Thumbnail.Source == null)
                throw new Exception("Picture review must be visible and web search paused.");
            Draw(w, 750, 510, "vision", output); Draw(w, 1280, 800, "vision", output);
            var workspace = new Workspace(root.FullName);
            workspace.Save(vision);
            var saved = workspace.History().Single();
            if (saved.PendingImage != null || saved.Turns[0].Image != photo) throw new Exception("Only submitted pictures persist.");
            w.Remove.RaiseEvent(new RoutedEventArgs(Button.ClickEvent));
            if (!w.Web.IsEnabled || w.Web.IsChecked != true || w.Send.IsEnabled || w.Thumbnail.Source != null)
                throw new Exception("Removing an image must restore web preference and clear preview.");
            SheetLayout(new NameSheet(w, "A title"), 530, 320, "rename", output);
            SheetLayout(new OptionsSheet(w, new Options(), false), 530, 630, "settings", output);
            var import = new TextImportSheet(w, "First line\nSecond line", "sample.md", 32000);
            if (!import.Result.StartsWith(TextImport.Start) || import.Result.Contains("sample.md")) throw new Exception("Text preview");
            SheetLayout(import, 630, 605, "import", output);
            var help = new HelpSheet(w);
            if (!help.Title.Contains(App.Build)) throw new Exception("Help does not match the installed version.");
            SheetLayout(help, 530, 595, "help", output);
            SheetLayout(help, 475, 480, "help-compact", output);
            Review44(w, root.FullName, output);
            var picker = new LibrarySheet(w, library, false);
            if (picker.Selection != fixture || picker.Projector != fixture.Projector) throw new Exception("Installed vision pair");
            SheetLayout(picker, 530, 592, "library", output);
            var other = new LocalModel(@"E:\Studio\snapshots\cafe000000000000012345\gemma-4-12b.gguf", 7800L << 20, @"E:\Studio\mmproj.gguf");
            var alpha = new LocalModel(@"E:\Studio\Code\Draft-assistant.gguf", 8100L << 20, null);
            var extra = other with { Path = @"E:\Studio\snapshots\face100000000000054321\gemma-4-12b.gguf" };
            var installed = new ModelLibrary(library.Engine, [fixture, other, alpha, extra]);
            var browser = new LibrarySheet(w, installed, true, other, false, true);
            if (browser.Selection != other || browser.CanStart || browser.Projector != null)
                throw new Exception("Picker lost the running text-only model.");
            SheetLayout(browser, 580, 710, "models", output);
            browser.Filter("draft");
            if (browser.Selection != alpha || !browser.CanStart || browser.Projector != null)
                throw new Exception("Filtered model selection did not update.");
            browser.Filter("NoSuchModel");
            if (browser.CanStart || browser.Selection != null) throw new Exception("Stale model still available.");
            browser.Filter("");
            if (browser.Selection != other || browser.Projector != null || browser.CanStart)
                throw new Exception("Clear search failed to restore the original choice.");
            var recovery = new LibrarySheet(w, installed, true, other, false, false);
            if (recovery.Selection != other || !recovery.CanStart) throw new Exception("Exited child cannot be restarted.");
            var unavailable = new LibrarySheet(w, installed with { Engine = null, Truncated = true }, false);
            if (unavailable.CanStart) throw new Exception("Missing engine allowed a start.");
            SheetLayout(unavailable, 475, 510, "models-offline", output);
            SessionChecks.Run(w, output);
            DelphiAdminChecks.Run(w, output);
            w.Models.ItemsSource = null;
            w.Intro.Text = "Choose an installed model to chat offline on this PC.";
            w.Status.Text = "Chats stay on this PC   ·   Review web searches before sharing";
            render.Invoke(w, [new Conversation()]);
            Draw(w, 1280, 800, "offline", output); Draw(w, 750, 510, "offline", output);
            if (w.Setup.Visibility != Visibility.Visible || w.Send.IsEnabled) throw new Exception("Offline model setup");
            var review = new SearchSheet(w, "Public sample");
            if (!review.Title.EndsWith(" – Oracle")) throw new Exception("Review sheet needs screen control exclusion suffix.");
            if (review.Query != "Public sample" || review.Skip) throw new Exception("Review the original public terms.");
            SheetLayout(review, 530, 330, "query", output);
            using var gateway = new Gateway(8080, true);
            var sheet = new MachinesSheet(w, gateway);
            var data = System.Text.Json.JsonSerializer.SerializeToNode(new
            {
                version = 2,
                enabled = true,
                mode = "same",
                pool = "auto",
                rpcSupported = true,
                active = new[] { "Studio Mac" },
                helpers = new[]{new{id="test-a",name="Studio Mac",enabled=true,online=true,ready=true,
                memoryBytes=64L<<30,models=3,message="Available"}}
            });
            typeof(MachinesSheet).GetMethod("ShowData", flags)!.Invoke(sheet, [data]);
            SheetLayout(sheet, 530, 615, "machines", output);
            ChatWorkflowTests.Run(output);
            DropChecks.Run(output);
            PaletteChecks.Run(output);
            ReadingChecks.Run(output);
            OrbitChecks.Run(output);
            DirectFixLayout.Run();
            FollowFixWorkflow.Run();
            VoiceWorkflow.Run(output);
            string isolated = @"Local\OracleTest-" + Guid.NewGuid().ToString("N");
            using (var old = new EventWaitHandle(false, EventResetMode.AutoReset, isolated + "-direct"))
            {
                if (App.TryWake(isolated, false) || old.WaitOne(0))
                    throw new Exception("Older app must not receive an activation.");
                using var chatSignal = new EventWaitHandle(false, EventResetMode.AutoReset, isolated + App.VersionSignal(false));
                using var settings = new EventWaitHandle(false, EventResetMode.AutoReset, isolated + App.VersionSignal(true));
                if (!App.TryWake(isolated, false) || !chatSignal.WaitOne(0) || settings.WaitOne(0) ||
                    !App.TryWake(isolated, true) || !settings.WaitOne(0) || chatSignal.WaitOne(0) || old.WaitOne(0))
                    throw new Exception("Incorrect activation destination.");
            }
            SheetLayout(new UpgradeNotice(), 475, 345, "upgrade", output);
            Console.WriteLine("Version-specific launch, profile protection and upgrade instructions passed.");
            UnifiedChecks.Run(output);
            LiveReplyChecks.Run(output);
            MoveSheetChecks.Run(w, output);
            FolderSheetChecks.Run(w, output);
            SpeedSheetChecks.Run(w, output);
            ToolReviewChecks.Run(w, output);
            ActivityChecks.Run(w, output);
            CouncilChecks.Run(w, output);
            ProjectSheetChecks.Run(w, output);
            KnowledgeChecks.Run(w, output);
            DevicesChecks.Run(w, output);
            ModelStoreChecks.Run(w, output);
            ArtifactChecks.Run(w, output);
            ApprovalWorkflow.Run(output);
            StopReviewChecks.Run();
            SearchWorkflow.Run(output);
            Endurance.Run(0);
            ExchangeChecks.Run();
            OtherDeviceChecks.Run(output);
            LeaveReplyChecks.Run(output);
            MenuChecks.Run(output);
            var longChat = new Conversation
            {
                Title = "Reading notes",
                Turns = Enumerable.Range(1, 245).Select(i =>
                new Turn(i % 2 == 1 ? "user" : "assistant", i == 3 ? "Horizon sample" : "Short note " + i)).ToList()
            };
            render.Invoke(w, [longChat]);
            if (w.Messages.Children.Count > 62) throw new Exception("Oversized message page.");
            var find = new MessageSearch(w, longChat);
            find.Search("horizon");
            if (find.Chosen != 2) throw new Exception("Search did not reach an earlier page.");
            w.ShowMatch(find.Chosen);
            if (!w.Messages.Children.OfType<StackPanel>().Any(p => ReferenceEquals(p.Tag, longChat.Turns[2])) ||
                w.Messages.Children.Count > 62) throw new Exception("Wrong match page.");
            find.Search("No such message");
            if (find.Chosen != -1) throw new Exception("Search result leaked between terms.");
            render.Invoke(w, [new Conversation()]);
            w.Models.ItemsSource = new Model[] { new("example", "Example local model", Vision: true), new("other", "Alternate text model", Vision: false) };
            typeof(MainWindow).GetMethod("ModelSuggestions", flags)!.Invoke(w, [w.Models.Items.Cast<Model>().ToList()]);
            typeof(MainWindow).GetMethod("Controls", flags)!.Invoke(w, null);
            w.Intro.Text = "Select a model for this conversation. You can switch later.";
            w.Status.Text = "Select a model before sending.";
            Draw(w, 1280, 800, "choose", output);
            ((Button)w.Suggestions.Children[0]).RaiseEvent(new RoutedEventArgs(Button.ClickEvent));
            if (w.Models.SelectedIndex != 0 || w.Suggestions.Visibility != Visibility.Collapsed) throw new Exception("Model shortcut.");
            Draw(w, 478, 495, "compact", output);
            w.Filter.Text = "No matching title";
            w.OpenFirstMatch();
            if (w.History.Items.Count != 0) throw new Exception("Enter opened a stale match.");
            w.Filter.Text = "planets";
            w.OpenFirstMatch();
            if (w.ThreadTitle.Text != chat.Title || w.SideBar.Visibility == Visibility.Visible)
                throw new Exception("Quick open failed to reach the matching conversation.");
            w.Filter.Clear();
            ConversationChecks.Run();
            Console.WriteLine("WPF layouts, image processing and local storage passed. No window displayed.");
        }
        finally
        {
            foreach (var file in root.GetFiles()) file.Delete();
            root.Delete();
        }
    }
}
