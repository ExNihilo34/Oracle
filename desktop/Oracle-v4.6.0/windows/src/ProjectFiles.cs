using System.IO;
using System.Net.Http;
using System.Net.Http.Headers;
using System.Text.Json;

namespace OracleWindows;

internal sealed record ProjectFile(string Id, string Name, string Kind, long Size, string Status, string Note)
{
    internal bool Reading => Status == "processing";
    internal bool Ready => Status == "ready";
    internal bool Attention => Status is "empty" or "failed";
    // The same words as on the other devices.
    internal string Line => Status switch
    {
        "processing" => "Reading…",
        "empty" or "failed" => Note.Length > 0 ? Note : "No text found in this file.",
        _ => ProjectFiles.KindName(Kind) + "   ·   " + ProjectFiles.Size(Size) + (Note.Length > 0 ? "   ·   " + Note : "")
    };
}

// A project as it is stored. Its texts are shown exactly: they are edited and saved again, so
// nothing in them may be shortened or masked.
internal sealed record ProjectDetails(string Id, string Name, string Description, string Instructions, ProjectFile[] Files,
    string Knowledge, bool Crowded)
{
    internal bool Reading => Files.Any(file => file.Reading);
}

internal static class ProjectFiles
{
    internal const int MaxFiles = 50, MaxBytes = 20 << 20, MaxName = 200, MaxDescription = 2000, MaxInstructions = 200_000, TextPart = 100_000;
    internal const string TooLarge = "is larger than 20 MB.", Empty = "is empty.", Unreadable = "couldn’t be opened. Close it in other programs and try again.",
        InstructionsHelp = "Tell the model how to answer in this project. This applies to every chat here.",
        Nothing = "Add files the model should know: PDFs, documents, notes.",
        ChangedElsewhere = "This project’s text was changed on another device meanwhile. Copy what you typed, then open the project again.",
        NoModel = "Load a model to see how much of this it can read.",
        Search = "Too much to read at once. Oracle picks the best passages for each message, and the model can search the files.",
        Auto = "Too much to read at once. Oracle picks the best passages for each message. This model can’t search the files itself, so answers may miss things.";

    internal static string KindName(string kind) => kind switch
    {
        "pdf" => "PDF", "docx" => "Word", "pptx" => "PowerPoint", "xlsx" => "Excel", "epub" => "E-book", "html" => "Web page", _ => "Text"
    };
    internal static string Size(long bytes) => bytes < 1000 ? $"{bytes} bytes" : bytes < 1_000_000 ? $"{bytes / 1000d:0} KB" : $"{bytes / 1_000_000d:0.0} MB";

    // A Windows text box ends its lines in another way than the other devices.
    internal static string Lines(string text) => text.Replace("\r\n", "\n").Replace('\r', '\n');

    static JsonElement Field(JsonElement row, string key) =>
        row.ValueKind == JsonValueKind.Object && row.TryGetProperty(key, out var value) ? value : default;
    static string Text(JsonElement row, string key, int max) =>
        Field(row, key) is { ValueKind: JsonValueKind.String } value && value.GetString() is { } text && text.Length <= max ? text : "";
    static long Number(JsonElement row, string key) =>
        Field(row, key) is { ValueKind: JsonValueKind.Number } value && value.TryGetInt64(out long number) && number > 0 ? number : 0;

    internal static ProjectFile File(JsonElement row)
    {
        string id = Text(row, "id", 32);
        if (!FileId(id)) throw new JsonException();
        string status = Text(row, "status", 20);
        return new(id, Text(row, "name", 1000) is { Length: > 0 } name ? name : "File", Text(row, "kind", 20), Number(row, "sizeBytes"),
            status is "processing" or "ready" or "empty" ? status : "failed", Text(row, "note", 400));
    }
    internal static bool FileId(string id) => id.Length is >= 8 and <= 32 && id.All(char.IsAsciiHexDigitLower);

    internal static ProjectDetails Read(JsonElement root)
    {
        string id = Text(root, "id", 32);
        // A text that can't be read must never be saved over by an empty one.
        if (!FileId(id) || Field(root, "files") is not { ValueKind: JsonValueKind.Array } list || list.GetArrayLength() > 500 ||
            Field(root, "name").ValueKind != JsonValueKind.String ||
            Field(root, "instructions") is { ValueKind: not (JsonValueKind.String or JsonValueKind.Undefined) }) throw new JsonException();
        var files = list.EnumerateArray().Select(File).ToArray();
        var (line, crowded) = Reads(Field(root, "knowledge"), files);
        return new(id, Field(root, "name").GetString()!, Text(root, "description", int.MaxValue), Text(root, "instructions", int.MaxValue), files, line, crowded);
    }

    // How much of the files the chosen model reads with every message.
    static (string Line, bool Crowded) Reads(JsonElement knowledge, ProjectFile[] files)
    {
        if (!files.Any(file => file.Ready) || knowledge.ValueKind != JsonValueKind.Object) return ("", false);
        long context = Number(knowledge, "contextSize");
        string mode = Text(knowledge, "mode", 20);
        if (context == 0 || mode == "") return (NoModel, false);
        if (mode != "full") return (mode == "search" ? Search : Auto, true);
        double share = Math.Max(1, Math.Round(100d * Number(knowledge, "tokens") / context));
        string model = Text(knowledge, "modelName", 200);
        return ($"Read in full with every message   ·   {share:0} % of {(model.Length > 0 ? model : "the model")}’s context size", false);
    }
}

internal sealed partial class OracleChats
{
    static string ProjectPath(string project, string file = "")
    {
        if (file.Length > 0 && !ProjectFiles.FileId(file)) throw new Notice("Invalid file identifier.");
        return "api/projects/" + Id(project) + (file.Length > 0 ? "/files/" + file : "");
    }

