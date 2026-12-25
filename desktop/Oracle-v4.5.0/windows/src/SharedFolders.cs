using System.Net.Http;
using System.Text.Json;

namespace OracleWindows;

// A folder Oracle may work in. It can be on this PC, on the machine that keeps the chats, or on
// another paired machine. FromProject: every chat of that project has it.
internal sealed record SharedFolder(string Id, string Name, bool Edit, bool Exists, string Machine, string Path, string[] Projects)
{
    internal string Where => Machine.Length > 0 ? "On " + Machine : Path;
    internal string Access => Edit ? "Read and edit" : "Read only";
}

// What this PC lets Oracle and the paired machines use.
internal sealed record FolderSharing(string Added, bool Shared, bool Lending);

internal sealed partial class OracleChats
{
    // "<folder>" on the machine that keeps the chats, or "<machine>.<folder>" on another one.
    internal static bool FolderId(string value) => value is { Length: >= 8 and <= 65 } && value.Split('.') is { Length: <= 2 } parts &&
        parts.All(part => part is { Length: >= 8 and <= 32 } && part.All(char.IsAsciiHexDigitLower));

    internal Task<SharedFolder[]> SharedFolders(CancellationToken token) =>
        Request(HttpMethod.Get, "api/workfolders", null, root =>
        {
            List<SharedFolder> found = [];
            foreach (var item in Rows(root, 500))
            {
                string id = Field(item, "id");
                // One that can't be shown honestly can't be switched on here.
                string name = Label(item, "name", 200);
                if (!FolderId(id) || name.Length == 0) continue;
                found.Add(new(id, name, Field(item, "access") == "edit",
                    !item.TryGetProperty("exists", out var exists) || exists.ValueKind != JsonValueKind.False,
                    Label(item, "machine", 120), Label(item, "path", 1000),
                    item.TryGetProperty("projects", out var projects) && projects.ValueKind == JsonValueKind.Array
                        ? Rows(projects, 1000).Where(p => p.ValueKind == JsonValueKind.String).Select(p => p.GetString()!).ToArray() : []));
            }
            return found.ToArray();
        }, token);

    static string[] FoldersIn(JsonElement root) =>
        root.TryGetProperty("folders", out var list) && list.ValueKind == JsonValueKind.Array
            ? Rows(list, 500).Select(item => item.GetString() ?? "").ToArray() : [];

    internal Task<string[]> ChatFolders(string id, CancellationToken token) =>
        Request(HttpMethod.Get, "api/chats/" + Id(id), null, root =>
            Text(root, "id") == id ? FoldersIn(root) : throw new Notice(Changed), token, MaxChatBytes);

    // Exactly these folders on. `before` is what the person saw: a change made on another device
    // in the meantime is shown first, never overwritten.
    internal async Task<OracleChat> SetFolders(string id, string[] before, string[] folders, CancellationToken token)
    {
        string path = "api/chats/" + Id(id);
        if (!folders.All(FolderId)) throw new Notice("Invalid folder identifier.");
        await ConfirmService(token);
        await CheckTools(id, false, false, null, token);
        var now = await Request(HttpMethod.Get, path, null, root => (Ready(root, id, true), FoldersIn(root)), token, MaxChatBytes);
        if (now.Item1.Screen) throw new Notice("Clear this chat’s tool permissions before choosing folders.");
        if (!now.Item2.ToHashSet().SetEquals(before)) throw new Notice("This chat’s folders changed on another device. Open Folders again.");
        return await Request(HttpMethod.Patch, path, new { folders }, root =>
            FoldersIn(root).ToHashSet().SetEquals(folders) ? ReadChat(root, id) :
                throw new Notice("Oracle couldn’t switch on every folder. Open Folders again to check them."), token, MaxChatBytes);
    }

    // Six random bytes, written by the service.
    internal static bool ChangeId(string value) => value is { Length: 12 } && value.All(char.IsAsciiHexDigitLower);

    // Puts a file back as it was. The service refuses when it was changed again since, and says why.
    internal async Task Undo(string change, CancellationToken token)
    {
        if (!ChangeId(change)) throw new Notice("This change can’t be undone.");
        await ConfirmService(token);
        try
        {
            if (!await Request(HttpMethod.Post, "api/workfolders/changes/" + change + "/undo", new { }, root => Flag(root, "ok"), token))
                throw new Notice("Oracle couldn’t confirm the undo. Check the file.");
        }
        catch (Notice refused) when (refused.Message == Rejected(409).Message)
        { throw new Notice("Not undone: the file was changed again since, or something else has its name now."); }
        catch (Notice refused) when (refused.Message == Rejected(404).Message)
        { throw new Notice("Oracle doesn’t have the earlier version any more. It keeps them for 7 days."); }
    }

