namespace OracleWindows;

// All calls and completion callbacks run on the owning dispatcher. A burst of
// refreshes schedules one further pass. Every caller awaits the final pass.
internal sealed class LibraryCoordinator
{
    internal readonly record struct Request(bool Reconnect, bool Quiet, long Version);
    TaskCompletionSource? completion;
    bool queued, reconnect, announce;
    long version;
    public bool Running => completion != null;
    public bool Current(Request request) => request.Version == version;
    public void Invalidate() => version++;

    public Task Refresh(bool check, bool quiet, Func<Request, Task> read)
    {
        queued = true;
        reconnect |= check;
        announce |= !quiet;
        if (completion != null) return completion.Task;
        var done = completion = new(TaskCreationOptions.RunContinuationsAsynchronously);
        _ = Drain(done, read);
        return done.Task;
    }
    async Task Drain(TaskCompletionSource done, Func<Request,Task> read)
    {
        try
        {
            while (queued)
            {
                var next = new Request(reconnect, !announce, version);
                queued = reconnect = announce = false;
                await read(next);
            }
            done.TrySetResult();
        }
        catch (Exception error) { done.TrySetException(error); }
        finally { completion = null; }
    }

    public static async Task Deliver<T>(Task<T> request, Action<T> success, Action<Exception> failed)
    {
        T result;
        try { result = await request; }
        catch (Exception ex) { failed(ex); return; }
        success(result);
    }
}
