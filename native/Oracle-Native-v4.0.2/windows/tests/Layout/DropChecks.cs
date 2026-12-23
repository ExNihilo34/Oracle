using System.IO;
using System.Reflection;
using System.Windows;
using System.Windows.Controls;
using System.Windows.Media;
using System.Windows.Media.Imaging;
using System.Windows.Threading;
using OracleWindows;

// Synthetic in-memory drag payloads. No real drag operation, clipboard access,
// interactive prompts, server, user profile or desktop window is required.
internal static class DropChecks
{
    const BindingFlags Hidden = BindingFlags.Instance | BindingFlags.NonPublic;
    internal static void Run(string? output)
    {
        if (Application.Current is not App { LayoutOnly: true }) throw new Exception("Layout fixture required.");
        int checks = 0;
        void Check(bool value, string message)
        {
            if (!value) throw new Exception("Attachment check failed: " + message);
            checks++;
        }
        var root = Directory.CreateTempSubdirectory("oracle-drop-");
        var folder = root.CreateSubdirectory("folder.png");
        try
        {
            var w = new MainWindow(new Workspace(root.FullName));
            FieldInfo Member(string name) => typeof(MainWindow).GetField(name, Hidden)!;
            using var gateway = (Gateway)Member("api").GetValue(w)!;
            using var server = (LocalServer)Member("owned").GetValue(w)!;
            var panel = w.ComposeArea.Children.OfType<Grid>().Single(g => g.Name == "AttachmentTarget");
            string Local(string file) => Path.Combine(root.FullName, file);
            static DataObject Drag(params string[] files)
            {
                var item = new DataObject();
                item.SetData(DataFormats.FileDrop, files, false);
                return item;
            }
            static DropKind Kind(IDataObject item, DragDropEffects allowed = DragDropEffects.Copy) =>
                MainWindow.DropCandidate(item, allowed, out _);
            foreach (var extension in new[] { "txt", "md", "CSV", "log" })
                Check(Kind(Drag(Local("sample." + extension))) == DropKind.Text, extension);
            foreach (var extension in new[] { "JPEG", "jpg", "png" })
                Check(Kind(Drag(Local("sample." + extension))) == DropKind.Photo, extension);
            foreach (var blocked in new[] {
                "relative.txt", "https://invalid.example/photo.png", @"\\invalid.example\volume\test.txt",
                @"\\?\C:\invalid\fake.png", Local("note.md:stream.txt"), Local("settings.txt"), Local("private-key.csv"),
                Local("photo.jpg.lnk"), Local(".env.txt"), Local("run.exe"), Local("image.svg")
            })
                Check(Kind(Drag(blocked)) == DropKind.None, "invalid path or extension");
            Check(Kind(Drag()) == DropKind.None && Kind(Drag(Local("a.txt"), Local("b.png"))) == DropKind.None, "single file");
            Check(Kind(new DataObject(DataFormats.UnicodeText, Local("sample.txt"))) == DropKind.None, "plain text drag");
            Check(Kind(Drag(Local("a.txt")), DragDropEffects.Move) == DropKind.None, "no move effects");
            try
            {
                MainWindow.RequireLocalFile(folder.FullName, DropKind.Photo);
                throw new Exception("Directory accepted.");
            }
            catch (Notice) { Check(true, "directory rejected"); }
            Check(w.ComposeArea.AllowDrop && !w.AcceptsDrop && !panel.IsHitTestVisible, "inactive before startup");
            var chat = (Conversation)Member("current").GetValue(w)!;
            Member("loaded").SetValue(w, true);
            w.Intro.Text = "Choose a local model to get started.";
            w.Draft.Text = "Please explain this in simple terms.";
            string draft = w.Draft.Text;
            Check(w.AcceptsDrop, "writable chat");
            chat.Archived = true;
            Check(!w.AcceptsDrop, "archive blocked");
            chat.Archived = false;
            chat.Earlier = true;
            Check(!w.AcceptsDrop, "earlier conversation blocked");
            chat.Earlier = false;
            using (var busy = new CancellationTokenSource())
            {
                Member("operation").SetValue(w, busy);
                w.DropHint(DropKind.Text);
                Check(!w.AcceptsDrop && panel.Visibility == Visibility.Collapsed, "operation in progress");
                Member("operation").SetValue(w, null);
            }
            void Render(DropKind kind, int width, int height)
            {
                var size = new Size(width, height);
                w.Surface.Measure(size);
                w.Surface.Arrange(new Rect(size));
                w.Surface.UpdateLayout();
                w.DropHint(kind);
                w.Surface.Measure(size);
                w.Surface.Arrange(new Rect(size));
                w.Surface.UpdateLayout();
                Check(panel.Visibility == Visibility.Visible && panel.ActualWidth >= 320 && panel.ActualHeight >= 80 &&
                      Math.Abs(panel.ActualWidth - w.Card.ActualWidth) < 1, "drop overlay fit");
                Check(!w.IsLoaded && !w.IsVisible && w.Draft.Text == draft && chat.PendingImage == null, "non-mutating preview");
                if (output != null)
                {
                    var bitmap = new RenderTargetBitmap(width, height, 96, 96, PixelFormats.Pbgra32);
                    bitmap.Render(w.Surface);
                    var png = new PngBitmapEncoder();
                    png.Frames.Add(BitmapFrame.Create(bitmap));
                    using var file = File.Create(Path.Combine(output, $"drop-{kind.ToString().ToLowerInvariant()}-{width}.png"));
                    png.Save(file);
                }
                w.DropHint(DropKind.None);
                Check(panel.Visibility == Visibility.Collapsed, "overlay dismissed");
            }
            Render(DropKind.Text, 1280, 800);
            Render(DropKind.Photo, 478, 500);
            var picture = Local("sample.png");
            var encoder = new PngBitmapEncoder();
            encoder.Frames.Add(BitmapFrame.Create(BitmapSource.Create(8, 8, 96, 96, PixelFormats.Bgr24, null, new byte[192], 24)));
            using (var outputFile = File.Create(picture)) encoder.Save(outputFile);
            File.WriteAllText(Local("broken.jpg"), "plain text");
            var frame = new DispatcherFrame();
            Exception? failure = null;
            w.Dispatcher.BeginInvoke(new Action(async () =>
            {
                try
                {
                    await w.PreparePhoto(picture);
                    string? first = chat.PendingImage;
                    Check(first != null && w.Thumbnail.Source != null && !w.Web.IsEnabled, "photo preview and web pause");
                    await w.PreparePhoto(Local("broken.jpg"));
                    Check(chat.PendingImage == first, "invalid photo preserves the existing preview");
                    Check(w.Draft.Text == draft && chat.Turns.Count == 0 && root.GetFiles("*.json").Length == 0,
                        "no submission, storage or draft replacement");
                }
                catch (Exception ex) { failure = ex; }
                finally { frame.Continue = false; }
            }));
            Dispatcher.PushFrame(frame);
            if (failure != null) throw failure;
            Console.WriteLine($"Passed {checks} offscreen attachment checks.");
        }
        finally
        {
            foreach (var file in root.GetFiles()) file.Delete();
            folder.Delete();
            root.Delete();
        }
    }
}
