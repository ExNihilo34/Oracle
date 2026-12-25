using System.Windows;
using System.Windows.Automation.Peers;

namespace OracleWindows;

public partial class MainWindow
{
    // Chats whose reply waits for an answer while something else is in front, the one that waits
    // longest first. A question never runs out, so it must not go unseen. It is shown only in its
    // chat: nothing can be allowed from here without having seen what it is.
    OracleChatSummary[] waitingChats = [];
    readonly HashSet<string> laterChats = []; // "Later", until their reply got its answer

    void ShowAsking()
    {
        if (exiting) return;
        var asking = summaries.Where(c => c.Asking).ToArray();
        laterChats.IntersectWith(asking.Select(c => c.Id));
        var now = asking.Where(c => !laterChats.Contains(c.Id) && (OnPage || c.Id != current.ServiceId)).OrderBy(c => c.Updated).ToArray();
        bool more = now.Any(c => waitingChats.All(old => old.Id != c.Id));
        waitingChats = now;
        AskingBar.Visibility = now.Length > 0 ? Visibility.Visible : Visibility.Collapsed;
        if (now.Length == 0) return;
        AskingText.Text = now.Length == 1 ? $"“{now[0].Title}” needs your answer" : $"{now.Length:N0} chats need your answer";
        AskingDetail.Text = now.Length == 1 ? "It waits until you allow or refuse its next step." : "They wait until you allow or refuse their next step.";
        if (more && AskingBar.IsVisible && AutomationPeer.ListenerExists(AutomationEvents.LiveRegionChanged))
            UIElementAutomationPeer.CreatePeerForElement(AskingText)?.RaiseAutomationEvent(AutomationEvents.LiveRegionChanged);
    }

    void OpenAsking(object sender, RoutedEventArgs e)
    {
        if (waitingChats.Length == 0) return;
        string id = waitingChats[0].Id;
        if (Free(() => OpenShared(id))) OpenShared(id);
    }

    void PutOffAsking(object sender, RoutedEventArgs e)
    {
        laterChats.UnionWith(waitingChats.Select(c => c.Id));
        ShowAsking();
    }
}
