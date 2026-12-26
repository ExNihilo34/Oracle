using System.Collections.Concurrent;
using System.IO;
using System.Net.Http;
using System.Net.Http.Json;
using System.Text.Json;

namespace OracleWindows;

// Service records stay in memory. Never resubmit an old transcript, reasoning,
// screen steps, project instructions or attachments as part of a new message.
internal sealed record OracleChatSummary(string Id, string Title, string ProjectId, DateTimeOffset Updated,
    bool Starred, string Kind, bool Generating = false, bool Asking = false);
internal sealed record OracleProject(string Id, string Name, string Description, int Files, int Chats,
    DateTimeOffset Updated, bool Starred)
{
    public override string ToString() => Name; // (what a screen reader calls its row in a list)
}
internal sealed record OracleChat(string Id, string Title, string ProjectId, Turn[] Turns, bool Web,
    bool Screen, bool Pending, string Status)
{
    public ToolApproval? Approval { get; init; }
    public bool NeedsApproval { get; init; }
    public string ToolStatus { get; init; } = "";
    public string PendingMessageId { get; init; } = "";
    public string PendingSince { get; init; } = "";
    public WaitingMessage[] Waiting { get; init; } = [];
    public int Folders { get; init; }
    public string Effort { get; init; } = "auto";
    public string Council { get; init; } = "off";
    // The reply to the message this app sent. Another reply may already have begun after it.
    public Turn? Answer { get; init; }
    internal Turn? Reply => Answer ?? (Turns.LastOrDefault() is { Role: "assistant" } last ? last : null);
}

internal sealed partial class OracleChats : IDisposable
{
    const int MaxChatBytes = 32 << 20, MaxPhotos = 8;
    const string Changed = "The service chat changed. Reopen it to check the latest reply.";
    const string Access = "The Oracle service requires local access. Check its pairing settings on this PC.";
    const string ReleaseFailed = "Oracle couldn’t verify that this chat’s tool switched off. Check the chat’s permissions before sending again.";
    readonly HttpClient client;
    readonly CancellationTokenSource lifetime = new();
    readonly CancellationToken closing;
    sealed record Receipt(string User, string Reply);
    sealed class Flight(CancellationTokenSource operation)
    {
        internal readonly CancellationTokenSource Operation = operation;
        internal readonly TaskCompletionSource<Receipt?> Accepted = new(TaskCreationOptions.RunContinuationsAsynchronously);
        internal volatile bool Stopping;
        internal bool Submitted;
    }
    readonly ConcurrentDictionary<string, Flight> sending = new(StringComparer.Ordinal);
    int disposed;

    internal OracleChats(OracleService service, HttpMessageHandler? test = null)
    {
        closing = lifetime.Token;
        client = new HttpClient(test ?? new SocketsHttpHandler
        {
            UseCookies = false, AllowAutoRedirect = false, UseProxy = false,
            PooledConnectionIdleTimeout = TimeSpan.FromSeconds(20),
            PooledConnectionLifetime = TimeSpan.FromMinutes(2)
        }) { BaseAddress = service.Root, Timeout = Timeout.InfiniteTimeSpan };
        client.DefaultRequestHeaders.Add("Origin", service.Root.GetLeftPart(UriPartial.Authority));
        client.DefaultRequestHeaders.Accept.ParseAdd("application/json");
    }

    public void Dispose()
    {
        if (Interlocked.Exchange(ref disposed, 1) != 0) return;
        lifetime.Cancel();
        client.Dispose();
        lifetime.Dispose();
    }

    static Notice Rejected(int code) => new(code switch
    {
        401 or 403 => Access,
        404 => "This chat or project is unavailable. Refresh the list.",
        409 => "Oracle couldn’t apply this change. Check for a reply in progress or unavailable tools, then refresh.",
        413 => "The message or photo is too large for the service.",
        423 => "Oracle is controlling the screen. Wait for it to finish or press Esc to stop it.",
        429 => "The service is busy. Wait a moment and refresh.",
        >= 300 and < 400 => "The service requested a redirect. Check the local Oracle port.",
        _ => $"The Oracle service returned HTTP {code}. Check the chat before trying again."
    }, transient: code is 502 or 503 or 504);

