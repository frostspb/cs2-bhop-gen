using System.IO;
using BhopLauncher.Launcher;

namespace BhopLauncher.Tests;

public sealed class SteamLocatorTests : IDisposable
{
    private readonly string _root = Path.Combine(Path.GetTempPath(), "BhopLauncherTests", Guid.NewGuid().ToString("N"));

    public SteamLocatorTests() => Directory.CreateDirectory(_root);

    public void Dispose()
    {
        if (Directory.Exists(_root))
        {
            Directory.Delete(_root, recursive: true);
        }
    }

    [Fact]
    public void ParseLibraryPaths_ExtractsBothLibraries_FromRealisticVdf()
    {
        const string vdf = """
            "libraryfolders"
            {
            	"0"
            	{
            		"path"		"C:\\Program Files (x86)\\Steam"
            		"label"		""
            		"contentid"		"123456"
            		"totalsize"		"0"
            		"apps"
            		{
            			"228980"		"1"
            		}
            	}
            	"1"
            	{
            		"path"		"D:\\SteamLibrary"
            		"label"		""
            		"contentid"		"789012"
            		"totalsize"		"0"
            		"apps"
            		{
            			"730"		"12345"
            		}
            	}
            }
            """;

        var paths = SteamLocator.ParseLibraryPaths(vdf);

        Assert.Equal([@"C:\Program Files (x86)\Steam", @"D:\SteamLibrary"], paths);
    }

    [Fact]
    public void FindCs2Root_SkipsLibraryWithoutCs2_AndFindsSecondLibrary()
    {
        var steamDir = Path.Combine(_root, "Steam");
        var libraryWithoutCs2 = Path.Combine(_root, "LibraryEmpty");
        var libraryWithCs2 = Path.Combine(_root, "LibraryCS2");
        var steamApps = Path.Combine(steamDir, "steamapps");
        Directory.CreateDirectory(steamApps);
        Directory.CreateDirectory(libraryWithoutCs2);
        var expectedCs2Root = Path.Combine(libraryWithCs2, "steamapps", "common", "Counter-Strike Global Offensive");
        var cs2Exe = Path.Combine(expectedCs2Root, "game", "bin", "win64", "cs2.exe");
        Directory.CreateDirectory(Path.GetDirectoryName(cs2Exe)!);
        File.WriteAllText(cs2Exe, "stub");
        var vdfPath = Path.Combine(steamApps, "libraryfolders.vdf");
        File.WriteAllText(
            vdfPath,
            $$"""
            "libraryfolders"
            {
            	"0"
            	{
            		"path"		"{{EscapeVdf(libraryWithoutCs2)}}"
            	}
            	"1"
            	{
            		"path"		"{{EscapeVdf(libraryWithCs2)}}"
            	}
            }
            """);

        var found = SteamLocator.FindCs2Root(
            _ => steamDir,
            path => string.Equals(path, vdfPath, StringComparison.OrdinalIgnoreCase) && File.Exists(path) ? File.ReadAllText(path) : null);

        Assert.Equal(expectedCs2Root, found, StringComparer.OrdinalIgnoreCase);
    }

    [Fact]
    public void FindCs2Root_FindsCs2InsideSteamLibrary_WhenVdfMissing()
    {
        var steamDir = Path.Combine(_root, "SteamSelf");
        var expectedCs2Root = Path.Combine(steamDir, "steamapps", "common", "Counter-Strike Global Offensive");
        var cs2Exe = Path.Combine(expectedCs2Root, "game", "bin", "win64", "cs2.exe");
        Directory.CreateDirectory(Path.GetDirectoryName(cs2Exe)!);
        File.WriteAllText(cs2Exe, "stub");

        var found = SteamLocator.FindCs2Root(_ => steamDir, _ => null);

        Assert.Equal(expectedCs2Root, found, StringComparer.OrdinalIgnoreCase);
    }

    [Fact]
    public void FindCs2Root_ReturnsNull_WhenSteamPathMissing()
    {
        Assert.Null(SteamLocator.FindCs2Root(_ => null, _ => null));
        Assert.Null(SteamLocator.FindCs2Root(_ => string.Empty, _ => null));
    }

    [Fact]
    public void FindCs2Root_ReturnsNull_WhenNoLibraryContainsCs2()
    {
        var steamDir = Path.Combine(_root, "SteamNoCs2");
        var otherLibrary = Path.Combine(_root, "OtherLibrary");
        var steamApps = Path.Combine(steamDir, "steamapps");
        Directory.CreateDirectory(steamApps);
        Directory.CreateDirectory(otherLibrary);
        var vdfPath = Path.Combine(steamApps, "libraryfolders.vdf");
        File.WriteAllText(vdfPath, $"\"libraryfolders\" {{ \"0\" {{ \"path\" \"{EscapeVdf(otherLibrary)}\" }} }}");

        var found = SteamLocator.FindCs2Root(_ => steamDir, _ => File.Exists(vdfPath) ? File.ReadAllText(vdfPath) : null);

        Assert.Null(found);
    }

    private static string EscapeVdf(string path) => path.Replace("\\", "\\\\", StringComparison.Ordinal);
}
