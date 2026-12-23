using System.IO;
using System.Windows;
using System.Windows.Controls;
using System.Windows.Media;
using System.Windows.Shapes;
using FilePath = System.IO.Path;

namespace OracleWindows;

internal enum DropKind { None, Text, Photo }

public partial class MainWindow
{
    readonly Grid dropPanel = new()
    {
        Visibility = Visibility.Collapsed, IsHitTestVisible = false, MaxWidth = 816,
        Name = "AttachmentTarget", ClipToBounds = true
    };
    readonly TextBlock dropTitle = new() { FontSize = 19, FontWeight = FontWeights.SemiBold };
    readonly TextBlock dropDetail = new() { FontSize = 13, Margin = new Thickness(0, 4, 0, 0), TextWrapping = TextWrapping.Wrap };
    readonly TextBlock dropIcon = new() { FontFamily = new FontFamily("Segoe Fluent Icons, Segoe MDL2 Assets"), FontSize = 24 };

    bool CanAttach => loaded && !Busy && !exiting && !current.Earlier && !current.Archived;
    internal bool AcceptsDrop => CanAttach && ComposeArea.Visibility == Visibility.Visible && ComposeArea.IsEnabled;

    void ConfigureDrop()
    {
        var background = new LinearGradientBrush(Color.FromRgb(18, 52, 46), Color.FromRgb(12, 30, 35), 26);
        dropPanel.Children.Add(new Border { Background = background, CornerRadius = new CornerRadius(23) });
        dropPanel.Children.Add(new Rectangle
        {
            RadiusX = 20, RadiusY = 20, Margin = new Thickness(3), Stroke = B("Mint"), StrokeThickness = 1.6,
            StrokeDashArray = new DoubleCollection { 5, 4 }, StrokeDashCap = PenLineCap.Round
        });
        var row = new DockPanel
        {
            VerticalAlignment = VerticalAlignment.Center, HorizontalAlignment = HorizontalAlignment.Center,
            Margin = new Thickness(20, 10, 20, 10)
        };
        dropIcon.Foreground = dropTitle.Foreground = B("Mint");
        dropIcon.HorizontalAlignment = HorizontalAlignment.Center;
        dropIcon.VerticalAlignment = VerticalAlignment.Center;
        dropDetail.Foreground = new SolidColorBrush(Color.FromRgb(198, 226, 221));
        row.Children.Add(new Border
        {
            Width = 50, Height = 50, CornerRadius = new CornerRadius(25), Margin = new Thickness(0, 0, 16, 0),
            Background = new SolidColorBrush(Color.FromArgb(30, 99, 255, 189)), Child = dropIcon
        });
        var words = new StackPanel { VerticalAlignment = VerticalAlignment.Center };
        words.Children.Add(dropTitle);
        words.Children.Add(dropDetail);
        row.Children.Add(words);
        dropPanel.Children.Add(row);
        Panel.SetZIndex(dropPanel, 10);
        ComposeArea.Children.Add(dropPanel);
        ComposeArea.AllowDrop = true;
        Plus.ToolTip = "Add a photo or file text. You can also drop one file into the message box.";
        // Tunnel first so the Windows text editor cannot insert a dragged URL or path on its own.
        ComposeArea.PreviewDragEnter += PreviewFile;
        ComposeArea.PreviewDragOver += PreviewFile;
        ComposeArea.PreviewDragLeave += (_, _) => DropHint(DropKind.None);
        ComposeArea.PreviewDrop += DropFile;
        ComposeArea.IsVisibleChanged += (_, _) => DropHint(DropKind.None);
        ComposeArea.IsEnabledChanged += (_, _) => DropHint(DropKind.None);
    }

