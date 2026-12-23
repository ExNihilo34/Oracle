using System.Text;
using System.Text.Json;
using OracleWindows;

// In-memory SSE only. Advancing the clock per event makes latency checks deterministic.
internal static class SpeedProbeTests
{
    static void Check(bool condition, string name)
    {
        if (!condition) throw new Exception("Speed test failed: " + name);
    }

    static async Task<SpeedSample> Sample(string sse, int slice = 4096, CancellationToken token = default)
    {
        using var bytes = new Pieces(Encoding.UTF8.GetBytes(sse), slice);
        int elapsed = 0;
        return await SpeedProbe.Read(bytes, () => elapsed += 100, token);
    }

    sealed class Pieces(byte[] data, int slice) : MemoryStream(data)
    {
        public override ValueTask<int> ReadAsync(Memory<byte> buffer, CancellationToken cancellationToken = default) =>
            base.ReadAsync(buffer[..Math.Min(buffer.Length, slice)], cancellationToken);
    }

    public static async Task Run()
    {
        string Prompt(int workload)
        {
            var bytes = SpeedProbe.Payload(workload);
            Check(bytes.SequenceEqual(SpeedProbe.Payload(workload)), "repeatable synthetic input");
            using var body = JsonDocument.Parse(bytes);
            var root = body.RootElement;
            Check(root.GetProperty("model").GetString() == "oracle-local" && root.GetProperty("stream").GetBoolean() &&
                root.GetProperty("stream_options").GetProperty("include_usage").GetBoolean() &&
                root.GetProperty("max_tokens").GetInt32() is >= 64 and <= 100 &&
                root.GetProperty("temperature").GetDouble() == 0 && root.GetProperty("cache_prompt").GetBoolean() &&
                !root.GetProperty("chat_template_kwargs").GetProperty("enable_thinking").GetBoolean(),
                "streaming request uses fixed decode settings and requests usage");
            var messages = root.GetProperty("messages");
            Check(messages.GetArrayLength() == 1 && messages[0].GetProperty("role").GetString() == "user",
                "one synthetic task with no prior messages");
            return messages[0].GetProperty("content").GetString()!;
        }
        string typical = Prompt(0), edits = Prompt(1), reuse = Prompt(2);
        Check(typical != reuse && reuse.StartsWith(typical[..300], StringComparison.Ordinal) &&
            edits.Contains("Platform 1") && edits.Contains("Platform 6"), "distinct tasks and shared prefix");

        Check(Enumerable.Range(0, 7).Select(Prompt).Distinct().Count() == 7 &&
            Prompt(6).StartsWith(Prompt(5)[..300], StringComparison.Ordinal), "separate warmup and second task order");

        static string Data(string text) => "data: " + text + "\r\n\r\n";
        static string Text(string content) => Data(JsonSerializer.Serialize(new { choices = new[] { new { delta = new { content } } } }));
        var done = Data("[DONE]");
        var usage = Data("""{"choices":[],"usage":{"completion_tokens":60}}""");
        var finish = Data("""{"choices":[{"delta":{},"finish_reason":"length"}],"timings":{"predicted_n":72,"predicted_per_second":500}}""");
        var hidden = Data("""{"choices":[{"delta":{"reasoning_content":"invisible"}}]}""");
        var visible = Text("Étoile");
        var sample = await Sample("\uFEFF: comment\r\n\r\n" + hidden + Text(" ") + Text("<thi") + Text("nk>thought") +
            Text("</th") + Text("ink>\n") + visible + finish + usage + done, 1);
        Check(sample.FirstMs == 700 && sample.TotalMs == 1000 && sample.Tokens == 72 && sample.TokensPerSecond == 72,
            "ignore reasoning and whitespace, use actual engine tokens divided by the full request duration");

        var late = await Sample(visible + Data("""{"choices":[{"delta":{},"finish_reason":"stop"}]}""") + usage + done);
        Check(late.Tokens == 60 && late.FirstMs == 100 && late.TotalMs == 400 && late.TokensPerSecond == 150,
            "read usage after the last answer delta without counting SSE packets as tokens");

        foreach (var broken in new[]
        {
            visible + done, hidden + usage + done, Text("<think>unfinished") + usage + done,
            visible + usage, visible + usage + "data: [DONE]\n", Data("not JSON") + done,
            visible + Data("""{"choices":[],"usage":{"completion_tokens":0}}""") + done,
            visible + Data("""{"choices":[],"error":{"message":"failure"}}""") + usage + done,
            visible + Data("""{"choices":[{"finish_reason":"tool_calls"}]}""") + usage + done,
            visible + Data("""{"choices":[],"usage":{"completion_tokens":1,"completion_tokens":2}}""") + done,
            new string('x', (1 << 20) + 1) + "\n\n" + visible + usage + done
        })
        {
            try { await Sample(broken); throw new Exception("Invalid benchmark generated a score."); }
            catch (Notice) { }
        }
        using var idle = new LocalServer();
        try { await SpeedProbe.Measure(idle, 0, default); throw new Exception("Unowned engine accepted."); }
        catch (Notice) { }
        using var cancelled = new CancellationTokenSource();
        cancelled.Cancel();
        try { await Sample(visible + finish + done, 1, cancelled.Token); throw new Exception("Canceled benchmark completed."); }
        catch (OperationCanceledException) { }
        Console.WriteLine("Speed benchmark stream checks passed.");
    }
}
