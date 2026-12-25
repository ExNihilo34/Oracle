using System.Net;
using System.Text.Json;
using OracleWindows;

static partial class Tests
{
    static async Task MachineLinksTests()
    {
        const string macId = "0123456789abcdef0123456789abcdef", bookId = "bbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbb";
        var service = new OracleService(18446);
        string access = """{"authenticated":true,"local":true,"pairingRequired":false}""";
        string paired = $$"""{"id":"{{macId}}","name":"Delphi"}""", extra = "";
        HttpStatusCode refusal = HttpStatusCode.OK;
        string reason = "";
        List<string> writes = [];
        List<string> bodies = [];
        string View(string more = "") => $$"""
            {"this":{"name":"My PC","lending":true,"lendingError":""},"machines":[{{paired}}{{extra}}],
             "users":[{"name":"Delphi"}],"found":[
              {"id":"{{bookId}}","name":"Travel MacBook Air","os":"macos","address":"192.168.1.21","pairing":true},
              {"id":"x","name":"Odd","os":"linux","address":"bad address/../x","pairing":false}]{{more}}}
            """;
        using var links = new MachineLinks(service, new Fake(async (request, token) =>
        {
            var path = request.RequestUri!.AbsolutePath;
            Verify(service.Local(request.RequestUri.AbsoluteUri) && request.RequestUri.Query == "" &&
                request.Headers.GetValues("Origin").Single() == "http://127.0.0.1:18446" &&
                request.Headers.Authorization == null && !request.Headers.Contains("Cookie"), "pairing asks only this PC's service");
            if (request.Method == HttpMethod.Get) return Reply(path switch
            {
                "/api/ping" => """{"app":"oracle","version":"3.6.0"}""",
                "/api/auth" => access,
                "/api/machines" => View(),
                _ => throw new Exception("Unexpected read " + path)
            });
            writes.Add(request.Method + " " + path);
            bodies.Add(request.Content == null ? "" : await request.Content.ReadAsStringAsync(token));
            if (refusal != HttpStatusCode.OK)
                return new HttpResponseMessage(refusal) { Content = new StringContent(reason, System.Text.Encoding.UTF8, "application/json") };
            if (path == "/api/machines" && request.Method == HttpMethod.Post)
                extra = $$""",{"id":"{{bookId}}","name":"Travel MacBook Air"}""";
            return Reply(path == "/api/machines/pairing" ? View(""","pairing":{"open":true,"code":"123 456","secondsLeft":598}""") : View());
        }));
        var found = await links.Search(default);
        Verify(found.Length == 1 && found[0] == new FoundMachine("Travel MacBook Air", "macos", "192.168.1.21", true),
            "machines found on the network, without unusable addresses");
        Verify(await links.Add(" 192.168.1.21 ", "123 456", default) == bookId, "the added machine is known at once");
        using (var sent = JsonDocument.Parse(bodies[^1]))
            Verify(writes[^1] == "POST /api/machines" && sent.RootElement.GetProperty("address").GetString() == "192.168.1.21" &&
                sent.RootElement.GetProperty("code").GetString() == "123456" && sent.RootElement.EnumerateObject().Count() == 2, "pairing request");
        int before = writes.Count;
        foreach (var (address, code) in new[] { ("", "123456"), ("192.168.1.21", "12345"), ("192.168.1.21", "12345a"),
            ("192.168.1.21", "１２３４５６"), ("http://x/y", "123456"), ("a b", "123456"), (new string('a', 256), "123456") })
            await Reject<Notice>(() => links.Add(address, code, default), "unusable pairing details");
        await links.Use(bookId, false, default);
        Verify(writes[^1] == "PATCH /api/machines/" + bookId && bodies[^1] == """{"enabled":false}""", "stop using a machine");
        await links.Remove(bookId, default);
        Verify(writes[^1] == "DELETE /api/machines/" + bookId && writes.Count == before + 2, "remove a machine");
        foreach (var bad in new[] { "", "../settings", bookId[..12], bookId.ToUpperInvariant() })
            await Reject<Notice>(() => links.Remove(bad, default), "only a real machine key goes into an address");
        Verify(writes.Count == before + 2, "refused input never reaches the service");

        var state = await links.Sharing(default);
        Verify(state is { Name: "My PC", Lending: true, Code: "", SecondsLeft: 0 } && state.Users.Single() == "Delphi", "who uses this PC");
        state = await links.ShowCode(default);
        Verify(state is { Code: "123456", SecondsLeft: 598 } && !state.ToString()!.Contains("123456") &&
            !JsonSerializer.Serialize(state).Contains("123456"), "a pairing code is only shown");
        Verify(writes[^2] == "PUT /api/settings" && bodies[^2] == """{"lendMachine":true}""" && writes[^1] == "POST /api/machines/pairing", "show a code");
        await links.HideCode(default);
        Verify(writes[^1] == "DELETE /api/machines/pairing", "hide the code");

        async Task Says(string expected, string check)
        {
            try { await links.Add("192.168.1.21", "123456", default); }
            catch (Notice notice) { Verify(notice.Message.Contains(expected), check); return; }
            throw new Exception("Expected refusal " + check);
        }
        refusal = HttpStatusCode.Forbidden;
        reason = """{"error":"That code isn't right. Check the code shown on Travel MacBook Air and try again."}""";
        await Says("That code isn't right", "the service's own reason is shown");
        refusal = HttpStatusCode.BadGateway;
        reason = "<html>";
        await Says("could not complete", "an unreadable error stays plain");
        refusal = HttpStatusCode.OK;
        access = """{"authenticated":true,"local":false,"pairingRequired":false}""";
        before = writes.Count;
        await Says("needs local access", "no change without local access");
        Verify(writes.Count == before, "nothing sent without local access");
    }
}
