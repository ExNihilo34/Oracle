using System.Globalization;
using System.Net.Http;
using System.Text.Json;
using System.Text.RegularExpressions;

namespace OracleWindows;

internal sealed record MemoryNote(string Id, string Name, int Facts, string Text = "");
internal sealed record MemoryChange(string Verb, string Subject, string Fact, string From);
internal sealed record OracleMemory(bool On, bool Auto, MemoryNote[] Notes, MemoryChange[] Recent);
internal sealed record Lesson(string Id, string Text, string Status, bool Mine);
internal sealed record LessonChange(string Id, string Verb, string Text, string Why, bool Undoable);
internal sealed record OracleLessons(string Mode, Lesson[] Lessons, LessonChange[] History, bool Reviewing, int Most, string Review);
internal sealed record OracleReminder(string Id, string Message, DateTimeOffset At, string Chat, bool Shown, bool Late)
{
    internal string ChatId { get; init; } = "";
    // Closed in a window or on a phone: no other shows it again.
    internal bool Seen { get; init; }
}
// Text: what is used, the person's own words or Oracle's. Usual: Oracle's own.
internal sealed record OraclePersonality(string Text, string Usual, bool On)
{
    internal bool Own => Knowledge.Words(Text) != Knowledge.Words(Usual);
}

// The same words and rules as on Oracle's page (memorystate.js, lessonsstate.js, ownstate.js, settings.js).
internal static partial class Knowledge
{
    internal const int MaxName = 60, MaxNote = 6000, MaxFact = 400, MaxLesson = 240, MinLesson = 12, MaxPersonality = 12000;
    internal const string MemoryHelp = "What Oracle knows about you and how you like things, from all your chats. It reads this before it answers, whichever model is loaded.",
        MemoryEmpty = "Nothing is remembered yet. Oracle adds notes as you chat, and you can add your own.",
        MemoryOff = "Memory is switched off, so these notes are kept but not read.",
        LearningHelp = "When your PC is quiet, Oracle looks back at replies you rated, asked again or corrected, and writes short lessons for itself. Every reply then follows them, whichever model is loaded.",
        LearningEmpty = "No lessons yet. Rate replies with the thumbs up or down under them, and Oracle learns from that the next time your PC is quiet.",
        RemindersHelp = "Oracle has to be running when a reminder is due. If it isn’t, the reminder is shown as soon as Oracle starts.",
        RemindersEmpty = "No reminders are waiting. Ask in any chat, for example “Remind me tomorrow at 9 to call the dentist.”",
        PersonalityHelp = "How Oracle behaves, thinks and talks. Every model reads this first, in every chat, project chat and thread. {name} becomes your name.",
        ChangedElsewhere = "This was changed on another device meanwhile. Copy what you typed, then open it again.";
    internal static readonly CouncilChoice[] Modes = [new("auto", "Learn by itself"), new("ask", "Suggest, I decide"), new("off", "Off")];

    internal static string Elsewhere(string home, string what) => $"The chats shown here live on {home}. Change its {what} in Oracle on {home}.";
    internal static string Facts(int n) => n > 1 ? $"{n:N0} facts" : n == 1 ? "1 fact" : "Empty";
    internal static string Words(string text) => ProjectFiles.Lines(text).Trim();
    internal static string Tag(Lesson lesson) => lesson.Status switch
    {
        "proposed" => "Suggested", "off" => "Paused", _ => lesson.Mine ? "Written by you" : "Learned from your feedback"
    };

    [GeneratedRegex(@"^\s*[-*•]\s+")] private static partial Regex Bullet();
    // A note is stored as lines that start with "- ". The text box shows one fact per line, without it.
    internal static string Shown(string text) => string.Join("\n", ProjectFiles.Lines(text).Split('\n').Select(line => Bullet().Replace(line, "").TrimEnd())).Trim('\n');
    internal static string Stored(string text) =>
        string.Join("\n", ProjectFiles.Lines(text).Split('\n').Select(line => Bullet().Replace(line, "").Trim()).Where(line => line.Length > 0).Select(line => "- " + line));

    // "Today, 3:00 PM", "Tomorrow, 9:00 AM", "Thu 24 Dec, 9:00 AM", in this PC's time.
    internal static string When(DateTimeOffset at, DateTimeOffset now)
    {
        var (day, today) = (at.ToOffset(TimeZoneInfo.Local.GetUtcOffset(at)).DateTime, now.ToOffset(TimeZoneInfo.Local.GetUtcOffset(now)).DateTime);
        string time = day.ToString("h:mm tt", CultureInfo.InvariantCulture);
        return (day.Date - today.Date).Days switch
        {
            0 => "Today, " + time, 1 => "Tomorrow, " + time, -1 => "Yesterday, " + time,
            _ => day.ToString(day.Year == today.Year ? "ddd d MMM" : "ddd d MMM yyyy", CultureInfo.InvariantCulture) + ", " + time
        };
    }

