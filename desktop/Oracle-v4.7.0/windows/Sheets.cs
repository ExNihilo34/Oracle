using System.IO;
using System.Windows;
using System.Windows.Automation;
using System.Windows.Controls;
using System.Windows.Media;
using System.Windows.Input;
using System.Text.Json.Nodes;
using Microsoft.Win32;

namespace OracleWindows;

internal class Sheet : Window
{
    protected readonly StackPanel Body = new();
    protected readonly TextBlock Status;
    protected readonly Button Apply;
    protected readonly Button Dismiss;
    protected readonly WrapPanel Actions = new() { HorizontalAlignment = HorizontalAlignment.Right };
    protected Brush ColorOf(string key) => (Brush)FindResource(key);
    protected TextBlock Note(string text, int size = 14, string color = "Soft") => new()
    {
        Text = text,
        FontSize = size,
        LineHeight = Math.Ceiling(size * 1.42),
        FontWeight = size >= 17 ? FontWeights.SemiBold : FontWeights.Normal,
        TextWrapping = TextWrapping.Wrap,
        Foreground = ColorOf(color),
        Margin = new Thickness(0, 4, 0, 4)
    };
    protected Button ActionButton(string text, RoutedEventHandler action, bool primary = false)
    {
        var b = new Button
        {
            Content = text, Margin = new Thickness(8, 3, 0, 0), Padding = new Thickness(15, 7, 15, 7),
            MinHeight = 37, MinWidth = 78, FontSize = 14, FontWeight = FontWeights.SemiBold
        };
        if (primary) b.Style = (Style)FindResource("Primary");
        b.Click += action; return b;
    }
    protected TextBlock Field(string name, FrameworkElement element)
    {
        var title = Note(name, 14, "Ink");
        title.FontWeight = FontWeights.SemiBold;
        title.Margin = new Thickness(0, Body.Children.Count == 0 ? 3 : 13, 0, 6);
        AutomationProperties.SetName(element, name);
        AutomationProperties.SetLabeledBy(element, title);
        element.MinHeight = 39;
        Body.Children.Add(title); Body.Children.Add(element);
        return title;
    }
    protected void Warn(string text) { Status.Text = text; Status.Foreground = ColorOf("Warn"); }
    protected Sheet(Window? owner, string title, string action, int height = 520)
    {
        if (owner?.IsLoaded == true) Owner = owner;
        Title = title + " – Oracle"; Style = (Style)FindResource("Glass");
        Width = Math.Min(580, SystemParameters.WorkArea.Width - 30); MinWidth = 475;
        Height = Math.Min(height, SystemParameters.WorkArea.Height - 30); MinHeight = 345;
        WindowStartupLocation = WindowStartupLocation.CenterOwner;
        ShowInTaskbar = false;
        var root = new DockPanel { Background = ColorOf("Base"), LastChildFill = true };
        var header = new DockPanel { Margin = new Thickness(24, 18, 24, 14) };
        var glyph = new TextBlock
        {
            Text = title switch {
                "Settings" => "\uE713", "Session monitor" => "\uE9D9", "Machines" or "Add a machine" or "Let another machine use this PC" => "\uE772",
                "Review web search" => "\uE774", "Review file text" or "Text of this file" or "Document" or "Documents" => "\uE8A5", "Rename chat" or "Rename device" => "\uE8AC", "Phones and other devices" => "\uE8EA", "Running programs" => "\uE756",
                "Folders for this chat" or "What may Oracle do here?" => "\uE8B7", "Thinking" => "\uE945", "What Oracle knows" => "\uE8F1", "Add a note" or "Edit note" or "Add a lesson" or "Edit lesson" => "\uE70F", "Council" or "Council seats" => "\uE902", "Project" => "\uE8B7", "Permissions" => "\uEA18", "Local models" => "\uE950", "Get models" => "\uE896", "Find in this chat" => "\uE721", _ => "\uE946"
            },
            FontFamily = new FontFamily("Segoe Fluent Icons, Segoe MDL2 Assets"),
            FontSize = 17, Foreground = ColorOf("Mint"),
            HorizontalAlignment = HorizontalAlignment.Center, VerticalAlignment = VerticalAlignment.Center
        };
        glyph.IsHitTestVisible = false;
        header.Children.Add(new Border
        {
            Child = glyph, Background = new SolidColorBrush(Color.FromArgb(26, 99, 255, 189)),
            Width = 36, Height = 36, CornerRadius = new CornerRadius(11), Margin = new Thickness(0, 0, 13, 0)
        });
        var name = Note(title, 22, "Ink"); name.Margin = new Thickness(0);
        name.VerticalAlignment = VerticalAlignment.Center;
        header.Children.Add(name);
        DockPanel.SetDock(header, Dock.Top); root.Children.Add(header);
        Dismiss = ActionButton("Cancel", (_, _) => Close()); Dismiss.IsCancel = true;
        Dismiss.Style = (Style)FindResource("Quiet");
        Dismiss.Foreground = ColorOf("Ink");
        Apply = ActionButton(action, (_, _) => Commit(), true);
        Actions.Children.Add(Dismiss); Actions.Children.Add(Apply);
        var footer = new StackPanel();
        Status = Note("", 13); Status.Margin = new Thickness(0, 0, 0, 8);
        var statusStyle = new Style(typeof(TextBlock));
        var empty = new Trigger { Property = TextBlock.TextProperty, Value = "" };
        empty.Setters.Add(new Setter(VisibilityProperty, Visibility.Collapsed));
        statusStyle.Triggers.Add(empty); Status.Style = statusStyle;
        AutomationProperties.SetLiveSetting(Status, AutomationLiveSetting.Polite);
        footer.Children.Add(Status); footer.Children.Add(Actions);
        var strip = new Border
        {
            Child = footer, Background = ColorOf("Side"), BorderBrush = ColorOf("Edge"),
            BorderThickness = new Thickness(0, 1, 0, 0), Padding = new Thickness(24, 12, 24, 15)
        };
        DockPanel.SetDock(strip, Dock.Bottom); root.Children.Add(strip);
        Body.Margin = new Thickness(24, 0, 24, 16);
        var viewport = new ScrollViewer
        {
            Content = Body, VerticalScrollBarVisibility = ScrollBarVisibility.Auto,
            HorizontalScrollBarVisibility = ScrollBarVisibility.Disabled, Focusable = false
        };
        KeyboardNavigation.SetTabIndex(viewport, 0);
        KeyboardNavigation.SetTabIndex(strip, 1);
        root.Children.Add(viewport);
        Content = root;
    }
    protected virtual void Commit() { DialogResult = true; }
    internal static bool Confirm(Window owner, string title, string note, string action)
    {
        var sheet = new Sheet(owner, title, action, 308);
        sheet.Body.Children.Add(sheet.Note(note, 16, "Ink"));
        sheet.Loaded += (_, _) => sheet.Dismiss.Focus();
        return sheet.ShowDialog() == true;
    }
}
internal sealed class NameSheet : Sheet
{
    readonly TextBox title = new() { MaxLength = 110 };
    internal string Result => title.Text.Trim();
    internal NameSheet(Window owner, string initial, bool project = false, string what = "Rename chat") : base(owner, project ? "Create project" : what, project ? "Create" : "Rename", 345)
    {
        title.Text = initial;
        Field(project ? "Project name" : "New title", title);
        Loaded += (_, _) => { title.Focus(); title.SelectAll(); };
        title.PreviewKeyDown += (_, e) => { if (e.Key == Key.Enter) { e.Handled = true; Commit(); } };
    }
    protected override void Commit()
    {
        if (Result.Length == 0 || Result.Length > 110 || Privacy.Secret(Result)) { Warn("Choose a short title without private credentials."); return; }
        base.Commit();
    }
}
internal sealed class OptionsSheet : Sheet
{
    readonly ComboBox backend = new(), size = new(), limit = new(), heat = new(), contextSize = new();
    static readonly int[] ContextSizes = [0, 8192, 16384, 32768, 65536];
    readonly List<string> modelFolders = [];
    readonly CheckBox updates = new() { Content = "Check GitHub for Windows updates", Margin = new Thickness(0,14,0,0) };
    readonly TextBox port = new();
    readonly CheckBox rain = new() { Content = "Show digital rain at the edges of chat", Margin = new Thickness(0, 18, 0, 3) };
    readonly CheckBox search = new() { Content = "Offer web search in new direct chats", Margin = new Thickness(0, 14, 0, 3) };
    readonly CheckBox helpers = new() { Content = "Allow choosing paired Java models", Margin = new Thickness(0, 12, 0, 0) };
    readonly StackPanel files = new();
    readonly bool hasChild;
    readonly Options old;
    internal string? Engine, Model;
    internal bool KeepChild => hasChild && backend.SelectedIndex == 4;
    public Options Result { get; private set; }
    internal OptionsSheet(Window owner, Options opts, bool child, bool oracleChat = false) : base(owner, "Settings", "Save", 780)
    {
        old = opts; Result = opts; hasChild = child;
        var appearance = new DockPanel { Margin = new Thickness(0, 0, 0, 4) };
        size.ItemsSource = Enumerable.Range(13, 14).ToArray(); size.SelectedItem = opts.TextSize;
        size.MinWidth = 92;
        AutomationProperties.SetName(size, "Text size for all chats");
        DockPanel.SetDock(size, Dock.Right);
        appearance.Children.Add(size);
        var label = Note("Text size for all chats", 15, "Ink");
        label.VerticalAlignment = VerticalAlignment.Center;
        appearance.Children.Add(label);
        Body.Children.Add(appearance);
        rain.Margin = new Thickness(0, 7, 0, 0);
        rain.IsChecked = opts.Rain; Body.Children.Add(rain);
        updates.IsChecked = opts.CheckUpdates;
        Body.Children.Add(updates);
        Body.Children.Add(Note("Only release information is requested. You choose when to install. Press F1 to check now.", 13));
        var direct = Note("Direct chats", 18, "Mint");
        direct.Margin = new Thickness(0, 18, 0, 0);
        Body.Children.Add(direct);
        Body.Children.Add(Note("The settings below apply only to direct chats. Use Models & tools for Oracle chats.", 13));
        string[] connections = ["Local server", "Oracle Java", "Load a GGUF file", "Oracle service API"];
        backend.ItemsSource = child ? connections.Append("Keep running GGUF").ToArray() : connections;
        backend.SelectedIndex = child ? 4 : opts.Java ? 1 : opts.Port == OracleService.DefaultPort ? 3 : 0;
        Field("Direct connection", backend);
        port.Text = opts.Port.ToString(); port.MaxLength = 5;
        var portLabel = Field("Local server port", port);
        var help = Note("");
        Body.Children.Add(help);
        helpers.IsChecked = opts.AllowHelpers;
        Body.Children.Add(helpers);
        foreach (bool engine in new[] { true, false })
        {
            var line = ActionButton(engine ? "Choose llama-server.exe" : "Choose a GGUF model", (_, _) => { });
            line.Margin = new Thickness(0, 7, 0, 1);
            line.Click += (_, _) =>
            {
                var file = new OpenFileDialog
                {
                    Filter = engine ? "llama-server.exe|llama-server.exe" : "GGUF model|*.gguf",
                    Multiselect = false,
                    CheckFileExists = true,
                    DereferenceLinks = false,
                    AddToRecent = false,
                    Title = engine ? "Choose llama-server.exe – Oracle" : "Choose a GGUF model – Oracle"
                };
                if (file.ShowDialog(this) != true) return;
                if (engine) Engine = file.FileName; else Model = file.FileName;
                line.Content = Privacy.Short(Path.GetFileName(file.FileName), 47);
            };
            files.Children.Add(line);
        }
        Body.Children.Add(files);
        void ShowSource()
        {
            files.Visibility = backend.SelectedIndex == 2 ? Visibility.Visible : Visibility.Collapsed;
            helpers.Visibility = backend.SelectedIndex == 1 ? Visibility.Visible : Visibility.Collapsed;
            port.IsEnabled = backend.SelectedIndex == 0;
            port.Visibility = portLabel.Visibility = port.IsEnabled ? Visibility.Visible : Visibility.Collapsed;
            Apply.Content = backend.SelectedIndex == 2 ? oracleChat ? "Start direct chat" : "Start model" : "Save";
            Status.Foreground = ColorOf("Soft");
            Status.Text = backend.SelectedIndex == 2 && oracleChat
                ? "Starting a local model opens a separate direct chat."
                : oracleChat ? "Your current Oracle chat will keep its model and destination."
                : "Check your direct connection before sharing private information.";
            help.Text = backend.SelectedIndex switch
            {
                1 => "Oracle Java uses port 18484. Helpers can receive chat text and photos. Memory pooling is controlled separately in Machines.",
                2 => "Run a trusted llama.cpp binary on a private port. The GGUF loads offline for this session only. Changing connections unloads it.",
                3 => "The direct API on port 8484 may share work with paired machines. Saved direct chats use local history.",
                4 => "The model will unload when you leave this connection or quit.",
                _ => "Use a trusted server on 127.0.0.1, such as llama.cpp. The default port is 8080. No credentials are sent."
            };
        }
        backend.SelectionChanged += (_, _) => ShowSource(); ShowSource();
        heat.ItemsSource = Enumerable.Range(0, 21).Select(i => i / 10d).ToArray(); heat.SelectedItem = opts.Temperature;
        limit.ItemsSource = new[] { 128, 256, 512, 1024, 2048, 4096, 8192, 16384, 32768, 65536, opts.Limit }.Distinct().Order().ToArray();
        limit.SelectedItem = opts.Limit;
        var values = new Grid { Margin = new Thickness(0, 13, 0, 0) };
        void Setting(string label, ComboBox combo, string helpText)
        {
            int col = values.ColumnDefinitions.Count;
            values.ColumnDefinitions.Add(new ColumnDefinition());
            var cell = new StackPanel { Margin = new Thickness(col == 0 ? 0 : 6, 0, col == 0 ? 6 : 0, 0) };
            var name = Note(label, 13, "Ink"); name.FontWeight = FontWeights.SemiBold;
            AutomationProperties.SetName(combo, label);
            AutomationProperties.SetHelpText(combo, helpText);
            combo.ToolTip = helpText;
            cell.Children.Add(name); cell.Children.Add(combo);
            Grid.SetColumn(cell, col); values.Children.Add(cell);
        }
        Setting("Temperature", heat, "Choose a lower value for more consistent replies.");
        Setting("Reply limit", limit, "Maximum number of tokens in each reply.");
        Body.Children.Add(values);
        Body.Children.Add(Note("Lower temperatures give more consistent replies. Reply limits are in tokens.", 13));
        contextSize.ItemsSource = new[] { "Automatic", "8K", "16K", "32K", "64K" };
        contextSize.SelectedIndex = Array.IndexOf(ContextSizes, opts.ContextSize);
        AutomationProperties.SetName(contextSize, "Context size");
        Body.Children.Add(Note("Context size", 13, "Ink"));
        Body.Children.Add(contextSize);
        Body.Children.Add(Note("Applies the next time Oracle loads a model on this PC. Larger conversations use more memory.", 13));
        modelFolders.AddRange(opts.ModelFolders ?? []);
        var folderList = new StackPanel { Margin = new Thickness(0, 6, 0, 0) };
        void RenderFolders()
        {
            folderList.Children.Clear();
            foreach (var path in modelFolders)
            {
                var line = new DockPanel();
                var remove = ActionButton("Remove", (_, _) => { modelFolders.Remove(path); RenderFolders(); });
                remove.ToolTip = "Stop scanning this folder. Its files stay in place.";
                DockPanel.SetDock(remove, Dock.Right);
                line.Children.Add(remove);
                line.Children.Add(Note(path, 13, "Ink"));
                folderList.Children.Add(line);
            }
        }
        var add = ActionButton("Add a model folder", (_, _) =>
        {
            if (modelFolders.Count >= 12) { Warn("Remove a folder before adding another."); return; }
            var picker = new OpenFolderDialog { Title = "Choose a local folder containing GGUF models" };
            if (picker.ShowDialog(this) != true) return;
            try
            {
                string path = ModelLibrary.ValidateFolder(picker.FolderName);
                if (path.Length > 512) { Warn("Choose a shorter folder path."); return; }
                if (!modelFolders.Contains(path, StringComparer.OrdinalIgnoreCase)) modelFolders.Add(path);
                RenderFolders();
                Status.Text = "Save to update the local model list.";
                Status.Foreground = ColorOf("Soft");
            }
            catch (Notice e) { Warn(e.Message); }
            catch { Warn("This folder couldn’t be opened. Choose another local folder."); }
        });
        add.HorizontalAlignment = HorizontalAlignment.Left;
        add.Margin = new Thickness(0, 10, 0, 0);
        Body.Children.Add(add);
        Body.Children.Add(folderList);
        Body.Children.Add(Note("Oracle looks for GGUF files in these folders. Linked folders are skipped.", 13));
        RenderFolders();
        search.IsChecked = opts.SearchDefault; Body.Children.Add(search);
        Body.Children.Add(Note("Review the exact terms before sending a search to Bing.", 13));
    }
    protected override void Commit()
    {
        int number = backend.SelectedIndex == 3 ? OracleService.DefaultPort : old.Port;
        if (backend.SelectedIndex == 0 && (!int.TryParse(port.Text, out number) || number is < 1024 or > 65535))
        {
            Warn("Choose a port from 1024 to 65535."); return;
        }
        if (backend.SelectedIndex == 2)
        {
            if (Model == null || Engine == null) { Warn("Choose a local executable and a model."); return; }
            if (!Confirm(this, "Start llama.cpp?", Engine + "\n\nOnly run an executable you trust. The selected GGUF will load into memory.", "Start model")) return;
        }
        else { Model = Engine = null; }
        bool session = KeepChild || backend.SelectedIndex == 2;
        bool java = session ? old.Java : backend.SelectedIndex == 1;
        Result = new Options(number, java, (double)(heat.SelectedItem ?? old.Temperature),
            (int)(limit.SelectedItem ?? old.Limit), (int)(size.SelectedItem ?? old.TextSize), rain.IsChecked == true,
            java == old.Java && old.Port == number ? old.Model : "", search.IsChecked == true,
            session ? old.AllowHelpers : java && helpers.IsChecked == true,
            contextSize.SelectedIndex < 0 ? old.ContextSize : ContextSizes[contextSize.SelectedIndex],
            modelFolders.Count == 0 ? null : modelFolders.ToArray(), updates.IsChecked == true);
        base.Commit();
    }
}
internal sealed class SearchSheet : Sheet
{
    readonly TextBox terms = new() { MaxLength = 150, TextWrapping = TextWrapping.Wrap };
    public bool Skip { get; private set; }
    public string Query => terms.Text.Trim();
    internal SearchSheet(Window owner, string initial) : base(owner, "Review web search", "Search and send", 380)
    {
        Body.Children.Add(Note("Bing receives only the terms below. Your model gets your message and excerpts from the results."));
        Field("Public search terms", terms);
        Actions.Children.Insert(1, ActionButton("Send without search", (_, _) => { Skip = true; DialogResult = true; }));
        if (Gateway.PublicQuery(initial)) terms.Text = initial;
        Status.Text = "Remove personal details and private links before searching.";
        Loaded += (_, _) => { terms.Focus(); terms.SelectAll(); };
        terms.PreviewKeyDown += (_, e) => { if (e.Key == Key.Enter) { e.Handled = true; Commit(); } };
    }
    protected override void Commit()
    {
        if (!Gateway.PublicQuery(Query)) { Warn("Enter a short public topic without private details, long numbers or links."); return; }
        base.Commit();
    }
}

