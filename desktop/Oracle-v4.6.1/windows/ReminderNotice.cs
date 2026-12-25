using System.Windows;
using System.Windows.Automation.Peers;

namespace OracleWindows;

public partial class MainWindow
{
    // Due and not closed on any device, the oldest first.
    OracleReminder[] reminders = [];
    readonly HashSet<string> closedReminders = []; // here, while the service may still list them
    bool readingReminders, remindersAgain;

    async void ReadReminders()
    {
        if (readingReminders) { remindersAgain = true; return; }
        readingReminders = true;
        try
        {
            for (int failed = 0; !exiting && failed < 3;)
            {
                remindersAgain = false;
                try
                {
                    ShowReminders(Knowledge.Due(await chats.Reminders(lifetime.Token)));
                    if (!remindersAgain) return;
                }
                catch (Notice)
                {
                    failed++;
                    await Task.Delay(TimeSpan.FromSeconds(5), lifetime.Token);
                }
            }
        }
        catch (Exception error) when (error is OperationCanceledException or ObjectDisposedException) { }
        finally { readingReminders = false; }
    }

    internal void ShowReminders(OracleReminder[] due)
    {
        if (exiting) return;
        string before = reminders.FirstOrDefault()?.Id ?? "";
        reminders = due = [.. due.Where(r => !closedReminders.Contains(r.Id))];
        ReminderBar.Visibility = due.Length > 0 ? Visibility.Visible : Visibility.Collapsed;
        if (due.Length == 0) return;
        var now = due[0];
        ReminderText.Text = now.Message;
        ReminderDetail.Text = string.Join("   ·   ", new[] { "Reminder", now.Late ? Knowledge.WasDue(now.At, DateTimeOffset.Now) : "", now.Chat.Length > 0 ? $"From “{now.Chat}”" : "",
            due.Length > 1 ? $"{due.Length - 1:N0} more" : "" }.Where(part => part.Length > 0));
        ReminderOpen.Visibility = shared.ContainsKey(now.ChatId) && (OnPage || current.ServiceId != now.ChatId) ? Visibility.Visible : Visibility.Collapsed;
        if (now.Id != before && ReminderBar.IsVisible && AutomationPeer.ListenerExists(AutomationEvents.LiveRegionChanged))
            UIElementAutomationPeer.CreatePeerForElement(ReminderText)?.RaiseAutomationEvent(AutomationEvents.LiveRegionChanged);
    }

    void OpenReminder(object sender, RoutedEventArgs e)
    {
        if (reminders.Length == 0) return;
        if (Busy) { SetStatus("Oracle is still working here. Open the chat when it’s done, or stop it first."); return; }
        string chat = reminders[0].ChatId;
        CloseReminder(sender, e);
        OpenShared(chat);
    }

    // The next one waits behind it. What the service says then replaces this list.
    async void CloseReminder(object sender, RoutedEventArgs e)
    {
        if (reminders.Length == 0) return;
        string id = reminders[0].Id;
        closedReminders.Add(id);
        ShowReminders(reminders[1..]);
        try { await chats.CloseReminder(id, lifetime.Token); }
        catch (Notice) { closedReminders.Remove(id); } // Gone on another device meanwhile, or it comes back with the next change.
        catch (Exception error) when (error is OperationCanceledException or ObjectDisposedException) { }
    }
}