    async Task<T> Request<T>(HttpMethod method, string path, object? body, Func<JsonElement, T> read,
        CancellationToken token, int maxBytes = 4 << 20, int seconds = 15, bool explained = false, string? late = null)
    {
        using var deadline = CancellationTokenSource.CreateLinkedTokenSource(token, closing);
        deadline.CancelAfter(TimeSpan.FromSeconds(seconds));
        var ct = deadline.Token;
        ct.ThrowIfCancellationRequested();
        using var request = new HttpRequestMessage(method, path);
        if (body != null) request.Content = JsonContent.Create(body);
        // The service wants to know how large a file is before it reads any of it.
        if (seconds > 15) await request.Content!.LoadIntoBufferAsync(ct).ConfigureAwait(false);
        try
        {
            using var response = await client.SendAsync(request, HttpCompletionOption.ResponseHeadersRead, ct).ConfigureAwait(false);
            if (!response.IsSuccessStatusCode) throw explained ? await Explained(response, ct).ConfigureAwait(false) : Rejected((int)response.StatusCode);
            if (response.Content.Headers.ContentLength > maxBytes) throw new Notice("This service response is too large.");
            if (response.Content.Headers.ContentType?.MediaType != "application/json") throw new JsonException();
            await response.Content.LoadIntoBufferAsync(maxBytes, ct).ConfigureAwait(false);
            var bytes = await response.Content.ReadAsByteArrayAsync(ct).ConfigureAwait(false);
            ct.ThrowIfCancellationRequested();
            using var json = JsonDocument.Parse(bytes, new JsonDocumentOptions { MaxDepth = 48, AllowDuplicateProperties = false });
            var result = read(json.RootElement);
            ct.ThrowIfCancellationRequested();
            return result;
        }
        catch (OperationCanceledException) when (!token.IsCancellationRequested && !closing.IsCancellationRequested)
        { throw new Notice(late ?? (explained ? "Oracle took too long. Open the project again to see what was done." : "Oracle took too long. Check the chat before sending again."), transient: true); }
        catch (Exception error) when (error is HttpRequestException or IOException)
        { throw new Notice(late?.Replace("took too long", "disconnected") ?? (explained ? "Oracle disconnected. Open the project again to see what was done." : "Oracle disconnected. Check the chat before sending again."), transient: true); }
        catch (Exception error) when (error is JsonException or InvalidOperationException or FormatException or KeyNotFoundException)
        { throw new Notice("Oracle returned an unreadable response. Refresh to check the current state."); }
    }

    // The service's own sentence about why it refused ("This file is already in the project.").
    static async Task<Notice> Explained(HttpResponseMessage response, CancellationToken token)
    {
        int code = (int)response.StatusCode;
        try
        {
            if (response.Content.Headers.ContentType?.MediaType != "application/json") return Rejected(code);
            await response.Content.LoadIntoBufferAsync(16384, token).ConfigureAwait(false);
            using var json = JsonDocument.Parse(await response.Content.ReadAsByteArrayAsync(token).ConfigureAwait(false));
            string reason = json.RootElement.ValueKind == JsonValueKind.Object ? Text(json.RootElement, "error").Trim() : "";
            return reason.Length > 0 && Privacy.Label(reason, 400) ? new Notice(reason, transient: code is 502 or 503 or 504) : Rejected(code);
        }
        catch (Exception error) when (error is JsonException or HttpRequestException or InvalidOperationException) { return Rejected(code); }
    }

    // Only local trust. Do not accept a pairing token or acquire a browser session.
    async Task ConfirmService(CancellationToken token)
    {
        var identity = await Request(HttpMethod.Get, "api/ping", null, OracleService.Compatible, token, 4096);
        if (!identity) throw new Notice("The local port did not identify the Oracle service.");
        bool allowed = await Request(HttpMethod.Get, "api/auth", null, OracleService.Authorized, token, 8192);
        if (!allowed) throw new Notice(Access);
    }

    static string Id(string value)
    {
        if (value is not { Length: >= 8 and <= 32 } || !value.All(char.IsAsciiHexDigitLower))
            throw new Notice("Invalid Oracle chat or project identifier.");
        return value;
    }
    static bool SafeMessageId(string value) => value is { Length: >= 1 and <= 64 } &&
        value.All(c => char.IsAsciiLetterOrDigit(c) || c is '_' or '-') && !Privacy.Secret(value);
    static string MessageId(string value) => SafeMessageId(value) ? value : throw new JsonException();

