using System.IO;
using System.Windows;
using System.Windows.Automation;
using System.Windows.Controls;
using System.Windows.Media;
using System.Windows.Media.Imaging;
using System.Windows.Threading;

namespace OracleWindows;

// How phones reach this PC, a code that lets one in, and the devices that may.
internal sealed class DevicesSheet : LiveSheet
{
    readonly DispatcherTimer clock = new() { Interval = TimeSpan.FromSeconds(1) };
    readonly TextBlock left;
    readonly Action<string, Window>? open;
    RemoteAccess? remote;
    PairedDevice[] devices = [];
    PhoneCode? code;
    int ticks;

    // open: a page of Tailscale's, in the browser, after a question.
    internal DevicesSheet(Window owner, OracleChats? chats, Action<string, Window>? open = null) : base(owner, chats, "Phones and other devices", "", 780)
    {
        this.open = open;
        Apply.Visibility = Visibility.Collapsed;
        left = Note("", 13);
        Body.Children.Add(page);
        clock.Tick += (_, _) => Tick();
        Loaded += async (_, _) => { Dismiss.Focus(); await First(); if (!closed) clock.Start(); };
        Closed += (_, _) => clock.Stop();
    }

    protected override async Task Load(CancellationToken token) => Present(await chats!.Remote(token), await chats.PairedDevices(token));

    internal void Present(RemoteAccess now, PairedDevice[] paired)
    {
        remote = now; devices = paired;
        if (!now.On) code = null;
        Draw();
    }
    internal void Present(PhoneCode made) { code = made; Draw(); }

    void Draw()
    {
        var now = remote!;
        page.Children.Clear();
        page.Children.Add(Note(Devices.Intro, 13));

        page.Children.Add(Heading("Remote access"));
        var mode = new ComboBox { ItemsSource = Devices.Modes, SelectedItem = Devices.Modes.First(m => m.Value == now.Mode), MinHeight = 39, Margin = new Thickness(0, 5, 0, 4) };
        AutomationProperties.SetName(mode, "Remote access");
        mode.SelectionChanged += (_, _) => Switch(((CouncilChoice)mode.SelectedItem).Value);
        page.Children.Add(mode);
        page.Children.Add(Note(Devices.ModeHelp(now.Mode), 13));
        if (now.Mode != "off")
        {
            var state = Note(Devices.State(now), 14, now.On ? "Mint" : "Warn");
            state.FontWeight = FontWeights.SemiBold;
            page.Children.Add(state);
            if (now.Message.Length > 0) page.Children.Add(Note(now.Message, 13));
            if (now.Link.Length > 0) page.Children.Add(Link(Devices.LinkText(now.State) + "…", () => open?.Invoke(now.Link, this)));
            foreach (var choice in now.Choices) page.Children.Add(Row(choice.Label, choice.Help, "Soft", (choice.Button, choice.Button, () => Settle(choice))));
            foreach (string note in now.Notes) page.Children.Add(Note(note, 13));
        }

        page.Children.Add(Heading("Connect a phone"));
        if (!now.On) page.Children.Add(Note(Devices.RemoteOff, 13));
        else
        {
            if (code != null) page.Children.Add(Pairing(code));
            page.Children.Add(Link(code == null ? "Make a pairing code" : "Make a new code", Make));
        }

        page.Children.Add(Heading(devices.Length == 0 ? "Paired devices" : $"Paired devices   ·   {devices.Length}"));
        if (devices.Length == 0) page.Children.Add(Note(Devices.NoDevices, 13));
        foreach (var device in devices)
            page.Children.Add(Row(device.Name, Devices.Used(device, DateTimeOffset.Now), "Soft", ("\uE70F", "Rename", () => Rename(device)), ("\uE74D", "Remove", () => Remove(device))));
    }

    UIElement Pairing(PhoneCode now)
    {
        var card = new DockPanel();
        if (Picture(now.Picture) is { } picture)
        {
            var image = new Image { Source = picture, Width = 168, Height = 168 };
            RenderOptions.SetBitmapScalingMode(image, BitmapScalingMode.NearestNeighbor);
            AutomationProperties.SetName(image, "QR code for the pairing code " + now.Code);
            // Black on white, whatever the colors of the app: cameras need it.
            var tile = new Border { Child = image, Background = Brushes.White, CornerRadius = new CornerRadius(10), Padding = new Thickness(6), Margin = new Thickness(0, 0, 16, 0), VerticalAlignment = VerticalAlignment.Top };
            DockPanel.SetDock(tile, Dock.Left);
            card.Children.Add(tile);
        }
        var texts = new StackPanel();
        texts.Children.Add(Selectable(now.Code, 26, "Pairing code"));
        (left.Parent as Panel)?.Children.Remove(left);
        texts.Children.Add(left);
        texts.Children.Add(Note(Devices.ByCamera, 13));
        if (now.Server.Length > 0)
        {
            texts.Children.Add(Note(Devices.ByApp, 13));
            texts.Children.Add(Selectable(now.Server, 14, "Address for the Oracle app"));
        }
        card.Children.Add(texts);
        left.Text = Devices.Left(now, DateTimeOffset.Now);
        return new Border
        {
            Child = card, Background = ColorOf("Panel"), BorderBrush = ColorOf("Subtle"), BorderThickness = new Thickness(1), CornerRadius = new CornerRadius(10),
            Padding = new Thickness(14), Margin = new Thickness(0, 6, 0, 4)
        };
    }
    TextBox Selectable(string text, int size, string name)
    {
        var box = new TextBox
        {
            Text = text, IsReadOnly = true, FontSize = size, FontFamily = new FontFamily("Cascadia Mono, Consolas"), Foreground = ColorOf("Ink"), Background = Brushes.Transparent,
            BorderThickness = new Thickness(0), Padding = new Thickness(0), TextWrapping = TextWrapping.Wrap, HorizontalAlignment = HorizontalAlignment.Left
        };
        AutomationProperties.SetName(box, name);
        return box;
    }
    static BitmapImage? Picture(byte[] png)
    {
        if (png.Length == 0) return null;
        try
        {
            var image = new BitmapImage();
            image.BeginInit(); image.CacheOption = BitmapCacheOption.OnLoad; image.StreamSource = new MemoryStream(png); image.EndInit();
            image.Freeze();
            return image;
        }
        catch (Exception error) when (error is NotSupportedException or IOException or ArgumentException or InvalidOperationException) { return null; }
    }

