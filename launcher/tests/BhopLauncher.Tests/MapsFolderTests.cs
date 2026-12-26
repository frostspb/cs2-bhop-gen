using System.IO;
using BhopLauncher.Launcher;

namespace BhopLauncher.Tests;

public sealed class MapsFolderTests
{
    [Fact]
    public void ForRoot_AppendsAddonMapsPath()
    {
        var root = Path.Combine(Path.GetTempPath(), "cs2_root");

        Assert.Equal(
            Path.Combine(root, "content", "csgo_addons", "bhop_ai", "maps"),
            MapsFolder.ForRoot(root));
        Assert.Equal("bhop_ai", MapsFolder.AddonName);
    }

    [Fact]
    public void ForRoot_IgnoresTrailingSeparator()
    {
        var root = Path.Combine(Path.GetTempPath(), "cs2_root");

        Assert.Equal(MapsFolder.ForRoot(root), MapsFolder.ForRoot(root + Path.DirectorySeparatorChar));
        Assert.Equal(MapsFolder.ForRoot(root), MapsFolder.ForRoot(root + Path.AltDirectorySeparatorChar));
    }

    [Fact]
    public void OpenMapsFolderCommand_InvokesInjectedActionWithAddonMapsDirectory()
    {
        var opened = new List<string>();
        var vm = new MainViewModel(null, cs2Root: @"C:\Games\CS2", openMapsFolder: opened.Add);

        vm.OpenMapsFolderCommand.Execute(null);

        Assert.Equal(MapsFolder.ForRoot(vm.Cs2Root), Assert.Single(opened));
    }
}
