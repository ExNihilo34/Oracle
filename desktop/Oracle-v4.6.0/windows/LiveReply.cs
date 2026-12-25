using System.Diagnostics;
using System.Windows;
using System.Windows.Automation;
using System.Windows.Controls;
using System.Windows.Media;
using System.Windows.Media.Animation;
using System.Windows.Shapes;
using System.Windows.Threading;

namespace OracleWindows;

public partial class MainWindow
{
    // A reply while it is being written. Its letters appear at an even pace. A finished paragraph,
    // table row or code block takes its final format at once, so nothing jumps when the reply ends.
    // While no letters appear, the line below says that Oracle is working and for how long.
    internal sealed class LiveReply : StackPanel
    {
        // Tests set this. Otherwise follow Windows: Settings → Accessibility → Animation effects.
        internal static bool? Motion { get; set; }
        static bool Moves => Motion ?? (SystemParameters.ClientAreaAnimation && Application.Current is not App { LayoutOnly: true });

        const int QuietMs = 1200;
        readonly MainWindow owner;
        readonly LetterFlow flow = new();
        readonly StackPanel done = new();
        readonly ContentControl table = new() { Focusable = false, Visibility = Visibility.Collapsed };
        readonly TextBox tail;
        readonly DockPanel readout = new() { Margin = new(0, 6, 0, 2) };
        readonly Ellipse ring = new() { Width = 13, Height = 13, StrokeThickness = 1.6 }, dot = new() { Width = 5, Height = 5 };
        readonly Grid glyph = new() { Width = 17, Height = 17, Margin = new(0, 1, 10, 0), VerticalAlignment = VerticalAlignment.Center };
        readonly TextBlock words = new() { FontSize = 14, VerticalAlignment = VerticalAlignment.Center };
        readonly TextBlock time = new() { FontSize = 12, Margin = new(10, 1, 0, 0), VerticalAlignment = VerticalAlignment.Center };
        readonly DispatcherTimer frame = new(DispatcherPriority.Render);
        readonly FormatBudget budget = new();
        CouncilView? council;
        DateTimeOffset began = DateTimeOffset.UtcNow;
        long last, lettersAt = Stopwatch.GetTimestamp();
        int seed, formatted;
        string label = "", tabled = "";
        bool waiting, finishing, blinking;
        TaskCompletionSource? finished;

        internal LiveReply(MainWindow owner)
        {
            this.owner = owner;
            Children.Add(done);
            Children.Add(table);
            tail = owner.Selectable("");
            tail.IsUndoEnabled = false;
            tail.Visibility = Visibility.Collapsed;
            Children.Add(tail);
            glyph.Children.Add(ring);
            glyph.Children.Add(dot);
            glyph.IsHitTestVisible = false;
            time.Foreground = words.Foreground = owner.B("Soft");
            readout.Children.Add(glyph);
            readout.Children.Add(words);
            readout.Children.Add(time);
            readout.LastChildFill = false;
            Children.Add(readout);
            // A screen reader hears once that Oracle is working, not every word.
            AutomationProperties.SetName(this, "Oracle is working");
            frame.Tick += (_, _) => Step();
            Loaded += (_, _) => { last = Stopwatch.GetTimestamp(); Step(); };
            Unloaded += (_, _) => { frame.Stop(); Complete(); };
            Tint();
            Step();
        }

        internal string Shown => flow.Visible;
        internal bool Behind => flow.Backlog > 0;
        internal bool Finishing => finishing;
        internal string Words => readout.Visibility == Visibility.Visible ? words.Text : "";
        internal string Clock => readout.Visibility == Visibility.Visible ? time.Text : "";

        // The reply's id and time give every device the same words at the same moment.
        internal void Begin(string id, string createdAt)
        {
            seed = ThinkingLine.Seed(id);
            began = ThinkingLine.Start(createdAt, DateTimeOffset.UtcNow);
            Step();
        }
        // What Oracle does right now, or "" for the changing words. Waiting: for the person.
        internal void Doing(string what, bool forPerson)
        {
            if (label == what && waiting == forPerson) return;
            label = what;
            waiting = forPerson;
            Tint();
            Step();
        }
        // The council at work on this reply, above its text. What was opened in it stays open.
        internal void Together(CouncilWork? work)
        {
            if (work == null || work == council?.Work) return;
            if (council == null) Children.Insert(0, council = new CouncilView(owner, work));
            else council.Show(work);
        }
        internal void Show(string text)
        {
            if (finishing || text == flow.Target) return;
            Aim(text);
            if (!Moves) flow.Skip();
            Step();
        }
        void Aim(string text)
        {
            // Replaced text can have the length of the text on screen, so ask for a new drawing.
            if (!text.StartsWith(flow.Target, StringComparison.Ordinal)) drawn = -1;
            flow.Aim(text);
            if (formatted > flow.Shown) Restart();
        }
        // The reply is complete. Let the last letters appear (a quarter of a second at most).
        internal Task Finish(string text)
        {
            if (!finishing)
            {
                Aim(text);
                flow.End();
                finishing = true;
                if (!Moves || !IsLoaded) flow.Skip();
                Step();
            }
            if (flow.Backlog == 0) return Task.CompletedTask;
            finished ??= new(TaskCreationOptions.RunContinuationsAsynchronously);
            return finished.Task;
        }
        internal void SkipToEnd()
        {
            flow.Skip();
            Step();
        }
        void Complete() { finished?.TrySetResult(); }

