using System.Windows;
using System.Windows.Automation;
using System.Windows.Controls;
using System.Windows.Controls.Primitives;
using System.Windows.Input;
using System.Windows.Media;

namespace OracleWindows;

// This window displays a single vetted request. The chat owns validation,
// network access and the lifetime of the pending request.
internal sealed class ToolReviewSheet : Sheet
{
    const string OnceWarning = "This action runs on the computer hosting the Oracle service. A program there can read or change files and access the network.";
    const string CommandWarning = "This runs on the computer named above, with your access to its files and the network. Check the whole command before allowing it.";
    const string StopWarning = "This stops the program on the computer named above. Work it hasn’t saved may be lost.";
    const string ReplyWarning = "Allow changes across all eligible folders, including deletions? Access ends with this reply or after one hour, whichever comes first. Stop ends the reply.";
    readonly Button deny;
    readonly Button? scope;
    readonly string warning;
    readonly bool canAllow;
    bool covered;
    bool reviewingReply, stale;

    internal bool? Decision { get; private set; }
    internal bool AllowReply { get; private set; }

    internal ToolReviewSheet(MainWindow owner, ToolApproval request)
        : base(owner, "Review tool request", "Allow once", 726)
    {
        Width = Math.Min(816, SystemParameters.WorkArea.Width - 30);
        MinHeight = 460;

        // Never derive an action from the question or substitute the detail
        // field for a missing preview. No markup or links are interpreted.
        bool sensitive = new[] { request.Question, request.Kind, request.Tool, request.Detail, request.Preview }
            .Any(text => Privacy.Values(text).Count > 0);
        string source = sensitive ? "" : request.Preview;
        // A vetted move or deletion has paths and a question, but no text diff.
        bool pathOnly = request.Kind == "folder" && request.Tool is "move_file" or "delete_file";
        canAllow = request.CanAllow && !sensitive && (pathOnly || !string.IsNullOrWhiteSpace(source));
        // A covered part that could be a command keeps "Allow once" locked until it was uncovered.
        covered = canAllow && request.Uncovered != "";
        warning = request.Kind == "google" ? "This changes your Google account. Check the full request before allowing this one action." :
            request.Tool == "run_command" ? CommandWarning : request.Tool == "running_programs" ? StopWarning :
            request.Kind != "folder" ? OnceWarning : request.Tool == "delete_file"
            ? "This deletes a file or folder on the computer hosting the Oracle service. You may not be able to undo it."
            : "This changes files on the computer hosting the Oracle service. Check the paths before allowing it.";
        var header = new StackPanel();
        var labels = new WrapPanel();
        void Label(string name, string value)
        {
            if (string.IsNullOrWhiteSpace(value)) return;
            var caption = Note(name + "   " + value, 13, "Mint");
            caption.Margin = new Thickness(0);
            labels.Children.Add(new Border
            {
                Child = caption, Background = ColorOf("Raised"), CornerRadius = new CornerRadius(7),
                Margin = new Thickness(0, 0, 8, 5), Padding = new Thickness(9, 2, 9, 2)
            });
        }
        if (!sensitive)
        {
            string action = request.Tool switch
            {
                "edit_file" => "Edit text", "write_file" => "Replace text",
                "move_file" => "Move", "delete_file" => "Delete",
                "run_command" => "Terminal command", "running_programs" => "Stop a program",
                "run_python" => "Python program", "create_event" or "change_event" => "Google Calendar",
                "write_email" or "organize_email" => "Gmail", "save_to_drive" => "Google Drive", _ => ""
            };
            if (action != "") Label("Action", action);
            Label("Tool", request.Tool);
        }
        header.Children.Add(labels);
        var question = Note(sensitive ? "This request may contain private credentials." :
            string.IsNullOrWhiteSpace(request.Question) ? "Review the proposed action" : request.Question, 18, "Ink");
        AutomationProperties.SetHeadingLevel(question, AutomationHeadingLevel.Level1);
        header.Children.Add(question);
        if (!sensitive && !string.IsNullOrWhiteSpace(request.Detail) &&
            !(request.Kind == "folder" && request.Question.Contains(request.Detail, StringComparison.Ordinal)))
            header.Children.Add(Note(request.Detail));
        if (!sensitive && request.Why != "" && !Privacy.Secret(request.Why)) header.Children.Add(Note(PermissionChoice.Asking(request.Why), 14, "Mint"));
        if (!sensitive && request.Note != "") header.Children.Add(Note(request.Note, 14, "Warn"));
        var requestCard = new Border
        {
            Child = header, Background = ColorOf("InputSurface"), BorderBrush = ColorOf("InputEdge"),
            BorderThickness = new Thickness(1), CornerRadius = new CornerRadius(16), Padding = new Thickness(16, 13, 16, 10)
        };
        Body.Children.Add(requestCard);

        if (source.Length != 0)
        {
            var bar = new DockPanel { Margin = new Thickness(1, 10, 1, 4) };
            int lines = source.Count(c => c == '\n') + (source.EndsWith('\n') ? 0 : 1);
            var wrap = new Button { Content = "Wrap lines", MinWidth = 91, FontWeight = FontWeights.SemiBold };
            wrap.Style = (Style)FindResource("Quiet");
            wrap.Foreground = ColorOf("Ink");
            wrap.BorderBrush = ColorOf("Edge");
            wrap.MinHeight = 32;
            wrap.FontSize = 13;
            wrap.Padding = new Thickness(10, 4, 10, 4);
            wrap.Margin = new Thickness(10, 0, 0, 0);
            wrap.ToolTip = "Fit long lines inside this preview. The original text stays unchanged.";
            DockPanel.SetDock(wrap, Dock.Right);
            bar.Children.Add(wrap);
            var info = Note(request.Kind == "folder" ? "− Removed     + Added" :
                lines == 1 ? "1 line" : $"{lines:N0} lines", 13, "Mint");
            info.VerticalAlignment = VerticalAlignment.Center;
            DockPanel.SetDock(info, Dock.Right);
            bar.Children.Add(info);
            var heading = Note(request.Kind == "folder" ? "File changes" : "Exact request", 14, "Ink");
            heading.VerticalAlignment = VerticalAlignment.Center;
            heading.FontWeight = FontWeights.SemiBold;
            bar.Children.Add(heading);
            Body.Children.Add(bar);
            var preview = new TextBox
            {
                Text = source, IsReadOnly = true, IsUndoEnabled = false, IsReadOnlyCaretVisible = true,
                AcceptsReturn = true, AllowDrop = false, TextWrapping = TextWrapping.NoWrap,
                FontFamily = new FontFamily("Cascadia Mono, Consolas"), FontSize = 14,
                Background = ColorOf("Side"), Foreground = ColorOf("Ink"), BorderBrush = ColorOf("Edge"),
                Padding = new Thickness(14, 12, 14, 12), FlowDirection = FlowDirection.LeftToRight,
                HorizontalScrollBarVisibility = ScrollBarVisibility.Auto,
                VerticalScrollBarVisibility = ScrollBarVisibility.Auto
            };
            if (covered)
            {
                var uncover = new Button { Content = "Uncover", MinWidth = 82, MinHeight = 32, FontSize = 13, FontWeight = FontWeights.SemiBold,
                    Style = (Style)FindResource("Quiet"), Foreground = ColorOf("Warn"), BorderBrush = ColorOf("Edge"),
                    Padding = new Thickness(10, 4, 10, 4), Margin = new Thickness(10, 0, 0, 0),
                    ToolTip = "Show the covered part on this screen. You can allow the request after that." };
                DockPanel.SetDock(uncover, Dock.Right);
                bar.Children.Insert(0, uncover);
                uncover.Click += (_, _) =>
                {
                    if (stale || Decision != null) return;
                    preview.Text = request.Uncovered;
                    covered = false;
                    uncover.IsEnabled = false;
                    uncover.Content = "Uncovered";
                    Apply.IsEnabled = canAllow;
                    Status.Text = warning;
                };
            }
            wrap.Click += (_, _) =>
            {
                bool on = preview.TextWrapping == TextWrapping.NoWrap;
                preview.HorizontalScrollBarVisibility = on ? ScrollBarVisibility.Disabled : ScrollBarVisibility.Auto;
                preview.TextWrapping = on ? TextWrapping.Wrap : TextWrapping.NoWrap;
                wrap.Content = on ? "No wrap" : "Wrap lines";
                wrap.ToolTip = on ? "Show original line breaks and scroll sideways." :
                    "Fit long lines inside this preview. The original text stays unchanged.";
            };
            // The app's implicit scrollbar template is vertical. Use the native
            // templates within this box so long lines scroll horizontally too.
            preview.Resources[typeof(ScrollBar)] = new Style(typeof(ScrollBar));
            AutomationProperties.SetName(preview, "Exact request, read-only plain text");
            AutomationProperties.SetHelpText(preview, "Use the arrow keys to review long lines. Ctrl+End moves to the end.");
            preview.Height = 132;
            // Resize around the actual question and footer. Very long questions
            // can still scroll without hiding the decision or its scope.
            if (Body.Parent is ScrollViewer viewport)
            {
                void FitPreview(object sender, SizeChangedEventArgs e) =>
                    preview.Height = Math.Max(120, viewport.ActualHeight - requestCard.ActualHeight - bar.ActualHeight
                        - bar.Margin.Top - bar.Margin.Bottom - Body.Margin.Bottom - 2);
                viewport.SizeChanged += FitPreview;
                requestCard.SizeChanged += FitPreview;
                bar.SizeChanged += FitPreview;
            }
            Body.Children.Add(preview);
        }

        if (canAllow && request.CanAllowReply && request.Kind == "folder" && !pathOnly)
        {
            scope = ActionButton("Always allow for this reply…", (_, _) => ReviewScope(!reviewingReply));
            scope.Padding = new Thickness(10, 7, 10, 7);
            scope.Style = (Style)FindResource("Quiet");
            scope.Foreground = ColorOf("Ink");
            scope.BorderBrush = ColorOf("Edge");
            scope.ToolTip = "Review a time-limited permission for later folder changes before choosing.";
            ((FrameworkElement)Content).SizeChanged += (_, e) =>
                scope.Width = e.NewSize.Width < 710 ? Math.Max(210, e.NewSize.Width - 56) : 218;
        }
        Dismiss.Content = "Close without deciding";
        Dismiss.Padding = new Thickness(10, 7, 10, 7);
        Dismiss.ToolTip = "Leave this request unanswered (Esc)";
        AutomationProperties.SetAcceleratorKey(Dismiss, "Esc");
        deny = ActionButton("Deny", (_, _) => Finish(false));
        deny.Foreground = ColorOf("Warn");
        Actions.Children.Insert(1, deny);
        if (scope != null) Actions.Children.Insert(0, scope);
        Apply.IsDefault = false;
        Apply.Padding = new Thickness(12, 7, 12, 7);
        Apply.IsEnabled = canAllow && !covered;
        if (!canAllow) Actions.Children.Remove(Apply);
        Status.Foreground = ColorOf("Warn");
        Status.Text = covered ? "Choose Uncover and read the covered part first. Then you can allow this request." : canAllow ? warning :
            "You can deny it here, or read and answer it on Oracle’s page (http://127.0.0.1:8484) or on a paired iPhone.";
        AutomationProperties.SetHelpText(Apply, warning);
        AutomationProperties.SetHelpText(deny, "Reject only this tool request.");
        FocusManager.SetFocusedElement(this, Dismiss);
        Loaded += (_, _) =>
        {
            if (stale) Close();
            else Dismiss.Focus();
        };
    }

    void ReviewScope(bool expanded)
    {
        if (scope == null || stale || Decision != null) return;
        reviewingReply = expanded;
        scope.Content = expanded ? "Back to Allow once" : "Always allow for this reply…";
        scope.ToolTip = expanded ? "Return to a decision about this request only." :
            "Review a time-limited permission for later folder changes before choosing.";
        Status.Text = expanded ? ReplyWarning : warning;
        Apply.Content = expanded ? "Allow for this reply" : "Allow once";
        AutomationProperties.SetHelpText(Apply, Status.Text);
        // A second, separate action is required. Repeated Enter cannot approve.
        Dismiss.Focus();
    }

    internal void Invalidate()
    {
        if (Decision.HasValue || stale) return;
        stale = true;
        Apply.IsEnabled = deny.IsEnabled = false;
        if (scope != null) scope.IsEnabled = false;
        if (IsVisible) Close();
    }

    internal bool TryDecide(bool allow)
    {
        if (stale || Decision.HasValue || allow && (!canAllow || covered)) return false;
        Decision = allow;
        AllowReply = allow && reviewingReply && scope != null;
        return true;
    }

    void Finish(bool allow)
    {
        if (TryDecide(allow)) base.Commit();
    }

    protected override void Commit() => Finish(true);
}
