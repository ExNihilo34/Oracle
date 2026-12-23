using System.Windows;
using System.Windows.Automation;
using System.Windows.Automation.Peers;
using System.Windows.Controls;
using System.Windows.Input;
using System.Windows.Media;
using System.Windows.Shell;
using System.Windows.Threading;

namespace OracleWindows;

internal sealed partial class Workbench
{
    static SolidColorBrush Ink(string value)
    {
        var brush = new SolidColorBrush((Color)ColorConverter.ConvertFromString(value));
        brush.Freeze();
        return brush;
    }
    static readonly SolidColorBrush Mint = Ink("#63FFBD"), White = Ink("#F1F8F7"), Muted = Ink("#A1B6BC"),
        Panel = Ink("#111C20"), Stroke = Ink("#2D4043"), Warning = Ink("#FFBD87"), Base = Ink("#080D10");
    readonly TextBlock heading = new() { FontWeight = FontWeights.SemiBold, FontSize = 26, TextWrapping = TextWrapping.Wrap };
    readonly TextBlock detail = new()
    {
        TextWrapping = TextWrapping.Wrap,
        LineHeight = 23,
        FontSize = 15,
        Margin = new Thickness(0, 9, 0, 23),
        Foreground = Muted
    };
    readonly TextBlock caption = new()
    {
        VerticalAlignment = VerticalAlignment.Center,
        TextTrimming = TextTrimming.CharacterEllipsis,
        FontSize = 13,
        Foreground = Muted,
        Margin = new Thickness(16, 0, 10, 0)
    };
    readonly TextBlock connection = new() { VerticalAlignment = VerticalAlignment.Center, FontSize = 12 };
    readonly System.Windows.Shapes.Ellipse signal = new() { Width = 7, Height = 7, Margin = new Thickness(0, 1, 7, 0) };
    readonly Grid fallback = new();
    readonly Button options, start, retry, status;
    readonly TextBlock portLabel = new() { FontSize = 12, Foreground = Muted, VerticalAlignment = VerticalAlignment.Center };
    readonly DispatcherTimer heartbeat = new() { Interval = TimeSpan.FromSeconds(6) };
    public Workbench(OracleService service, string profile, Action direct)
    {
        this.service = service; this.profile = profile; openDirect = direct;
        Title = "Workspace – Oracle";
        Width = Math.Min(1440, SystemParameters.WorkArea.Width * .92);
        Height = Math.Min(980, SystemParameters.WorkArea.Height * .94);
        MinWidth = 640; MinHeight = 480;
        UseLayoutRounding = true;
        WindowStartupLocation = WindowStartupLocation.CenterScreen;
        Background = Base; Foreground = White; FontFamily = new FontFamily("Segoe UI");
        Icon = new System.Windows.Media.Imaging.BitmapImage(new Uri($"pack://application:,,,/{typeof(Workbench).Assembly.GetName().Name};component/assets/Oracle.png"));
        WindowChrome.SetWindowChrome(this, new WindowChrome
        {
            CaptionHeight = 46,
            ResizeBorderThickness = new Thickness(5),
            GlassFrameThickness = new Thickness(0),
            CornerRadius = new CornerRadius(0),
            UseAeroCaptionButtons = false
        });
        var surface = new DockPanel { Background = Base };
        Content = surface;
        StateChanged += (_, _) => surface.Margin = WindowState == WindowState.Maximized ? new Thickness(7) : new Thickness(0);
        var bar = new DockPanel();
        var top = new Border { Child = bar, Background = Ink("#131715"), Height = 47, BorderBrush = Ink("#28312D"), BorderThickness = new Thickness(0, 0, 0, 1) };
        DockPanel.SetDock(top, Dock.Top); surface.Children.Add(top);
        var icon = new Image { Source = Icon, Width = 24, Height = 24, Margin = new Thickness(14, 0, 9, 0) };
        bar.Children.Add(icon);
        var word = new TextBlock { Text = "Oracle", FontSize = 15, FontWeight = FontWeights.SemiBold, VerticalAlignment = VerticalAlignment.Center, Margin = new Thickness(0, 0, 11, 0) };
        bar.Children.Add(word);
        options = ButtonFor("Workspace  ▾", ShowMenu, "Workspace menu");
        options.ToolTip = "Workspace menu  ·  F6";
        options.ContextMenu = WorkspaceMenu();
        AutomationProperties.SetAcceleratorKey(options, "F6");
        WindowChrome.SetIsHitTestVisibleInChrome(options, true);
        bar.Children.Add(options);
        var controls = new StackPanel { Orientation = Orientation.Horizontal };
        WindowChrome.SetIsHitTestVisibleInChrome(controls, true);
        DockPanel.SetDock(controls, Dock.Right); bar.Children.Add(controls);
        status = ButtonFor("", CheckNow, "Check workspace connection");
        var state = new StackPanel { Orientation = Orientation.Horizontal };
        state.Children.Add(signal); state.Children.Add(connection);
        status.Content = state;
        controls.Children.Add(status);
        var parallel = ButtonFor("Parallel search", OpenParallelSearch);
        parallel.ToolTip = "Look up public terms alongside screen control";
        parallel.Foreground = Mint;
        parallel.Margin = new Thickness(5, 0, 0, 0);
        controls.Children.Add(parallel);
        var directChat = ButtonFor("Native chat", openDirect);
        directChat.ToolTip = "Open Native chat  ·  Ctrl+Shift+D";
        AutomationProperties.SetAcceleratorKey(directChat, "Ctrl+Shift+D");
        directChat.Foreground = Mint; directChat.Background = Ink("#193228");
        directChat.BorderBrush = Ink("#2B5140"); directChat.Margin = new Thickness(5, 0, 12, 0);
        controls.Children.Add(directChat);
        controls.Children.Add(CaptionButton("\uE921", "Minimize", () => SystemCommands.MinimizeWindow(this)));
        var size = CaptionButton("\uE922", "Maximize", () =>
        {
            if (WindowState == WindowState.Maximized) SystemCommands.RestoreWindow(this); else SystemCommands.MaximizeWindow(this);
        });
        StateChanged += (_, _) =>
        {
            bool large = WindowState == WindowState.Maximized;
            size.Content = large ? "\uE923" : "\uE922"; size.ToolTip = large ? "Restore" : "Maximize";
            AutomationProperties.SetName(size, (string)size.ToolTip);
        };
        controls.Children.Add(size);
        controls.Children.Add(CaptionButton("\uE8BB", "Close workspace", Close));
        bar.Children.Add(caption);
        SizeChanged += (_, _) =>
        {
            parallel.Visibility = ActualWidth < 810 ? Visibility.Collapsed : Visibility.Visible;
            caption.Visibility = ActualWidth < 980 ? Visibility.Collapsed : Visibility.Visible;
            word.Visibility = ActualWidth < 750 ? Visibility.Collapsed : Visibility.Visible;
        };
        surface.Children.Add(content);
        content.Children.Add(fallback);

        var glow = new RadialGradientBrush(Color.FromArgb(31, 67, 221, 147), Colors.Transparent) { RadiusX = .48, RadiusY = .52 };
        glow.Freeze();
        fallback.Background = glow;
        var box = new StackPanel();
        var panel = new Border
        {
            Child = box,
            MaxWidth = 536,
            VerticalAlignment = VerticalAlignment.Center,
            Margin = new Thickness(26, 14, 26, 14),
            Padding = new Thickness(32, 28, 32, 27),
            Background = Panel,
            CornerRadius = new CornerRadius(20),
            BorderBrush = Stroke,
            BorderThickness = new Thickness(1)
        };
        fallback.Children.Add(panel);
        var label = new DockPanel { Margin = new Thickness(0, 0, 0, 20) };
        label.Children.Add(new Image { Source = Icon, Width = 42, Height = 42, Margin = new Thickness(0, 0, 13, 0) });
        label.Children.Add(new TextBlock
        {
            Text = "Oracle Workspace",
            FontWeight = FontWeights.SemiBold,
            FontSize = 14,
            Foreground = Mint,
            VerticalAlignment = VerticalAlignment.Center
        });
        portLabel.Text = $"This PC  ·  {service.Port}"; portLabel.HorizontalAlignment = HorizontalAlignment.Right;
        label.Children.Add(portLabel);
        box.Children.Add(label);
        box.Children.Add(heading); box.Children.Add(detail);
        AutomationProperties.SetLiveSetting(heading, AutomationLiveSetting.Polite);
        AutomationProperties.SetLiveSetting(connection, AutomationLiveSetting.Polite);
        var row = new WrapPanel();
        box.Children.Add(row);
        start = ButtonFor("Start Oracle", () => _ = Connect(true));
        retry = ButtonFor("Try again", () => _ = Connect(false));
        retry.ToolTip = "Check the workspace again  ·  F5";
        foreach (var action in new[] { start, retry, ButtonFor("Native chat", openDirect) })
        {
            action.Margin = new Thickness(0, 0, 9, 0); action.Height = 40; action.Padding = new Thickness(17, 6, 17, 6);
            action.FontWeight = FontWeights.SemiBold; action.FontSize = 14; action.BorderBrush = Stroke;
            row.Children.Add(action);
        }
        start.Background = Mint; start.Foreground = Base;
        heartbeat.Tick += Heartbeat;
        Loaded += (_, _) => { heartbeat.Start(); _ = Connect(false); };
        Closed += (_, _) =>
        {
            heartbeat.Stop(); heartbeat.Tick -= Heartbeat;
            shutdown.Cancel(); DisposeView(); shutdown.Dispose();
        };
        PreviewKeyDown += (_, args) =>
        {
            if (args.Key == Key.F6 && Keyboard.Modifiers == ModifierKeys.None) { ShowMenu(); args.Handled = true; }
            else if (!ready && args.Key == Key.F5 && Keyboard.Modifiers == ModifierKeys.None) { CheckNow(); args.Handled = true; }
            else if (args.Key == Key.D && Keyboard.Modifiers == (ModifierKeys.Control | ModifierKeys.Shift))
            {
                openDirect(); args.Handled = true;
            }
        };
    }
    Button ButtonFor(string text, Action action, string? label = null)
    {
        var button = new Button
        {
            Content = text,
            FontFamily = FontFamily,
            FontSize = 13,
            Background = Brushes.Transparent,
            Foreground = White,
            Height = 33,
            MinHeight = 0,
            VerticalAlignment = VerticalAlignment.Center,
            Padding = new Thickness(11, 2, 11, 2),
            BorderBrush = Brushes.Transparent,
            BorderThickness = new Thickness(1)
        };
        AutomationProperties.SetName(button, label ?? text);
        button.Click += (_, _) => action();
        return button;
    }
    Button CaptionButton(string glyph, string label, Action action)
    {
        var button = ButtonFor(glyph, action, label);
        button.ToolTip = label; button.FontFamily = new FontFamily("Segoe MDL2 Assets");
        button.FontSize = 11; button.Width = 44; button.Height = 36; button.Padding = new Thickness(0);
        return button;
    }
    void Connection(string text, Brush color)
    {
        bool changed = connection.Text != text;
        signal.Fill = color; connection.Text = text; connection.Foreground = color;
        status.ToolTip = $"Check connection  ·  127.0.0.1:{service.Port}";
        AutomationProperties.SetName(status, $"{text}. Check workspace connection.");
        if (changed && AutomationPeer.ListenerExists(AutomationEvents.LiveRegionChanged))
            UIElementAutomationPeer.CreatePeerForElement(connection)?.RaiseAutomationEvent(AutomationEvents.LiveRegionChanged);
    }
    ContextMenu WorkspaceMenu()
    {
        var menu = new ContextMenu
        {
            Style = (Style)FindResource("Commands"),
            Background = Panel,
            Foreground = White,
            FontFamily = FontFamily,
            BorderBrush = Stroke,
            Padding = new Thickness(5),
            MinWidth = 224,
            FontSize = 13
        };
        void Item(string label, Action action, string shortcut = "")
        {
            var item = new MenuItem { Header = label, Padding = new Thickness(9, 5, 16, 5), InputGestureText = shortcut };
            item.Click += (_, _) => action(); menu.Items.Add(item);
        }
        foreach (var (label, page) in new[]{("New chat","new"),("Projects","projects"),("Show monitor","monitor"),
            ("Models","models"),("Get models","downloads"),("Machines","machines"),("Council","council"),
            ("Voice","voice"),("Tools","tools"),("Devices","devices"),("Memory","memory"),("Folders","folders"),
            ("Local engine","engine"),("Appearance","appearance"),("Settings","settings")})
            Item(label, () => OpenPage(page));
        menu.Items.Add(new Separator());
        Item("Parallel search", OpenParallelSearch);
        Item("Native chat", openDirect, "Ctrl+Shift+D");
        Item("Reload workspace…", () =>
        {
            if (!ready || MessageBox.Show(this, "Reload the workspace? Save any unsent text first.", "Oracle",
                MessageBoxButton.YesNo, MessageBoxImage.Question, MessageBoxResult.No) == MessageBoxResult.Yes) _ = Connect(false);
        });
        Item("About Oracle", () => MessageBox.Show(this,
            $"Oracle Native for Windows 4.0.3\nWorkspace service on this PC, port {service.Port}\n\nNative chat and Workspace keep separate histories. Closing Workspace leaves the local service running.",
            "Oracle", MessageBoxButton.OK, MessageBoxImage.Information));
        return menu;
    }
    ParallelSearchWindow? searchPanel;
    void OpenParallelSearch()
    {
        if (searchPanel == null)
        {
            searchPanel = new ParallelSearchWindow(this, service);
            searchPanel.Closed += (_, _) => searchPanel = null;
            searchPanel.Show();
        }
        if (searchPanel.WindowState == WindowState.Minimized) searchPanel.WindowState = WindowState.Normal;
        searchPanel.Activate();
        if (searchPanel.Protected) searchPanel.Query.Focus();
    }
    void ShowMenu()
    {
        var menu = options.ContextMenu!;
        menu.PlacementTarget = options; menu.Placement = System.Windows.Controls.Primitives.PlacementMode.Bottom; menu.IsOpen = true;
    }
}
