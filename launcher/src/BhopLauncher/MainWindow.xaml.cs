using System.Windows;
using System.Windows.Controls;
using BhopLauncher.Launcher;

namespace BhopLauncher;

public partial class MainWindow : Window
{
    public MainWindow()
    {
        InitializeComponent();
        var location = PythonResolver.Resolve(AppContext.BaseDirectory, null);
        IPythonRunner? runner = location is null ? null : new PythonRunner(location);
        DataContext = new MainViewModel(runner, Confirm);
    }

    private void OnLogTextChanged(object sender, TextChangedEventArgs e) => LogTextBox.ScrollToEnd();

    private bool Confirm(string message) =>
        MessageBox.Show(this, message, "CS2 Bhop Generator", MessageBoxButton.YesNo, MessageBoxImage.Question)
            == MessageBoxResult.Yes;
}