    internal static bool NoteId(string id) => id.Length is > 0 and <= 48 && id[0] != '-' && id.All(c => char.IsAsciiLetterLower(c) || char.IsAsciiDigit(c) || c == '-');
    internal static bool ShortId(string id) => id.Length is > 0 and <= 32 && id.All(char.IsAsciiHexDigitLower);
    internal static JsonElement Field(JsonElement row, string key) => row.ValueKind == JsonValueKind.Object && row.TryGetProperty(key, out var value) ? value : default;
    internal static string Text(JsonElement row, string key) => Field(row, key) is { ValueKind: JsonValueKind.String } value ? value.GetString()! : "";
    internal static bool Yes(JsonElement row, string key) => Field(row, key).ValueKind == JsonValueKind.True;
    static int Number(JsonElement row, string key) => Field(row, key) is { ValueKind: JsonValueKind.Number } value && value.TryGetInt32(out int n) && n > 0 ? n : 0;
    internal static IEnumerable<JsonElement> List(JsonElement root, string key, int most) =>
        Field(root, key) is { ValueKind: JsonValueKind.Array } list ? list.EnumerateArray().Take(most).Where(row => row.ValueKind == JsonValueKind.Object) : [];
    internal static string OneLine(string text, int most)
    {
        text = string.Join(' ', text.Split((char[]?)null, StringSplitOptions.RemoveEmptyEntries));
        return text.Length <= most ? text : text[..(char.IsHighSurrogate(text[most - 2]) ? most - 2 : most - 1)] + "…";
    }

    // One note as it is stored: it is edited and saved again, so nothing in it may be shortened.
    internal static MemoryNote ReadNote(JsonElement row)
    {
        string id = Text(row, "id");
        if (!NoteId(id) || Field(row, "text") is not { ValueKind: JsonValueKind.String } text) throw new JsonException();
        return new(id, Text(row, "name") is { Length: > 0 } name ? name : id, 0, text.GetString()!);
    }
    internal static OracleMemory ReadMemory(JsonElement root)
    {
        if (Field(root, "notes").ValueKind != JsonValueKind.Array) throw new JsonException();
        return new(Yes(root, "enabled"), Yes(root, "auto"),
            [.. List(root, "notes", 200).Where(n => NoteId(Text(n, "id"))).Select(n => new MemoryNote(Text(n, "id"),
                OneLine(Text(n, "name"), MaxName) is { Length: > 0 } name ? name : Text(n, "id"), Number(n, "facts")))],
            [.. List(root, "recent", 100).Select(c => (Verb: Text(c, "action") switch { "remember" => "Remembered", "forget" => "Forgot", "tidy" => "Tidied", _ => "" }, c))
                .Where(c => c.Verb.Length > 0).Take(12)
                .Select(c => new MemoryChange(c.Verb, OneLine(Text(c.c, "subject"), 100), c.Verb == "Tidied" ? "" : OneLine(Privacy.Mask(Text(c.c, "fact")), MaxFact), OneLine(Text(c.c, "chatTitle"), 120)))]);
    }
    internal static OracleLessons ReadLessons(JsonElement root)
    {
        if (Field(root, "lessons").ValueKind != JsonValueKind.Array) throw new JsonException();
        string mode = Text(root, "mode");
        int Order(Lesson lesson) => lesson.Status switch { "proposed" => 0, "on" => 1, _ => 2 };
        return new(Modes.Any(m => m.Value == mode) ? mode : "auto",
            [.. List(root, "lessons", 200).Where(l => ShortId(Text(l, "id")) && Text(l, "text").Trim().Length > 0 && Text(l, "status") is "on" or "off" or "proposed")
                .Select(l => new Lesson(Text(l, "id"), Text(l, "text").Trim(), Text(l, "status"), Text(l, "by") == "you")).OrderBy(Order)],
            [.. List(root, "history", 200).Select(c => (Verb: Text(c, "action") switch
                {
                    "learned" => "Learned", "proposed" => "Suggested", "dropped" => "Dropped", "kept" => "Kept", "turned down" => "Turned down", "added" => "You added",
                    "edited" => "Edited", "paused" => "Paused", "resumed" => "Resumed", "deleted" => "Deleted", "undone" => "Undone", _ => ""
                }, c)).Where(c => c.Verb.Length > 0 && ShortId(Text(c.c, "id"))).Take(12)
                .Select(c => new LessonChange(Text(c.c, "id"), c.Verb, OneLine(Privacy.Mask(Text(c.c, "text")), MaxLesson), OneLine(Privacy.Mask(Text(c.c, "why")), 300), Yes(c.c, "undoable")))],
            Yes(root, "reviewing"), Number(root, "max") is > 0 and int most ? most : 15, OneLine(Text(Field(root, "lastReview"), "summary"), 300));
    }
    internal static OracleReminder[] ReadReminders(JsonElement root)
    {
        if (Field(root, "waiting").ValueKind != JsonValueKind.Array) throw new JsonException();
        OracleReminder[] Of(string key, bool shown) =>
        [
            .. List(root, key, 500).Where(r => ShortId(Text(r, "id")) && Text(r, "message").Trim().Length > 0 && Field(r, "at") is { ValueKind: JsonValueKind.String } at && at.TryGetDateTimeOffset(out _))
                .Select(r => new OracleReminder(Text(r, "id"), OneLine(Privacy.Mask(Text(r, "message")), 500), Field(r, "at").GetDateTimeOffset(), OneLine(Text(r, "chatTitle"), 120), shown, Yes(r, "late")) { ChatId = Text(r, "chatId"), Seen = Yes(r, "seen") })
        ];
        return [.. Of("waiting", false), .. Of("shown", true)];
    }
    // ("yesterday" in the middle of a sentence; a day's name keeps its capital)
    internal static string Midway(string when) =>
        when.StartsWith("To", StringComparison.Ordinal) || when.StartsWith("Yes", StringComparison.Ordinal) ? char.ToLowerInvariant(when[0]) + when[1..] : when;
    internal static string WasDue(DateTimeOffset at, DateTimeOffset now) => "It was due " + Midway(When(at, now));
    // Due, and not closed anywhere yet. The oldest first.
    internal static OracleReminder[] Due(IEnumerable<OracleReminder> all) => [.. all.Where(r => r.Shown && !r.Seen).Reverse()];
    internal static OraclePersonality ReadPersonality(JsonElement root)
    {
        // Without Oracle's own words here, an empty text can't be told from "as usual".
        if (Field(root, "personality") is not { ValueKind: JsonValueKind.String } own || Field(root, "personalityDefault") is not { ValueKind: JsonValueKind.String } usual)
            throw new Notice("Update Oracle to change its personality here.");
        return new(own.GetString()!.Trim() is { Length: > 0 } text ? text : usual.GetString()!, usual.GetString()!, Field(root, "personalityOn").ValueKind != JsonValueKind.False);
    }
}