    // How much the model thinks in this chat. "auto" is the model's own setting.
    internal async Task<string> SetEffort(string id, string level, CancellationToken token)
    {
        if (!ThinkingLevels.All.Contains(level)) throw new Notice("Unknown thinking level.");
        await ConfirmService(token);
        string now = await Request(HttpMethod.Patch, "api/chats/" + Id(id), new { effort = level },
            root => Text(root, "id") == id ? ThinkingLevels.Read(root) : throw new Notice(Changed), token, MaxChatBytes);
        return now == level ? now : throw new Notice("Oracle kept the previous thinking level.");
    }

    // Shows another kept version, with the conversation that followed it.
    internal async Task<OracleChat> ShowVersion(string id, MessageVersion from, int index, CancellationToken token)
    {
        string path = "api/chats/" + Id(id);
        if (index < 0 || index >= from.Count) throw new Notice("There is no such version.");
        await ConfirmService(token);
        await Request(HttpMethod.Get, path, null, root => Ready(root, id, true), token, MaxChatBytes);
        return await Request(HttpMethod.Post, path + "/messages/" + MessageId(from.MessageId) + "/version", new { version = index },
            root => ReadChat(root, id), token, MaxChatBytes);
    }

    // The last reply again, by the service, which keeps the earlier one as a version. One submission.
    internal async Task Regenerate(string id, string? expectedModel, Func<CancellationToken, Task>? verifyDestination, CancellationToken token)
    {
        string path = "api/chats/" + Id(id);
        await ConfirmService(token);
        await CheckTools(id, false, false, expectedModel, token);
        var (state, role) = await Request(HttpMethod.Get, path, null, root =>
        {
            var ready = Ready(root, id, true);
            return (ready, ready.Count == 0 ? "" : Text(root.GetProperty("messages")[ready.Count - 1], "role"));
        }, token, MaxChatBytes);
        if (state.Web || state.Screen) throw new Notice("Clear this chat’s tool permissions before trying again.");
        if (role != "assistant") throw new Notice(Changed);
        if (verifyDestination != null) await verifyDestination(token);
        bool started = await Request(HttpMethod.Post, path + "/regenerate", new { messageId = MessageId(state.Last) },
            root => SafeMessageId(Text(root, "assistantId")), token, 8 << 20);
        if (!started) throw new Notice("Oracle couldn’t confirm this. Press F5 to check the chat before trying again.");
    }
}

internal sealed partial class MachineLinks
{
    static FolderSharing Folders(JsonElement root, string added) => new(added,
        Field(root, "shareFolders").ValueKind == JsonValueKind.True, Field(root, "lending").ValueKind == JsonValueKind.True);

    internal async Task<FolderSharing> FolderState(CancellationToken token)
    {
        using var doc = await Request(HttpMethod.Get, "api/reach", null, 12, token).ConfigureAwait(false);
        return Folders(doc.RootElement, "");
    }

    // Always a folder on this PC, also while this PC shows another machine's chats. `share` lets
    // the paired machines work in the folders of this PC, and is asked about in the sheet.
    internal async Task<FolderSharing> AddFolder(string path, bool edit, bool share, CancellationToken token)
    {
        if (path is not { Length: > 0 and <= 1000 } || path.Any(char.IsControl)) throw new Notice("Choose a folder on this PC.");
        if (share)
        {
            using var settings = await Change(HttpMethod.Put, "api/settings", new { shareFolders = true }, 15, token).ConfigureAwait(false);
            if (Field(settings.RootElement, "shareFolders").ValueKind != JsonValueKind.True)
                throw new Notice("Oracle kept this PC’s folders private.");
        }
        string id;
        using (var doc = await Change(HttpMethod.Post, "api/reach/folders", new { path, access = edit ? "edit" : "read" }, 15, token).ConfigureAwait(false))
            id = Text(doc.RootElement, "id");
        if (!OracleChats.FolderId(id)) throw new Notice(Invalid);
        using var state = await Request(HttpMethod.Get, "api/reach", null, 12, token).ConfigureAwait(false);
        return Folders(state.RootElement, id);
    }
}
