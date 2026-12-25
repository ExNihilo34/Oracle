using System.Collections.Concurrent;
using System.Diagnostics;
using System.IO;
using System.Net;
using System.Net.Http;
using System.Net.Http.Json;
using System.Reflection;
using System.Windows;
using System.Windows.Controls;
using System.Windows.Threading;
using OracleWindows;

// Real WPF input, debounce and sidebar rendering. The only reachable service
// is an in-memory fixture that controls when each synthetic response arrives.
internal static class SearchWorkflow
{
    const BindingFlags Private = BindingFlags.Instance | BindingFlags.NonPublic;
    const string Project = "abcdef1234567890", First = "00000000000000a1", Second = "00000000000000a2";
    const string Personal = "00000000000000b1", Other = "00000000000000b2";
    static readonly TimeSpan Timeout = TimeSpan.FromSeconds(10);

    static void Check(bool ok, string detail)
    {
        if (!ok) throw new InvalidOperationException("Sidebar search failed: " + detail);
    }

    sealed class Response(string query, string hit)
    {
        internal readonly string Route = "/api/chats/search?q=" + Uri.EscapeDataString(query);
        internal readonly string Hit = hit;
        internal readonly TaskCompletionSource Arrived = new(TaskCreationOptions.RunContinuationsAsynchronously);
        internal readonly TaskCompletionSource Release = new(TaskCreationOptions.RunContinuationsAsynchronously);
        internal readonly TaskCompletionSource Returned = new(TaskCreationOptions.RunContinuationsAsynchronously);
        internal readonly TaskCompletionSource Cancelled = new(TaskCreationOptions.RunContinuationsAsynchronously);
    }

    sealed class Fixture : HttpMessageHandler
    {
        readonly ConcurrentQueue<Response> expected = new();
        readonly List<Response> planned = [];
        internal int Calls, Unexpected;
        internal Response Expect(string query, string hit)
        {
            var response = new Response(query, hit);
            planned.Add(response);
            expected.Enqueue(response);
            return response;
        }
        internal void ReleaseAll()
        {
            foreach (var item in planned) item.Release.TrySetResult();
        }
        static HttpResponseMessage Json(object data) => new(HttpStatusCode.OK) { Content = JsonContent.Create(data) };
        protected override async Task<HttpResponseMessage> SendAsync(HttpRequestMessage request, CancellationToken token)
        {
            Interlocked.Increment(ref Calls);
            var uri = request.RequestUri!;
            if (request.Method == HttpMethod.Get && request.Content == null &&
                uri.GetLeftPart(UriPartial.Authority) == "http://127.0.0.1:19483" &&
                request.Headers.Authorization == null && !request.Headers.Contains("Cookie"))
            {
                if (uri.PathAndQuery == "/api/ping") return Json(new { app = "oracle", version = "3.6.1" });
                if (uri.PathAndQuery == "/api/auth")
                    return Json(new { authenticated = true, local = true, pairingRequired = false });
                if (expected.TryDequeue(out var item) && uri.PathAndQuery == item.Route)
                {
                    using var registration = token.Register(() => item.Cancelled.TrySetResult());
                    item.Arrived.TrySetResult();
                    // Deliberately deliver a late response even after cancellation.
                    await item.Release.Task.WaitAsync(Timeout);
                    item.Returned.TrySetResult();
                    return item.Hit == "" ? new HttpResponseMessage(HttpStatusCode.ServiceUnavailable)
                        : Json(new[] { new { chatId = item.Hit } });
                }
            }
            // Never include a rejected query in diagnostics.
            Interlocked.Increment(ref Unexpected);
            throw new InvalidOperationException("Unexpected search request");
        }
    }

    internal static void Run(string? output)
    {
        Check(Application.Current is App { LayoutOnly: true }, "offscreen application required");
        var frame = new DispatcherFrame();
        Exception? failure = null;
        Dispatcher.CurrentDispatcher.BeginInvoke(new Action(async () =>
        {
            try { await Exercise(output); }
            catch (Exception error) { failure = error; }
            finally { frame.Continue = false; }
        }));
        Dispatcher.PushFrame(frame);
        if (failure != null) throw failure;
    }

