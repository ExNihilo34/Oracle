using OracleWindows;
partial class Tests
{
    static async Task CoordinatorChecks()
    {
        var library = new LibraryCoordinator();
        var wait = new TaskCompletionSource(TaskCreationOptions.RunContinuationsAsynchronously);
        int attempts = 0;
        bool stale = false;
        List<LibraryCoordinator.Request> delivered = [];
        async Task Read(LibraryCoordinator.Request request)
        {
            if (++attempts == 1) await wait.Task;
            if (library.Current(request)) delivered.Add(request);
            else stale = true;
        }
        Task first = library.Refresh(false, true, Read);
        library.Invalidate();
        for (int i = 0; i < 100; i++)
            Verify(first == library.Refresh(i == 10, i != 7, Read), "overlapping library reads share completion");
        wait.SetResult();
        await first.WaitAsync(TimeSpan.FromSeconds(3));
        Verify(attempts == 2 && stale && !library.Running && delivered is [{ Reconnect: true, Quiet: false }], "one fresh trailing read");
        var late = new TaskCompletionSource<int>();
        var visible = new List<int>();
        Task slow = LibraryCoordinator.Deliver(late.Task, visible.Add, _ => visible.Add(-1));
        await LibraryCoordinator.Deliver(Task.FromResult(4), visible.Add, _ => visible.Add(-1));
        Verify(visible is [4] && !slow.IsCompleted, "one slow source does not block library");
        late.SetException(new IOException());
        await slow;
        Verify(visible is [4, -1], "one failed source retains other results");
        await library.Refresh(false, true, Read);
        Verify(attempts == 3 && !library.Running, "coordinator reusable after synchronous completion");
    }
}