    // A pending reply can still be displayed when its identity is ambiguous.
    // Never use an older assistant or a queued successor as the Stop target.
    static string PendingReply(JsonElement root, string? expected)
    {
        var rows = root.GetProperty("messages");
        int n = rows.GetArrayLength();
        if (n == 0 || (root.TryGetProperty("generating", out var active) && active.ValueKind != JsonValueKind.True))
            return "";
        var latest = rows[n - 1];
        string id = Field(latest, "id");
        if (Field(latest, "role") != "assistant" || !Flag(latest, "pending") || Text(latest, "error") != "" ||
            !SafeMessageId(id) || (expected != null && expected != id)) return "";
        return Rows(rows, 20000).Count(row => Flag(row, "pending") || Field(row, "id") == id) == 1 ? id : "";
    }
    static string Text(JsonElement item, string key) =>
        item.TryGetProperty(key, out var value) ? value.GetString() ?? "" : "";
    static bool Flag(JsonElement item, string key) => item.TryGetProperty(key, out var v) && v.GetBoolean();
    static DateTimeOffset Stamp(JsonElement item) =>
        item.TryGetProperty("updatedAt", out var v) && v.TryGetDateTimeOffset(out var stamp) ? stamp : default;
    static string Label(JsonElement item, string key, int max, string fallback = "")
    {
        string value = Text(item, key);
        return !string.IsNullOrWhiteSpace(value) && value.Length <= max && !Privacy.Secret(value)
            ? Privacy.Short(value, max) : fallback;
    }
    static string ProjectId(JsonElement item) => Text(item, "projectId") is { Length: > 0 } id ? Id(id) : "";
    static int Count(JsonElement item, string key)
    {
        if (!item.TryGetProperty(key, out var v)) return 0;
        if (v.ValueKind == JsonValueKind.Array) return v.GetArrayLength();
        return v.TryGetInt32(out var n) && n >= 0 ? n : throw new JsonException();
    }
    static JsonElement.ArrayEnumerator Rows(JsonElement array, int limit)
    {
        if (array.GetArrayLength() > limit) throw new Notice("The service returned too many items.");
        return array.EnumerateArray();
    }
    static OracleProject Project(JsonElement item) => new(Id(Text(item, "id")), Label(item, "name", 200, "Project"),
        Label(item, "description", 2000), Count(item, "files"), Count(item, "chats"), Stamp(item), Flag(item, "starred"));

    public Task<OracleChatSummary[]> Chats(CancellationToken token) =>
        Request(HttpMethod.Get, "api/chats", null, root => Rows(root, 20000).Select(item => new OracleChatSummary(
            Id(Text(item, "id")), Label(item, "title", 500, "New chat"), ProjectId(item), Stamp(item),
            Flag(item, "starred"), Label(item, "kind", 32), Flag(item, "generating"), Flag(item, "asking"))).ToArray(), token, 16 << 20);

    public Task<OracleProject[]> Projects(CancellationToken token) =>
        Request(HttpMethod.Get, "api/projects", null, root => Rows(root, 200).Select(Project).ToArray(), token);

    public async Task<HashSet<string>> Search(string query, CancellationToken token)
    {
        token.ThrowIfCancellationRequested();
        if (string.IsNullOrWhiteSpace(query)) return new(StringComparer.Ordinal);
        if (!Privacy.Label(query, 200)) throw new Notice("Use up to 200 characters without credentials.");
        await ConfirmService(token);
        return await Request(HttpMethod.Get, "api/chats/search?q=" + Uri.EscapeDataString(query), null,
            root => Rows(root, 40).Select(hit => Id(Text(hit, "chatId"))).ToHashSet(StringComparer.Ordinal), token);
    }

    public async Task<OracleProject> CreateProject(string name, CancellationToken token)
    {
        if (!Privacy.Label(name, 200) || string.IsNullOrWhiteSpace(name))
            throw new Notice("Choose a project name of up to 200 characters without credentials.");
        await ConfirmService(token);
        return await Request(HttpMethod.Post, "api/projects", new { name = name.Trim() }, Project, token);
    }

    public Task<OracleChat> CreateChat(string projectId, CancellationToken token) => CreateChat(projectId, [], token);
    internal async Task<OracleChat> CreateChat(string projectId, string[] folders, CancellationToken token)
    {
        if (projectId != "") Id(projectId);
        if (!folders.All(FolderId)) throw new Notice("Invalid folder identifier.");
        await ConfirmService(token);
        var tools = new { web = false, screen = false };
        object body = folders.Length == 0 ? new { projectId, tools } : new { projectId, tools, folders };
        var chat = await Request(HttpMethod.Post, "api/chats", body, root => ReadChat(root), token);
        if (chat.ProjectId != projectId || chat.Web || chat.Screen || chat.Pending || chat.Turns.Length != 0 ||
            chat.Folders != folders.Distinct().Count())
            throw new Notice("The service created an unexpected chat. Refresh the list before sending.");
        return chat;
    }

