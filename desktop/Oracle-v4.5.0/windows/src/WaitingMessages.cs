using System.Net.Http;
using System.Text.Json;

namespace OracleWindows;

// A message written while Oracle is still replying. The service keeps it with the chat and sends it
// when the reply ends, so it also shows, and can be changed, on the Mac and the phone.
internal sealed record WaitingMessage(string Id, string Text, bool Photo);

internal sealed partial class OracleChats
{
    const string QueueUnconfirmed = "Oracle couldn’t confirm this. Press F5 to check the waiting messages before trying again.";

    static WaitingMessage[] WaitingIn(JsonElement root)
    {
        if (!root.TryGetProperty("queue", out var queue)) return [];
        List<WaitingMessage> found = [];
        foreach (var item in Rows(queue, 50))
        {
            string id = Field(item, "id"), text = Field(item, "content");
            if (!SafeMessageId(id)) continue;
            if (text.Length > 32000) text = "[Long message]";
            else if (Privacy.Secret(text)) text = "[Sensitive message hidden]";
            found.Add(new(id, text, item.TryGetProperty("images", out var images) &&
                images.ValueKind == JsonValueKind.Array && images.GetArrayLength() != 0));
        }
        return [.. found];
    }

    // Exactly one submission, like Send. A reply that uses web or screen access would hand that
    // access on to the next message, so such a message has to wait in the draft instead.
    internal async Task<WaitingMessage[]> Queue(string id, string text, string? image, CancellationToken token)
    {
        string path = "api/chats/" + Id(id);
        if (image != null && !Privacy.Image(image)) throw new Notice("Use a local JPEG.");
        if (text == null || text.Length > 1_000_000 || Privacy.Secret(text) ||
            string.IsNullOrWhiteSpace(text) && image == null) throw new Notice("Enter a message without credentials.");
        await ConfirmService(token);
        await CheckTools(id, false, false, null, token);
        var chat = await Chat(id, token);
        if (chat.Web || chat.Screen)
            throw new Notice("This reply uses web or screen access. Send your next message when it ends.");
        object body = image == null ? new { content = text } : new { content = text, images = new[] { image } };
        return await Request(HttpMethod.Post, path + "/queue", body, WaitingIn, token, MaxChatBytes);
    }

    // Returns what still waits. The message is taken out only if it was waiting a moment ago, so a
    // message that has just been sent isn't put back into the draft as if it were unsent.
    internal async Task<WaitingMessage[]> TakeBack(string id, WaitingMessage message, CancellationToken token)
    {
        string path = "api/chats/" + Id(id);
        await ConfirmService(token);
        if (!(await Chat(id, token)).Waiting.Contains(message))
            throw new Notice("This message was already sent or changed.");
        var left = await Request(HttpMethod.Delete, path + "/queue/" + MessageId(message.Id), new { }, WaitingIn, token, MaxChatBytes);
        return left.All(item => item.Id != message.Id) ? left : throw new Notice(QueueUnconfirmed);
    }

    // After Stop or an error the service keeps the messages until someone sends them.
    internal async Task SendWaiting(string id, WaitingMessage message, CancellationToken token)
    {
        string path = "api/chats/" + Id(id);
        await ConfirmService(token);
        await CheckTools(id, false, false, null, token);
        var chat = await Chat(id, token);
        if (chat.Pending) throw new Notice("Wait for the current service reply or stop it first.");
        if (chat.Web || chat.Screen) throw new Notice("Clear this chat’s tool permissions before sending.");
        if (!chat.Waiting.Contains(message)) throw new Notice("This message was already sent or changed.");
        bool sent = await Request(HttpMethod.Post, path + "/queue/" + MessageId(message.Id) + "/send", new { },
            root => SafeMessageId(Text(root, "assistantId")), token, 8 << 20);
        if (!sent) throw new Notice(QueueUnconfirmed);
    }
}
