using System.Diagnostics;
using System.IO.Compression;
using System.Net;
using System.Net.Http.Headers;
using System.Security.Cryptography;
using System.Text;
using System.Text.Json;
using OracleWindows;

internal static class WindowsUpdateTests
{
    const string Prefix = "Oracle-Windows-v", Remote = "https://github.com/ExNihilo34/Oracle/releases/download/";
    static void Assert(bool value, string reason)
    {
        if (!value) throw new Exception("Windows updater: " + reason);
    }

    static async Task Reject(Func<Task> action, string reason)
    {
        try { await action(); }
        catch (Notice) { return; }
        throw new Exception("Windows updater accepted " + reason);
    }

    static string Hash(byte[] content) => Convert.ToHexString(SHA256.HashData(content)).ToLowerInvariant();

    // A scripted HTTPS peer: no sockets, accounts, external files or GitHub credentials.
    sealed class Releases(Version available, byte[] package) : HttpMessageHandler
    {
        public bool Sums, Resume, Resumed, Rechecked, BadSize, WrongUrl, NoDigest;
        public string? Redirect, PackageDigest, OverrideChecksum;
        public int PackageRequests;
        string Name => Prefix + available + "-x64.zip";
        string Checksums => Sums ? "SHA256SUMS.txt" : Name + ".sha256";
        string Tag => "oracle-windows-v" + available;
        string Location(string name) => Remote + Tag + "/" + name;
        byte[] Manifest => Encoding.UTF8.GetBytes(OverrideChecksum ?? $"{Hash(package)}  {Name}\n");

        object Asset(string name, byte[] data) => new
        {
            name, size = data.Length + (BadSize && name == Name ? 1 : 0), state = "uploaded",
            browser_download_url = WrongUrl ? "https://github.com/unrelated/owner" : Location(name),
            digest = NoDigest ? null : "sha256:" + (name == Name ? PackageDigest ?? Hash(data) : Hash(data))
        };

        byte[] Index() => JsonSerializer.SerializeToUtf8Bytes(new object[]
        {
            new { tag_name = "v990.0.1", draft = false, prerelease = false },
            new { tag_name = "oracle-windows-v991.0.1", draft = true, prerelease = false },
            new { tag_name = "oracle-windows-v992.0.1", draft = false, prerelease = true },
            new { tag_name = "oracle-windows-v993.0.1-beta", draft = false, prerelease = false },
            new { tag_name = Tag, draft = false, prerelease = false,
                assets = new[] { Asset(Name, package), Asset(Checksums, Manifest) } },
            new { tag_name = "oracle-windows-v0.0.1", draft = false, prerelease = false }
        });

        static HttpResponseMessage Body(byte[] data) => new(HttpStatusCode.OK) { Content = new ByteArrayContent(data) };
        HttpResponseMessage Respond(HttpRequestMessage request)
        {
            Assert(request.Method == HttpMethod.Get && request.Headers.Authorization == null &&
                !request.Headers.Contains("Cookie"), "anonymous requests only");
            string address = request.RequestUri!.AbsoluteUri;
            if (address == "https://api.github.com/repos/ExNihilo34/Oracle/releases?per_page=20")
            {
                if (request.Headers.IfNoneMatch.Any(e => e.Tag == "\"build\""))
                {
                    Rechecked = true;
                    return new(HttpStatusCode.NotModified);
                }
                var response = Body(Index());
                response.Headers.ETag = new EntityTagHeaderValue("\"build\"");
                return response;
            }
            if (address == Location(Checksums)) return Body(Manifest);
            const string cdn = "https://release-assets.githubusercontent.com/example";
            if (address == Location(Name))
            {
                PackageRequests++;
                var redirect = new HttpResponseMessage(HttpStatusCode.Redirect);
                redirect.Headers.Location = new Uri(Redirect ?? cdn);
                return redirect;
            }
            Assert(address == cdn, "blocked a redirect before sending the request");
            if (!Resume) return Body(package);
            int middle = package.Length / 2;
            if (request.Headers.Range == null)
            {
                var dropped = Body(package[..middle]);
                dropped.Content.Headers.ContentLength = package.Length;
                return dropped;
            }
            Assert(request.Headers.Range.Ranges.Single().From == middle, "resume from the correct offset");
            Resumed = true;
            var partial = Body(package[middle..]);
            partial.StatusCode = HttpStatusCode.PartialContent;
            partial.Content.Headers.ContentRange = new ContentRangeHeaderValue(middle, package.Length - 1, package.Length);
            return partial;
        }
        protected override Task<HttpResponseMessage> SendAsync(HttpRequestMessage request, CancellationToken cancellationToken)
        {
            cancellationToken.ThrowIfCancellationRequested();
            return Task.FromResult(Respond(request));
        }
    }