internal sealed partial class OracleChats
{
    const string LateKnowledge = "Oracle took too long. Open this window again to see what was saved.";
    static bool Done(JsonElement root) => Flag(root, "ok") ? true : throw new Notice("Oracle did not confirm this. Open the window again to check.");
    static string NotePath(string id) => Knowledge.NoteId(id) ? "api/memory/notes/" + id : throw new Notice("Invalid note.");
    static string LessonPath(string id) => Knowledge.ShortId(id) ? "api/lessons/" + id : throw new Notice("Invalid lesson.");
    async Task<T> ChangeKnowledge<T>(HttpMethod method, string path, object body, Func<JsonElement, T> read, CancellationToken token)
    {
        await ConfirmService(token);
        return await Request(method, path, body, read, token, explained: true, late: LateKnowledge);
    }

    internal Task<OracleMemory> Memory(CancellationToken token) => Request(HttpMethod.Get, "api/memory", null, Knowledge.ReadMemory, token, explained: true, late: LateKnowledge);
    internal Task<MemoryNote> MemoryNote(string id, CancellationToken token) => Request(HttpMethod.Get, NotePath(id), null, Knowledge.ReadNote, token, explained: true, late: LateKnowledge);
    internal Task DeleteMemoryNote(string id, CancellationToken token) => ChangeKnowledge(HttpMethod.Delete, NotePath(id), new { }, Done, token);

    // null: a new note. Never saves over what another device, or Oracle itself, wrote meanwhile.
    internal async Task<MemoryNote> SaveMemoryNote(MemoryNote? before, string name, string text, CancellationToken token)
    {
        name = string.Join(' ', name.Split((char[]?)null, StringSplitOptions.RemoveEmptyEntries)); text = Knowledge.Stored(text);
        if (name.Length is 0 or > Knowledge.MaxName) throw new Notice("Give the note a name of up to 60 characters.");
        if (text.Length > Knowledge.MaxNote) throw new Notice("A note can be 6,000 characters at most.");
        if (Privacy.Secret(name) || Privacy.Secret(text) && !(before != null && Privacy.Secret(before.Text))) throw new Notice("Remove private credentials first. Every reply reads these notes.");
        if (before == null) return await ChangeKnowledge(HttpMethod.Post, "api/memory/notes", new { name, text }, Knowledge.ReadNote, token);
        var change = new Dictionary<string, string>();
        if (name != before.Name) change["name"] = name;
        if (text != Knowledge.Stored(before.Text)) change["text"] = text;
        if (change.Count == 0) return before;
        var now = await MemoryNote(before.Id, token);
        if (now.Name != before.Name || now.Text != before.Text) throw new Notice(Knowledge.ChangedElsewhere);
        return await ChangeKnowledge(HttpMethod.Patch, NotePath(before.Id), change, Knowledge.ReadNote, token);
    }

