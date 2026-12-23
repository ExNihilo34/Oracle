using System.Diagnostics;
using System.IO;
using System.Net.Http;
using System.Net.ServerSentEvents;
using System.Text.Json;

namespace OracleWindows;

internal sealed record SpeedSample(double TokensPerSecond, double FirstMs, double TotalMs, long PeakBytes, int Tokens);

internal static class SpeedProbe
{
    const int Limit = 96;
    const string Brief = "A mountain observatory is hosting a public night. The doors open at six, and the last " +
        "shuttle departs at ten. The telescope platform has a step-free route from the east entrance. " +
        "Visitors can borrow binoculars and red lights at the desk. White lights disturb night vision. " +
        "A cloud cover forecast is posted at noon. In poor weather the team runs indoor sky tours instead. ";
    const string Garden = "A community garden has two public entrances. The gate by Maple Street has a paved ramp. " +
        "The riverside gate closes before sunset. Visitors can refill bottles at the greenhouse. " +
        "Seeds are available on Saturdays. Plots near the path are reserved for schools. " +
        "Please leave flowers for the bees. Produce marked with a green flag is free to pick. ";
    const string BadStream = "The local engine returned an incomplete or invalid speed test. Try again.";

    internal static byte[] Payload(int workload)
    {
        string prompt = workload switch
        {
            0 => Brief + "Write a welcoming guide for first-time visitors in about 70 words. Return only the guide.",
            1 => "Rewrite all six lines, changing 'closed' to 'open'. Keep the exact wording otherwise. Return only the lines.\n" +
                string.Join("\n", Enumerable.Range(1, 6).Select(n => $"Platform {n} is closed for evening visits from six to ten.")),
            2 => Brief + "Write about 70 words of instructions for the volunteer at the entrance. Return only the instructions.",
            3 => "Write a short description of a glass of water in the morning light.",
            4 => "Replace July with August throughout the following schedule. Keep every line.\n" +
                string.Join("\n", Enumerable.Range(1, 6).Select(n => $"The July {n} rehearsal is at the west theater at noon.")),
            5 => Garden + "Create a short welcome note in 70 words for gardeners visiting for the first time.",
            6 => Garden + "Explain the rules to a school group in 70 words. Return only the explanation.",
            _ => throw new ArgumentOutOfRangeException(nameof(workload))
        };
        return JsonSerializer.SerializeToUtf8Bytes(new
        {
            model = "oracle-local", messages = new[] { new { role = "user", content = prompt } },
            stream = true, stream_options = new { include_usage = true }, temperature = 0, seed = 42,
            max_tokens = Limit, cache_prompt = true, chat_template_kwargs = new { enable_thinking = false }
        });
    }

    internal static async Task<SpeedSample> Measure(LocalServer server, int workload, CancellationToken token)
    {
        token.ThrowIfCancellationRequested();
        int port = server.Port;
        using var deadline = CancellationTokenSource.CreateLinkedTokenSource(token);
        deadline.CancelAfter(TimeSpan.FromMinutes(3));
        using var client = new HttpClient(new HttpClientHandler
        {
            AllowAutoRedirect = false, UseCookies = false, UseProxy = false
        }) { Timeout = Timeout.InfiniteTimeSpan };
        using var request = new HttpRequestMessage(HttpMethod.Post, $"http://127.0.0.1:{port}/v1/chat/completions")
        {
            Content = new ByteArrayContent(Payload(workload))
        };
        request.Content.Headers.ContentType = new("application/json");
        if (!server.OwnsEndpoint() || server.Port != port)
            throw new Notice("The selected local engine is no longer running. Load it again.");

        long peak = server.MemoryBytes ?? 0;
        using var timer = new PeriodicTimer(TimeSpan.FromMilliseconds(100));
        async Task ObserveMemory()
        {
            while (await timer.WaitForNextTickAsync().ConfigureAwait(false))
                peak = Math.Max(peak, server.MemoryBytes ?? 0);
        }
        var monitor = ObserveMemory();
        SpeedSample sample;
        try
        {
            var ct = deadline.Token;
            var clock = Stopwatch.StartNew();
            using var response = await client.SendAsync(request, HttpCompletionOption.ResponseHeadersRead, ct).ConfigureAwait(false);
            if (!response.IsSuccessStatusCode ||
                !string.Equals(response.Content.Headers.ContentType?.MediaType, "text/event-stream", StringComparison.OrdinalIgnoreCase))
                throw new Notice("The local engine could not stream a speed test. Check the model and try again.");
            await using var stream = await response.Content.ReadAsStreamAsync(ct).ConfigureAwait(false);
            sample = await Read(stream, () => clock.Elapsed.TotalMilliseconds, ct).ConfigureAwait(false);
        }
        catch (OperationCanceledException) when (!token.IsCancellationRequested)
        {
            throw new Notice("The local speed test timed out. Try a smaller model.");
        }
        finally
        {
            timer.Dispose();
            await monitor.ConfigureAwait(false);
        }
        token.ThrowIfCancellationRequested();
        peak = Math.Max(peak, server.MemoryBytes ?? 0);
        if (peak == 0) throw new Notice("Couldn’t read the local engine’s memory use.");
        return sample with { PeakBytes = peak };
    }