    static string[] Files(string name) =>
    [
        name + ".exe", name + ".dll", name + ".deps.json", name + ".runtimeconfig.json",
        "README.md", "assets/fonts/OFL-chakrapetch.txt", "assets/fonts/OFL-sharetechmono.txt"
    ];

    static string Create(string root, Version version, Func<string, byte[]> read)
    {
        string folder = Prefix + version;
        string path = Path.Combine(root, folder);
        Directory.CreateDirectory(Path.Combine(path, "assets", "fonts"));
        foreach (var name in Files(folder)) File.WriteAllBytes(Path.Combine(path, name), read(name));
        return path;
    }

    static byte[] Zip(Version version, byte[] image, string? change = null)
    {
        string folder = Prefix + version;
        using var memory = new MemoryStream();
        using (var archive = new ZipArchive(memory, ZipArchiveMode.Create, true))
        {
            foreach (var name in Files(folder))
            {
                if (name == "README.md" && change == "missing") continue;
                string path = folder + "/" + (name != "README.md" ? name : change switch
                {
                    "extra" => "other.dll",
                    "duplicate" => folder + ".dll",
                    "escape" => "../../outside.txt",
                    _ => name
                });
                var entry = archive.CreateEntry(path, CompressionLevel.Fastest);
                if (name == "README.md" && change == "linked") entry.ExternalAttributes = unchecked((int)0xA1FF0000);
                using var content = entry.Open();
                content.Write(name.EndsWith(".exe") || name.EndsWith(".dll") ? image : "fixture"u8.ToArray());
            }
        }
        return memory.ToArray();
    }

    static Version Product(string file) => Version.Parse(FileVersionInfo.GetVersionInfo(file).ProductVersion!.Split('+')[0]);

    internal static async Task Run()
    {
        // Real version resources on two local .NET files keep the production version
        // checks enabled. These test copies are read as bytes and never executed.
        string own = typeof(WindowsUpdateTests).Assembly.Location;
        string framework = typeof(System.Collections.Specialized.NameValueCollection).Assembly.Location;
        Version v1 = Product(own), v2 = Product(framework);
        Assert(v1 < v2, "test fixture needs two release versions");
        byte[] image = File.ReadAllBytes(framework);
        byte[] package = Zip(v2, image);
        var root = Directory.CreateTempSubdirectory("oracle-update-");
        try
        {
            string old = Create(root.FullName, v1, name => name.EndsWith(".exe") || name.EndsWith(".dll")
                ? File.ReadAllBytes(own) : "fixture"u8.ToArray());
            string target = Path.Combine(root.FullName, Prefix + v2);
            Assert(WindowsUpdates.Previous(old, v1) == null, "no guessed rollback");
            async Task Fail(Releases github, string reason)
            {
                using var client = new WindowsUpdates(github);
                await Reject(async () =>
                {
                    var offered = await client.Check(v1, default);
                    Assert(offered != null, "expected a test release");
                    await client.Install(offered!, old, v1, default);
                }, reason);
                Assert(Directory.EnumerateFileSystemEntries(root.FullName).Single() == old, "staging cleanup for " + reason);
            }
            await Fail(new(v2, package) { WrongUrl = true }, "unrelated repository");
            await Fail(new(v2, package) { BadSize = true }, "bad size");
            await Fail(new(v2, package) { PackageDigest = new string('0', 64) }, "GitHub digest mismatch");
            await Fail(new(v2, package) { OverrideChecksum = Hash(package) + "  other.zip" }, "unrelated checksum");
            await Fail(new(v2, package) { OverrideChecksum = new string('0', 64) + "  " + Prefix + v2 + "-x64.zip" }, "incorrect checksum");
            foreach (var address in new[] { "http://release-assets.githubusercontent.com/x",
                "https://release-assets.githubusercontent.com.invalid/x", "https://release-assets.githubusercontent.com:9443/x",
                "https://guest@release-assets.githubusercontent.com/x" })
                await Fail(new(v2, package) { Redirect = address }, "unsafe redirect");
            foreach (var change in new[] { "missing", "extra", "duplicate", "linked", "escape" })
                await Fail(new(v2, Zip(v2, image, change)), change + " member");
            await Fail(new(v2, Zip(v2, File.ReadAllBytes(own))), "product version mismatch");

            var feed = new Releases(v2, package) { Resume = true, Sums = true };
            using var service = new WindowsUpdates(feed);
            var release = await service.Check(v1, default);
            Assert(release?.Version == v2 && await service.Check(v2, default) == null && feed.Rechecked &&
                feed.PackageRequests == 0, "version filtering, ETag and check without download");
            using var stop = new CancellationTokenSource();
            stop.Cancel();
            try { await service.Install(release!, old, v1, stop.Token); throw new Exception("Cancelled update installed"); }
            catch (OperationCanceledException) { }
            Assert(!Directory.Exists(target), "cancel preserves old release");
            Directory.CreateDirectory(target);
            File.WriteAllText(Path.Combine(target, "keep.txt"), "preserve");
            await Reject(() => service.Install(release!, old, v1, default), "overwrite existing directory");
            Assert(File.ReadAllText(Path.Combine(target, "keep.txt")) == "preserve", "preserved existing content");
            Directory.Delete(target, true);
            var next = await service.Install(release!, old + Path.DirectorySeparatorChar, v1, default);
            Assert(feed.Resumed && next.Directory == target && next.Hashes.Count == 7, "resume and side-by-side install");
            WindowsUpdates.Verify(next);
            var previous = WindowsUpdates.Previous(next.Directory, v2);
            Assert(previous?.Directory == old, "previous release found after restart");
            WindowsUpdates.Verify(previous!);
            using var again = new WindowsUpdates(new Releases(v2, package) { NoDigest = true });
            var zipSum = await again.Check(v1, default);
            WindowsUpdates.Verify(await again.Install(zipSum!, old, v1, default));
            File.AppendAllText(previous!.Executable, "changed");
            Assert(WindowsUpdates.Previous(next.Directory, v2) == null, "tampered rollback unavailable");
            await Reject(() => Task.Run(() => WindowsUpdates.Verify(previous)), "changed previous version");
            File.WriteAllText(Path.Combine(next.Directory, "injected.dll"), "unexpected");
            await Reject(() => Task.Run(() => WindowsUpdates.Verify(next)), "unlisted library");
            File.Delete(Path.Combine(next.Directory, "injected.dll"));
            File.AppendAllText(next.Executable, "changed");
            await Reject(() => Task.Run(() => WindowsUpdates.Verify(next)), "changed install before launch");
        }
        finally { root.Delete(true); }
        Console.WriteLine("Passed isolated Windows release, download, install and rollback checks.");
    }