    public async Task UpdateChat(string id, string? title, bool? starred, CancellationToken token)
    {
        string path = "api/chats/" + Id(id);
        var body = new Dictionary<string, object>();
        if (title != null)
        {
            if (!Privacy.Label(title, 500) || string.IsNullOrWhiteSpace(title))
                throw new Notice("Choose a chat title of up to 500 characters without credentials.");
            body["title"] = title.Trim();
        }
        if (starred.HasValue) body["starred"] = starred.Value;
        if (body.Count == 0) return;
        await ConfirmService(token);
        bool updated = await Request(HttpMethod.Patch, path, body, root =>
            Text(root, "id") == id && (title == null || Text(root, "title") == title.Trim())
            && (!starred.HasValue || Flag(root, "starred") == starred.Value), token, MaxChatBytes);
        if (!updated) throw new Notice(Changed);
    }

    static Snapshot Movable(JsonElement root, string id)
    {
        var state = Ready(root, id);
        // Changing project strips a project chat's kind and thread metadata
        // on the server. Never convert these into ordinary conversations.
        if (state.Kind is not ("" or "chat") || root.TryGetProperty("thread", out _))
            throw new Notice("Project threads and dedicated project chats must stay in their original project.");
        if (state.Web || state.Screen)
            throw new Notice("Clear this chat’s tool permissions before moving it.");
        // General is represented by an absent projectId or the empty string.
        if (root.TryGetProperty("projectId", out var project) && project.ValueKind != JsonValueKind.String)
            throw new JsonException();
        return state;
    }

    public async Task<OracleChat> MoveChat(string id, string expectedProject, string destination, CancellationToken token)
    {
        string path = "api/chats/" + Id(id);
        if (expectedProject != "") Id(expectedProject);
        if (destination != "") Id(destination);
        if (destination == expectedProject) throw new Notice("This chat is already there.");

        // Keep a local send or another move from racing this edit. Stop may
        // cancel this operation locally, but it must never stop a server reply.
        using var run = CancellationTokenSource.CreateLinkedTokenSource(closing, token);
        if (!sending.TryAdd(id, new Flight(run))) throw new Notice("This chat already has a request in progress.");
        try
        {
            var ct = run.Token;
            await ConfirmService(ct);
            if (destination != "" && (await Projects(ct)).Count(p => p.Id == destination) != 1)
                throw new Notice("That project is no longer available. Refresh the project list.");
            await CheckTools(id, false, false, null, ct);

            // The server has no conditional PATCH. Read the origin last and
            // send the membership only, once. Never replay an uncertain move.
            var before = await Request(HttpMethod.Get, path, null, root => Movable(root, id), ct, MaxChatBytes);
            if (before.Project != expectedProject)
                throw new Notice("This chat changed projects elsewhere. Refresh the list before moving it.");
            try
            {
                return await Request(HttpMethod.Patch, path, new { projectId = destination }, root =>
                {
                    if (Movable(root, id) != (before with { Project = destination })) throw new Notice(Changed);
                    return ReadChat(root, id);
                }, ct, MaxChatBytes);
            }
            catch (Notice)
            {
                throw new Notice("Oracle couldn’t confirm the move. Refresh the chat list to check where it is.");
            }
        }
        finally { sending.TryRemove(id, out _); }
    }