    internal void DropHint(DropKind kind)
    {
        if (kind == DropKind.None || !AcceptsDrop)
        {
            dropPanel.Visibility = Visibility.Collapsed;
            return;
        }
        bool photo = kind == DropKind.Photo;
        dropIcon.Text = photo ? "\uEB9F" : "\uE8A5";
        dropTitle.Text = photo ? "Drop to attach a photo" : "Drop to review file text";
        dropDetail.Text = photo
            ? current.PendingImage == null ? "Preview it here before sending." : "You’ll confirm before replacing your photo."
            : "Choose what to insert into your draft.";
        dropPanel.Visibility = Visibility.Visible;
    }

    static DropKind FileKind(string path)
    {
        if (string.IsNullOrWhiteSpace(path) || path.Length > 32767 || !FilePath.IsPathFullyQualified(path) ||
            !char.IsAsciiLetter(path[0]) || path[1] != ':' || path.AsSpan(2).Contains(':') ||
            path.Any(char.IsControl) || Privacy.Secret(path)) return DropKind.None;
        var name = FilePath.GetFileName(path);
        if (name.StartsWith('.') || TextImport.DisplayName(name) == "Selected file") return DropKind.None;
        return FilePath.GetExtension(name).ToLowerInvariant() switch
        {
            ".jpg" or ".jpeg" or ".png" => DropKind.Photo,
            ".txt" or ".md" or ".csv" or ".log" => DropKind.Text,
            _ => DropKind.None
        };
    }

    // During hover inspect only the explicit file list. No content is opened,
    // no shell link is resolved and no text or URL is converted into a path.
    internal static DropKind DropCandidate(IDataObject data, DragDropEffects allowed, out string path)
    {
        path = "";
        if ((allowed & DragDropEffects.Copy) == 0) return DropKind.None;
        try
        {
            if (!data.TryGetData<string[]>(DataFormats.FileDrop, false, out var files) || files is not [string file])
                return DropKind.None;
            var kind = FileKind(file);
            if (kind != DropKind.None) path = file;
            return kind;
        }
        catch (Exception) { return DropKind.None; } // A drag source can disappear mid-operation.
    }

    internal static void RequireLocalFile(string path, DropKind expected)
    {
        const string message = "Choose one local photo or text file. Shortcuts and online files cannot be attached.";
        if (expected == DropKind.None || FileKind(path) != expected) throw new Notice(message);
        string full = FilePath.GetFullPath(path);
        string part = FilePath.GetPathRoot(full)!;
        if (new DriveInfo(part).DriveType is not (DriveType.Fixed or DriveType.Removable)) throw new Notice(message);
        FileAttributes attributes = 0;
        foreach (var segment in full[part.Length..].Split(FilePath.DirectorySeparatorChar))
        {
            part = FilePath.Combine(part, segment);
            attributes = File.GetAttributes(part);
            if ((attributes & (FileAttributes.ReparsePoint | FileAttributes.Offline |
                FileAttributes.Device | FileAttributes.System)) != 0) throw new Notice(message);
        }
        if ((attributes & FileAttributes.Directory) != 0) throw new Notice(message);
    }

    void PreviewFile(object sender, DragEventArgs e)
    {
        e.Handled = true;
        var kind = AcceptsDrop ? DropCandidate(e.Data, e.AllowedEffects, out _) : DropKind.None;
        e.Effects = kind == DropKind.None ? DragDropEffects.None : DragDropEffects.Copy;
        DropHint(kind);
    }

    void DropFile(object sender, DragEventArgs e)
    {
        e.Handled = true;
        e.Effects = DragDropEffects.None;
        DropHint(DropKind.None);
        if (!AcceptsDrop) return;
        var kind = DropCandidate(e.Data, e.AllowedEffects, out var path);
        if (kind == DropKind.None)
        {
            SetStatus("Drop one local JPG, PNG, TXT, Markdown, CSV or log file.", true);
            return;
        }
        e.Effects = DragDropEffects.Copy;
        if (kind == DropKind.Photo) _ = PreparePhoto(path);
        else _ = ReviewFile(path);
    }
}
