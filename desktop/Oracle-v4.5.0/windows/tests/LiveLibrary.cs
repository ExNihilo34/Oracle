using OracleWindows;

static partial class Tests
{
    // This opt-in integration check cannot submit a prompt, follow a redirect, or accept a remote route.
    sealed class ReadOnlyLibrary(OracleService service) : DelegatingHandler(new SocketsHttpHandler
    {
        UseProxy = false, UseCookies = false, AllowAutoRedirect = false
    })
    {
        protected override Task<HttpResponseMessage> SendAsync(HttpRequestMessage request, CancellationToken token)
        {
            var uri = request.RequestUri ?? throw new InvalidOperationException();
            var path = uri.AbsolutePath;
            bool chat = path.StartsWith("/api/chats/", StringComparison.Ordinal) &&
                path.Length is >= 19 and <= 43 && path[11..].All(char.IsAsciiHexDigitLower);
            if (!service.Local(uri.AbsoluteUri) || !uri.IsLoopback || uri.Query != "" || uri.Fragment != "" ||
                request.Method != HttpMethod.Get || request.Content != null || request.Headers.Authorization != null ||
                request.Headers.Contains("Cookie") || (!chat && path is not
                    ("/api/chats" or "/api/projects" or "/api/models" or "/api/status" or "/api/monitor" or
                     "/api/web/status" or "/api/ping" or "/api/auth")))
                throw new InvalidOperationException();
            return base.SendAsync(request, token);
        }
    }

    static async Task LiveLibrary()
    {
        using var timeout = new CancellationTokenSource(TimeSpan.FromSeconds(55));
        var token = timeout.Token;
        var service = new OracleService(8484);
        using var library = new OracleChats(service, new ReadOnlyLibrary(service));
        using var monitor = new MachineMonitor(service, new ReadOnlyLibrary(service));
        using var tools = new ServiceToolsApi(service, new ReadOnlyLibrary(service));
        string stage = "local service";
        try
        {
            if (await service.Probe(token) == null) throw new InvalidOperationException();
            stage = "shared library";
            var summaries = await library.Chats(token);
            var projects = await library.Projects(token);
            int linked = summaries.Count(c => c.ProjectId.Length != 0);
            Console.WriteLine($"Shared chats {summaries.Length} · projects {projects.Length} · linked chats {linked}");
            var rows = summaries.Select(c => new Conversation {
                ServiceId = c.Id, Title = c.Title, Pinned = c.Starred, ProjectId = c.ProjectId,
                Generating = c.Generating, ProjectName = projects.FirstOrDefault(p => p.Id == c.ProjectId)?.Name ?? ""
            }).ToList();
            var general = ConversationTools.Rows(rows, HistoryScope.Chats, "", Guid.Empty);
            var combined = ConversationTools.Rows(rows, HistoryScope.All, "", Guid.Empty);
            if (general.Count + linked != combined.Count || combined.Count != summaries.Length ||
                general.Any(row => row.Chat.ProjectId.Length > 0)) throw new InvalidOperationException();
            Console.WriteLine($"General service chats {general.Count} · combined {combined.Count} · project rows in general 0");
            stage = "representative chat mapping";
            var active = ConversationTools.Rows(rows, HistoryScope.InProgress, "", Guid.Empty);
            if (active.Count != summaries.Count(row => row.Generating) || active.Any(row => !row.Chat.Generating))
                throw new InvalidOperationException();
            int mapped = 0;
            foreach (var row in summaries.GroupBy(c => c.ProjectId.Length != 0).Select(group => group.First()))
            {
                var chat = await library.Chat(row.Id, token);
                if (chat.Id != row.Id || chat.ProjectId != row.ProjectId ||
                    chat.Turns.Any(turn => turn.Role is not ("user" or "assistant") || turn.Text == null))
                    throw new InvalidOperationException();
                mapped++;
            }
            Console.WriteLine($"Chat mappings verified {mapped}");
            stage = "recent activity state";
            int delivered = 0, actions = 0, issues = 0, speeds = 0;
            int pending = 0, waiting = 0, reviewable = 0, decidable = 0;
            foreach (var row in summaries.Where(r => r.Updated >= DateTimeOffset.UtcNow.AddHours(-12))
                         .OrderByDescending(r => r.Updated).Take(5))
            {
                var chat = await library.Chat(row.Id, token);
                foreach (var turn in chat.Turns)
                {
                    if (turn.Activity is not { } activity) continue;
                    if (turn.Role != "assistant" || turn.InProgress || activity.Steps.Length > 40) throw new InvalidOperationException();
                    if (activity.Steps.Length != 0) delivered++;
                    actions += activity.Steps.Length;
                    issues += activity.Steps.Count(step => step.Attention);
                    if (activity.Rate > 0) speeds++;
                }
                if (chat.Pending) pending++;
                if (chat.NeedsApproval) waiting++;
                if (chat.Approval != null) reviewable++;
                if (chat.Approval?.CanAllow == true) decidable++;
            }
            Console.WriteLine($"Activity mapped on {delivered} replies · steps {actions} · flagged {issues} · speed available {speeds}");
            if (decidable > reviewable || reviewable > waiting || waiting > pending) throw new InvalidOperationException();
            Console.WriteLine($"Recent active {pending} · waiting {waiting} · reviewable {reviewable} · can approve {decidable}");
            stage = "Java history";
            var java = JavaHistory.Read(Path.Combine(Environment.GetFolderPath(Environment.SpecialFolder.LocalApplicationData),
                "Oracle-Java-v1"));
            Console.WriteLine($"Java chats {java.Chats.Count} · skipped {java.Skipped}");
            stage = "machine status";
            var machine = await monitor.Read("", token);
            Console.WriteLine($"Machines {machine.Machines.Count} · shown online {machine.Online} · models {machine.Models.Count}");
            stage = "service tools";
            var state = await tools.Load(token);
            if (state.Current is { Usable: true } model && !state.Active)
            {
                await tools.VerifyDestination(model, token);
                Console.WriteLine("Read-only destination recheck passed.");
            }
            Console.WriteLine($"Service models {state.Models.Count} · selected usable {state.Current?.Usable == true} · remote {state.Current?.Remote == true}");
            Console.WriteLine($"Web {state.Web} · screen enabled {state.ScreenEnabled} · PC checked {state.Checked} · model passed {state.Verdict == "pass"} · active {state.Active}");
        }
        catch (Exception)
        {
            // Do not include raw exceptions, response data, identifiers, profile paths, or titles.
            throw new InvalidOperationException($"Read-only integration check failed during {stage}.");
        }
    }
}