    static Citation[]? Sources(JsonElement row)
    {
        if (!row.TryGetProperty("sources", out var list)) return null;
        List<Citation> usable = [];
        foreach (var item in Rows(list, 40))
        {
            if (Text(item, "kind") != "web") continue;
            string url = Text(item, "url");
            if (!OracleService.External(url) || Privacy.Secret(url)) continue;
            var uri = new Uri(url);
            var source = new Citation(Label(item, "title", 150, Privacy.Short(uri.Host, 150)),
                uri.GetLeftPart(UriPartial.Path), "");
            if (Privacy.ValidCitation(source)) usable.Add(source);
            if (usable.Count == 4) break;
        }
        return usable.Count == 0 ? null : usable.ToArray();
    }
    static MessageVersion? VersionOf(JsonElement row)
    {
        int count = row.TryGetProperty("versionCount", out var n) && n.ValueKind == JsonValueKind.Number && n.TryGetInt32(out var c) ? c : 0;
        if (count is < 2 or > 100 || !SafeMessageId(Text(row, "id"))) return null;
        int shown = row.TryGetProperty("version", out var v) && v.ValueKind == JsonValueKind.Number && v.TryGetInt32(out var i) ? i : count - 1;
        return shown >= 0 && shown < count ? new(Text(row, "id"), shown, count) : null;
    }
    static Turn DisplayTurn(JsonElement row, string role)
    {
        string content = Text(row, "content");
        if (content.Length > 1_000_000) content = "[Long message omitted]";
        else if (role == "assistant") content = Flag(row, "pending") ? Privacy.MaskPreview(content) : Privacy.Mask(content);
        else if (Privacy.Secret(content)) content = "[Sensitive message hidden]";
        string? image = null;
        string[] more = [];
        if (role == "user" && row.TryGetProperty("images", out var images) && images.GetArrayLength() != 0)
        {
            var usable = Rows(images, 200).Where(item => item.ValueKind == JsonValueKind.String).Select(item => item.GetString()!)
                .Where(Privacy.Image).Take(MaxPhotos).ToArray();
            image = usable.FirstOrDefault();
            if (usable.Length > 1) more = usable[1..];
            if (images.GetArrayLength() > usable.Length)
                content = (content + "\n[Other photos omitted]").Trim();
        }
        bool failed = Text(row, "error").Length != 0;
        if (failed && content.Length == 0) content = "This reply ended before it had an answer.";
        var council = role == "assistant" ? CouncilWork.Parse(row) : null;
        return new Turn(role, content, Label(row, "modelName", 1024), Flag(row, "pending") || failed,
            role == "assistant" ? Sources(row) : null, image, Truncated: Flag(row, "truncated"))
        {
            MorePhotos = more,
            Version = VersionOf(row),
            InProgress = role == "assistant" && Flag(row, "pending") && !failed,
            Activity = role == "assistant" && !Flag(row, "pending") ? ReplyActivity.Parse(row, council == null) : null,
            Council = council,
            Ended = role == "assistant" ? EndedWhy(Text(row, "error")) : "",
            Notes = role == "assistant" && !Flag(row, "pending") ? NotesOf(row) : [],
            Made = role == "assistant" && !Flag(row, "pending") ? Artifacts.Links(row) : []
        };
    }
    // The service writes its reasons for the person: out of memory, no model, a lost machine.
    static string EndedWhy(string error) => error switch
    {
        "" => "",
        "Stopped" => "You stopped this reply.",
        "Interrupted" => "Oracle was closed or restarted while it wrote this reply. Send your message again to go on.",
        _ when Privacy.Label(error, 600) => error,
        _ => "Oracle couldn’t finish this reply. Check the selected service model."
    };
    static string[] NotesOf(JsonElement row) => row.TryGetProperty("notices", out var list) && list.ValueKind == JsonValueKind.Array
        ? list.EnumerateArray().Take(5).Where(n => n.ValueKind == JsonValueKind.String).Select(n => n.GetString()!.Trim())
            .Where(n => n.Length > 0 && Privacy.Label(n, 600)).Distinct().ToArray() : [];
    static OracleChat ReadChat(JsonElement root, string? expected = null, string? answer = null, string? user = null)
    {
        string id = Id(Text(root, "id"));
        if (expected != null && id != expected) throw new Notice(Changed);
        bool tools = root.TryGetProperty("tools", out var settings);
        var turns = new List<Turn>();
        bool pending = Flag(root, "generating"), matched = false;
        string status = "", priorUser = "";
        Turn? asked = null;
        foreach (var row in Rows(root.GetProperty("messages"), 20000))
        {
            string role = Text(row, "role");
            if (role is not ("assistant" or "user")) continue;
            turns.Add(DisplayTurn(row, role));
            if (role == "user") priorUser = Text(row, "id");
            bool target = answer != null && Text(row, "id") == answer;
            if (target && (role != "assistant" || priorUser != user || matched)) throw new Notice(Changed);
            if (answer != null && !target) continue;
            matched = true;
            bool writing = Flag(row, "pending");
            if (target) { pending = writing; asked = turns[^1]; }
            else pending |= writing;
            status = Text(row, "error") switch
            {
                "Stopped" => "Reply stopped.",
                "" when writing => "Oracle is writing…",
                "" when Flag(row, "truncated") => "The reply reached the model’s context limit.",
                "" => "",
                // The service writes these for the person: out of memory, no model, a lost machine.
                var reason when Privacy.Label(reason, 600) => reason,
                _ => "Oracle couldn’t finish this reply. Check the selected service model."
            };
        }
        if (answer != null && !matched) throw new Notice(Changed);
        var chat = new OracleChat(id, Label(root, "title", 500, "New chat"), ProjectId(root), turns.ToArray(),
            tools && Flag(settings, "web"), tools && Flag(settings, "screen"), pending, status)
        {
            Answer = asked,
            Waiting = WaitingIn(root),
            Effort = ThinkingLevels.Read(root),
            Council = CouncilStyles.Read(root),
            Folders = root.TryGetProperty("folders", out var folders) && folders.ValueKind == JsonValueKind.Array
                ? folders.GetArrayLength() : 0
        };
        string reply = pending ? PendingReply(root, answer) : "";
        // Only a time, for "how long so far". Anything else is ignored where it is used.
        string since = reply == "" ? "" : Rows(root.GetProperty("messages"), 20000).Where(row => Text(row, "id") == reply)
            .Select(row => Text(row, "createdAt")).LastOrDefault(at => at.Length <= 40) ?? "";
        return pending ? WithToolStatus(chat with { PendingMessageId = reply, PendingSince = since }, root, answer) : chat;
    }

