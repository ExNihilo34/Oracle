using System.Windows;
using System.Windows.Controls;
using System.Windows.Input;

namespace OracleWindows;

internal sealed class UpgradeNotice : Sheet
{
    internal UpgradeNotice() : base(null, "Oracle is already open", "Close this notice", 345)
    {
        WindowStartupLocation = WindowStartupLocation.CenterScreen;
        ShowInTaskbar = true;
        Actions.Children.Remove(Dismiss);
        Apply.IsCancel = true;
        FocusManager.SetFocusedElement(this, Apply);
        Body.Children.Add(new Border
        {
            Background = ColorOf("InputSurface"), BorderBrush = ColorOf("Edge"),
            BorderThickness = new Thickness(1), CornerRadius = new CornerRadius(12),
            Padding = new Thickness(14, 7, 14, 7), Margin = new Thickness(0, 0, 0, 10),
            Child = Note($"Opening Oracle  {App.Build}", 16, "Mint")
        });
        Body.Children.Add(Note("Another copy is starting or a different version is using your chats.", 15, "Ink"));
        Body.Children.Add(Note("Check the version in the open window. To switch, save any draft, let replies finish, then close that window and open this version again."));
        Status.Text = "Your open window stays as it is.";
    }

    protected override void Commit() => Close();
}
