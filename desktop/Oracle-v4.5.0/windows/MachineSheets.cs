using System.Windows;
using System.Windows.Automation;
using System.Windows.Controls;
using System.Windows.Threading;

namespace OracleWindows;

// Pair with one more computer: pick it (or type its address) and type the code it shows.
internal sealed class AddMachineSheet : Sheet
{
    readonly MachineLinks links;
    readonly CancellationTokenSource lifetime = new();
    readonly StackPanel found = new();
    readonly TextBox address = new() { MaxLength = 255 }, code = new() { MaxLength = 9 };
    readonly Button again;
    bool busy, closed;
    internal string Added { get; private set; } = "";

    internal AddMachineSheet(Window owner, MachineLinks links) : base(owner, "Add a machine", "Pair", 690)
    {
        this.links = links;
        Body.Children.Add(Note("1.  On the other computer, open Oracle, then Settings → Machines.", 14, "Ink"));
        Body.Children.Add(Note("2.  Turn on “Let my other machines use this one”, then press “Show pairing code”.", 14, "Ink"));
        Body.Children.Add(Note("3.  Pick that computer below and type the code it shows.", 14, "Ink"));
        var title = Note("Found on your network", 14, "Ink");
        title.FontWeight = FontWeights.SemiBold;
        title.Margin = new Thickness(0, 13, 0, 4);
        Body.Children.Add(title);
        AutomationProperties.SetLiveSetting(found, AutomationLiveSetting.Polite);
        Body.Children.Add(found);
        again = ActionButton("Search again", (_, _) => _ = Search());
        again.Style = (Style)FindResource("Quiet");
        again.HorizontalAlignment = HorizontalAlignment.Left;
        again.Margin = new Thickness(0, 4, 0, 0);
        Body.Children.Add(again);
        Field("Its address", address);
        address.ToolTip = "For example 192.168.1.20 or macbook.local";
        Field("Pairing code", code);
        Body.Children.Add(Note("The code is used once to pair. Oracle for Windows doesn’t store it.", 13));
        address.TextChanged += (_, _) => Status.Text = "";
        code.TextChanged += (_, _) => Status.Text = "";
        Loaded += (_, _) => { address.Focus(); _ = Search(); };
        Closing += (_, _) => { closed = true; code.Clear(); lifetime.Cancel(); };
    }

    internal void Present(IReadOnlyList<FoundMachine> machines)
    {
        found.Children.Clear();
        foreach (var machine in machines)
        {
            string kind = new PairedMachine(machine.Name, machine.Os, "").Kind;
            var text = new StackPanel();
            text.Children.Add(Note(machine.Name, 15, "Ink"));
            text.Children.Add(Note($"{kind}   ·   {machine.Address}" + (machine.ShowsCode ? "   ·   showing a code" : ""), 13));
            var choose = ActionButton("", (_, _) => { address.Text = machine.Address; code.Focus(); });
            choose.Content = text;
            choose.HorizontalContentAlignment = HorizontalAlignment.Left;
            choose.HorizontalAlignment = HorizontalAlignment.Stretch;
            choose.Margin = new Thickness(0, 3, 0, 3);
            AutomationProperties.SetName(choose, $"Choose {machine.Name}");
            found.Children.Add(choose);
        }
        if (machines.Count == 0)
            found.Children.Add(Note("None found. Check that Oracle is open there and that it lets your other machines use it, or type its address below."));
    }

    async Task Search()
    {
        if (closed) return;
        again.IsEnabled = false;
        found.Children.Clear();
        found.Children.Add(Note("Looking for your machines…"));
        try
        {
            var machines = await links.Search(lifetime.Token);
            if (!closed) Present(machines);
        }
        catch (Notice reason)
        {
            if (closed) return;
            found.Children.Clear();
            found.Children.Add(Note(reason.Message, 14, "Warn"));
        }
        catch (OperationCanceledException) { }
        finally { again.IsEnabled = true; }
    }