    public Task<OracleChat> Chat(string id, CancellationToken token) =>
        Request(HttpMethod.Get, "api/chats/" + Id(id), null, root => ReadChat(root, id), token, MaxChatBytes);

    // The service can start a queued PC message with the same chat permissions
    // immediately after a reply. Reject queued work before any tool change.
    // Tool-only patches preserve updatedAt and the messages already in the chat.
    sealed record Snapshot(string Project, string Kind, string Updated, int Count, string Last, bool Web, bool Screen,
        string Folders = "");

    // A message may go to a chat that works in shared folders: every change there still asks, by the
    // service's own rules. Screen control and moving to a project keep to chats without folders.
    static Snapshot Ready(JsonElement root, string id, bool folders = false)
    {
        if (Text(root, "id") != id) throw new Notice(Changed);
        string places = "";
        if (root.TryGetProperty("folders", out var list) && list.GetArrayLength() != 0)
        {
            if (!folders) throw new Notice("Use a chat without shared folders for this.");
            places = string.Join('\n', Rows(list, 100).Select(item => item.GetString()));
        }
        if (root.TryGetProperty("queue", out var queue) && queue.GetArrayLength() != 0)
            throw new Notice("A message is waiting in this chat. Send or remove it first.");
        var messages = root.GetProperty("messages");
        if (Flag(root, "generating") || Rows(messages, 20000).Any(row => Flag(row, "pending")))
            throw new Notice("Wait for the current service reply or stop it first.");
        int count = messages.GetArrayLength();
        bool tools = root.TryGetProperty("tools", out var settings);
        return new(ProjectId(root), Text(root, "kind"), Text(root, "updatedAt"), count,
            count == 0 ? "" : Text(messages[count - 1], "id"), tools && Flag(settings, "web"), tools && Flag(settings, "screen"), places);
    }

    // A remote screen can be armed outside Chat.tools. Never let a plain
    // message start such a run. The server still enforces eligibility and 423.
    async Task CheckTools(string id, bool web, bool screen, string? expectedModel, CancellationToken token)
    {
        await Request(HttpMethod.Get, "api/status", null, root =>
        {
            if (expectedModel != null && (!root.TryGetProperty("model", out var model)
                || expectedModel.Length == 0 || Text(model, "id") != expectedModel))
                throw new Notice("The selected model changed. Refresh and review it before sending.");
            var reach = root.GetProperty("reach");
            if (reach.GetProperty("screens").TryGetProperty(id, out _) || reach.GetProperty("running").TryGetProperty(id, out _))
                throw new Notice("This chat is linked to another screen. Switch that screen off first.");
            var local = root.GetProperty("screen");
            if (local.GetProperty("active").GetBoolean()) throw Rejected(423);
            if (screen && Text(root.GetProperty("sync"), "state") != "off")
                throw new Notice("Use a chat on this PC before requesting screen control.");
            if (screen && (!Flag(local, "enabled") || !Flag(local, "checked") || Text(local, "model") != "pass"))
                throw new Notice("Check this PC and test the selected vision model before using screen control.");
            return true;
        }, token);
        if (web && !await Request(HttpMethod.Get, "api/web/status", null, root => Flag(root, "enabled"), token))
            throw new Notice("Web search is off in the Oracle service.");
    }

    public Task<OracleChat> Send(string id, string text, bool web, bool screen, Action<OracleChat>? progress,
        CancellationToken token) => Send(id, text, web, screen, progress, token, null);

    public Task<OracleChat> Send(string id, string text, bool web, bool screen, Action<OracleChat>? progress,
        CancellationToken token, string? image, string? expectedModel = null) =>
        Send(id, text, web, screen, progress, token, image, expectedModel, null);

