using System.IO;
using System.Net.Http;
using System.Text.Json;

namespace OracleWindows;

// A separate GET-only loopback channel. The controller never receives a query,
// a result, a new tool or permission to bypass the screen session lock.
internal sealed class ParallelLookup : IDisposable
{
    readonly HttpClient state;
    readonly Gateway search;
    readonly CancellationTokenSource lifetime = new();
    readonly TimeSpan delay;
    readonly TimeSpan expiry;
    int inFlight;
    int closed;

    internal ParallelLookup(OracleService service, HttpMessageHandler? local = null, HttpMessageHandler? publicWeb = null,
        TimeSpan? pollInterval = null, TimeSpan? queueExpiry = null)
    {
        state = new HttpClient(local ?? new SocketsHttpHandler
        {
            UseCookies = false, UseProxy = false, AllowAutoRedirect = false,
            PooledConnectionLifetime = TimeSpan.FromSeconds(30)
        })
        {
            BaseAddress = service.Root, MaxResponseContentBufferSize = 512, Timeout = TimeSpan.FromSeconds(3)
        };
        search = new Gateway(service.Port, test: publicWeb);
        delay = pollInterval ?? TimeSpan.FromSeconds(1);
        expiry = queueExpiry ?? TimeSpan.FromMinutes(5);
    }

    async Task<bool> Ready(bool queued, CancellationToken token)
    {
        const string unavailable = "Can’t check Workspace permissions. Start the updated Oracle service and try again.";
        try
        {
            var data = await state.GetByteArrayAsync("api/screen/search-state", token);
            using var doc = JsonDocument.Parse(data, new JsonDocumentOptions { MaxDepth = 2, AllowDuplicateProperties = false });
            var root = doc.RootElement;
            if (root.ValueKind != JsonValueKind.Object || root.EnumerateObject().Count() != 3 ||
                !root.TryGetProperty("web", out var web) || !root.TryGetProperty("active", out var active) ||
                !root.TryGetProperty("enabled", out var enabled)) throw new Notice(unavailable);
            var allowed = web.GetBoolean();
            var armed = enabled.GetBoolean();
            var running = active.GetBoolean();
            if (!allowed) throw new Notice("Web search is off. Turn it on in Workspace settings under Tools.");
            if (queued && !armed) throw new Notice("Screen control is off. Use Search now for an independent lookup.");
            return running;
        }
        catch (Exception ex) when (ex is HttpRequestException or JsonException or InvalidOperationException or IOException)
        { throw new Notice(unavailable); }
        catch (OperationCanceledException) when (!token.IsCancellationRequested) { throw new Notice(unavailable); }
    }

    public async Task<Citation[]> Run(string query, bool waitForScreen, CancellationToken token)
    {
        ObjectDisposedException.ThrowIf(Volatile.Read(ref closed) != 0, this);
        if (!Gateway.PublicQuery(query)) throw new Notice("Review your query and remove any private details.");
        if (Interlocked.Exchange(ref inFlight, 1) != 0) throw new Notice("Cancel the pending search before starting another.");
        try
        {
            using var run = CancellationTokenSource.CreateLinkedTokenSource(token, lifetime.Token);
            var ct = run.Token;
            ct.ThrowIfCancellationRequested();
            using (var queue = CancellationTokenSource.CreateLinkedTokenSource(ct))
            {
                queue.CancelAfter(expiry);
                try
                {
                    bool running = await Ready(waitForScreen, queue.Token);
                    if (waitForScreen && running)
                        throw new Notice("Screen control is already running. Use Search now to search alongside it.");
                    while (waitForScreen && !running)
                    {
                        await Task.Delay(delay, queue.Token);
                        running = await Ready(true, queue.Token);
                    }
                    queue.Token.ThrowIfCancellationRequested();
                }
                catch (OperationCanceledException) when (!ct.IsCancellationRequested && queue.IsCancellationRequested)
                { throw new Notice("The queue expired. No search was sent."); }
            }

            ct.ThrowIfCancellationRequested();
            var results = await search.Search(query, ct);
            ct.ThrowIfCancellationRequested();
            return results;
        }
        finally { Volatile.Write(ref inFlight, 0); }
    }

    public void Dispose()
    {
        if (Interlocked.Exchange(ref closed, 1) != 0) return;
        lifetime.Cancel();
        state.Dispose();
        search.Dispose();
        lifetime.Dispose();
    }
}
