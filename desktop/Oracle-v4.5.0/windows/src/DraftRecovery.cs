using System.IO;
using System.Runtime.InteropServices;
using System.Security.Cryptography;
using System.Text.Json;

namespace OracleWindows;

// This is separate from the transcript. It has no settings, title, model,
// search permissions, tool requests or automatic send behavior.
internal sealed record RecoveryDraft(Guid Id, string? ServiceId, string ProjectId, bool Fresh,
    int TurnCount, string Text, string? Photo)
{
    static bool ServiceKey(string s) => s.Length is >= 8 and <= 32 && s.All(char.IsAsciiHexDigitLower);

    internal bool Valid() =>
        Id != Guid.Empty && TurnCount >= 0 && Text is { Length: <= 32000 } && !Privacy.Secret(Text) &&
        (Photo == null ? !string.IsNullOrWhiteSpace(Text) : Privacy.Image(Photo)) &&
        ProjectId != null && (ProjectId == "" || ServiceKey(ProjectId)) &&
        (ServiceId == null ? ProjectId == "" : ServiceId == "" ? Fresh : !Fresh && ServiceKey(ServiceId));

    internal static RecoveryDraft? Capture(Conversation chat)
    {
        if (chat.Temporary || chat.Earlier || chat.PendingImage == null && string.IsNullOrWhiteSpace(chat.Draft)) return null;
        var item = new RecoveryDraft(chat.Id, chat.ServiceId, chat.ProjectId,
            chat.ServiceId == "" || chat.ServiceId == null && chat.Revision == null, chat.Turns.Count,
            chat.Draft, chat.PendingImage);
        return item.Valid() ? item : null;
    }

    internal bool Restore(Conversation chat)
    {
        if (chat.Temporary || chat.Earlier || chat.Draft.Length != 0 || chat.PendingImage != null ||
            chat.ServiceId != ServiceId || chat.ProjectId != ProjectId || !Valid()) return false;
        if (ServiceId == null)
        {
            if (Id != chat.Id || Fresh != (chat.Revision == null)) return false;
            // The process may have ended between saving an outgoing message
            // and clearing its draft. Never offer the same send as unsent.
            if (chat.Turns.Skip(TurnCount).Any(t => t.Role == "user" &&
                (t.Text == Text.Trim() || string.IsNullOrWhiteSpace(Text) && Photo != null))) return false;
        }
        chat.Draft = Text;
        chat.PendingImage = Photo;
        return true;
    }
}

internal sealed partial class Workspace
{
    string DraftFile => Path.Combine(folder, "drafts-v1.bin");
    byte[]? draftRevision;
    bool draftsOpened;
    const int DraftLimit = 64 * 1024 * 1024;

    internal RecoveryDraft[] OpenDrafts()
    {
        draftsOpened = false;
        draftRevision = null;
        if (!File.Exists(DraftFile))
        {
            draftsOpened = true;
            return [];
        }
        using var file = OpenSnapshot(DraftFile);
        if (file.Length is < 16 or > DraftLimit) throw new InvalidDataException();
        var bytes = new byte[(int)file.Length];
        file.ReadExactly(bytes);
        var clear = DraftProtection.Transform(bytes, protect: false);
        try
        {
            var drafts = JsonSerializer.Deserialize<RecoveryDraft[]>(clear, ReadOptions)
                ?? throw new InvalidDataException();
            if (drafts.Any(d => d == null || !d.Valid())) throw new InvalidDataException();
            draftRevision = SHA256.HashData(bytes);
            draftsOpened = true;
            return drafts;
        }
        finally { CryptographicOperations.ZeroMemory(clear); }
    }

    internal void StoreDrafts(RecoveryDraft[] entries)
    {
        if (!draftsOpened || entries.Any(d => !d.Valid()))
            throw new Notice("Check the draft for private details or an unsupported photo.");
        if (entries.Length == 0 && draftRevision == null) return;

        using var writer = AcquireWriter(DraftFile);
        if (File.Exists(DraftFile))
        {
            using var current = OpenSnapshot(DraftFile);
            if (draftRevision == null || current.Length > DraftLimit ||
                !SHA256.HashData(current).AsSpan().SequenceEqual(draftRevision))
                throw new Notice("Drafts changed in another window. Your saved copy was left alone.");
        }
        else if (draftRevision != null) throw new Notice("The saved draft file has changed. Check the profile.");
        if (entries.Length == 0)
        {
            File.Delete(DraftFile);
            draftRevision = null;
            return;
        }

        byte[] clear = JsonSerializer.SerializeToUtf8Bytes(entries);
        byte[] sealedBytes;
        try
        {
            if (clear.Length > DraftLimit) throw new Notice("Remove large unsent photos before closing.");
            sealedBytes = DraftProtection.Transform(clear, protect: true);
        }
        finally { CryptographicOperations.ZeroMemory(clear); }
        if (sealedBytes.Length > DraftLimit) throw new Notice("Remove large unsent photos before closing.");
        string temp = DraftFile + "." + Guid.NewGuid().ToString("N") + ".tmp";
        try
        {
            using (var file = new FileStream(temp, FileMode.CreateNew, FileAccess.Write, FileShare.None))
            {
                file.Write(sealedBytes);
                file.Flush(true);
            }
            File.Move(temp, DraftFile, overwrite: draftRevision != null);
            draftRevision = SHA256.HashData(sealedBytes);
        }
        finally { if (File.Exists(temp)) File.Delete(temp); }
    }

    // Windows DPAPI, current account only, without an interactive prompt.
    // Never fall back to a plaintext file if protection is unavailable.
    static class DraftProtection
    {
        [StructLayout(LayoutKind.Sequential)]
        struct Blob { public int Length; public nint Pointer; }

        [DllImport("crypt32.dll", ExactSpelling = true)]
        static extern bool CryptProtectData(ref Blob data, nint description, nint entropy,
            nint reserved, nint prompt, int flags, out Blob result);
        [DllImport("crypt32.dll", ExactSpelling = true)]
        static extern bool CryptUnprotectData(ref Blob data, nint description, nint entropy,
            nint reserved, nint prompt, int flags, out Blob result);
        [DllImport("kernel32.dll", ExactSpelling = true)]
        static extern nint LocalFree(nint memory);

        internal static byte[] Transform(byte[] bytes, bool protect)
        {
            const int NoPrompt = 1;
            if (!OperatingSystem.IsWindows()) throw new PlatformNotSupportedException();
            var pinned = GCHandle.Alloc(bytes, GCHandleType.Pinned);
            var result = new Blob();
            try
            {
                var input = new Blob { Length = bytes.Length, Pointer = pinned.AddrOfPinnedObject() };
                bool ok = protect
                    ? CryptProtectData(ref input, 0, 0, 0, 0, NoPrompt, out result)
                    : CryptUnprotectData(ref input, 0, 0, 0, 0, NoPrompt, out result);
                if (!ok || result.Pointer == 0 || result.Length is < 1 or > DraftLimit)
                    throw new InvalidDataException();
                var output = new byte[result.Length];
                Marshal.Copy(result.Pointer, output, 0, output.Length);
                if (!protect)
                {
                    var zeros = new byte[Math.Min(4096, result.Length)];
                    for (int offset = 0; offset < result.Length; offset += zeros.Length)
                        Marshal.Copy(zeros, 0, result.Pointer + offset, Math.Min(zeros.Length, result.Length - offset));
                }
                return output;
            }
            finally
            {
                if (result.Pointer != 0) LocalFree(result.Pointer);
                pinned.Free();
            }
        }
    }
}