    static async Task Wait(Func<bool> condition, string detail)
    {
        var clock = Stopwatch.StartNew();
        while (!condition())
        {
            Check(clock.Elapsed < Timeout, detail);
            await Task.Delay(20);
        }
    }

    static async Task Exercise(string? output)
    {
        var directory = Directory.CreateTempSubdirectory("oracle-search-");
        using var http = new Fixture();
        try
        {
            var w = new MainWindow(new Workspace(directory.FullName), 19483, http, allowSearchTest: true);
            void Set(string name, object value) => typeof(MainWindow).GetField(name, Private)!.SetValue(w, value);
            void Call(string name, params object[] args) => typeof(MainWindow).GetMethod(name, Private)!.Invoke(w, args);
            bool Only(string id) => w.History.Items.Count == 1 && w.History.Items[0] is HistoryRow row && row.Chat.ServiceId == id;
            bool StatusVisible() => w.HistorySearchStatus.Visibility == Visibility.Visible && w.HistorySearchStatus.Text.Length > 0;
            void Clear()
            {
                var button = w.ClearHistoryFilter;
                Check(button.Visibility == Visibility.Visible && button.IsEnabled, "clear is accessible");
                button.RaiseEvent(new RoutedEventArgs(Button.ClickEvent, button));
                Check(w.Filter.Text == "" && button.Visibility == Visibility.Collapsed && !StatusVisible(), "clear resets feedback");
            }
            void General()
            {
                Check(w.Scope.SelectedIndex == (int)HistoryScope.Chats && w.History.Items.Count == 2 &&
                    w.History.Items.Cast<HistoryRow>().All(row => row.Chat.ProjectId == ""), "general history excludes project members");
            }
            void Draw(int width, int height, string name)
            {
                var surface = w.Surface;
                void Arrange()
                {
                    surface.Measure(new Size(width, height));
                    surface.Arrange(new Rect(0, 0, width, height));
                    surface.UpdateLayout();
                }
                Arrange();
                if (w.SideBar.Visibility != Visibility.Visible) { Call("SetPanel", true); Arrange(); }
                Check(!w.IsVisible && !w.IsLoaded && surface.ActualWidth == width, "offscreen layout");
                foreach (var control in new FrameworkElement[] { w.Filter, w.ClearHistoryFilter, w.History, w.HistorySearchStatus })
                {
                    if (control.Visibility != Visibility.Visible) continue;
                    var p = control.TranslatePoint(new Point(), surface);
                    Check(control.ActualWidth > 12 && control.ActualHeight > 10 && p.X >= 0 && p.Y >= 0 &&
                        p.X + control.ActualWidth <= width + 1 && p.Y + control.ActualHeight <= height + 1,
                        "search control clipped: " + control.Name);
                }
                Layout.Save(surface, width, height, name, output);
            }
            async Task<Response> Start(string query, string result)
            {
                var response = http.Expect(query, result);
                w.Filter.Text = query;
                // A refresh or conversation update may render during debounce.
                Call("RenderHistory");
                await response.Arrived.Task.WaitAsync(Timeout);
                await Wait(StatusVisible, "no pending status");
                return response;
            }
            async Task Late(Response item)
            {
                await item.Cancelled.Task.WaitAsync(Timeout);
                item.Release.TrySetResult();
                await item.Returned.Task.WaitAsync(Timeout);
                await Dispatcher.Yield(DispatcherPriority.ApplicationIdle);
            }

            var now = DateTimeOffset.Now;
            Set("loaded", true);
            Set("connected", true);
            Set("earlierChecked", true);
            Set("projects", new OracleProject[] { new(Project, "Coastal survey", "Field notes and maps", 3, 2, now, false) });
            Set("summaries", new OracleChatSummary[]
            {
                new(First, "Photographing the coast", Project, now.AddMinutes(-7), false, ""),
                new(Second, "A light at the harbour entrance", Project, now.AddMinutes(-26), true, ""),
                new(Personal, "Weekend train routes", "", now.AddMinutes(-60), false, ""),
                new(Other, "A better reading list", "", now.AddMinutes(-90), false, "")
            });
            var earlier = new Conversation { Earlier = true, Title = "Travel journal • earlier edition" };
            var archived = new Conversation { Archived = true, Title = "Travel journal • archived" };
            var local = (List<Conversation>)typeof(MainWindow).GetField("history", Private)!.GetValue(w)!;
            local.AddRange([earlier, archived,
                new Conversation { Earlier = true, Title = "Travel map" },
                new Conversation { Archived = true, Title = "Travel checklist" }]);
            Call("IndexChats");
            var home = new Conversation { ServiceId = "", Search = false };
            Call("OpenConversation", home);
            General();

            // A → B → A. Comparing the query text alone cannot distinguish
            // a delayed first response from a result for the current query.
            var first = await Start("fog & tides", First);
            var second = await Start("wind chart", Personal);
            var latest = await Start("fog & tides", Second);
            Check(w.History.Items.Count == 0, "stale rows during search");
            w.OpenFirstMatch();
            latest.Release.TrySetResult();
            await Wait(() => Only(Second), "full-text match found inside a project");
            Check(ReferenceEquals(typeof(MainWindow).GetField("current", Private)!.GetValue(w), home),
                "Enter on empty results must not navigate later");
            await Late(second);
            await Late(first);
            Check(Only(Second) && !StatusVisible(), "late searches overwrote the current result or feedback");
            Check(((HistoryRow)w.History.Items[0]).ProjectLabel == "Coastal survey", "search result identifies its project");
            Draw(1440, 900, "search-results");
            Clear();
            General();

            var outage = await Start("Weekend", "");
            string pending = w.HistorySearchStatus.Text;
            Check(Only(Personal), "title result while service is pending");
            outage.Release.TrySetResult();
            await Wait(() => StatusVisible() && w.HistorySearchStatus.Text != pending, "outage feedback");
            Check(Only(Personal), "outage discarded a title match");
            Draw(488, 610, "search-offline-compact");
            var retry = await Start("sea glass", First);
            retry.Release.TrySetResult();
            await Wait(() => Only(First) && !StatusVisible(), "new query did not recover");
            Clear();
            General();

            var clearing = await Start("ferry times", Second);
            Clear();
            await Late(clearing);
            General();
            int calls = http.Calls;
            w.Filter.Text = "password" + "="; // A field marker only. Never use an actual value.
            await Wait(() => w.History.IsEnabled && StatusVisible(), "local search feedback for sensitive input");
            Check(http.Calls == calls, "sensitive input triggered a service request");
            Clear();

            foreach (var scope in new[] { HistoryScope.Archive, HistoryScope.Earlier })
            {
                var pendingSearch = await Start("Travel", First);
                w.Scope.SelectedIndex = (int)scope;
                await Late(pendingSearch);
                Check(w.History.Items.Count == 2 && !StatusVisible(), "local scope retained service results or feedback");
                calls = http.Calls;
                w.Filter.Text = "journal";
                var wanted = scope == HistoryScope.Archive ? archived : earlier;
                await Wait(() => w.History.Items.Count == 1 && w.History.Items[0] is HistoryRow row &&
                    row.Chat == wanted, "local collection did not filter");
                Check(http.Calls == calls && !StatusVisible(), "service search escaped a local-only scope");
                Clear();
                w.Scope.SelectedIndex = (int)HistoryScope.Chats;
                General();
            }
            Check(http.Unexpected == 0 && !directory.EnumerateFileSystemInfos().Any(), "unexpected request or profile write");
            w.Close();
            Console.WriteLine("History search debounce, cancellation, local scopes, privacy, outage and recovery passed.");
        }
        finally
        {
            http.ReleaseAll();
            directory.Delete();
        }
    }
}