    internal Task<OracleLessons> Lessons(CancellationToken token) => Request(HttpMethod.Get, "api/lessons", null, Knowledge.ReadLessons, token, explained: true, late: LateKnowledge);
    static string LessonText(string text)
    {
        text = string.Join(' ', text.Split((char[]?)null, StringSplitOptions.RemoveEmptyEntries));
        if (text.Length is < Knowledge.MinLesson or > Knowledge.MaxLesson) throw new Notice("Write one rule of 12 to 240 characters.");
        return Privacy.Secret(text) ? throw new Notice("Remove private credentials first. Every reply reads the lessons.") : text;
    }
    static bool Any(JsonElement root) => root.ValueKind == JsonValueKind.Object;
    internal Task AddLesson(string text, CancellationToken token) => ChangeKnowledge(HttpMethod.Post, "api/lessons", new { text = LessonText(text) }, Any, token);
    internal Task RewordLesson(string id, string text, CancellationToken token) => ChangeKnowledge(HttpMethod.Patch, LessonPath(id), new { text = LessonText(text) }, Any, token);
    internal Task FollowLesson(string id, bool on, CancellationToken token) => ChangeKnowledge(HttpMethod.Patch, LessonPath(id), new { status = on ? "on" : "off" }, Any, token);
    internal Task DeleteLesson(string id, CancellationToken token) => ChangeKnowledge(HttpMethod.Delete, LessonPath(id), new { }, Done, token);
    internal Task UndoLesson(string change, CancellationToken token) =>
        ChangeKnowledge(HttpMethod.Post, Knowledge.ShortId(change) ? $"api/lessons/changes/{change}/undo" : throw new Notice("Invalid change."), new { }, Any, token);

    internal Task<OracleReminder[]> Reminders(CancellationToken token) => Request(HttpMethod.Get, "api/reminders", null, Knowledge.ReadReminders, token, explained: true, late: LateKnowledge);
    internal Task CloseReminder(string id, CancellationToken token) =>
        ChangeKnowledge(HttpMethod.Post, Knowledge.ShortId(id) ? $"api/reminders/{id}/seen" : throw new Notice("Invalid reminder."), new { }, Done, token);
    internal Task DeleteReminder(string id, CancellationToken token) =>
        ChangeKnowledge(HttpMethod.Delete, Knowledge.ShortId(id) ? "api/reminders/" + id : throw new Notice("Invalid reminder."), new { }, Done, token);

    internal Task<OraclePersonality> Personality(CancellationToken token) => Request(HttpMethod.Get, "api/settings", null, Knowledge.ReadPersonality, token, explained: true, late: LateKnowledge);
    internal async Task<OraclePersonality> SavePersonality(OraclePersonality before, string text, bool on, CancellationToken token)
    {
        text = Knowledge.Words(text);
        if (text.Length > Knowledge.MaxPersonality) throw new Notice("Use up to 12,000 characters.");
        if (Privacy.Secret(text) && !Privacy.Secret(before.Text)) throw new Notice("Remove private credentials first. Every model reads this.");
        var change = new Dictionary<string, object>();
        // Oracle's own words are stored as "", so better ones in a later version arrive by themselves.
        string usual = Knowledge.Words(before.Usual);
        if (text != Knowledge.Words(before.Text)) change["personality"] = text == usual ? "" : text;
        if (on != before.On) change["personalityOn"] = on;
        if (change.Count == 0) return before;
        if (await Personality(token) != before) throw new Notice(Knowledge.ChangedElsewhere);
        return await ChangeKnowledge(HttpMethod.Put, "api/settings", change, Knowledge.ReadPersonality, token);
    }

    // The switches of memory and learning: settings of this Oracle.
    internal Task SetKnowledge(string key, object value, CancellationToken token) =>
        ChangeKnowledge(HttpMethod.Put, "api/settings", new Dictionary<string, object> { [key is "memory" or "memoryAuto" or "selfImprove" ? key : throw new ArgumentException(key)] = value }, Any, token);
}
