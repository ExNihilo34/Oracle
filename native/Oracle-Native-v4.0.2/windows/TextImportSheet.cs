using System.Windows;
using System.Windows.Automation;
using System.Windows.Controls;
using System.Windows.Media;

namespace OracleWindows;

internal sealed class TextImportSheet : Sheet
{
    internal string Result { get; private set; } = "";
    internal TextImportSheet(Window owner, string inputText, string fileName, int remainingCharacters)
        : base(owner, "Review file text", "Insert into draft", 650)
    {
        TextImport.Validate(inputText);
        Width = Math.Min(660, SystemParameters.WorkArea.Width - 30);
        var room = Math.Clamp(remainingCharacters, 0, TextImport.Limit);
        Body.Children.Add(Note("Check for private details. Oracle quotes this text as untrusted material and leaves the file name and location out of your message."));
        var heading = new DockPanel { Margin = new Thickness(0, 6, 0, 4) };
        var title = Note(TextImport.DisplayName(fileName), 14, "Ink");
        title.FontWeight = FontWeights.SemiBold;
        title.TextWrapping = TextWrapping.NoWrap;
        title.TextTrimming = TextTrimming.CharacterEllipsis;
        var badge = Note("Read only", 13, "Mint");
        badge.Margin = new Thickness(14, 4, 0, 4);
        DockPanel.SetDock(badge, Dock.Right);
        heading.Children.Add(badge); heading.Children.Add(title);
        Body.Children.Add(heading);
        var preview = new TextBox
        {
            Text = inputText,
            IsReadOnly = true,
            IsUndoEnabled = false,
            AcceptsReturn = true,
            FontFamily = (FontFamily)FindResource("Mono"),
            FontSize = 15,
            Height = Math.Clamp(Height - 392, 130, 258),
            Padding = new Thickness(15, 12, 15, 12),
            Background = ColorOf("Panel"),
            Foreground = ColorOf("Ink"),
            BorderBrush = ColorOf("Edge"),
            IsReadOnlyCaretVisible = true,
            TextWrapping = TextWrapping.Wrap,
            VerticalScrollBarVisibility = ScrollBarVisibility.Auto,
            AllowDrop = false
        };
        AutomationProperties.SetName(preview, "Plain text preview");
        AutomationProperties.SetHelpText(preview, "Select a passage, then choose Use selection to include just that passage.");
        Body.Children.Add(preview);
        var tools = new WrapPanel { Margin = new Thickness(0, 7, 0, 0) };
        Body.Children.Add(tools);
        var use = ActionButton("Use selection", (_, _) => { });
        var reset = ActionButton("Restore full text", (_, _) => { });
        foreach (var button in new[] { use, reset })
        {
            button.Style = (Style)FindResource("Quiet");
            button.Foreground = ColorOf("Mint");
            button.FontSize = 14;
            button.Padding = new Thickness(10, 4, 10, 4);
            button.MinHeight = 30;
            button.Margin = new Thickness(0, 0, 8, 0);
            tools.Children.Add(button);
        }
        var count = Note("", 13);
        AutomationProperties.SetLiveSetting(count, AutomationLiveSetting.Polite);
        Body.Children.Add(count);
        void Refresh(string text)
        {
            var quoted = TextImport.Quote(text);
            preview.Text = text;
            preview.Select(0, 0);
            preview.ScrollToHome();
            use.IsEnabled = false;
            reset.IsEnabled = text != inputText;
            Apply.IsEnabled = quoted.Length <= room;
            Result = Apply.IsEnabled ? quoted : "";
            count.Text = $"{quoted.Length:N0} characters including the label  ·  {room:N0} available";
            count.Foreground = ColorOf(Apply.IsEnabled ? "Soft" : "Warn");
            Status.Foreground = ColorOf(Apply.IsEnabled ? "Soft" : "Warn");
            Status.Text = Apply.IsEnabled ? "Review and edit your draft before sending. Nothing is sent or saved here." :
                room <= TextImport.Start.Length + TextImport.End.Length + 6 ? "Make room in your draft before adding a file." :
                "Select a shorter passage above, then choose Use selection. No text was cut.";
        }
        preview.SelectionChanged += (_, _) => use.IsEnabled = preview.SelectionLength > 0 &&
            !string.IsNullOrWhiteSpace(preview.SelectedText);
        use.Click += (_, _) =>
        {
            try { Refresh(preview.SelectedText); }
            catch (Notice ex) { Result = ""; Apply.IsEnabled = false; reset.IsEnabled = true; Warn(ex.Message); }
        };
        reset.Click += (_, _) => Refresh(inputText);
        Refresh(inputText);
        Loaded += (_, _) => preview.Focus();
    }
    protected override void Commit()
    {
        if (Apply.IsEnabled && Result.Length > 0) base.Commit();
    }
}