    // StreamingReply ends at finish_reason. Benchmarks also need the subsequent usage packet.
    internal static async Task<SpeedSample> Read(Stream stream, Func<double> elapsedMs, CancellationToken token)
    {
        int predicted = 0, usage = 0, events = 0;
        double? first = null;
        var visible = new VisibleText();
        var options = new JsonDocumentOptions { MaxDepth = 16, AllowDuplicateProperties = false };
        using var bounded = new LimitedInput(stream);
        try
        {
            await foreach (var item in SseParser.Create(bounded).EnumerateAsync(token).ConfigureAwait(false))
            {
                token.ThrowIfCancellationRequested();
                double now = elapsedMs();
                if (++events > 1024 || item.Data.Length > 65536 || item.EventType == "error") throw new Notice(BadStream);
                if (item.Data == "[DONE]")
                {
                    if (first == null) throw new Notice("The test ended without visible text. Try a non-thinking model.");
                    int tokens = predicted > 0 ? predicted : usage;
                    if (tokens is <= 0 or > Limit || now <= 0 || now < first.Value)
                        throw new Notice("The engine didn’t report a usable token count or duration.");
                    // Always include prefill and any reasoning. Do not mix engine-only rates with wall time.
                    return new SpeedSample(tokens * 1000d / now, first.Value, now, 0, tokens);
                }
                using var packet = JsonDocument.Parse(item.Data, options);
                var root = packet.RootElement;
                if (root.TryGetProperty("error", out var error) && error.ValueKind != JsonValueKind.Null)
                    throw new Notice(BadStream);
                if (root.TryGetProperty("timings", out var timings) && timings.ValueKind == JsonValueKind.Object &&
                    timings.TryGetProperty("predicted_n", out var count)) predicted = count.GetInt32();
                if (root.TryGetProperty("usage", out var counts) && counts.ValueKind == JsonValueKind.Object &&
                    counts.TryGetProperty("completion_tokens", out var total)) usage = total.GetInt32();
                var choices = root.GetProperty("choices");
                if (choices.GetArrayLength() == 0) continue;
                var choice = choices[0];
                if (choices.GetArrayLength() != 1 ||
                    (choice.TryGetProperty("index", out var index) && index.GetInt32() != 0) ||
                    (choice.TryGetProperty("finish_reason", out var reason) && reason.GetString() is not (null or "stop" or "length")))
                    throw new Notice(BadStream);
                if (first == null && choice.TryGetProperty("delta", out var delta) &&
                    delta.TryGetProperty("content", out var content) && content.GetString() is { } text && visible.Feed(text))
                    first = now;
            }
        }
        catch (Exception ex) when (ex is JsonException or InvalidOperationException or KeyNotFoundException or FormatException)
        {
            throw new Notice(BadStream);
        }
        throw new Notice(BadStream);
    }

    // Some templates emit inline reasoning markers split across several deltas.
    sealed class VisibleText
    {
        string pending = "";
        bool thinking;
        public bool Feed(string text)
        {
            var span = (pending + text).AsSpan();
            pending = "";
            while (!span.IsEmpty)
            {
                if (!thinking) span = span.TrimStart();
                string marker = thinking ? "</think>" : "<think>";
                if (thinking)
                {
                    int start = span.IndexOf('<');
                    if (start < 0) return false;
                    span = span[start..];
                }
                if (marker.AsSpan().StartsWith(span, StringComparison.Ordinal) && span.Length < marker.Length)
                {
                    pending = span.ToString();
                    return false;
                }
                if (!span.StartsWith(marker, StringComparison.Ordinal))
                {
                    if (!thinking) return true;
                    span = span[1..];
                    continue;
                }
                thinking = !thinking;
                span = span[marker.Length..];
            }
            return false;
        }
    }

    // Bound even a single unterminated SSE line before the framework parser buffers it.
    sealed class LimitedInput(Stream source) : Stream
    {
        int remaining = 1 << 20;
        public override async ValueTask<int> ReadAsync(Memory<byte> buffer, CancellationToken cancellationToken = default)
        {
            if (remaining == 0) throw new Notice(BadStream);
            int n = await source.ReadAsync(buffer[..Math.Min(buffer.Length, remaining)], cancellationToken).ConfigureAwait(false);
            remaining -= n;
            return n;
        }
        public override Task<int> ReadAsync(byte[] buffer, int offset, int count, CancellationToken token) =>
            ReadAsync(buffer.AsMemory(offset, count), token).AsTask();
        public override bool CanRead => true;
        public override bool CanSeek => false;
        public override bool CanWrite => false;
        public override long Length => throw new NotSupportedException();
        public override long Position { get => throw new NotSupportedException(); set => throw new NotSupportedException(); }
        public override void Flush() { }
        public override int Read(byte[] buffer, int offset, int count) => throw new NotSupportedException();
        public override long Seek(long offset, SeekOrigin origin) => throw new NotSupportedException();
        public override void SetLength(long value) => throw new NotSupportedException();
        public override void Write(byte[] buffer, int offset, int count) => throw new NotSupportedException();
    }
}
