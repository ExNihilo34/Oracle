using System.Globalization;
using System.Net.Http;
using System.Security.Cryptography;
using System.Text;
using System.Text.Json;
using System.Text.RegularExpressions;

namespace OracleWindows;

// Transient only. Never put a question, program or diff in a saved Turn.
internal sealed record ToolApproval(string ChatId, string MessageId, string StepId, string AskId,
    string Kind, string Tool, string Question, string Detail, string Preview, bool CanAllow)
{
    internal bool CanAllowReply { get; init; }
    internal string Fingerprint { get; init; } = "";
    // Why the service left this one to the person. Shown, never used for a decision.
    internal string Why { get; init; } = "";
    // What this window covers or writes out (see ShownRequest), and the same text uncovered when
    // the covered part could hold more than a key: then it is allowed only once it was looked at.
    internal string Note { get; init; } = "";
    internal string Uncovered { get; init; } = "";
    public override string ToString() => "Pending Oracle tool request";
}

internal sealed partial class OracleChats
{
    const string StaleQuestion = "This request changed or expired. Review the latest reply.";
    static string Field(JsonElement item, string name) =>
        item.ValueKind == JsonValueKind.Object && item.TryGetProperty(name, out var value) &&
        value.ValueKind == JsonValueKind.String ? value.GetString()! : "";

    static bool StepId(string id) => id is { Length: >= 2 and <= 7 } &&
        id[0] == 's' && id.AsSpan(1).IndexOfAnyExceptInRange('0', '9') < 0;
    static bool AskId(string id) => id is { Length: 16 } && id.All(char.IsAsciiHexDigitLower);

    static string Activity(JsonElement step) => Field(step, "status") switch
    {
        "waiting" => "Waiting for your decision.",
        "running" => Field(step, "kind") switch
        {
            "code" => Field(step, "tool") == "run_command" ? "Running a command…" : "Running a program…",
            "search" => "Searching the web…",
            "page" => "Reading a web page…",
            "screen" => "Using screen control…",
            "files" => "Reading project files…",
            "folder" => "Working with files…",
            _ => "Using a tool…"
        },
        "done" => "Tool finished. Preparing the reply…",
        "refused" => "Tool request declined.",
        "stopped" => "Tool stopped.",
        "error" => "The tool couldn’t finish.",
        _ => ""
    };

    static OracleChat WithToolStatus(OracleChat chat, JsonElement root, string? target)
    {
        var messages = root.GetProperty("messages");
        int count = messages.GetArrayLength();
        if (count == 0) return chat;
        var latest = messages[count - 1];
        string message = Field(latest, "id");
        if (Field(latest, "role") != "assistant" || !Flag(latest, "pending") ||
            (target != null && message != target) || !latest.TryGetProperty("steps", out var steps) ||
            steps.ValueKind != JsonValueKind.Array || steps.GetArrayLength() == 0) return chat;
        var last = steps[steps.GetArrayLength() - 1];
        if (!steps.EnumerateArray().Any(s => Field(s, "status") == "waiting"))
            // The seat that writes now ("Analyst is answering…"), not only that a tool runs.
            return chat with { ToolStatus = chat.Turns.LastOrDefault()?.Council is { Live: true } council ? council.Label : Activity(last) };

        // Step IDs restart at s1 in every message. Neither a historical step
        // nor an ambiguous set of waiting requests may produce a decision.
        ToolApproval? approval = null;
        string step = Field(last, "id"), ask = Field(last, "askId");
        if (Field(last, "status") == "waiting" && Field(last, "kind") != "screen" &&
            StepId(step) && AskId(ask) && message.Length is > 0 and <= 64 &&
            message.All(c => char.IsAsciiLetterOrDigit(c) || c is '_' or '-') && !Privacy.Secret(message) &&
            steps.GetArrayLength() <= 80 && Field(latest, "error") == "" &&
            steps.EnumerateArray().Count(s => Field(s, "status") == "waiting" || Field(s, "id") == step ||
                Field(s, "askId") == ask) == 1 &&
            messages.EnumerateArray().Count(m => Field(m, "id") == message || Flag(m, "pending")) == 1)
            approval = Review(chat.Id, message, last, root);
        string status = approval == null ? "A tool is waiting. Review it on the original device or press Stop."
            : "Waiting for your decision.";
        return chat with { NeedsApproval = true, Approval = approval, Status = status, ToolStatus = status };
    }

    static bool FolderPath(string text) => text.Length is > 0 and < 200 && text.Contains('/') &&
        text.IndexOfAny(['\\', ':', '*', '?', '"', '<', '>', '|']) < 0 &&
        text.Split('/').All(part => part != "" && part.Trim() == part && !part.EndsWith('.'));