    public async Task<OracleChat> Send(string id, string text, bool web, bool screen, Action<OracleChat>? progress,
        CancellationToken token, string? image, string? expectedModel, Func<CancellationToken, Task>? verifyDestination,
        Action<int>? reconnecting = null, Action<string>? preview = null, bool spoken = false)
    {
        string path = "api/chats/" + Id(id);
        if (web && screen) throw new Notice("Use Parallel search to keep web results separate from screen control.");
        if (image != null && (web || screen || !Privacy.Image(image)))
            throw new Notice("Use a local JPEG with web search and screen control off.");
        if (text == null || text.Length > 1_000_000 || Privacy.Secret(text) ||
            string.IsNullOrWhiteSpace(text) && image == null) throw new Notice("Enter a message without credentials.");
        // Request deadlines and stream silence guard the connection. Elapsed
        // time alone must never interrupt a confirmed, still-pending reply.
        using var run = CancellationTokenSource.CreateLinkedTokenSource(closing, token);
        var flight = new Flight(run);
        if (!sending.TryAdd(id, flight)) throw new Notice("This chat already has a request in progress.");
        string? enabledTool = null;
        try
        {
            var ct = run.Token;
            await ConfirmService(ct);
            var (before, prior) = await Request(HttpMethod.Get, path, null,
                root => (Ready(root, id, !screen), ReadChat(root, id)), ct, MaxChatBytes);
            if (screen && before.Kind.Length != 0)
                throw new Notice("Screen control requires a regular chat. Choose a conversation outside project threads.");
            await CheckTools(id, web, screen, expectedModel, ct);
            var wanted = before with { Web = web, Screen = screen };
            enabledTool = screen ? "screen" : web ? "web" : null;
            if (before != wanted)
            {
                var changed = await Request(HttpMethod.Patch, path, new { tools = new { web, screen } },
                    root => Ready(root, id, !screen), ct, MaxChatBytes);
                if (changed != wanted) throw new Notice(Changed);
                await CheckTools(id, web, screen, expectedModel, ct);
            }
            // A different client can edit or queue work between HTTP requests.
            // Re-read even after a successful PATCH. This is not an atomic lock.
            var final = await Request(HttpMethod.Get, path, null, root => Ready(root, id, !screen), ct, MaxChatBytes);
            if (final != wanted) throw new Notice(Changed);
            if (verifyDestination != null) await verifyDestination(ct);
            // Spoken: Oracle answers in sentences that sound natural read aloud.
            object body = spoken ? new { content = text, spoken } : image == null ? new { content = text } : new { content = text, images = new[] { image } };
            // Exactly one submission. Failure to see a later reply never replays it.
            lock (flight)
            {
                ct.ThrowIfCancellationRequested();
                if (flight.Stopping) throw new OperationCanceledException(ct);
                flight.Submitted = true;
            }
            var receipt = await Request(HttpMethod.Post, path + "/send", body, root =>
            {
                var message = root.GetProperty("message");
                if (Text(message, "role") != "user") throw new JsonException();
                var accepted = new Receipt(MessageId(Text(message, "id")), MessageId(Text(root, "assistantId")));
                if (accepted.User == accepted.Reply) throw new JsonException();
                return accepted;
            }, ct, 8 << 20);
            flight.Accepted.TrySetResult(receipt);
            ct.ThrowIfCancellationRequested();
            progress?.Invoke(prior with
            {
                Pending = true, PendingMessageId = receipt.Reply, Web = web, Screen = screen,
                Status = "Message accepted. Waiting for Oracle…",
                Turns = [.. prior.Turns, new Turn("user", text, Image: image)]
            });
            // Match this send's actual assistant ID even if another device
            // starts a queued message immediately after this one finishes.
            var follower = new ReplyFollower(this, preview);
            while (true)
            {
                var update = await ReadReply(id, ct, reconnecting, receipt.Reply, receipt.User);
                ct.ThrowIfCancellationRequested();
                if (!update.Pending)
                {
                    if (enabledTool != null)
                    {
                        var tool = enabledTool;
                        enabledTool = null;
                        // The reply is final even if releasing its permission fails or Stop races cleanup.
                        if (!await Disarm(path, id, tool))
                        {
                            progress?.Invoke(update with
                            {
                                Status = ReleaseFailed, Screen = screen || update.Screen, Web = web || update.Web
                            });
                            throw new Notice(ReleaseFailed);
                        }
                        update = update with { Screen = false, Web = false };
                    }
                    progress?.Invoke(update);
                    return update;
                }
                progress?.Invoke(update);
                await follower.Wait(update, ct);
            }
        }
        catch (Exception error)
        {
            // Keep a single owner of cleanup, including after Stop or a failed
            // submission. A failed cleanup needs attention even on cancellation.
            if (enabledTool != null)
            {
                // A broken reader is not a Stop. An accepted request may still
                // be running on the service after the local network has failed.
                if (flight.Accepted.Task.IsCompletedSuccessfully && !flight.Stopping)
                    throw new Notice("Oracle may still be working. Reopen this chat to check the reply. When it finishes, use Clear chat permissions.");
                if (!await Disarm(path, id, enabledTool)) throw new Notice(ReleaseFailed);
            }
            if (error is OperationCanceledException && !closing.IsCancellationRequested && !token.IsCancellationRequested
                && run.IsCancellationRequested && !flight.Stopping)
                throw new Notice("The service reply may still be running. Refresh the chat to check or stop it.");
            throw;
        }
        finally
        {
            flight.Accepted.TrySetResult(null);
            sending.TryRemove(id, out _);
        }
    }

