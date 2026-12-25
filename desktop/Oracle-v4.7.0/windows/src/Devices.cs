using System.Net.Http;
using System.Text.Json;
using System.Text.RegularExpressions;

namespace OracleWindows;

// A program a model started after a yes, and that still runs.
internal sealed record RunningProgram(string Id, string Command, string Folder, DateTimeOffset Since);
internal sealed record PairedDevice(string Id, string Name, string Kind, DateTimeOffset? Used);
// Pairs a phone. Server: what the iPhone app asks for. Picture: the QR code as a PNG, or empty.
internal sealed record PhoneCode(string Code, DateTimeOffset Until, string Server, byte[] Picture);
// Target: what "replace" removes, or "" to keep both.
internal sealed record RemoteChoice(string Label, string Help, string Button, string Target);
// How other devices reach this PC. Link: the page that has the next step.
internal sealed record RemoteAccess(string Mode, string State, string Address, string Message, string Link, RemoteChoice[] Choices, string[] Notes)
{
    internal bool On => State == "on";
}

// The same words and rules as on Oracle's page (settings.js, logic.js, programs.js).
internal static partial class Devices
{
    internal const string Intro = "Use Oracle on your iPhone, on another phone or on a tablet, at home or away. Everything still runs on this PC.",
        RemoteOff = "Remote access is off, so no phone can reach this PC yet. Turn it on first.",
        NoDevices = "Devices you connect with a code appear here.",
        ProgramsHelp = "Oracle started these after you allowed it. They end when you stop them or when Oracle closes.",
        NoPrograms = "No program that Oracle started is running.",
        ByCamera = "Scan this with the iPhone camera, then choose Share and Add to Home Screen in Safari.",
        ByApp = "In the Oracle app, enter this address and the code:";
    internal static readonly CouncilChoice[] Modes = [new("off", "Off"), new("tailscale", "Tailscale (recommended)"), new("lan", "Home Wi-Fi only")];

    internal static string ModeHelp(string mode) => mode switch
    {
        "tailscale" => "Tailscale is a free private network between your own devices. Nothing is opened to the public internet. Install it here and on the phone, and sign in with the same account.",
        "lan" => "Phones on your home network can reach this PC. Away from home they can’t.",
        _ => "No other device can open Oracle on this PC."
    };
    internal static string State(RemoteAccess now) => now.Choices.Length > 0 ? "Something else uses this PC’s Tailscale address" : now.State switch
    {
        "off" => "Off", "on" => "On", "starting" => "Starting…", "needs-install" => "Tailscale isn’t installed", "needs-login" => "Sign in to Tailscale",
        "needs-https" => "Turn on HTTPS in Tailscale", _ => "Something needs attention"
    };
    internal static string LinkText(string state) => state switch { "needs-install" => "Download Tailscale", "needs-login" => "Sign in to Tailscale", _ => "Open Tailscale settings" };
    internal static string Kind(string kind) => kind switch { "app" => "Oracle app", "api" => "API key", _ => "Browser" };
    internal static string Used(PairedDevice device, DateTimeOffset now) =>
        Kind(device.Kind) + (device.Used is { } at ? "   ·   last used " + Knowledge.Midway(Knowledge.When(at, now)) : "");
    internal static string Left(PhoneCode code, DateTimeOffset now) =>
        code.Until <= now ? "This code has expired." : $"Expires in {(int)(code.Until - now).TotalMinutes}:{(code.Until - now).Seconds:00}";

    [GeneratedRegex("^[A-Z0-9]{4}-[A-Z0-9]{4}$")] private static partial Regex Pairing();
    internal static bool ProgramId(string id) => id.Length is > 1 and <= 24 && id[0] == 'p' && id.Skip(1).All(char.IsAsciiDigit);
    static DateTimeOffset? Moment(JsonElement row, string key) =>
        Knowledge.Field(row, key) is { ValueKind: JsonValueKind.String } at && at.TryGetDateTimeOffset(out var found) ? found : null;
    static string Web(string url) => url.Length <= 300 && Uri.TryCreate(url, UriKind.Absolute, out var u) && u.Scheme is "http" or "https" && u.UserInfo.Length == 0 ? url : "";