    // The server uses difflib with two context lines. Verify hunk counts too:
    // an incomplete diff must never be mistaken for a whole change.
    [GeneratedRegex(@"^@@ -[0-9]+(?:,([0-9]+))? \+[0-9]+(?:,([0-9]+))? @@$")]
    private static partial Regex Hunk();

    static bool CompleteDiff(string text, string file)
    {
        var lines = text.Split('\n');
        if (lines.Length < 4 || lines[0] != $"--- {file} (before)" || lines[1] != $"+++ {file} (after)") return false;
        int old = 0, next = 0;
        bool changed = false;
        foreach (string line in lines.Skip(2))
        {
            // (the service ends a line it had to cut at 500 characters with an ellipsis)
            if (line.Length is 0 or > 500 || line.Length == 500 && line[^1] == '…') return false;
            if (line.StartsWith("@@", StringComparison.Ordinal))
            {
                var match = Hunk().Match(line);
                if (!match.Success || old != 0 || next != 0) return false;
                old = next = 1;
                if (match.Groups[1].Success && !int.TryParse(match.Groups[1].Value, out old) ||
                    match.Groups[2].Success && !int.TryParse(match.Groups[2].Value, out next)) return false;
            }
            else
            {
                if (line[0] is not (' ' or '-' or '+')) return false;
                if (line[0] != '+') old--;
                if (line[0] != '-') next--;
                if (old < 0 || next < 0) return false;
                changed |= line[0] != ' ';
            }
        }
        return changed && old == 0 && next == 0;
    }

    static bool FolderAction(string tool, string question, string detail, string diff)
    {
        if (tool == "move_file")
        {
            var paths = detail.Split(" → ");
            return diff == "" && paths.Length == 2 && paths.All(FolderPath) &&
                (question == $"Move {paths[0]} to {paths[1]}?" || question == $"Move the folder {paths[0]} to {paths[1]}?");
        }
        if (!FolderPath(detail)) return false;
        return tool switch
        {
            "edit_file" => question == $"Change {detail}?" && CompleteDiff(diff, detail),
            "write_file" => question == $"Replace all the text of {detail}?" && CompleteDiff(diff, detail),
            "delete_file" => diff == "" && (question == $"Delete the empty folder {detail}?" ||
                Regex.IsMatch(question, "^Delete " + Regex.Escape(detail) + @" \([0-9]+(?:\.[0-9]+)? (?:B|KB|MB|GB)\)\?$") ||
                Regex.IsMatch(question, "^Delete the folder " + Regex.Escape(detail) + @" and the [0-9]+ files? in it\?$")),
            _ => false
        };
    }

    // The service records the model's spelling in detail, but writes the
    // resolved, folder-qualified path into the question and both diff headers.
    // Do not infer a folder when projects or several roots can be in scope.
    static string ReviewPath(string detail, string diff, bool singleLocalRoot)
    {
        if (detail.Length is 0 or >= 200) return detail;
        string relative = detail.Replace('\\', '/');
        if (!FolderPath("root/" + relative)) return detail;
        if (!singleLocalRoot) return relative;
        int end = diff.IndexOf('\n');
        if (end is <= 0 or > 215) return relative;
        string before = diff[..end];
        if (!before.StartsWith("--- ", StringComparison.Ordinal) ||
            !before.EndsWith(" (before)", StringComparison.Ordinal) || before.Length <= 13) return relative;
        string resolved = before[4..^9];
        int split = resolved.IndexOf('/');
        return FolderPath(resolved) && split > 0 && resolved[(split + 1)..] == relative ? resolved : relative;
    }

    // Google actions use the folder envelope but never grant reusable access.
    static bool GoogleAction(string tool, string question, string preview)
    {
        if (string.IsNullOrWhiteSpace(preview) || !preview.Split('\n').All(line => line.StartsWith(' '))) return false;
        return tool switch
        {
            "create_event" => question == "Add this to your calendar?",
            "change_event" => question is "Change this event?" or "Accept this invitation?" or
                "Answer this invitation with maybe?" or "Decline this invitation?" or
                "Delete this event?" or "Delete this event and all its repeats?",
            "write_email" => question is "Send this email?" or "Save this draft in Gmail?" or
                "Send this reply?" or "Forward this email?",
            "organize_email" => question is "Archive?" or "Move to the inbox?" or "Mark as read?" or
                "Mark as unread?" or "Star?" or "Take the star off?" or "Move to the trash?" or
                "Take out of the trash?" ||
                (question.StartsWith("Add the label “", StringComparison.Ordinal) && question.EndsWith("” to?", StringComparison.Ordinal)) ||
                (question.StartsWith("Take the label “", StringComparison.Ordinal) && question.EndsWith("” off?", StringComparison.Ordinal)),
            "save_to_drive" => question is "Replace the content of this file in Google Drive?" or
                "Make this folder in Google Drive?" or "Save this in Google Drive?",
            _ => false
        };
    }

