using System.Diagnostics;
using System.IO;
using System.Reflection;
using System.Security.Cryptography;
using System.Windows.Media;
using System.Windows.Media.Imaging;
using System.Windows.Threading;
using OracleWindows;

// Opt-in smoke test. Use a known engine, an explicitly named model and generated inputs only.
internal static class Live
{
    internal static void Run()
    {
        var dispatcher = Dispatcher.CurrentDispatcher;
        var frame = new DispatcherFrame();
        Exception? failure = null;
        dispatcher.BeginInvoke(new Action(async () =>
        {
            try { await Exercise(); }
            catch (Exception error) { failure = error; }
            finally { frame.Continue = false; }
        }));
        Dispatcher.PushFrame(frame);
        if (failure != null) throw failure;
    }
    static async Task Exercise()
    {
        var catalog = ModelLibrary.Installed();
        if (catalog.Engine == null) throw new Exception("Missing local engine.");
        using (var input = File.OpenRead(catalog.Engine))
            if (Convert.ToHexString(SHA256.HashData(input)) != "BB0D9ECFC7AA81C6CF2E8C8E2DE4982B784339835B062EFA1BEBE75396380264")
                throw new Exception("Expected the locally qualified b13560-cuda engine.");
        var model = catalog.Files.FirstOrDefault(x => Path.GetFileName(x.Path) == "gemma-4-E4B-it-Q4_K_M.gguf");
        if (model?.Projector == null) throw new Exception("Missing Gemma 4 E4B and vision files.");
        Console.WriteLine($"Found {catalog.Files.Count} local models. Testing Gemma 4 E4B with vision.");
        var root = Directory.CreateTempSubdirectory("oracle-model-test-");
        try
        {
            var db = new Workspace(root.FullName);
            var w = new MainWindow(db);
            const BindingFlags flags = BindingFlags.Instance | BindingFlags.NonPublic;
            void Field(string name, object value) => typeof(MainWindow).GetField(name, flags)!.SetValue(w, value);
            var server = (LocalServer)typeof(MainWindow).GetField("owned", flags)!.GetValue(w)!;
            using (server)
            {
                Field("loaded", true);
                Field("options", new Options(SearchDefault: false, Temperature: 0, Limit: 512));
                var chat = new Conversation();
                var render = typeof(MainWindow).GetMethod("OpenConversation", flags)!;
                render.Invoke(w, [chat]);
                var timer = Stopwatch.StartNew();
                await w.StartLocal(catalog.Engine, model, model.Projector);
                if (!server.OwnsEndpoint() || w.Models.SelectedItem is not Model { Id: "oracle-local" } || w.Web.IsChecked != false)
                    throw new Exception("Engine startup failed. " + w.Status.Text);
                Console.WriteLine($"Ready in {timer.Elapsed.TotalSeconds:F1}s. Verified process, port and model. Job guard active = {server.CrashCleanupEnabled}.");
                int originalPort = server.Port;
                var missing = new LocalModel(Path.Combine(root.FullName, "missing-model.gguf"), 0, null);
                await w.StartLocal(catalog.Engine, missing, null);
                if (server.Port != originalPort || !server.OwnsEndpoint() || w.Models.SelectedItem is not Model { Id: "oracle-local" })
                    throw new Exception("A missing replacement model interrupted a working session.");
                Console.WriteLine("An invalid replacement left the original local model running on its port.");
                timer.Restart();
                w.Draft.Text = "What is 13 plus 9? Reply with the number only.";
                await w.Ask(false);
                if (chat.Turns.Count != 2 || !chat.Turns[1].Text.Contains("22")) throw new Exception("Text check failed. " + w.Status.Text);
                Console.WriteLine($"Native chat answered correctly in {timer.Elapsed.TotalSeconds:F1}s.");
                w.Draft.Text = "Leave this draft in place.";
                await w.Ask(true);
                if (w.Draft.Text != "Leave this draft in place." || chat.Turns.Count != 2 || !chat.Turns[1].Text.Contains("22"))
                    throw new Exception("Retry must preserve unsent drafts and replace only the reply.");
                Console.WriteLine("Retry replaced the answer and preserved an unsent draft.");
                var path = Path.Combine(root.FullName, "fixture.png");
                var png = new PngBitmapEncoder();
                byte[] rgb = new byte[320 * 240 * 3];
                for (int i = 0; i < rgb.Length; i += 3) rgb[i + 2] = 255;
                png.Frames.Add(BitmapFrame.Create(BitmapSource.Create(320, 240, 96, 96, PixelFormats.Rgb24, null, rgb, 320 * 3)));
                using (var output = File.Create(path)) png.Save(output);
                chat.PendingImage = MainWindow.EncodePicture(path);
                render.Invoke(w, [chat]);
                w.Web.IsChecked = true;
                w.Draft.Text = "What is the single solid color in this picture? Reply with just its English name.";
                if (w.Web.IsEnabled || !w.Send.IsEnabled) throw new Exception("Expected photo search bypass.");
                timer.Restart();
                await w.Ask(false);
                var saved = db.History().Single();
                if (saved.Turns.Count != 4 || saved.Turns[2].Image == null || !saved.Turns[3].Text.Contains("blue", StringComparison.OrdinalIgnoreCase))
                    throw new Exception("Vision or saved history failed. " + w.Status.Text);
                Console.WriteLine($"Vision answered correctly in {timer.Elapsed.TotalSeconds:F1}s. All four turns reopened.");
                int port = server.Port;
                timer.Restart();
                w.Close();
                if (server.Running || server.Port != 0) throw new Exception("Native window did not dispose the child process.");
                var endpoint = new OracleService(port);
                for (int n = 0; n < 20 && endpoint.Listening() == true; n++) await Task.Delay(50);
                if (endpoint.Listening() != false) throw new Exception("The test’s loopback listener was not released.");
                Console.WriteLine($"Released child process and its port in {timer.ElapsedMilliseconds} ms.");
            }
        }
        finally
        {
            foreach (var file in root.GetFiles()) file.Delete();
            root.Delete();
        }
    }
}