internal sealed class MachinesSheet : Sheet
{
    readonly Gateway api;
    readonly CancellationTokenSource closed = new();
    readonly ComboBox mode = new() { ItemsSource = new[] { "Off", "Same model", "Any ready model" } };
    readonly ComboBox pool = new() { ItemsSource = new[] { "Off", "Auto • only if needed", "All eligible" } };
    readonly StackPanel helpers = new();
    readonly TextBlock info;
    readonly CheckBox master = new() { Content = "Borrow from paired machines", Margin = new Thickness(0, 12, 0, 4) };
    readonly Dictionary<string, CheckBox> checks = [];
    JsonArray? exclusions;
    readonly Button refresh;
    readonly string[] modes = ["off", "same", "any"], pools = ["off", "auto", "all"];
    int version = -1;
    bool busy, changed;
    public bool Changed => changed;
    internal MachinesSheet(Window owner, Gateway api) : base(owner, "Machines", "Apply", 710)
    {
        this.api = api;
        Body.Children.Add(Note("These controls apply to Oracle Java on this PC. This list shows paired machines that allow lending. Choose Refresh to check again."));
        Body.Children.Add(master);
        Field("When this PC is busy", mode); Field("Pool memory", pool);
        info = Note(""); Body.Children.Add(info);
        Body.Children.Add(Note("Paired helpers", 18, "Ink")); Body.Children.Add(helpers);
        refresh = ActionButton("Refresh", (_, _) => _ = Load(true));
        Actions.Children.Insert(0, refresh); Apply.IsEnabled = false;
        Loaded += (_, _) => _ = Load(false);
        Closed += (_, _) => closed.Cancel();
        Closing += (_, e) => { if (busy && !Dismiss.IsEnabled) e.Cancel = true; };
    }
    static string Clean(string? s) => string.IsNullOrWhiteSpace(s) || Privacy.Secret(s) ? "" : Privacy.Short(s, 160);
    void ShowData(JsonObject data)
    {
        int next = data["version"]!.GetValue<int>();
        var rows = data["helpers"]!.AsArray();
        exclusions = data["disabled"]?.AsArray();
        if (next < 0 || rows.Count > 256) throw new InvalidDataException();
        master.IsChecked = data["enabled"]!.GetValue<bool>();
        mode.SelectedIndex = Array.IndexOf(modes, data["mode"]!.GetValue<string>());
        pool.SelectedIndex = Array.IndexOf(pools, data["pool"]!.GetValue<string>());
        if (mode.SelectedIndex < 0 || pool.SelectedIndex < 0) throw new InvalidDataException();
        pool.IsEnabled = data["rpcSupported"]!.GetValue<bool>();
        var used = string.Join(", ", data["active"]?.AsArray().Select(s => Clean(s?.GetValue<string>())) ?? []);
        info.Text = (!pool.IsEnabled ? "Pooling is unavailable with this engine. " : "") + (used == "" ? "Manual model selection remains available when both options are off." : "Using " + used);
        checks.Clear(); helpers.Children.Clear();
        foreach (var h in rows)
        {
            var id = h!["id"]!.GetValue<string>(); if (string.IsNullOrWhiteSpace(id)) throw new InvalidDataException();
            string state = h["busy"]?.GetValue<bool>() == true ? "In use" : h["online"]?.GetValue<bool>() != true ? "Offline" : h["ready"]?.GetValue<bool>() == true ? "Ready" : "Online";
            string name = Clean(h["name"]?.GetValue<string>());
            var check = new CheckBox { IsChecked = h["enabled"]!.GetValue<bool>(), Content = Privacy.Short(name == "" ? "Helper" : name, 33), Margin = new Thickness(0, 10, 0, 3) };
            checks.Add(id, check); helpers.Children.Add(check);
            var memory = (h["memoryBytes"]?.GetValue<long>() ?? 0) / 1073741824.0;
            helpers.Children.Add(Note($"{state}   ·   {memory:F1} GiB   ·   {h["models"]?.GetValue<int>() ?? 0} models    " + Clean(h["message"]?.GetValue<string>())));
        }
        if (rows.Count == 0) helpers.Children.Add(Note("No paired helpers yet."));
        version = next; Status.Foreground = ColorOf("Soft"); Status.Text = Clean(data["message"]?.GetValue<string>());
    }
    async Task Load(bool probe, object? update = null)
    {
        if (busy) return; busy = true;
        Body.IsEnabled = refresh.IsEnabled = Apply.IsEnabled = false;
        Dismiss.IsEnabled = update == null;
        Status.Text = probe ? "Checking helpers…" : update != null ? "Applying changes…" : "Reading settings…";
        try
        {
            var result = await api.Machines(probe, update, closed.Token);
            if (closed.IsCancellationRequested) return;
            if (update != null && result["version"]?.GetValue<int>() != version + 1) throw new InvalidDataException();
            ShowData(result); changed |= probe || update != null;
            if (update != null) Status.Text = "Saved to Oracle Java. " + Status.Text;
        }
        catch (Exception ex)
        {
            version = -1;
            Warn(ex is Notice ? ex.Message : "Open Oracle Java with Machines support on port 18484, then refresh.");
        }
        finally
        {
            busy = false; Dismiss.IsEnabled = refresh.IsEnabled = true; Body.IsEnabled = Apply.IsEnabled = version >= 0;
        }
    }
    protected override void Commit()
    {
        if (busy || version < 0) return;
        if (master.IsChecked == true && !Confirm(this, "Allow borrowing?",
            "Remote models can see conversations and images sent to them. Pooled machines receive model layers and computation data and may fetch a matching engine. Use only trusted helpers.", "Allow")) return;
        _ = Load(false, new
        {
            version,
            enabled = master.IsChecked == true,
            mode = modes[mode.SelectedIndex],
            pool = pools[pool.SelectedIndex],
            disabled = Gateway.Exclusions(exclusions, checks.ToDictionary(pair => pair.Key, pair => pair.Value.IsChecked == true))
        });
    }
}