    // A phone that used the code appears in the list by itself, and "Starting…" becomes what it is.
    async void Tick()
    {
        if (code is { } shown) left.Text = Devices.Left(shown, DateTimeOffset.Now);
        if (++ticks % 4 != 0 || busy || closed || remote == null || !(code != null && code.Until > DateTimeOffset.Now || remote.State == "starting")) return;
        try
        {
            var (now, paired) = (await chats!.Remote(lifetime.Token), await chats.PairedDevices(lifetime.Token));
            if (busy || closed) return;
            var added = paired.Where(d => devices.All(known => known.Id != d.Id)).ToArray();
            if (added.Length == 0 && now.State == remote.State && now.Address == remote.Address) return;
            if (added.Length > 0) code = null;
            Present(now, paired);
            if (added.Length > 0) Say($"{added[0].Name} is connected.");
        }
        catch (Exception error) when (error is Notice or OperationCanceledException or ObjectDisposedException) { }
    }

    void Switch(string mode)
    {
        if (mode == remote!.Mode) return;
        Change(mode == "off" ? "Remote access is off." : "Saved.", async token => { Say("Setting things up. This can take up to half a minute. If Windows asks, answer there."); await chats!.SetRemote(mode, token); });
    }
    void Settle(RemoteChoice choice) =>
        Change("Saved.", async token => { Say("Setting things up. This can take up to half a minute. If Windows asks, answer there."); await chats!.ResolveRemote(choice, token); });
    void Make() => Change("Scan the code within ten minutes.", async token => { Say("Making a code. If Windows asks, answer there."); code = await chats!.NewPhoneCode(token); });
    void Rename(PairedDevice device)
    {
        var sheet = new NameSheet(this, device.Name, what: "Rename device");
        if (sheet.ShowDialog() == true && !closed && sheet.Result != device.Name) Change("Renamed.", token => chats!.RenameDevice(device.Id, sheet.Result, token));
    }
    void Remove(PairedDevice device)
    {
        if (Confirm(this, $"Remove {device.Name}?", "It is signed out right away and needs a new pairing code to use Oracle again.", "Remove"))
            Change($"{device.Name} was removed.", token => chats!.RemoveDevice(device.Id, token));
    }
}

// The programs a model started and left running, such as a server.
internal sealed class ProgramsSheet : LiveSheet
{
    readonly DispatcherTimer clock = new() { Interval = TimeSpan.FromSeconds(5) };
    RunningProgram[]? shown;

    internal ProgramsSheet(Window owner, OracleChats? chats) : base(owner, chats, "Running programs", "", 480)
    {
        Apply.Visibility = Visibility.Collapsed;
        Body.Children.Add(page);
        clock.Tick += async (_, _) =>
        {
            if (busy || closed || shown == null) return;
            try
            {
                var now = await chats!.Programs(lifetime.Token);
                if (!busy && !closed && !now.SequenceEqual(shown)) Present(now);
            }
            catch (Exception error) when (error is Notice or OperationCanceledException or ObjectDisposedException) { }
        };
        Loaded += async (_, _) => { Dismiss.Focus(); await First(); if (!closed) clock.Start(); };
        Closed += (_, _) => clock.Stop();
    }

    protected override async Task Load(CancellationToken token) => Present(await chats!.Programs(token));

    internal void Present(RunningProgram[] now)
    {
        shown = now;
        page.Children.Clear();
        page.Children.Add(Note(now.Length == 0 ? Devices.NoPrograms : Devices.ProgramsHelp, 13));
        foreach (var program in now)
            page.Children.Add(Row(program.Command, "Running since " + Knowledge.Midway(Knowledge.When(program.Since, DateTimeOffset.Now)) + (program.Folder.Length > 0 ? "   ·   " + program.Folder : ""), "Soft",
                ("Stop", "Stop", () => Change("Stopped, with everything it had started.", token => chats!.StopProgram(program.Id, token)))));
    }
}

public partial class MainWindow
{
    bool CanManageDevices => connected && UsingService && !Busy && !exiting && chats != null;
    void ShowDevices() { if (CanManageDevices) new DevicesSheet(this, chats, OpenReference).ShowDialog(); }
    void ShowPrograms() { if (CanManageDevices && toolsState?.Commands == true) new ProgramsSheet(this, chats).ShowDialog(); }
}