    // The service's three questions about commands (oracle/tools/shell.py). Each names the computer and the folder.
    static bool CommandQuestion(string tool, string question) => tool switch
    {
        "run_command" => Regex.IsMatch(question,
            @"\A(?:Run this command on [^\n]{1,64}, in [^\n]{1,190}|Start this program on [^\n]{1,64}, in [^\n]{1,190}, and keep it running)\?\z",
            RegexOptions.CultureInvariant),
        "running_programs" => Regex.IsMatch(question, @"\AStop this program on [^\n]{1,64}, in [^\n]{1,190}\?\z",
            RegexOptions.CultureInvariant),
        _ => false
    };

    static ToolApproval Review(string chat, string message, JsonElement step, JsonElement root)
    {
        string kind = Field(step, "kind"), tool = Field(step, "tool"), ask = Field(step, "ask"),
            detail = Field(step, "detail"), code = Field(step, "code"), diff = Field(step, "diff");
        bool supplied = step.TryGetProperty("askOnce", out var once);
        string? unknown = null;
        bool Unsupported(string name)
        {
            if (name.Length is > 0 and <= 48 && name.All(c => char.IsAsciiLetterOrDigit(c) || c is '_' or '-') &&
                !Privacy.Secret(name)) unknown = name;
            return false;
        }
        // The service sends these fields. A new or misshapen one may change what a yes means.
        bool known = step.EnumerateObject().All(p => p.Name switch
        {
            "id" or "kind" or "tool" or "status" or "ask" or "askId" or "detail" or "code" or "diff" or "autoWhy" or "title" =>
                p.Value.ValueKind == JsonValueKind.String,
            "auto" => p.Value.ValueKind is JsonValueKind.True or JsonValueKind.False,
            "at" or "ms" => p.Value.ValueKind == JsonValueKind.Number,
            "askOnce" => once.ValueKind is JsonValueKind.True or JsonValueKind.False,
            _ => Unsupported(p.Name)
        });
        bool program = known && kind == "code" && once.ValueKind == JsonValueKind.True && !step.TryGetProperty("diff", out _) &&
            !string.IsNullOrWhiteSpace(code) &&
            // Service 3.7: a command in the terminal of the computer that the question names.
            (tool == "run_python" ? ask == "Run this program on the PC?" : CommandQuestion(tool, ask));
        bool local = root.TryGetProperty("folders", out var folders) && folders.ValueKind == JsonValueKind.Array &&
            folders.GetArrayLength() > 0 && folders.EnumerateArray().All(f => f.ValueKind == JsonValueKind.String &&
                f.GetString() is { Length: 12 } id && id.All(char.IsAsciiHexDigitLower));

        if (known && kind == "folder" && tool is "edit_file" or "write_file")
            detail = ReviewPath(detail, diff, local && folders.GetArrayLength() == 1 &&
                (!root.TryGetProperty("projectId", out var project) || project.ValueKind == JsonValueKind.String && project.ValueEquals("")));
        bool folder = known && kind == "folder" && !step.TryGetProperty("code", out _) && FolderAction(tool, ask, detail, diff);
        bool google = known && kind == "folder" && once.ValueKind == JsonValueKind.True &&
            !step.TryGetProperty("code", out _) && GoogleAction(tool, ask, diff);
        bool complete = program || folder || google;

        // The action is one this app knows. Now everything it shows has to be readable as it is.
        string what = tool is "run_command" or "running_programs" ? "command" : program ? "program" : google ? "request" : "change";
        var source = !complete ? new("") : program ? ShownRequest.Of(code, 10000, 300, what) :
            ShownRequest.Of(diff, google ? 65536 : 12000, google ? 2000 : 400, what);
        var question = complete ? ShownRequest.Of(ask, 300, 1, "question") : new("");
        var subject = complete ? ShownRequest.Of(detail, 200, 1, "description") : new("");
        var reason = ShownRequest.Of(Field(step, "autoWhy"), 200, 1, "reason");
        string problem = new[] { source.Problem, question.Problem, subject.Problem }.FirstOrDefault(p => p != "") ??
            // A path or a question is read as a whole: nothing of it may stay covered.
            (question.Uncovered + subject.Uncovered != "" ? "Its description holds text that looks like a password." : "");
        complete &= problem == "";

        // Match all fields on recheck, even ones withheld from a deny-only
        // preview. Only the digest survives parsing, never the hidden text.
        var bytes = JsonSerializer.SerializeToUtf8Bytes(new
        {
            step, project = Field(root, "projectId"),
            folders = folders.ValueKind == JsonValueKind.Undefined ? (JsonElement?)null : folders
        });
        string fingerprint;
        try { fingerprint = Convert.ToHexString(SHA256.HashData(bytes)); }
        finally { CryptographicOperations.ZeroMemory(bytes); }
        string blocked = unknown != null ? $"Oracle doesn’t recognize the field “{unknown}”. This request can only be denied." :
            problem != "" ? "This request can’t be shown in full here. " + problem :
            "This request isn’t complete, or it’s of a kind this version of Oracle doesn’t know.";
        return new(chat, message, Field(step, "id"), Field(step, "askId"),
            complete && google ? "google" : complete ? kind : "other", complete ? tool : "", complete ? question.Text : blocked,
            complete ? subject.Text : "", complete ? source.Text : "", complete)
        {
            Fingerprint = fingerprint, Why = reason.Problem == "" && known ? reason.Text : "",
            Note = complete ? string.Join(" ", new[] { source.Note, question.Note, subject.Note }.Where(n => n != "").Distinct()) : "",
            Uncovered = complete ? source.Uncovered : "",
            CanAllowReply = complete && folder && local && (tool is "write_file" or "edit_file") &&
                (!supplied || once.ValueKind == JsonValueKind.False)
        };
    }

