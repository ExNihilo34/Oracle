using System.IO;
using System.Windows;
using System.Windows.Controls;
using System.Windows.Media;
using System.Windows.Media.Imaging;
using System.Windows.Threading;

namespace OracleWindows;

public partial class MainWindow
{
    // Restrict WIC to two built-in decoders. Re-encoding pixels removes EXIF location and other metadata.
    static BitmapSource Decode(Stream file, int edge, bool attachment)
    {
        Span<byte> magic = stackalloc byte[8];
        file.ReadExactly(magic); file.Position = 0;
        const BitmapCreateOptions flags = BitmapCreateOptions.DelayCreation | BitmapCreateOptions.IgnoreColorProfile;
        BitmapDecoder decoder;
        if (magic[0] == 255 && magic[1] == 216 && magic[2] == 255)
            decoder = new JpegBitmapDecoder(file, flags, BitmapCacheOption.None);
        else if (attachment && magic.SequenceEqual(new byte[] { 137, 80, 78, 71, 13, 10, 26, 10 }))
            decoder = new PngBitmapDecoder(file, flags, BitmapCacheOption.None);
        else throw new Notice("Choose a JPEG or PNG picture.");
        var raw = decoder.Frames[0];
        if (raw.PixelWidth is < 1 or > 16000 || raw.PixelHeight is < 1 or > 16000 ||
            (long)raw.PixelWidth * raw.PixelHeight > 32_000_000)
            throw new Notice("Choose a picture up to 32 megapixels and 16,000 pixels per side.");
        int orientation = 1;
        if (attachment && decoder is JpegBitmapDecoder)
        {
            try
            {
                if (raw.Metadata is BitmapMetadata m && m.GetQuery("/app1/ifd/{ushort=274}") is ushort value)
                    orientation = value;
            }
            catch { /* Optional camera orientation. */ }
        }
        double scale = Math.Min(1, edge / (double)Math.Max(raw.PixelWidth, raw.PixelHeight));
        BitmapSource picture = raw;
        if (scale < 1) picture = new TransformedBitmap(picture, new ScaleTransform(scale, scale));
        if (orientation is 2 or 4 or 5 or 7)
            picture = new TransformedBitmap(picture, new ScaleTransform(-1, 1));
        int angle = orientation switch { 3 or 4 => 180, 6 or 7 => 90, 5 or 8 => 270, _ => 0 };
        if (angle != 0) picture = new TransformedBitmap(picture, new RotateTransform(angle));
        // Materialize a detached thumbnail or image without retaining the original decoder.
        picture = new FormatConvertedBitmap(picture, PixelFormats.Pbgra32, null, 0);
        int width = picture.PixelWidth, height = picture.PixelHeight;
        byte[] pixels = new byte[checked(width * height * 4)];
        picture.CopyPixels(pixels, width * 4, 0);
        for (int i = 0; i < pixels.Length; i += 4)
        {
            int white = 255 - pixels[i + 3];
            if (white == 0) continue;
            for (int j = 0; j < 3; j++) pixels[i + j] = (byte)Math.Min(255, pixels[i + j] + white);
            pixels[i + 3] = 255;
        }
        var result = BitmapSource.Create(width, height, 96, 96, PixelFormats.Bgr32, null, pixels, width * 4);
        result.Freeze(); return result;
    }
    internal static string EncodePicture(string path)
    {
        if (!System.IO.Path.IsPathFullyQualified(path) || path.StartsWith(@"\\", StringComparison.Ordinal) ||
            new DriveInfo(System.IO.Path.GetPathRoot(path)!).DriveType == DriveType.Network ||
            (File.GetAttributes(path) & FileAttributes.ReparsePoint) != 0)
            throw new Notice("Choose a picture saved on your PC.");
        using var file = new FileStream(path, FileMode.Open, FileAccess.Read, FileShare.Read);
        if (file.Length > 24 * 1024 * 1024) throw new Notice("Choose a picture smaller than 24 MB.");
        var pixels = Decode(file, 1536, true);
        // Re-encode from the detached pixels, never from another lossy pass.
        // Keep the original quality for small images and preserve dimensions
        // for screenshots whose fine text benefits from the extra detail.
        foreach (int quality in new[] { 90, 82, 74 })
        {
            var encoder = new JpegBitmapEncoder { QualityLevel = quality };
            encoder.Frames.Add(BitmapFrame.Create(pixels));
            using var buffer = new MemoryStream();
            encoder.Save(buffer);
            if (buffer.Length <= 1_400_000 || quality == 74 && buffer.Length <= 3_000_000)
                return Privacy.ImagePrefix + Convert.ToBase64String(buffer.GetBuffer(), 0, (int)buffer.Length);
        }
        throw new Notice("The photo is too large. Try a smaller version.");
    }
    internal static BitmapSource? Picture(string? url, int size)
    {
        if (url == null || !Privacy.Image(url)) return null;
        try
        {
            using var stream = new MemoryStream(Convert.FromBase64String(url[Privacy.ImagePrefix.Length..]));
            return Decode(stream, Math.Clamp(size, 64, 420), false);
        }
        catch { return null; }
    }
    void DisplayImage()
    {
        Thumbnail.Source = Picture(current.PendingImage, 112);
        Preview.Visibility = current.PendingImage == null ? Visibility.Collapsed : Visibility.Visible;
    }
    async void Attach(object? sender, RoutedEventArgs? e)
    {
        if (!CanAttach) return;
        var picker = new Microsoft.Win32.OpenFileDialog
        {
            Title = "Attach a picture – Oracle", Filter = "JPEG or PNG|*.jpg;*.jpeg;*.png",
            AddToRecent = false, DereferenceLinks = false, Multiselect = false, CheckFileExists = true
        };
        if (picker.ShowDialog(this) != true) return;
        await PreparePhoto(picker.FileName);
    }
    internal async Task PreparePhoto(string path)
    {
        if (!CanAttach) return;
        var chat = current;
        var previous = chat.PendingImage;
        var pending = Begin("Preparing photo…");
        try
        {
            var image = await Task.Run(() =>
            {
                RequireLocalFile(path, DropKind.Photo);
                pending.Token.ThrowIfCancellationRequested();
                return EncodePicture(path);
            }, pending.Token);
            pending.Token.ThrowIfCancellationRequested();
            if (exiting || current != chat || chat.Earlier ||
                chat.Archived || chat.PendingImage != previous) return;
            if (previous != null && !Sheet.Confirm(this, "Replace the current photo?",
                "Your message text will stay in the draft. The new photo will replace your unsent photo.", "Replace photo"))
            {
                SetStatus("Kept the original photo.");
                return;
            }
            pending.Token.ThrowIfCancellationRequested();
            if (exiting || current != chat || chat.Earlier || chat.Archived || chat.PendingImage != previous) return;
            current.PendingImage = image;
            DisplayImage();
            SetStatus("Photo ready   ·   Web search paused for this message");
        }
        catch (OperationCanceledException) { SetStatus("Photo cancelled. Your draft is unchanged."); }
        catch (Exception ex) { SetStatus(ex is Notice ? ex.Message : "Could not open that image. Choose a valid JPEG or PNG.", true); }
        finally { Finish(); if (!exiting) Draft.Focus(); }
    }
    void RemoveImage(object sender, RoutedEventArgs e)
    {
        if (Busy) return;
        current.PendingImage = null; DisplayImage(); CheckpointDrafts(); Controls(); Draft.Focus();
        SetStatus("Photo removed.");
    }
    // Read aloud, in Oracle’s own voice. Windows’ voice only where Oracle has none yet.
    SentenceSpeaker reader = null!;
    void StopSpeech()
    {
        speechTimer.Stop();
        if (speaking != null) speaking.Content = "Read aloud";
        speaking = null;
        reader.Stop();
        try { if (speaker != null) speaker.Speak("", 18); } catch { }
    }
    readonly DispatcherTimer speechTimer = new() { Interval = TimeSpan.FromMilliseconds(500) };
    void Speak(Button toggle, string text)
    {
        bool stop = speaking == toggle;
        StopSpeech();
        if (stop) return;
        if (talk != null) { SetStatus("End the conversation first, then choose Read aloud."); return; }
        var sentences = VoiceRules.Sentences(text, true);
        if (sentences.Count == 0) { SetStatus("There is nothing to read aloud in this reply."); return; }
        if (VoiceNow.ReadAloud == "ready")
        {
            reader.Failed = (message, _) => { if (speaking == toggle) { StopSpeech(); SetStatus(message, true); } };
            reader.Drained = () => { if (speaking == toggle) StopSpeech(); };
            speaking = toggle; toggle.Content = "Stop reading";
            foreach (string sentence in sentences) reader.Say(sentence);
            reader.End();
            return;
        }
        try
        {
            if (speaker == null)
            {
                var voice = Type.GetTypeFromProgID("SAPI.SpVoice", true)!;
                speaker = Activator.CreateInstance(voice)!;
                speechTimer.Tick += (_, _) =>
                {
                    try { if (speaker!.WaitUntilDone(0)) StopSpeech(); }
                    catch { StopSpeech(); }
                };
            }
            // SVSFlagsAsync | SVSFIsNotXML. Never interpret arbitrary model text as SSML.
            speaker!.Speak(string.Join('\n', sentences), 17);
            speaking = toggle; toggle.Content = "Stop reading"; speechTimer.Start();
        }
        catch { StopSpeech(); SetStatus("Windows speech is unavailable. Check your installed voices.", true); }
    }
}
