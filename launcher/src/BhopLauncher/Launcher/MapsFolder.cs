using System.Diagnostics;
using System.IO;

namespace BhopLauncher.Launcher;

public static class MapsFolder
{
    public const string AddonName = Cs2Locator.AddonName;

    public static string ForRoot(string cs2Root) => Cs2Locator.AddonMapsDirectory(cs2Root);

    public static void Open(string cs2Root) => OpenDirectory(ForRoot(cs2Root));

    internal static void OpenDirectory(string directory)
    {
        Directory.CreateDirectory(directory);
        Process.Start(new ProcessStartInfo
        {
            FileName = directory,
            UseShellExecute = true,
        });
    }
}