    public async Task ClearTools(string id, CancellationToken token)
    {
        string path = "api/chats/" + Id(id);
        await ConfirmService(token);
        if (sending.ContainsKey(id)) throw new Notice("Wait for this request to finish or stop it first.");
        var body = new { tools = new { web = false, screen = false } };
        if (!await Request(HttpMethod.Patch, path, body, root => ToolsOff(root, id), token, MaxChatBytes))
            throw new Notice(ReleaseFailed);
    }

    static bool ToolsOff(JsonElement root, string id) =>
        Text(root, "id") == id && root.GetProperty("messages").ValueKind == JsonValueKind.Array &&
        (!root.TryGetProperty("tools", out var tools) || !Flag(tools, "screen") && !Flag(tools, "web"));

    // The server keeps a chat armed after a reply. Release this permission
    // without writing any other switch. A 423 or outage must not trigger a retry.
    async Task<bool> Disarm(string path, string id, string tool)
    {
        if (closing.IsCancellationRequested) return false;
        using var limit = new CancellationTokenSource(TimeSpan.FromSeconds(12)); // The chat may live on another machine.
        try
        {
            var body = new { tools = new Dictionary<string, bool> { [tool] = false } };
            return await Request(HttpMethod.Patch, path, body, root => ToolsOff(root, id), limit.Token, MaxChatBytes);
        }
        catch (Exception error) when (error is Notice or ObjectDisposedException or OperationCanceledException)
        { return false; }
    }

    public async Task Stop(string id, CancellationToken token, string? expectedReply = null)
    {
        string path = "api/chats/" + Id(id);
        token.ThrowIfCancellationRequested();
        if (expectedReply != null && !SafeMessageId(expectedReply)) throw new Notice(Changed);
        Receipt? receipt = null;
        if (sending.TryGetValue(id, out var flight))
        {
            bool cancel;
            lock (flight)
            {
                cancel = !flight.Submitted;
                if (cancel && expectedReply != null) throw new Notice(Changed);
                if (cancel) flight.Stopping = true;
            }
            if (cancel)
            {
                try { flight.Operation.Cancel(); } catch (ObjectDisposedException) { }
                return;
            }
            // A failed submission never authorizes stopping someone else's job.
            receipt = await flight.Accepted.Task.WaitAsync(token);
            if (expectedReply != null && receipt?.Reply != expectedReply) throw new Notice(Changed);
            if (receipt == null) return;
        }
        await ConfirmService(token);
        if (receipt != null || expectedReply != null)
        {
            // The service stops the entire chat. Avoid stopping a newer
            // generation when the original reply has already finished.
            bool ours = await Request(HttpMethod.Get, path, null, root =>
            {
                if (Text(root, "id") != id || PendingReply(root, expectedReply ?? receipt?.Reply) == "") return false;
                if (receipt == null) return true;
                var rows = root.GetProperty("messages");
                int n = rows.GetArrayLength();
                return n >= 2 && Text(rows[n - 2], "role") == "user" && Text(rows[n - 2], "id") == receipt.User;
            }, token, MaxChatBytes);
            if (!ours && expectedReply != null) throw new Notice(Changed);
            if (!ours) return;
        }
        sending.TryGetValue(id, out var live);
        if (flight != live && expectedReply != null) throw new Notice(Changed);
        if (flight != live) return;
        bool ok = await Request(HttpMethod.Post, path + "/stop", new { }, root => Flag(root, "ok"), token);
        if (!ok) throw new Notice("Oracle did not confirm the stop. Refresh the chat.");
        if (flight != null) flight.Stopping = true;
    }
}
