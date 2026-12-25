using System.Text;
using System.IO;

namespace OracleWindows;

internal enum HistoryScope { Chats, All, Pinned, Archive, Earlier, InProgress }

internal sealed record HistoryRow(Conversation Chat, string Heading, bool Active)
{
    public string Title => Chat.Title;
    public override string ToString() => Title; // (what a screen reader calls its row in a list)
    public string ProjectLabel => Chat.ProjectId == "" ? "" :
        Chat.ProjectName.Length == 0 ? "Project chat" : Chat.ProjectName;
    public bool Pinned => Chat.Pinned;
    public bool Asking => Chat.Asking;
    public bool Draft => Chat.Draft.Length > 0 || Chat.PendingImage != null;
    public string Detail => Chat.Asking ? "This chat waits for your answer." : Chat.ServiceId != null
        ? $"{(Chat.ProjectName.Length == 0 ? "Oracle" : Chat.ProjectName)}   ·   {Chat.Updated.LocalDateTime:g}"
        : $"{Chat.EarlierSource}   {Chat.Turns.Count} messages   ·   {Chat.Updated.LocalDateTime:g}".Trim();
}

internal static class ConversationTools
{
    internal static Conversation Branch(Conversation original, int through)
    {
        if (original.Temporary) throw new Notice("Temporary chats cannot create saved branches.");
        if (through < 0 || through >= original.Turns.Count) throw new Notice("Choose a message to branch from.");
        return new Conversation
        {
            Title = Privacy.Short("Branch · " + original.Title, 110),
            Search = original.Search,
            // A saved message has one photo. Say so where a phone or Mac sent more.
            Turns = original.Turns.Take(through + 1).Select(turn => turn.MorePhotos.Length == 0 ? turn with { Version = null } :
                turn with { Version = null, MorePhotos = [], Text = (turn.Text + "\n[Other photos omitted]").Trim() }).ToList()
        };
    }
    internal static List<HistoryRow> Rows(IEnumerable<Conversation> chats, HistoryScope scope, string term, Guid active, HashSet<string>? matches = null)
    {
        term = term.Trim();
        // Membership is determined by the service's project ID, never by title text.
        // Keep the complete index intact for project navigation and global search.
        bool groupedPins = scope is HistoryScope.Chats or HistoryScope.All;
        bool Include(Conversation c) => scope switch
        {
            HistoryScope.Chats when term.Length == 0 && c.ProjectId.Length != 0 => false,
            HistoryScope.InProgress => !c.Archived && !c.Earlier && c.Generating && c.ServiceId is { Length: > 0 },
            HistoryScope.Earlier => c.Earlier,
            HistoryScope.Pinned => !c.Earlier && !c.Archived && c.Pinned,
            HistoryScope.Archive => !c.Earlier && c.Archived,
            _ => (!c.Earlier || c.EarlierSource is "Java" or "Oracle 1") && !c.Archived
        };
        bool Match(string s) => s.Contains(term, StringComparison.CurrentCultureIgnoreCase);
        var rows = new List<HistoryRow>();
        var date = DateTime.Today;
        string previous = "";
        foreach (var c in chats.Where(Include).Where(c => term == "" || Match(c.Title) || Match(c.ProjectName) || (c.ServiceId != null && matches?.Contains(c.ServiceId) == true) || c.Turns.Any(t => Match(t.Text) || Match(t.Model)))
            .OrderByDescending(c => groupedPins && c.Pinned).ThenByDescending(c => c.Updated))
        {
            string group = groupedPins && c.Pinned ? "Pinned" : (date - c.Updated.LocalDateTime.Date).Days switch
            {
                <= 0 => "Today",
                1 => "Yesterday",
                <= 7 => "Previous 7 days",
                <= 30 => "Previous 30 days",
                _ => "Older"
            };
            rows.Add(new(c, group == previous ? "" : group, c.Id == active));
            previous = group;
        }
        return rows;
    }
    // Plain text only, no image data, embedded content or markup execution.
    internal static async Task Export(string target, string text, CancellationToken token)
    {
        if (!Path.IsPathFullyQualified(target) || target.StartsWith('\\') ||
            !target.EndsWith(".txt", StringComparison.OrdinalIgnoreCase) || target.AsSpan(2).Contains(':') ||
            new DriveInfo(Path.GetPathRoot(target)!).DriveType == DriveType.Network || Privacy.Secret(text))
            throw new Notice("Choose a local text file and keep sensitive information out of exports.");
        var temp = Path.Combine(Path.GetDirectoryName(target)!, ".oracle-" + Guid.NewGuid().ToString("N") + ".tmp");
        try
        {
            await File.WriteAllTextAsync(temp, text, new UTF8Encoding(false), token);
            token.ThrowIfCancellationRequested();
            File.Move(temp, target, true);
        }
        finally { if (File.Exists(temp)) File.Delete(temp); }
    }
    internal static string Transcript(Conversation chat)
    {
        if (chat.Temporary || !chat.Valid) throw new Notice("This conversation cannot be exported.");
        var text = new StringBuilder().AppendLine(chat.Title).AppendLine();
        foreach (var turn in chat.Turns)
        {
            text.AppendLine(turn.Role == "user" ? "You" : "Oracle  ·  " + turn.Model);
            if (turn.Image != null) text.AppendLine("[Photo omitted]");
            text.AppendLine(turn.Text);
            if (turn.Partial || turn.Truncated) text.AppendLine("[Incomplete reply]");
            if (turn.Sources != null) foreach (var s in turn.Sources) text.AppendLine(s.Title + " — " + s.Address);
            text.AppendLine();
        }
        return text.ToString();
    }
}
