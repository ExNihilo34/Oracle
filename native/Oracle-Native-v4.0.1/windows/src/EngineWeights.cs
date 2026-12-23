using System.Buffers.Binary;
using System.IO;
using System.Text.RegularExpressions;

namespace OracleWindows;

// Index files by name and size. Before listing installed weights or launching
// a selection, check the fixed header of every part without mapping tensors.
internal static partial class EngineWeights
{
    [GeneratedRegex(@"^(.*-)([0-9]{5})-of-([0-9]{5})\.gguf$", RegexOptions.IgnoreCase | RegexOptions.CultureInvariant)]
    private static partial Regex Shard();
    [GeneratedRegex(@"(?:^|[-_./])(?:mmproj|projector)(?:[-_.]|$)", RegexOptions.IgnoreCase | RegexOptions.CultureInvariant)]
    private static partial Regex Vision();
    [GeneratedRegex(@"(?:embed|rerank|adapter|ggml-vocab|(?:^|[-_.])(?:lora|mtp|draft)(?:[-_.]|$))", RegexOptions.IgnoreCase | RegexOptions.CultureInvariant)]
    private static partial Regex Other();
    internal static bool IsVision(string path) => Vision().IsMatch(Path.GetFileName(path));
    internal static bool IsChat(string path)
    {
        var name = Path.GetFileName(path);
        if (IsVision(path) || Other().IsMatch(name)) return false;
        var shard = Shard().Match(name);
        return !shard.Success || shard.Groups[2].Value == "00001";
    }

    static bool Header(FileInfo file)
    {
        using var stream = new FileStream(file.FullName, FileMode.Open, FileAccess.Read, FileShare.Read, 1, FileOptions.RandomAccess);
        Span<byte> header = stackalloc byte[24];
        if (stream.Length != file.Length || stream.Length < 64) return false;
        stream.ReadExactly(header);
        if (!header[..4].SequenceEqual("GGUF"u8)) return false;
        uint version = BinaryPrimitives.ReadUInt32LittleEndian(header[4..]);
        long tensors = BinaryPrimitives.ReadInt64LittleEndian(header[8..]);
        long metadata = BinaryPrimitives.ReadInt64LittleEndian(header[16..]);
        // Lower bounds for the descriptor tables only. llama.cpp validates
        // the complete format and model compatibility when the user loads it.
        return version is 2 or 3 && tensors > 0 && tensors <= (stream.Length - 24) / 24 &&
            metadata >= 0 && metadata <= (stream.Length - 24 - tensors * 24) / 12;
    }
    internal static bool Measure(string path, bool verify, out long bytes, out int parts,
        CancellationToken token = default, IReadOnlySet<string>? listed = null)
    {
        bytes = 0; parts = 1;
        if (!path.EndsWith(".gguf", StringComparison.OrdinalIgnoreCase)) return false;
        var match = Shard().Match(Path.GetFileName(path));
        if (match.Success)
        {
            parts = int.Parse(match.Groups[3].Value);
            if (match.Groups[2].Value != "00001" || parts is < 1 or > 256) return false;
        }
        try
        {
            for (int i = 1; i <= parts; i++)
            {
                token.ThrowIfCancellationRequested();
                var name = i == 1 ? path : Path.Combine(Path.GetDirectoryName(path)!,
                    $"{match.Groups[1].Value}{i:00000}-of-{parts:00000}.gguf");
                if (listed != null && !listed.Contains(name)) return false;
                var info = new FileInfo(name);
                if (!info.Exists || (info.Attributes & (FileAttributes.Offline | FileAttributes.ReparsePoint)) != 0 ||
                    info.Length == 0 || (verify && !Header(info))) return false;
                bytes = checked(bytes + info.Length);
            }
            return true;
        }
        catch (Exception e) when (e is IOException or UnauthorizedAccessException or OverflowException) { return false; }
    }
    internal static void Require(string model, string? projector, CancellationToken token)
    {
        if (!IsChat(model) || !Measure(model, true, out _, out _, token))
            throw new Notice("Choose a complete chat model in GGUF v2 or v3 format. For split downloads, select part 00001 and keep all parts together.");
        if (projector != null && !Measure(projector, true, out _, out _, token))
            throw new Notice("The vision file is incomplete or unreadable. Try text only or replace the matching projector.");
    }
}