    // Explicit local developer rehearsal only. Supply the trusted build output
    // and the next Windows ZIP and sidecar from Package.ps1. Both launches run
    // the app's isolated, offline --check mode, never the user's profile.
    internal static async Task Rehearse(string currentFolder, string nextZip)
    {
        string currentName = Path.GetFileName(Path.TrimEndingDirectorySeparator(currentFolder));
        string filename = Path.GetFileName(nextZip);
        Assert(currentName.StartsWith(Prefix, StringComparison.Ordinal) && filename.StartsWith(Prefix, StringComparison.Ordinal) &&
            filename.EndsWith("-x64.zip", StringComparison.Ordinal), "expected a Windows build folder and x64 ZIP");
        Version running = Version.Parse(currentName[Prefix.Length..]);
        Version next = Version.Parse(filename[Prefix.Length..^8]);
        string sums = File.ReadAllText(nextZip + ".sha256");
        var root = Directory.CreateTempSubdirectory("oracle-update-rehearsal-");
        try
        {
            var from = Create(root.FullName, running, name => File.ReadAllBytes(Path.Combine(currentFolder, name)));
            using var client = new WindowsUpdates(new Releases(next, File.ReadAllBytes(nextZip)) { OverrideChecksum = sums });
            var release = await client.Check(running, default) ?? throw new Exception("Missing test release.");
            var installed = await client.Install(release, from, running, default);
            await Launch(installed);
            var previous = WindowsUpdates.Previous(installed.Directory, next) ?? throw new Exception("No verified rollback.");
            await Launch(previous);
            Console.WriteLine($"Passed Windows update {running} to {next} and back, including both offline launch checks.");
        }
        finally { root.Delete(true); }

        static async Task Launch(InstalledWindows build)
        {
            WindowsUpdates.Verify(build);
            using var process = Process.Start(new ProcessStartInfo(build.Executable, "--check")
            {
                WorkingDirectory = build.Directory, UseShellExecute = false, CreateNoWindow = true,
                WindowStyle = ProcessWindowStyle.Hidden
            }) ?? throw new Exception("Could not launch test build.");
            using var timeout = new CancellationTokenSource(TimeSpan.FromSeconds(45));
            try { await process.WaitForExitAsync(timeout.Token); }
            catch (OperationCanceledException)
            {
                if (!process.HasExited) process.Kill();
                await process.WaitForExitAsync();
                throw;
            }
            Assert(process.ExitCode == 0, "offline launch failed for " + build.Version);
        }
    }
}
