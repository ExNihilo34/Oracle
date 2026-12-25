using System.IO;
using System.Runtime.CompilerServices;
using System.Security.Cryptography;
using System.Text.Json;

namespace OracleWindows;

internal sealed partial class Workspace
{
    // A reference is a digest, never a user-supplied path. Branches get their
    // own copies so deleting one conversation cannot break another.
    const string ImageMarker = "photo-v1:";
    const int MaxPhotoBytes = 3 * 1024 * 1024;
    static string PhotoPath(string chat, string digest) => chat + "." + digest + ".jpg";
    static bool MatchesPhoto(byte[] bytes, string digest) =>
        bytes is [255, 216, 255, ..] && Convert.ToHexString(SHA256.HashData(bytes)) == digest;

    static byte[] ReadPhoto(string chat, string digest)
    {
        using var file = OpenSnapshot(PhotoPath(chat, digest));
        if (file.Length is < 6 or > MaxPhotoBytes) throw new InvalidDataException();
        var bytes = new byte[(int)file.Length];
        file.ReadExactly(bytes);
        if (!MatchesPhoto(bytes, digest)) throw new InvalidDataException();
        return bytes;
    }

    // Loading the sidebar must not expand all photos from all chats into
    // base64. On demand, a missing or changed image gets the UI's existing
    // "Image unavailable" state. Its original reference survives later saves.
    internal sealed class SavedPhoto(string chatFile, string hash)
    {
        internal string Chat { get; } = chatFile;
        internal string Digest { get; } = hash;
        WeakReference<string>? cache;
        internal string Url()
        {
            if (cache != null && cache.TryGetTarget(out var existing)) return existing;
            try
            {
                var data = Privacy.ImagePrefix + Convert.ToBase64String(ReadPhoto(Chat, Digest));
                if (!Privacy.Image(data)) return "";
                cache = new(data);
                return data;
            }
            catch (Exception e) when (e is IOException or InvalidDataException or UnauthorizedAccessException)
            {
                return "";
            }
        }
    }

    static void RestorePhotos(string path, Conversation chat)
    {
        var photos = new Dictionary<string, SavedPhoto>(StringComparer.Ordinal);
        for (int i = 0; i < chat.Turns.Count; i++)
        {
            var turn = chat.Turns[i];
            if (turn.Image is not string marker || !marker.StartsWith(ImageMarker, StringComparison.Ordinal)) continue;
            var hash = marker[ImageMarker.Length..];
            if (turn.Role != "user" || hash.Length != 64 || !hash.All(char.IsAsciiHexDigitUpper))
                throw new InvalidDataException();
            if (!photos.TryGetValue(hash, out var photo)) photos.Add(hash, photo = new SavedPhoto(path, hash));
            chat.Turns[i] = turn with { Image = null, Photo = photo };
        }
        chat.SavedPhotos = [.. photos.Keys];
    }

    static void RetirePhotos(string chat, IEnumerable<string> hashes)
    {
        foreach (var hash in hashes)
        {
            try
            {
                // Never remove an unknown replacement at a former photo path.
                ReadPhoto(chat, hash);
                File.Delete(PhotoPath(chat, hash));
            }
            catch (Exception e) when (e is IOException or InvalidDataException or UnauthorizedAccessException)
            {
                // A missing, linked or inaccessible file must not invalidate an
                // already committed chat update.
            }
        }
    }

    sealed class PhotoPlan
    {
        // Do not keep an extra copy of large images alive just to cache hashes.
        static readonly ConditionalWeakTable<string, string> Digests = new();
        readonly Dictionary<string, string> copies = new(StringComparer.Ordinal);
        readonly string chatFile;
        internal readonly HashSet<string> Keep = new(StringComparer.Ordinal);
        internal readonly byte[] Json;

        static byte[] Decode(string data) => Convert.FromBase64String(data[Privacy.ImagePrefix.Length..]);
        internal PhotoPlan(string path, Conversation chat, CancellationToken token)
        {
            chatFile = path;
            var turns = new List<Turn>(chat.Turns.Count);
            foreach (var turn in chat.Turns)
            {
                token.ThrowIfCancellationRequested();
                string hash;
                if (turn.Photo is { } photo && photo.Chat == path) hash = photo.Digest;
                else if (turn.Image is string data)
                {
                    if (!Privacy.Image(data))
                        throw new Notice("A photo is missing or damaged. Restore it before copying this conversation.");
                    hash = Digests.GetValue(data, static url => Convert.ToHexString(SHA256.HashData(Decode(url))));
                    if (!chat.SavedPhotos.Contains(hash, StringComparer.Ordinal)) copies.TryAdd(hash, data);
                }
                else { turns.Add(turn); continue; }

                Keep.Add(hash);
                turns.Add(turn with { Image = ImageMarker + hash });
            }
            Json = JsonSerializer.SerializeToUtf8Bytes(Snapshot(chat, turns));
        }

        // Called only while owning the chat's revision-checked writer lease.
        // Publish every new image before the JSON can refer to it.
        internal void Publish(List<string> created, CancellationToken token)
        {
            foreach (var (hash, data) in copies)
            {
                token.ThrowIfCancellationRequested();
                var path = PhotoPath(chatFile, hash);
                if (File.Exists(path)) { ReadPhoto(chatFile, hash); continue; }
                var tmp = path + "." + Guid.NewGuid().ToString("N") + ".tmp";
                try
                {
                    using (var file = new FileStream(tmp, FileMode.CreateNew, FileAccess.Write, FileShare.None))
                    {
                        file.Write(Decode(data));
                        file.Flush(true);
                    }
                    File.Move(tmp, path);
                    created.Add(hash);
                }
                finally { if (File.Exists(tmp)) File.Delete(tmp); }
            }
        }
    }
}