    internal static RunningProgram[] ReadPrograms(JsonElement root)
    {
        if (Knowledge.Field(root, "programs").ValueKind != JsonValueKind.Array) throw new JsonException();
        return [.. Knowledge.List(root, "programs", 200).Where(p => ProgramId(Knowledge.Text(p, "id")) && Knowledge.Yes(p, "running"))
            .Select(p => new RunningProgram(Knowledge.Text(p, "id"),
                Knowledge.OneLine(Privacy.Mask(Knowledge.Text(p, "command").Trim().Split('\n')[0]), 200) is { Length: > 0 } command ? command : "A program",
                Knowledge.OneLine(Privacy.Mask(Knowledge.Text(p, "folder")), 260),
                Knowledge.Field(p, "started") is { ValueKind: JsonValueKind.Number } at && at.TryGetDouble(out double seconds) && seconds is > 0 and < 4e10
                    ? DateTimeOffset.FromUnixTimeSeconds((long)seconds) : throw new JsonException()))];
    }
    internal static PairedDevice[] ReadDevices(JsonElement root)
    {
        if (root.ValueKind != JsonValueKind.Array) throw new JsonException();
        return [.. root.EnumerateArray().Take(200).Where(d => Knowledge.ShortId(Knowledge.Text(d, "id")))
            .Select(d => new PairedDevice(Knowledge.Text(d, "id"), Knowledge.OneLine(Privacy.Mask(Knowledge.Text(d, "name")), 80) is { Length: > 0 } name ? name : "Unnamed device",
                Knowledge.Text(d, "kind"), Moment(d, "lastSeen") ?? Moment(d, "createdAt")))];
    }
    internal static PhoneCode ReadCode(JsonElement root)
    {
        string code = Knowledge.Text(root, "code"), qr = Knowledge.Text(root, "qr");
        const string png = "data:image/png;base64,";
        if (!Pairing().IsMatch(code) || Moment(root, "expiresAt") is not { } until) throw new JsonException();
        return new(code, until, Web(Knowledge.Text(root, "serverUrl")), qr.Length < 400_000 && qr.StartsWith(png, StringComparison.Ordinal) ? Convert.FromBase64String(qr[png.Length..]) : []);
    }
    internal static RemoteAccess ReadRemote(JsonElement root)
    {
        string mode = Knowledge.Text(root, "mode"), state = Knowledge.Text(root, "state"), link = Knowledge.Text(root, "actionUrl"), message = Knowledge.OneLine(Knowledge.Text(root, "message"), 600);
        if (!Modes.Any(m => m.Value == mode) || state.Length is 0 or > 40) throw new JsonException();
        var other = mode == "tailscale" && state == "error" ? Knowledge.Field(root, "conflict") : default;
        List<RemoteChoice> choices = [];
        List<string> notes = [];
        if (other.ValueKind == JsonValueKind.Object)
        {
            string Said(string key) => Knowledge.Text(other, key).Trim();
            bool leftover = Knowledge.Field(other, "listening").ValueKind == JsonValueKind.False;
            if (Said("summary") is { Length: > 0 } summary) message = Knowledge.OneLine(summary, 600);
            if (Knowledge.Yes(other, "canReplace") && Said("target") is { Length: > 0 } target)
                choices.Add(new("Use this address for Oracle", (leftover ? "Removes the leftover." : "Stops sharing what is there now through Tailscale.") +
                    $" Oracle will be at {(Said("address") is { Length: > 0 } address ? address : "this address")}.", "Replace", target));
            if (Said("keepBothUrl") is { Length: > 0 } both)
                choices.Insert(Knowledge.Yes(other, "listening") ? 0 : choices.Count, new("Give Oracle its own address", $"Leaves the other one as it is. Oracle will be at {both}.", "Keep both", ""));
            else notes.Add("Keeping both isn’t possible: the other Tailscale addresses of this PC are in use too.");
            if (Said("command") is { Length: > 0 } command) notes.Add($"Or remove it yourself: in a terminal, run {command}, then choose Tailscale again.");
        }
        return new(mode, state, Web(Knowledge.Text(root, "url")), message, OracleService.External(link) ? link : "", [.. choices], [.. notes]);
    }
}

internal sealed partial class OracleChats
{
    const string LateDevices = "Oracle took too long. Open this window again to see how things are now.";
    // Windows itself may ask first, for up to a minute, and Tailscale can take half a minute.
    async Task<T> ChangeDevices<T>(HttpMethod method, string path, object body, Func<JsonElement, T> read, CancellationToken token, int seconds = 15)
    {
        await ConfirmService(token);
        return await Request(method, path, body, read, token, seconds: seconds, explained: true, late: LateDevices);
    }
    Task<T> LookUp<T>(string path, Func<JsonElement, T> read, CancellationToken token) =>
        Request(HttpMethod.Get, path, null, read, token, explained: true, late: LateDevices);
    static string DevicePath(string id) => Knowledge.ShortId(id) ? "api/devices?id=" + id : throw new Notice("Invalid device.");

    internal Task<RunningProgram[]> Programs(CancellationToken token) => LookUp("api/programs", Devices.ReadPrograms, token);
    internal Task StopProgram(string id, CancellationToken token) =>
        ChangeDevices(HttpMethod.Post, Devices.ProgramId(id) ? $"api/programs/{id}/stop" : throw new Notice("Invalid program."), new { }, Devices.ReadPrograms, token, 30);

    internal Task<PairedDevice[]> PairedDevices(CancellationToken token) => LookUp("api/devices", Devices.ReadDevices, token);
    internal Task RenameDevice(string id, string name, CancellationToken token) => ChangeDevices(HttpMethod.Patch, DevicePath(id), new { name = name.Trim() }, Any, token);
    internal Task RemoveDevice(string id, CancellationToken token) => ChangeDevices(HttpMethod.Delete, DevicePath(id), new { }, Done, token);

    internal Task<RemoteAccess> Remote(CancellationToken token) => LookUp("api/remote", Devices.ReadRemote, token);
    internal Task<RemoteAccess> SetRemote(string mode, CancellationToken token) => ChangeDevices(HttpMethod.Post, "api/remote", new { mode }, Devices.ReadRemote, token, 120);
    internal Task<RemoteAccess> ResolveRemote(RemoteChoice choice, CancellationToken token) => ChangeDevices(HttpMethod.Post, "api/remote",
        choice.Target.Length > 0 ? new { mode = "tailscale", resolve = "replace", target = choice.Target } : (object)new { mode = "tailscale", resolve = "keep-both" }, Devices.ReadRemote, token, 120);
    // A code that lets one more phone in, for ten minutes.
    internal Task<PhoneCode> NewPhoneCode(CancellationToken token) => ChangeDevices(HttpMethod.Post, "api/devices/pair-code", new { }, Devices.ReadCode, token, 90);
}