    protected override async void Commit()
    {
        if (busy || closed) return;
        busy = true;
        Apply.IsEnabled = false;
        Status.Foreground = ColorOf("Soft");
        Status.Text = "Pairing…";
        try
        {
            string added = await links.Add(address.Text, code.Text, lifetime.Token);
            if (closed) return;
            Added = added;
            DialogResult = true;
        }
        catch (Notice reason)
        {
            if (closed) return;
            Warn(reason.Message);
            code.Focus();
            code.SelectAll();
        }
        catch (OperationCanceledException) { }
        finally { busy = false; Apply.IsEnabled = true; }
    }
}

// The other direction: let one of the person's computers use this PC.
internal sealed class ShareMachineSheet : Sheet
{
    readonly MachineLinks links;
    readonly CancellationTokenSource lifetime = new();
    readonly DispatcherTimer clock = new() { Interval = TimeSpan.FromSeconds(1) };
    readonly TextBlock number, note, users;
    DateTime ends;
    bool busy, closed;

    internal ShareMachineSheet(Window owner, MachineLinks links) : base(owner, "Let another machine use this PC", "Show pairing code", 470)
    {
        this.links = links;
        Dismiss.Content = "Close";
        Body.Children.Add(Note("A machine you pair can use the models on this PC, in both directions once each side has added the other. Only a machine that has the code can pair.", 14, "Ink"));
        number = Note("", 38, "Mint");
        number.FontFamily = (System.Windows.Media.FontFamily)FindResource("Mono");
        number.Margin = new Thickness(0, 14, 0, 2);
        AutomationProperties.SetName(number, "Pairing code");
        Body.Children.Add(number);
        Body.Children.Add(note = Note("Checking…"));
        Body.Children.Add(users = Note(""));
        clock.Tick += (_, _) => Tick();
        Loaded += (_, _) => _ = Run(links.Sharing);
        Closing += (_, _) =>
        {
            closed = true;
            clock.Stop();
            lifetime.Cancel();
            if (number.Text == "") return;
            number.Text = "";
            _ = EndCode();
        };
    }

    // The code stops working with this window, not ten minutes later.
    async Task EndCode()
    {
        using var limit = new CancellationTokenSource(TimeSpan.FromSeconds(15));
        try { await links.HideCode(limit.Token); }
        catch (Exception e) when (e is Notice or OperationCanceledException or ObjectDisposedException) { }
    }

    internal void Present(ShareState state)
    {
        bool open = state.Code != "" && state.SecondsLeft > 0;
        number.Text = open ? state.Code[..3] + " " + state.Code[3..] : "";
        number.Visibility = open ? Visibility.Visible : Visibility.Collapsed;
        ends = DateTime.UtcNow.AddSeconds(state.SecondsLeft);
        users.Text = state.Users.Count == 0 ? "No machine uses this PC yet." : "These use this PC: " + string.Join(", ", state.Users);
        Apply.Content = open ? "New code" : "Show pairing code";
        if (open) { Tick(); if (IsLoaded) clock.Start(); }
        else
        {
            clock.Stop();
            note.Text = state.Problem != "" ? state.Problem : state.Lending
                ? "Show a code, then type it on the other computer."
                : "Showing a code also turns on “Let my other machines use this one” for this PC.";
        }
    }
    void Tick()
    {
        int left = (int)Math.Ceiling((ends - DateTime.UtcNow).TotalSeconds);
        if (left <= 0)
        {
            clock.Stop();
            number.Text = "";
            number.Visibility = Visibility.Collapsed;
            note.Text = "That code has expired. Show a new one.";
            Apply.Content = "Show pairing code";
            return;
        }
        note.Text = $"On the other computer, add this PC and type this code. It works for {left / 60}:{left % 60:00}.";
    }
    async Task Run(Func<CancellationToken, Task<ShareState>> work)
    {
        if (busy || closed) return;
        busy = true;
        Apply.IsEnabled = false;
        try
        {
            var state = await work(lifetime.Token);
            if (closed) return;
            Status.Text = "";
            Present(state);
        }
        catch (Notice reason) { if (!closed) { Warn(reason.Message); if (number.Text == "") note.Text = ""; } }
        catch (OperationCanceledException) { }
        finally { busy = false; Apply.IsEnabled = true; }
    }
    protected override void Commit() => _ = Run(links.ShowCode);
}
