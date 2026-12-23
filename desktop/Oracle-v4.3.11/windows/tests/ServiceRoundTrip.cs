using System.Text.Json;
using OracleWindows;

static partial class Tests
{
    // No live transport. The companion test supplies two independent reads of
    // its own temporary chat. Only a fixed arithmetic example is eligible.
    static async Task ServiceRoundTrip(string mode)
    {
        if (mode is not ("allow" or "deny") || !Console.IsInputRedirected)
            throw new InvalidOperationException("Use the isolated service test.");
        var first = await Console.In.ReadLineAsync() ?? throw new InvalidDataException();
        var second = await Console.In.ReadLineAsync() ?? throw new InvalidDataException();
        using var source = JsonDocument.Parse(first);
        string chat = source.RootElement.GetProperty("id").GetString()!;
        string route = "/api/chats/" + chat;
        string? sent = null;
        int reads = 0;
        using var api = new OracleChats(new OracleService(19483), new Fake(async (request, token) =>
        {
            string path = request.RequestUri!.PathAndQuery;
            if (request.Method == HttpMethod.Get)
            {
                if (path == "/api/ping") return Reply("""{"app":"oracle","version":"3.6.0"}""");
                if (path == "/api/auth") return Reply("""{"authenticated":true,"local":true,"pairingRequired":false}""");
                if (path == route) return Reply(++reads == 1 ? first : second);
            }
            if (request.Method != HttpMethod.Post || path != route + "/steps/s1/answer" || sent != null)
                throw new InvalidOperationException("Unexpected test route.");
            sent = await request.Content!.ReadAsStringAsync(token);
            return Reply("""{"ok":true}""");
        }));
        using var deadline = new CancellationTokenSource(TimeSpan.FromSeconds(10));
        var view = await api.Chat(chat, deadline.Token);
        if (view.Approval is not { Kind: "code", StepId: "s1", CanAllow: true, CanAllowReply: false,
                Tool: "run_python", Preview: "print(17 * 23)" } request)
            throw new InvalidOperationException("The service example did not produce a reviewable request.");
        await api.Answer(request, mode == "allow", deadline.Token);
        using var body = JsonDocument.Parse(sent ?? throw new InvalidOperationException("Missing decision."));
        var decision = body.RootElement;
        Verify(reads == 2 && decision.EnumerateObject().Count() == 2 &&
            decision.GetProperty("askId").GetString() == request.AskId &&
            decision.GetProperty("answer").GetString() == mode, "unmodified service identity and choice");
        Console.WriteLine(decision.GetProperty("answer").GetString());
    }
}
