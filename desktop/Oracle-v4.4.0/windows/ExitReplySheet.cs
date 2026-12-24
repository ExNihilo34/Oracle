using System.Windows;

namespace OracleWindows;

internal sealed class ExitReplySheet : Sheet
{
    internal bool LeaveRunning { get; private set; }
    internal ExitReplySheet(Window owner, bool canLeave) : base(owner, "Close while Oracle is replying?", "Stop and close", 365)
    {
        Dismiss.Content = "Stay";
        if (canLeave)
        {
            Apply.Content = "Close, let Oracle finish";
            Actions.Children.Insert(1, ActionButton("Stop and close", (_, _) => { DialogResult = true; }));
        }
        Body.Children.Add(Note(canLeave
            ? "The service can finish the reply after this window closes. Reopen the chat to read it. A request for permission still needs a decision before it expires."
            : "This reply is starting or has active tool permissions. Stop it before closing so Oracle can confirm the stop and check permissions.", 16, "Ink"));
        Loaded += (_, _) => Dismiss.Focus();
        allowBackground = canLeave;
    }
    readonly bool allowBackground;
    protected override void Commit() { LeaveRunning = allowBackground; base.Commit(); }
}
