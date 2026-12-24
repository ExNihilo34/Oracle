using System.Text;
using System.Text.Json;
using OracleWindows;

static partial class Tests
{
    static async Task PrivacyFixes()
    {
        string[] safe = [
            "risk-assessment-template", "task-management app", "disk-partitioning guide", "ask-me-anything",
            "password = input('Password: ')", "token: str = Field()", "const token = getToken()",
            "API_KEY=os.environ['X']", "The secret: use butter", "token = 'a'", "password=getPassword123()",
            "task-management-2026-with-many-layers", "read " + "SK-" + new string('a', 25) + "9",
            "This is a quote: 'a token of appreciation'."
        ];
        foreach (var text in safe)
        {
            Verify(!Privacy.Secret(text) && Privacy.Mask(text) == text, "normal words and source code are safe");
            var filter = new Privacy.ReplyFilter();
            var plain = new StringBuilder();
            foreach (var c in text) plain.Append(filter.Append(c.ToString()));
            Verify(plain.Append(filter.Finish()).ToString() == text, "safe reply passes through one character at a time");
        }

        // Artificial patterns only. No user settings or live endpoint involved.
        string payload = new string('Q', 35) + "2";
        string[] examples = ["sk" + "-" + payload, "gh" + "p_" + payload, "gh" + "u_" + payload,
            "github" + "_pat_" + payload, "AK" + "IA" + new string('A', 16), "Bearer " + payload + "/==",
            "password = '" + payload + "'", "\"client_secret\": \"" + payload + "\"",
            "access_token=" + payload, "Authorization: Bearer " + payload,
            "-----BEGIN " + "PRIVATE KEY-----\n" + payload + "\n-----END PRIVATE KEY-----"];
        var prefix = "Keep this opening sentence and all of its ordinary words. ";
        var suffix = " More text follows. Keep this closing sentence as well.";
        foreach (var example in examples)
        {
            string raw = prefix + example + suffix;
            string cleaned = Privacy.Mask(raw);
            Verify(Privacy.Secret(raw) && !Privacy.Secret(cleaned) && Privacy.Mask(cleaned) == cleaned &&
                cleaned.StartsWith(prefix) && cleaned.EndsWith(suffix) && !cleaned.Contains(payload) &&
                !cleaned.Contains(example), "mask only likely credential and preserve surrounding text");
            for (int i = 0; i <= example.Length; i++)
            {
                var filter = new Privacy.ReplyFilter();
                var first = prefix + example[..i];
                var preview = filter.Append(first);
                var live = Privacy.MaskPreview(first);
                Verify(cleaned.StartsWith(preview, StringComparison.Ordinal) && cleaned.StartsWith(live, StringComparison.Ordinal),
                    "neither pending stream reveals a split credential");
                var all = preview + filter.Append(example[i..] + suffix) + filter.Finish();
                Verify(all == cleaned, "split stream recombines without leaking or duplicating a value");
            }
            var charFilter = new Privacy.ReplyFilter();
            var deltas = new StringBuilder();
            foreach (var c in raw) deltas.Append(charFilter.Append(c.ToString()));
            Verify(deltas.Append(charFilter.Finish()).ToString() == cleaned, "mask survives character-sized events");
        }

        var temporary = Directory.CreateTempSubdirectory("oracle-safe-messages-");
        try
        {
            var workspace = new Workspace(temporary.FullName);
            string message = string.Join('\n', safe);
            string answer = prefix + examples[0] + suffix;
            var chat = new Conversation { Turns = [new("user", message), new("assistant", answer)] };
            await Reject<Notice>(() => workspace.SaveAsync(chat, default), "never persist an unmasked credential");
            chat.Turns[1] = new("assistant", Privacy.Mask(answer));
            await workspace.SaveAsync(chat, default);
            var old = new Workspace(temporary.FullName).History().Single();
            Verify(old.Turns[0].Text == message && old.Turns[1].Text == Privacy.Mask(answer) &&
                !File.ReadAllText(Directory.GetFiles(temporary.FullName, "*.json").Single()).Contains(payload),
                "round-trip safe message and masked reply through disk");
        }
        finally { temporary.Delete(true); }

        string Wire(string text) => "data: " + JsonSerializer.Serialize(new { choices = new[] { new { delta = new { content = text } } } }) + "\n\n";
        foreach (var example in examples)
        {
            var split = example.Length / 2;
            string wire = Wire(prefix + example[..split]) + Wire(example[split..] + suffix) + "data: [DONE]\n\n";
            var parts = new List<string>();
            var parser = new StreamingReply(new("example", "example"), parts.Add);
            using var stream = new MemoryStream(Encoding.UTF8.GetBytes(wire));
            var answer = await parser.ReadAsync(stream, default, TimeSpan.FromSeconds(2));
            Verify(answer == Privacy.Mask(prefix + example + suffix) && answer == string.Concat(parts), "masked direct reply");
        }
    }
}