        void Tint()
        {
            var colour = owner.B(waiting ? "Warn" : "Mint");
            ring.Stroke = dot.Fill = colour;
            words.Foreground = owner.B(waiting ? "Warn" : "Soft");
            Blink(!waiting);
        }
        void Blink(bool on)
        {
            on &= Moves && readout.Visibility == Visibility.Visible;
            if (blinking == on) return;
            blinking = on;
            if (!on)
            {
                dot.BeginAnimation(OpacityProperty, null);
                ring.BeginAnimation(OpacityProperty, null);
                return;
            }
            DoubleAnimation Pulse(double from, double to) => new(from, to, TimeSpan.FromMilliseconds(700))
            {
                AutoReverse = true, RepeatBehavior = RepeatBehavior.Forever,
                EasingFunction = new SineEase { EasingMode = EasingMode.EaseInOut }
            };
            dot.BeginAnimation(OpacityProperty, Pulse(1, .12));
            ring.BeginAnimation(OpacityProperty, Pulse(.4, 1));
        }

        void Step()
        {
            long now = Stopwatch.GetTimestamp();
            double elapsed = last == 0 ? 0 : Stopwatch.GetElapsedTime(last, now).TotalMilliseconds;
            // Counting starts with the first letters after a pause, not at the pause.
            if (flow.Backlog > 0 && !frame.IsEnabled) elapsed = Math.Min(elapsed, 1000d / 60);
            last = now;
            if (flow.Backlog > 0 && Moves) flow.Advance(elapsed);
            if (flow.Shown != drawn)
            {
                lettersAt = now;
                Draw();
                if (owner.follow && IsLoaded) owner.Reader.ScrollToEnd();
            }
            if (flow.Backlog == 0) Complete();

            bool quiet = flow.Shown == 0 || waiting || Stopwatch.GetElapsedTime(lettersAt, now).TotalMilliseconds > QuietMs;
            bool working = !finishing && flow.Backlog == 0 && quiet;
            var shown = working ? Visibility.Visible : Visibility.Collapsed;
            if (readout.Visibility != shown) { readout.Visibility = shown; Blink(working && !waiting); }
            if (working)
            {
                double ms = Math.Max(0, (DateTimeOffset.UtcNow - began).TotalMilliseconds);
                Set(words, label != "" ? label : ThinkingLine.Shown(seed, ms, !Moves));
                Set(time, waiting ? "" : ThinkingLine.Time(ms));
            }
            if (!IsLoaded || finishing && flow.Backlog == 0) { frame.Stop(); return; }
            var pace = TimeSpan.FromMilliseconds(flow.Backlog > 0 ? 15 : !working ? 200 : label == "" && Moves ? ThinkingLine.LetterMs : 250);
            if (frame.Interval != pace) frame.Interval = pace;
            if (!frame.IsEnabled) frame.Start();
        }
        static void Set(TextBlock block, string text) { if (block.Text != text) block.Text = text; }

        int drawn;
        void Restart()
        {
            done.Children.Clear();
            formatted = 0;
        }
        void Draw()
        {
            drawn = flow.Shown;
            string text = flow.Visible;
            int settled = LetterFlow.Settled(text, formatted);
            if (settled > formatted)
            {
                owner.AddFormatted(done, text[formatted..settled], budget);
                formatted = settled;
            }
            string rest = text[formatted..];
            int rows = LetterFlow.TableEnd(rest, out int start);
            string grid = rows > 0 ? rest[start..rows] : "";
            if (grid != tabled)
            {
                tabled = grid;
                table.Content = grid == "" ? null : owner.Prose(grid.TrimEnd(), new FormatBudget());
                table.Visibility = grid == "" ? Visibility.Collapsed : Visibility.Visible;
            }
            string open = LetterFlow.Tail(rest, out bool code);
            var face = (FontFamily)FindResource(code ? "Mono" : "Face");
            if (tail.FontFamily != face)
            {
                tail.FontFamily = face;
                tail.Padding = code ? new(15, 12, 15, 12) : new(0);
                tail.Background = code ? owner.B("Panel") : Brushes.Transparent;
            }
            string before = tail.Text;
            if (open != before)
            {
                if (open.StartsWith(before, StringComparison.Ordinal)) tail.AppendText(open[before.Length..]);
                else tail.Text = open;
            }
            tail.Margin = new(0, done.Children.Count > 0 && open != "" ? 13 : 0, 0, 0);
            tail.Visibility = open == "" ? Visibility.Collapsed : Visibility.Visible;
        }
    }
}
