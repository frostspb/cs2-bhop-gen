using System.IO;
using BhopLauncher.Launcher;

namespace BhopLauncher.Tests;

public sealed class MapCatalogTests : IDisposable
{
    private readonly string _root = Path.Combine(Path.GetTempPath(), "BhopLauncherTests", Guid.NewGuid().ToString("N"));

    public MapCatalogTests() => Directory.CreateDirectory(_root);

    public void Dispose()
    {
        if (Directory.Exists(_root))
        {
            Directory.Delete(_root, recursive: true);
        }
    }

    [Fact]
    public void Scan_MergesBothDirectories_NewestFirst_WithLaunchableFlags()
    {
        var addonMaps = CreateDir("content", "csgo_addons", "bhop_ai", "maps");
        var gameMaps = CreateDir("game", "csgo", "maps");
        var baseTime = new DateTime(2026, 1, 1, 0, 0, 0, DateTimeKind.Utc);
        var addonOnly = CreateVpk(addonMaps, "bhop_addon_only.vpk", baseTime.AddHours(1));
        var addonShared = CreateVpk(addonMaps, "bhop_shared.vpk", baseTime.AddHours(2));
        var gameShared = CreateVpk(gameMaps, "bhop_shared.vpk", baseTime.AddHours(3));
        var gameOnly = CreateVpk(gameMaps, "bhop_game_only.vpk", baseTime.AddHours(4));
        var customAddon = CreateVpk(addonMaps, "custom_addon.vpk", baseTime.AddMinutes(30));
        CreateVpk(gameMaps, "de_dust2.vpk", baseTime.AddHours(10));
        File.WriteAllText(Path.Combine(gameMaps, "bhop_notes.txt"), "not a vpk");

        var entries = MapCatalog.Scan(_root);

        Assert.Equal(
            ["bhop_game_only", "bhop_shared", "bhop_addon_only", "custom_addon"],
            entries.Select(entry => entry.Name).ToArray());

        var shared = entries.Single(entry => entry.Name == "bhop_shared");
        Assert.Equal(addonShared, shared.AddonVpkPath);
        Assert.Equal(gameShared, shared.GameVpkPath);
        Assert.Equal(baseTime.AddHours(3), shared.BuiltAtUtc);
        Assert.True(shared.IsLaunchable);

        var addonEntry = entries.Single(entry => entry.Name == "bhop_addon_only");
        Assert.Equal(addonOnly, addonEntry.AddonVpkPath);
        Assert.Null(addonEntry.GameVpkPath);
        Assert.True(addonEntry.IsLaunchable);

        var gameEntry = entries.Single(entry => entry.Name == "bhop_game_only");
        Assert.Null(gameEntry.AddonVpkPath);
        Assert.Equal(gameOnly, gameEntry.GameVpkPath);
        Assert.True(gameEntry.IsLaunchable);

        var customEntry = entries.Single(entry => entry.Name == "custom_addon");
        Assert.Equal(customAddon, customEntry.AddonVpkPath);
        Assert.Null(customEntry.GameVpkPath);
        Assert.True(customEntry.IsLaunchable);
    }

    [Fact]
    public void Scan_ReturnsEmpty_WhenMapDirectoriesMissing()
    {
        Directory.CreateDirectory(Path.Combine(_root, "game"));

        Assert.Empty(MapCatalog.Scan(_root));
    }

    [Fact]
    public void Scan_ReturnsEmpty_WhenDirectoriesExistButHaveNoVpk()
    {
        var addonMaps = CreateDir("content", "csgo_addons", "bhop_ai", "maps");
        var gameMaps = CreateDir("game", "csgo", "maps");
        File.WriteAllText(Path.Combine(addonMaps, "bhop_x.vmap"), "stub");
        File.WriteAllText(Path.Combine(gameMaps, "bhop_y.txt"), "stub");

        Assert.Empty(MapCatalog.Scan(_root));
    }

    [Fact]
    public void MapEntry_IsNotLaunchable_WhenNoVpkPaths()
    {
        var entry = new MapEntry("bhop_empty", null, null, DateTime.UtcNow);

        Assert.False(entry.IsLaunchable);
    }

    private string CreateDir(params string[] parts)
    {
        var path = Path.Combine([_root, .. parts]);
        Directory.CreateDirectory(path);
        return path;
    }

    private static string CreateVpk(string directory, string name, DateTime lastWriteUtc)
    {
        var path = Path.Combine(directory, name);
        File.WriteAllText(path, "stub");
        File.SetLastWriteTimeUtc(path, lastWriteUtc);
        return path;
    }
}