    internal Task<ProjectDetails> ProjectDetails(string id, CancellationToken token) =>
        Request(HttpMethod.Get, ProjectPath(id), null, ProjectFiles.Read, token, 16 << 20, explained: true);

    // Sends only what was changed, and never over a text that another device changed meanwhile.
    internal async Task<ProjectDetails> SaveProject(ProjectDetails before, string name, string description, string instructions, CancellationToken token)
    {
        name = name.Trim(); description = description.Trim(); instructions = ProjectFiles.Lines(instructions);
        if (name.Length is 0 or > ProjectFiles.MaxName) throw new Notice("Give the project a name of up to 200 characters.");
        if (description.Length > ProjectFiles.MaxDescription) throw new Notice("Use up to 2,000 characters for the description.");
        if (instructions.Length > ProjectFiles.MaxInstructions) throw new Notice("Use up to 200,000 characters for the instructions.");
        var change = new Dictionary<string, string>();
        if (name != before.Name.Trim()) change["name"] = name;
        if (description != before.Description.Trim()) change["description"] = description;
        if (instructions != ProjectFiles.Lines(before.Instructions)) change["instructions"] = instructions;
        if (change.Count == 0) return before;
        await ConfirmService(token);
        var now = await ProjectDetails(before.Id, token);
        if (change.ContainsKey("name") && now.Name != before.Name || change.ContainsKey("description") && now.Description != before.Description ||
            change.ContainsKey("instructions") && now.Instructions != before.Instructions) throw new Notice(ProjectFiles.ChangedElsewhere);
        return await Request(HttpMethod.Patch, ProjectPath(before.Id), change, ProjectFiles.Read, token, 16 << 20, explained: true);
    }

    internal async Task<ProjectFile> AddProjectFile(string project, string path, CancellationToken token)
    {
        string name = Path.GetFileName(path);
        byte[] data;
        try
        {
            await using var source = new FileStream(path, FileMode.Open, FileAccess.Read, FileShare.ReadWrite | FileShare.Delete, 1 << 16, FileOptions.Asynchronous);
            if (source.Length > ProjectFiles.MaxBytes) throw new Notice($"“{name}” {ProjectFiles.TooLarge}");
            if (source.Length == 0) throw new Notice($"“{name}” {ProjectFiles.Empty}");
            data = new byte[source.Length];
            await source.ReadExactlyAsync(data, token);
        }
        catch (Exception error) when (error is IOException or UnauthorizedAccessException or NotSupportedException or ArgumentException)
        { throw new Notice($"“{name}” {ProjectFiles.Unreadable}"); }
        await ConfirmService(token);
        // The service reads one file at a time; it may take a slow link to another machine a while.
        return await Request(HttpMethod.Post, ProjectPath(project) + "/files", new { name, data }, ProjectFiles.File, token, seconds: 310, explained: true);
    }

    internal async Task RemoveProjectFile(string project, string file, CancellationToken token)
    {
        await ConfirmService(token);
        if (!await Request(HttpMethod.Delete, ProjectPath(project, file), new { }, root => Flag(root, "ok"), token, explained: true))
            throw new Notice("Oracle did not confirm that the file was removed. Open the project again to check.");
    }

    // The text the model reads, in parts. The service counts whole characters, Windows counts an
    // emoji as two, so where the next part begins is worked out here.
    internal Task<(string Text, long Next, long Total)> ProjectFileText(string project, string file, long offset, CancellationToken token) =>
        Request(HttpMethod.Get, ProjectPath(project, file) + $"/text?offset={offset}&limit={ProjectFiles.TextPart}", null, root =>
        {
            string text = root.GetProperty("text").GetString() ?? "";
            return (text, offset + text.EnumerateRunes().Count(), root.GetProperty("total").GetInt64());
        }, token, explained: true);

    // The original goes to a file of its own beside the target and takes its name only when it is whole.
    internal async Task SaveProjectFile(string project, string file, string target, CancellationToken token)
    {
        string part = target + "." + Guid.NewGuid().ToString("N")[..8] + ".partial", path = ProjectPath(project, file) + "/download";
        using var deadline = CancellationTokenSource.CreateLinkedTokenSource(token, closing);
        deadline.CancelAfter(TimeSpan.FromSeconds(310));
        try
        {
            using var request = new HttpRequestMessage(HttpMethod.Get, path);
            request.Headers.Accept.Add(new MediaTypeWithQualityHeaderValue("application/octet-stream"));
            using var response = await client.SendAsync(request, HttpCompletionOption.ResponseHeadersRead, deadline.Token);
            if (!response.IsSuccessStatusCode) throw await Explained(response, deadline.Token);
            await response.Content.LoadIntoBufferAsync(ProjectFiles.MaxBytes + 1024, deadline.Token);
            await using (var output = new FileStream(part, FileMode.CreateNew, FileAccess.Write, FileShare.None))
                await response.Content.CopyToAsync(output, deadline.Token);
            System.IO.File.Move(part, target, true);
        }
        catch (OperationCanceledException) when (!token.IsCancellationRequested && !closing.IsCancellationRequested)
        { throw new Notice("Oracle took too long. The file was not saved."); }
        catch (HttpRequestException) { throw new Notice("Oracle disconnected. The file was not saved."); }
        catch (Exception error) when (error is IOException or UnauthorizedAccessException)
        { throw new Notice("The file couldn’t be saved there. Choose another folder and try again."); }
        finally { try { System.IO.File.Delete(part); } catch (Exception error) when (error is IOException or UnauthorizedAccessException) { } }
    }
}
