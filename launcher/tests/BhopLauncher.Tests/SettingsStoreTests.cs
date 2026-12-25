using System.IO;
using BhopLauncher.Launcher;

namespace BhopLauncher.Tests;

public sealed class SettingsStoreTests : IDisposable
{
    private readonly string _root = Path.Combine(Path.GetTempPath(), "BhopLauncherTests", Guid.NewGuid().ToString("N"));

    public SettingsStoreTests() => Directory.CreateDirectory(_root);

    public void Dispose()
    {
        if (Directory.Exists(_root))
        {
            Directory.Delete(_root, recursive: true);
        }
    }

    [Fact]
    public void Load_ReturnsDefaults_WhenFileMissing()
    {
        var store = new SettingsStore(Path.Combine(_root, "missing.json"));

        var loaded = store.Load();

        Assert.Equal(Cs2Locator.DefaultRoot, loaded.Cs2Root);
        Assert.Equal("bhop_gen", loaded.MapName);
        Assert.Equal(12, loaded.Count);
        Assert.Equal(0, loaded.Seed);
        Assert.Equal(MapRequest.DefaultPreset, loaded.Preset);
        Assert.Equal(MapRequest.DefaultTheme, loaded.Theme);
        Assert.Equal(MapRequest.DefaultTime, loaded.Time);
        Assert.Null(loaded.SelectedMap);
    }

    [Fact]
    public void Load_ReturnsDefaults_WhenJsonMalformed()
    {
        var path = Path.Combine(_root, "broken.json");
        File.WriteAllText(path, "{ not valid json");
        var store = new SettingsStore(path);

        var loaded = store.Load();

        Assert.Equal(Cs2Locator.DefaultRoot, loaded.Cs2Root);
        Assert.Equal("bhop_gen", loaded.MapName);
        Assert.Equal(12, loaded.Count);
        Assert.Null(loaded.SelectedMap);
    }

    [Fact]
    public void SaveAndLoad_RoundTripsAllSettings_WithSelectedMap()
    {
        var path = Path.Combine(_root, "nested", "settings.json");
        var store = new SettingsStore(path);
        var original = new LauncherSettings
        {
            Cs2Root = @"D:\Games\CS2",
            MapName = "bhop_custom",
            Count = 48,
            Seed = 7,
            Preset = "hard",
            Theme = "flat_plastic_lab",
            Time = "night",
            SelectedMap = "bhop_custom",
        };

        store.Save(original);
        var loaded = store.Load();

        Assert.Equal(original.Cs2Root, loaded.Cs2Root);
        Assert.Equal(original.MapName, loaded.MapName);
        Assert.Equal(original.Count, loaded.Count);
        Assert.Equal(original.Seed, loaded.Seed);
        Assert.Equal(original.Preset, loaded.Preset);
        Assert.Equal(original.Theme, loaded.Theme);
        Assert.Equal(original.Time, loaded.Time);
        Assert.Equal("bhop_custom", loaded.SelectedMap);
    }

    [Fact]
    public void SaveAndLoad_PreservesNullSelectedMap_AndOmitsItFromJson()
    {
        var path = Path.Combine(_root, "settings.json");
        var store = new SettingsStore(path);
        var original = new LauncherSettings { SelectedMap = null, Seed = 3 };

        store.Save(original);
        var loaded = store.Load();
        var json = File.ReadAllText(path);

        Assert.Null(loaded.SelectedMap);
        Assert.Equal(3, loaded.Seed);
        Assert.DoesNotContain("selectedMap", json, StringComparison.OrdinalIgnoreCase);
        Assert.Contains("\"mapName\"", json, StringComparison.Ordinal);
    }

    [Fact]
    public void Save_LeavesNoTemporaryFileBehind()
    {
        var path = Path.Combine(_root, "settings.json");
        var store = new SettingsStore(path);

        store.Save(new LauncherSettings());
        store.Save(new LauncherSettings { Count = 20 });

        Assert.False(File.Exists(path + ".tmp"));
        Assert.True(File.Exists(path));
        Assert.Equal(20, store.Load().Count);
    }

    [Fact]
    public void DefaultPath_PointsIntoLocalAppData()
    {
        var expected = Path.Combine(
            Environment.GetFolderPath(Environment.SpecialFolder.LocalApplicationData),
            "BhopLauncher",
            "settings.json");

        Assert.Equal(expected, SettingsStore.DefaultPath, StringComparer.OrdinalIgnoreCase);
    }
}