    // Recover only by reading. A dropped connection never authorizes another
    // submission, permission change, answer or Stop. Recheck the service first.
    internal async Task<OracleChat> ReadReply(string id, CancellationToken token, Action<int>? reconnecting,
        string? reply = null, string? user = null)
    {
        var path = "api/chats/" + Id(id);
        for (int attempt = 0; ; attempt++)
        {
            try
            {
                if (attempt != 0) await ConfirmService(token);
                return await Request(HttpMethod.Get, path, null, root => ReadChat(root, id, reply, user), token, MaxChatBytes);
            }
            catch (Notice failure) when (failure.Transient && attempt < 3 && !closing.IsCancellationRequested)
            {
                token.ThrowIfCancellationRequested();
                reconnecting?.Invoke(attempt + 1);
                using var delay = CancellationTokenSource.CreateLinkedTokenSource(token, closing);
                await Task.Delay(600 << attempt, delay.Token);
            }
        }
    }

    // Keep duplicate clicks and uncertain network outcomes from replaying a
    // decision. This lock never covers I/O or the emergency Stop path.
    readonly Queue<(string Chat, string Ask)> submittedQuestions = new();
    internal bool DecisionSubmitted(ToolApproval item)
    {
        lock (submittedQuestions) return submittedQuestions.Contains((item.ChatId, item.AskId));
    }

    internal async Task Answer(ToolApproval expected, bool allow, CancellationToken token, bool allowReply = false)
    {
        string chat = Id(expected.ChatId);
        if (!StepId(expected.StepId) || !AskId(expected.AskId) || expected.Fingerprint.Length == 0 ||
            allow && !expected.CanAllow || allowReply && (!allow || !expected.CanAllowReply))
            throw new Notice("This approval option isn’t available. Review the request again.");
        await ConfirmService(token);
        if (allowReply && !await Request(HttpMethod.Get, "api/status", null, root =>
            Field(root.GetProperty("sync"), "state") == "off", token))
            throw new Notice("Reply-wide permission requires a local chat.");
        var latest = await Chat(chat, token);
        if (latest.Approval != expected) throw new Notice(StaleQuestion);
        var key = (chat, expected.AskId);
        lock (submittedQuestions)
        {
            token.ThrowIfCancellationRequested();
            if (submittedQuestions.Contains(key)) throw new Notice(StaleQuestion);
            if (submittedQuestions.Count >= 256) submittedQuestions.Dequeue();
            submittedQuestions.Enqueue(key);
        }
        var body = new { answer = allowReply ? "allow-all" : allow ? "allow" : "deny", askId = expected.AskId };
        bool accepted = await Request(HttpMethod.Post, $"api/chats/{chat}/steps/{expected.StepId}/answer",
            body, result => Flag(result, "ok"), token, 8192);
        if (!accepted) throw new Notice("Oracle couldn’t confirm the decision. Refresh the reply.");
    }
}
