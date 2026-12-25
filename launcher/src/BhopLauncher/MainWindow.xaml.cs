using System.ComponentModel;
using System.IO;
using System.Windows;
using System.Windows.Controls;
using BhopLauncher.Launcher;
using Microsoft.Win32;

namespace BhopLauncher;

public partial class MainWindow : Window
{
    public MainWindow()
    {
        InitializeComponent();
        var location = PythonResolver.Resolve(AppContext.BaseDirectory, null);
        IPythonRunner? runner = location is null ? null : new PythonRunner(location);
        var viewModel = new MainViewModel(
            runner,
            Confirm,
            settings: new SettingsStore(SettingsStore.DefaultPath),
            sound: new SystemSoundNotifier());
        DataContext = viewModel;
        viewModel.LoadSettings();
    }

    protected override void OnClosing(CancelEventArgs e)
    {
        (DataContext as MainViewModel)?.SaveSettings();
        base.OnClosing(e);
    }

    private void OnBrowseCs2Root(object sender, RoutedEventArgs e)
    {
        if (DataContext is not MainViewModel viewModel)
        {
            return;
        }

        var dialog = new OpenFolderDialog { Title = "Папка CS2" };
        if (!string.IsNullOrWhiteSpace(viewModel.Cs2Root) && Directory.Exists(viewModel.Cs2Root))
        {
            dialog.InitialDirectory = viewModel.Cs2Root;
        }

        if (dialog.ShowDialog(this) == true)
        {
            viewModel.SetCs2Root(dialog.FolderName);
        }
    }

    private void OnLogTextChanged(object sender, TextChangedEventArgs e) => LogTextBox.ScrollToEnd();

    private bool Confirm(string message) =>
        MessageBox.Show(this, message, "CS2 Bhop Generator", MessageBoxButton.YesNo, MessageBoxImage.Question)
            == MessageBoxResult.Yes;
}
