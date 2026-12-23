using System.Buffers;
using System.IO;
using System.Text;
using System.Text.Json;

namespace OracleWindows;

// One completion per instance. SSE framing follows WHATWG HTML 9.2.5–6.
// This is a POST, so an interrupted request must never reconnect or replay.
internal sealed class StreamingReply(Model model, Action<string> progress)
{
    internal const int MaxEventBytes = 1_048_576;
    const int MaxStreamBytes = 32 * 1024 * 1024, MaxText = 1_000_000;
    readonly ArrayBufferWriter<byte> line = new(1024), data = new(1024);
    readonly StringBuilder answer = new();
    bool firstLine = true, afterCR, errorEvent, complete;
    string pending = "";
    int events;
    internal bool Truncated { get; private set; }

    internal async Task<string> ReadAsync(Stream stream, CancellationToken token, TimeSpan idle)
    {
        var bytes = new byte[8192];
        int total = 0;
        using var timeout = CancellationTokenSource.CreateLinkedTokenSource(token);
        try
        {
            while (!complete)
            {
                token.ThrowIfCancellationRequested();
                timeout.CancelAfter(idle);
                int count = await stream.ReadAsync(bytes.AsMemory(), timeout.Token).ConfigureAwait(false);
                timeout.Token.ThrowIfCancellationRequested();
                if (count == 0) break; // An event without its closing blank line is not dispatched.
                if ((total += count) > MaxStreamBytes) throw new Notice("The reply exceeded the streaming limit.");
                Feed(bytes.AsSpan(0, count), token);
            }
        }
        catch (OperationCanceledException) when (!token.IsCancellationRequested && timeout.IsCancellationRequested)
        {
            throw new Notice("The model stopped responding. Check the server, then retry your message.");
        }
        return Finish(token);
    }
    internal string ReadJson(ReadOnlyMemory<byte> bytes, CancellationToken token)
    {
        token.ThrowIfCancellationRequested();
        if (bytes.Span.StartsWith(Encoding.UTF8.Preamble)) bytes = bytes[3..];
        Packet(bytes, false);
        return Finish(token);
    }
    void Feed(ReadOnlySpan<byte> input, CancellationToken token)
    {
        // Split on ASCII delimiters before decoding, including when a UTF-8
        // character or the CRLF pair straddles two network reads.
        while (input.Length > 0 && !complete)
        {
            if (afterCR && input[0] == '\n')
            {
                afterCR = false;
                input = input[1..];
                continue;
            }
            afterCR = false;
            int separator = input.IndexOfAny((byte)'\r', (byte)'\n');
            int length = separator < 0 ? input.Length : separator;
            if (line.WrittenCount + length > MaxEventBytes) throw new Notice("A reply line was too large.");
            if (length > 0) line.Write(input[..length]);
            if (separator < 0) return;
            token.ThrowIfCancellationRequested();
            afterCR = input[separator] == '\r';
            input = input[(separator + 1)..];
            Line(line.WrittenSpan);
            line.Clear();
        }
    }
    void Line(ReadOnlySpan<byte> row)
    {
        if (firstLine && row.StartsWith(Encoding.UTF8.Preamble)) row = row[3..];
        firstLine = false;
        if (row.IsEmpty)
        {
            if (errorEvent) throw new Notice("The model interrupted this answer. Check model availability and retry.");
            if (data.WrittenCount > 0)
            {
                if (++events > 100_000) throw new Notice("The model sent too many stream events.");
                var payload = data.WrittenMemory[..^1];
                if (payload.Span.SequenceEqual("[DONE]"u8)) complete = true;
                else if (!payload.IsEmpty) Packet(payload, true);
                data.Clear();
            }
            errorEvent = false;
            return;
        }
        if (row[0] == ':') return;
        int separator = row.IndexOf((byte)':');
        var field = separator < 0 ? row : row[..separator];
        var value = separator < 0 ? ReadOnlySpan<byte>.Empty : row[(separator + 1)..];
        if (value.Length > 0 && value[0] == ' ') value = value[1..];
        if (field.SequenceEqual("event"u8)) errorEvent = value.SequenceEqual("error"u8);
        if (!field.SequenceEqual("data"u8)) return;
        if (data.WrittenCount + value.Length + 1 > MaxEventBytes) throw new Notice("A reply event was too large.");
        data.Write(value);
        data.Write("\n"u8);
    }
    static JsonElement Field(JsonElement parent, string name) =>
        parent.ValueKind == JsonValueKind.Object && parent.TryGetProperty(name, out var value) ? value : default;
    static string Text(JsonElement value) => value.ValueKind switch
    {
        JsonValueKind.String => value.GetString()!,
        JsonValueKind.Undefined or JsonValueKind.Null => "",
        _ => throw new JsonException()
    };
    void Packet(ReadOnlyMemory<byte> bytes, bool stream)
    {
        // Dispose the DOM before reusing the event buffer. Only displayable
        // content from choice zero can reach the chat or the progress callback.
        using var document = JsonDocument.Parse(bytes, new JsonDocumentOptions { MaxDepth = 32, AllowDuplicateProperties = false });
        var packet = document.RootElement;
        if (packet.ValueKind != JsonValueKind.Object) throw new JsonException();
        if (Field(packet, "error").ValueKind is not (JsonValueKind.Undefined or JsonValueKind.Null))
            throw new Notice("The model reported an error. Check its context size and retry.");
        string reported = Text(Field(packet, "model"));
        // Oracle Java identifies helpers as model@peer. Its transport sends
        // only the inner model ID to the explicitly selected peer.
        if (reported.Length > 0 && reported != model.Id &&
            !(model.Remote && model.Id.IndexOf('@') is > 0 && reported == model.Id[..model.Id.IndexOf('@')]))
            throw new Notice("The server answered with a different model. Refresh and select the intended model.");
        var choices = Field(packet, "choices");
        if (choices.ValueKind != JsonValueKind.Array) throw new JsonException();
        if (choices.GetArrayLength() == 0) return; // Optional usage-only packet.
        var choice = choices[0];
        var index = Field(choice, "index");
        if (choices.GetArrayLength() != 1 || choice.ValueKind != JsonValueKind.Object ||
            (index.ValueKind != JsonValueKind.Undefined && (index.ValueKind != JsonValueKind.Number || !index.TryGetInt32(out var i) || i != 0)))
            throw new Notice("The server returned an unexpected choice. Request one answer at a time.");
        var part = Field(choice, stream ? "delta" : "message");
        if (Text(Field(part, "role")) is not ("" or "assistant")) throw new JsonException();
        var reason = Text(Field(choice, "finish_reason"));
        switch (reason)
        {
            case "": break;
            case "stop": complete = true; break;
            case "length": Truncated = true; complete = true; break;
            case "tool_calls" or "function_call": throw new Notice("This answer requires a tool. Open Models & tools to check model permissions.");
            case "content_filter": throw new Notice("The model declined to return this answer.");
            default: throw new Notice("The model could not finish its answer. Try a shorter prompt.");
        }
        var piece = Text(Field(part, "content"));
        if (piece.Length > 0) Append(piece);
        if (!stream) complete = true;
    }
    void Append(string piece)
    {
        if (answer.Length + piece.Length > MaxText) throw new Notice("The reply exceeded the text limit.");
        // Hold a short suffix until the next deltas arrive. A credential marker
        // split across events must be detected before its value is displayed.
        var batch = pending + piece;
        if (Privacy.Secret(batch)) throw new Notice("This reply may contain private credentials and was stopped.");
        answer.Append(piece);
        if (batch.Length <= 48) { pending = batch; return; }
        int cut = batch.Length - 32;
        if (char.IsHighSurrogate(batch[cut - 1])) cut--;
        progress(batch[..cut]);
        pending = batch[cut..];
    }
    string Finish(CancellationToken token)
    {
        token.ThrowIfCancellationRequested();
        if (!complete) throw new Notice("The connection ended before the answer finished. Retry when the model is ready.");
        var result = answer.ToString();
        if (string.IsNullOrWhiteSpace(result)) throw new Notice("No answer text arrived. Increase the reply limit or try another model.");
        if (Privacy.Secret(result)) throw new Notice("This reply may contain private credentials and was stopped.");
        if (pending.Length > 0) progress(pending);
        token.ThrowIfCancellationRequested();
        return result;
    }
}
