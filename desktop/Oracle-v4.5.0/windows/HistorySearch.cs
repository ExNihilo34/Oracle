using System.Windows;
using System.Windows.Automation;

namespace OracleWindows;

public partial class MainWindow
{
    readonly bool searchFixture;
    CancellationTokenSource? finding;
    HashSet<string>? hits;
    bool searchFailed;
    string displayedFilter = "";

    bool SearchesService => CurrentScope is HistoryScope.Chats or HistoryScope.All or HistoryScope.Pinned or HistoryScope.InProgress;

    void ClearHistoryFilter_Click(object sender, RoutedEventArgs e)
    {
        Filter.Clear();
        Filter.Focus();
    }

    void CancelHistorySearch()
    {
        var old = finding;
        finding = null;
        old?.Cancel();
        hits = null;
        searchFailed = false;
    }

    // The index may have just connected or brought in new matches.
    // Preserve any typing delay that is already running.
    void RestartHistorySearch()
    {
        CancelHistorySearch();
        if (filterDelay.IsEnabled) RenderHistory();
        else RunHistorySearch();
    }

    bool CanSearchMessages(string query) => query.Length != 0 && connected && SearchesService &&
        Privacy.Label(query, 200) && (Application.Current is not App { LayoutOnly: true } || searchFixture);

    void RunHistorySearch()
    {
        filterDelay.Stop();
        if (exiting) return;
        string query = Filter.Text.Trim();
        if (!CanSearchMessages(query))
        {
            RenderHistory();
            return;
        }
        _ = SearchService(query);
    }

    async Task SearchService(string query)
    {
        CancelHistorySearch();
        using var request = CancellationTokenSource.CreateLinkedTokenSource(lifetime.Token);
        finding = request;
        RenderHistory();
        bool Current() => !exiting && !request.IsCancellationRequested && finding == request &&
            connected && SearchesService && Filter.Text.Trim() == query;
        try
        {
            var results = await chats.Search(query, request.Token);
            // A fresh request may have the exact same text as a canceled one.
            if (Current()) hits = results;
        }
        catch (Exception) { if (Current()) searchFailed = true; }
        finally
        {
            if (finding == request)
            {
                finding = null;
                if (!exiting) RenderHistory();
            }
        }
    }

    void ShowHistorySearchState()
    {
        string query = Filter.Text.Trim();
        bool typing = filterDelay.IsEnabled && (query != displayedFilter || CanSearchMessages(query));
        bool pending = typing || finding != null;
        string text = query == "" ? "" :
            typing ? "Searching…" :
            !SearchesService ? "" :
            !Privacy.Label(query, 200) ? "Local matches only. Check for private details." :
            searchFailed || !connected ? "Local matches only. Press F5 to reconnect." :
            finding != null ? "Searching messages…" :
            hits?.Count >= 40 ? "Top 40 service matches. Try a more specific search." : "";
        HistorySearchStatus.Text = text;
        HistorySearchStatus.Foreground = B(pending ? "Mint" : "Soft");
        HistorySearchStatus.Visibility = text == "" ? Visibility.Collapsed : Visibility.Visible;
        AutomationProperties.SetName(HistorySearchStatus, text);
        History.IsEnabled = displayedFilter == query;
        if (query != "" && History.Items.Count == 0 && text != "")
        {
            EmptyHistory.Text = pending ? "" : "No matches in the available chats.";
            EmptyHistory.Visibility = pending ? Visibility.Collapsed : Visibility.Visible;
        }
    }
}
