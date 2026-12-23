using System.Windows;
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
        Body.Children.Add(Note("Check for private details. Oracle adds a label and quotes the text as untrusted material. The file name and location stay out of your message."));
        var title = Note(TextImport.DisplayName(fileName), 15, "Ink");
        title.FontWeight = FontWeights.SemiBold;
        Body.Children.Add(title);
        var preview = new TextBox
        {
            Text = inputText,
            IsReadOnly = true,
            IsUndoEnabled = false,
            AcceptsReturn = true,
            FontFamily = (FontFamily)FindResource("Mono"),
            FontSize = 15,
            Height = Math.Clamp(Height - 355, 135, 285),
            TextWrapping = TextWrapping.Wrap,
            VerticalScrollBarVisibility = ScrollBarVisibility.Auto,
            AllowDrop = false
        };
        System.Windows.Automation.AutomationProperties.SetName(preview, "Plain text preview");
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
            tools.Children.Add(button);
        }
        var count = Note("", 13);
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
            count.Text = $"{quoted.Length:N0} characters with label  ·  {room:N0} available in draft";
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
