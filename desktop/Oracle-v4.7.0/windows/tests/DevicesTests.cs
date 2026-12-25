using System.Net;
using System.Text;
using System.Text.Json;
using OracleWindows;

static partial class Tests
{
    // Phones, remote access and the programs a model left running. test_together.py does the same with a real service.
    static async Task DevicesTests()
    {
        static T Read<T>(string json, Func<JsonElement, T> read) { using var doc = JsonDocument.Parse(json); return read(doc.RootElement); }
        var programs = Read("""
            {"programs":[{"id":"p3","command":"python -m http.server 8000\nmore","folder":"C:\\Example","chatId":"x","running":true,"started":1798200000.5,"ended":null,"code":null,"stopped":false},
             {"id":"p2","command":"done","running":false,"started":1798200000},{"id":"../x","command":"bad","running":true,"started":1798200000},
             {"id":"p1","command":"serve --password=hunter2hunter2","folder":"","running":true,"started":1798200000}]}
            """, Devices.ReadPrograms);
        Verify(programs is [{ Id: "p3", Command: "python -m http.server 8000", Folder: @"C:\Example" }, { Id: "p1", Folder: "" }] && programs[0].Since.ToUnixTimeSeconds() == 1798200000, "the programs that run, by their first line");
        Verify(!programs[1].Command.Contains("hunter2"), "a password in a command isn't shown: " + programs[1].Command);

        var devices = Read("""
            [{"id":"0a1b2c3d4e5f6071","name":"Alex's iPhone","kind":"app","createdAt":"2026-12-01T08:00:00Z","lastSeen":"2026-12-24T17:00:00Z","current":false},
             {"id":"0a1b2c3d4e5f6072","name":" ","kind":"browser","createdAt":"2026-12-01T08:00:00Z","lastSeen":""},{"id":"?","name":"x"},7,{"id":"0a1b2c3d4e5f6073","name":"Editor","kind":"api"}]
            """, Devices.ReadDevices);
        var noon = new DateTimeOffset(new DateTime(2026, 12, 24, 12, 0, 0, DateTimeKind.Local));
        Verify(devices is [{ Name: "Alex's iPhone", Kind: "app" }, { Name: "Unnamed device", Used: not null }, { Kind: "api", Used: null }], "the paired devices");
        Verify(Devices.Used(devices[0] with { Used = noon.AddHours(-2) }, noon) == "Oracle app   ·   last used today, 10:00 AM" && Devices.Used(devices[2], noon) == "API key", "what it is, and when it was used");

        string picture = Convert.ToBase64String([1, 2, 3]);
        var code = Read($$"""{"code":"ABCD-EF23","expiresAt":"2026-12-24T17:00:00Z","url":"https://pc.example.ts.net/#pair=ABCD-EF23","qr":"data:image/png;base64,{{picture}}","serverUrl":"https://pc.example.ts.net"}""", Devices.ReadCode);
        Verify(code is { Code: "ABCD-EF23", Server: "https://pc.example.ts.net", Picture: [1, 2, 3] }, "a code with its picture");
        Verify(Devices.Left(code, code.Until.AddSeconds(-125)) == "Expires in 2:05" && Devices.Left(code, code.Until) == "This code has expired.", "how long it lasts");
        Verify(Read("""{"code":"ABCD-EF23","expiresAt":"2026-12-24T17:00:00Z","qr":"data:image/svg+xml;base64,AAAA","serverUrl":"javascript:x"}""", Devices.ReadCode) is { Picture: [], Server: "" }, "only a picture, only an address");

        Verify(Read("""{"mode":"off","state":"off"}""", Devices.ReadRemote) is { On: false, Address: "", Choices: [] }, "off");
        var on = Read("""{"mode":"tailscale","state":"on","url":"https://pc.example.ts.net","message":""}""", Devices.ReadRemote);
        Verify(on is { On: true, Address: "https://pc.example.ts.net" } && Devices.State(on) == "On", "on");
        var install = Read("""{"mode":"tailscale","state":"needs-install","message":"Install Tailscale.","actionUrl":"https://tailscale.com/download"}""", Devices.ReadRemote);
        Verify(install.Link == "https://tailscale.com/download" && Devices.State(install) == "Tailscale isn’t installed" && Devices.LinkText(install.State) == "Download Tailscale", "the next step");
        Verify(Read("""{"mode":"tailscale","state":"needs-login","actionUrl":"file:///c:/x"}""", Devices.ReadRemote).Link == "", "opens only web pages");
        string Taken(string more) => $$$"""{"mode":"tailscale","state":"error","message":"m","conflict":{"target":"http://127.0.0.1:8765","summary":"Another program uses it.","address":"https://pc.example.ts.net","canReplace":true,"command":"tailscale serve reset"{{{more}}}}}""";
        var taken = Read(Taken(""","listening":true,"keepBothUrl":"https://pc.example.ts.net:8443" """), Devices.ReadRemote);
        Verify(taken is { Message: "Another program uses it.", Choices: [{ Button: "Keep both", Target: "" }, { Button: "Replace", Target: "http://127.0.0.1:8765" }], Notes: [_] } && Devices.State(taken).StartsWith("Something else", StringComparison.Ordinal), "keeping a program that runs comes first");
        var stale = Read(Taken(""","listening":false,"keepBothUrl":"" """), Devices.ReadRemote);
        Verify(stale is { Choices: [{ Button: "Replace" }], Notes: [_, _] } && stale.Choices[0].Help.StartsWith("Removes the leftover.", StringComparison.Ordinal), "a leftover can only be replaced");
        foreach (var bad in new[] { "{}", "7", """{"programs":5,"mode":"on","code":"abc"}""", """{"mode":"off","code":"ABCD-EF23"}""", """{"programs":[{"id":"p1","command":"x","running":true}],"mode":"lan","state":""}""" })
            foreach (var read in new Action[] { () => Read(bad, Devices.ReadPrograms), () => Read(bad, Devices.ReadDevices), () => Read(bad, Devices.ReadCode), () => Read(bad, Devices.ReadRemote) })
                try { read(); Verify(false, "unreadable " + bad); } catch (JsonException) { Verify(true, "unreadable"); }

        var sent = new List<string>();
        string? refusal = null;
        using var api = new OracleChats(new OracleService(19487), new Fake(async (request, token) =>
        {
            string route = request.RequestUri!.PathAndQuery;
            if (request.Method == HttpMethod.Get)
                return Reply(route switch { "/api/ping" => """{"app":"oracle","version":"3.9.0"}""", "/api/auth" => """{"authenticated":true,"local":true,"pairingRequired":false}""", _ => throw new Exception("Unexpected read " + route) });
            sent.Add($"{request.Method} {route} {await request.Content!.ReadAsStringAsync(token)}");
            if (refusal != null) return new(HttpStatusCode.Forbidden) { Content = new StringContent(JsonSerializer.Serialize(new { error = refusal }), Encoding.UTF8, "application/json") };
            return Reply(route.StartsWith("/api/programs", StringComparison.Ordinal) ? """{"programs":[]}""" : route == "/api/remote" ? """{"mode":"tailscale","state":"on"}"""
                : route.EndsWith("pair-code", StringComparison.Ordinal) ? """{"code":"ABCD-EF23","expiresAt":"2026-12-24T17:00:00Z"}""" : """{"ok":true,"id":"0a"}""");
        }));
        await api.StopProgram("p3", default);
        await api.RenameDevice("0a1b2c3d4e5f6071", " Kitchen iPad ", default);
        await api.RemoveDevice("0a1b2c3d4e5f6071", default);
        await api.SetRemote("tailscale", default);
        await api.ResolveRemote(taken.Choices[0], default);
        await api.ResolveRemote(taken.Choices[1], default);
        Verify((await api.NewPhoneCode(default)).Code == "ABCD-EF23", "a code");
        Verify(string.Join("|", sent) == """POST /api/programs/p3/stop {}|PATCH /api/devices?id=0a1b2c3d4e5f6071 {"name":"Kitchen iPad"}|DELETE /api/devices?id=0a1b2c3d4e5f6071 {}|POST /api/remote {"mode":"tailscale"}|POST /api/remote {"mode":"tailscale","resolve":"keep-both"}|POST /api/remote {"mode":"tailscale","resolve":"replace","target":"http://127.0.0.1:8765"}|POST /api/devices/pair-code {}""",
            "each change: " + string.Join("|", sent));
        foreach (string id in new[] { "", "p", "p1/../p2", "x1", "p1x" }) await Reject<Notice>(() => api.StopProgram(id, default), "only a program");
        foreach (string id in new[] { "", "a&b=c", "../x" }) await Reject<Notice>(() => api.RemoveDevice(id, default), "only a device");
        Verify(sent.Count == 7, "refused before anything is sent");
        refusal = "Not confirmed on the PC.";
        try { await api.NewPhoneCode(default); Verify(false, "refused"); }
        catch (Notice reason) { Verify(reason.Message == refusal, "Oracle's own reason: " + reason.Message); }
        Console.WriteLine("Phones, remote access and running programs passed.");
    }
}
