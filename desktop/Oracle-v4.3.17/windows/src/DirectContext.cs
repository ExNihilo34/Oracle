using System.Text;

namespace OracleWindows;

// Estimate locally: the same endpoint also supports non-llama servers and
// remote Java helpers, so never POST a transcript to a separate tokenizer.
internal readonly record struct DirectContext(int Start, int ReplyLimit)
{
    const int Frame = 12, Header = 192, Photo = 1024;
    static int Cost(string text) => Frame + (Encoding.UTF8.GetByteCount(text) + 2) / 3;
    internal static DirectContext Fit(IReadOnlyList<Turn> turns, string system, int size, int requested, int earliest = 0)
    {
        int start = turns.Count - 1;
        int available = size - Header - (system.Length == 0 ? 0 : Cost(system))
            - Cost(turns[start].Text) - (turns[start].Image == null ? 0 : Photo);
        // Never cut the latest prompt, a photo or the instructions in half.
        // Let the actual tokenizer decide borderline cases for this one turn.
        int limit = Math.Clamp(available, 64, requested);
        int budget = available - limit;
        for (int i = start - 1; i >= earliest; i--)
        {
            budget -= Cost(turns[i].Text);
            if (budget < 0) break;
            // Include whole exchanges only. Older photos never leave storage.
            if (turns[i].Role == "user") start = i;
        }
        return new(start, limit);
    }
}
