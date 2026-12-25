using System.Windows;
using System.Windows.Threading;

namespace OracleWindows;

public partial class MainWindow
{
    readonly DispatcherTimer recoveryTimer = new(DispatcherPriority.Background) { Interval = TimeSpan.FromSeconds(3) };
    readonly List<RecoveryDraft> waitingForService = [];
    RecoveryDraft[] lastCheckpoint = [];
    Task? recoveryWrite;
    bool recoveryReady, applyingDrafts, recoveryQueued, recoveryFailed;

    async void InitializeRecovery()
    {
        if (Application.Current is not App { LayoutOnly: false, Inspecting: false }) return;
        RecoveryDraft[] saved;
        try { saved = await Task.Run(db.OpenDrafts); }
        catch (Exception)
        {
            if (!exiting) SetStatus("Oracle couldn't open saved drafts. Keep unsent work open and check the local profile.", true);
            return;
        }
        if (exiting) return;

        lastCheckpoint = saved;
        foreach (var draft in saved)
        {
            if (draft.ServiceId != null || draft.Fresh)
            {
                waitingForService.Add(draft);
                continue;
            }
            var local = history.FirstOrDefault(c => !c.Earlier && c.Id == draft.Id);
            if (local != null && draft.Restore(local)) ShowRestoredDraft(local);
        }

        recoveryReady = true;
        ResumeSharedDrafts();
        if (saved.Length > 0) RenderHistory();
        // A regular tick also covers continuous typing and photo-only drafts.
        Draft.TextChanged += (_, _) =>
        {
            if (Draft.Text.Length == 0 && recoveryReady)
                _ = Dispatcher.InvokeAsync(CheckpointDrafts, DispatcherPriority.Background);
        };
        recoveryTimer.Tick += (_, _) => CheckpointDrafts();
        recoveryTimer.Start();
    }

    void ShowRestoredDraft(Conversation chat)
    {
        if (chat != current || Draft.Text.Length != 0) return;
        Draft.Text = chat.Draft;
        Draft.CaretIndex = Draft.Text.Length;
        DisplayImage();
        Controls();
    }

    void ResumeSharedDrafts()
    {
        if (!recoveryReady || applyingDrafts || exiting || waitingForService.Count == 0) return;
        applyingDrafts = true;
        try
        {
            foreach (var item in waitingForService.ToArray())
            {
                if (item.ServiceId is { Length: > 0 } id)
                {
                    if (!shared.TryGetValue(id, out var chat) || item.ProjectId != chat.ProjectId) continue;
                    if (item.Restore(chat)) ShowRestoredDraft(chat);
                    // An edit made since launch takes priority.
                    waitingForService.Remove(item);
                    continue;
                }
                // A new direct message must never land in a service composer,
                // nor a project draft in a general conversation.
                if (item.ServiceId == null && history.Any(c => c.Id == item.Id && !c.Earlier))
                {
                    waitingForService.Remove(item);
                    continue;
                }
                if (item.ProjectId != "" && !projects.Any(p => p.Id == item.ProjectId)) continue;
                if (Busy || OnPage || current.Temporary || current.Earlier || current.Archived ||
                    current.Turns.Count != 0 || current.Revision != null || current.ServiceId is { Length: > 0 } ||
                    current.PendingImage != null || current.Draft.Length != 0 || Draft.Text.Length != 0) continue;
                var fresh = new Conversation
                {
                    Id = item.Id,
                    ServiceId = item.ServiceId,
                    ProjectId = item.ProjectId,
                    ProjectName = ProjectName(item.ProjectId),
                    Search = false
                };
                if (!item.Restore(fresh)) continue;
                OpenConversation(fresh);
                if (current == fresh)
                {
                    waitingForService.Remove(item);
                    if (!UsingService && !connected && !readingModels && Selected == null) _ = ReadModels();
                }
            }
        }
        finally { applyingDrafts = false; }
    }

    IEnumerable<Conversation> DraftOwners() => history.Concat(shared.Values).Append(current).Distinct();

    RecoveryDraft[] PendingDrafts() =>
        DraftOwners().Select(RecoveryDraft.Capture).OfType<RecoveryDraft>()
            .Concat(waitingForService).OrderBy(d => d.Id).ToArray();

    async void CheckpointDrafts()
    {
        if (!recoveryReady || exiting || applyingDrafts) return;
        if (recoveryWrite != null) { recoveryQueued = true; return; }
        var next = PendingDrafts();
        if (next.SequenceEqual(lastCheckpoint)) return;
        try
        {
            recoveryWrite = Task.Run(() => db.StoreDrafts(next));
            await recoveryWrite;
            lastCheckpoint = next;
            recoveryFailed = false;
        }
        catch (Exception)
        {
            if (!recoveryFailed && !exiting)
                SetStatus("Couldn't save a recovery copy. Keep your draft open and check the available disk space.", true);
            recoveryFailed = true;
        }
        finally
        {
            recoveryWrite = null;
            if (recoveryQueued)
            {
                recoveryQueued = false;
                _ = Dispatcher.InvokeAsync(CheckpointDrafts, DispatcherPriority.Background);
            }
        }
    }

    // The background job never needs the dispatcher, so a close or last-resort
    // exception handler can serialize the final snapshot after it finishes.
    bool FlushDrafts()
    {
        if (!recoveryReady) return false;
        try
        {
            if (recoveryWrite != null)
            {
                try { recoveryWrite.GetAwaiter().GetResult(); }
                catch (Exception) { /* Retry once with the latest state below. */ }
            }
            var next = PendingDrafts();
            if (recoveryWrite != null || !next.SequenceEqual(lastCheckpoint)) db.StoreDrafts(next);
            lastCheckpoint = next;
            return true;
        }
        catch (Exception) { return false; }
    }

    internal void SaveCrashRecovery()
    {
        if (Dispatcher.CheckAccess()) FlushDrafts();
    }

    bool CloseRecovery()
    {
        if (Application.Current is App { LayoutOnly: true } or App { Inspecting: true }) return true;
        var drafts = DraftOwners().Where(c => !c.Temporary && !c.Earlier &&
            (!string.IsNullOrWhiteSpace(c.Draft) || c.PendingImage != null)).ToArray();
        bool saved = FlushDrafts();
        if ((!saved && (recoveryReady || drafts.Length > 0)) || drafts.Any(c => RecoveryDraft.Capture(c) == null))
            return false;
        recoveryReady = false;
        recoveryTimer.Stop();
        return true;
    }
}
