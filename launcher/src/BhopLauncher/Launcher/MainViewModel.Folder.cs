namespace BhopLauncher.Launcher;

public sealed partial class MainViewModel
{
    private readonly Action<string> _openMapsFolder;

    public RelayCommand OpenMapsFolderCommand { get; }

    private void OpenMapsFolder() => _openMapsFolder(MapsFolder.ForRoot(Cs2Root));
}
