using System.IO;
using BhopLauncher.Launcher;

namespace BhopLauncher.Tests;

public sealed class VpkCleanerTests : IDisposable
{
    private readonly string _root = Path.Combine(Path.GetTempPath(), "BhopLauncherTests", Guid.NewGuid().ToString("N"));

    public void Dispose()
    {
        if (Directory.Exists(_root))
        {
            Directory.Delete(_root, recursive: true);
        }
    }

    [Fact]
    public void Clean_DeletesOnlyBhopVpk_InBothMapDirectories()
    {
        var addonMaps = CreateDir("content", "csgo_addons", "bhop_ai", "maps");
        var targetMaps = CreateDir("game", "csgo", "maps");
        var doomed = new[]
        {
            CreateFile(addonMaps, "bhop_alpha.vpk"),
            CreateFile(addonMaps, "bhop_beta.vpk"),
            CreateFile(targetMaps, "bhop_alpha.vpk"),
            CreateFile(targetMaps, "bhop_gamma.vpk"),
        };
        var kept = new[]
        {
            CreateFile(addonMaps, "custom_map.vpk"),
            CreateFile(addonMaps, "bhop_notes.txt"),
            CreateFile(addonMaps, "bhop_map.vmap"),
            CreateFile(targetMaps, "de_dust2.vpk"),
            CreateFile(_root, "bhop_root.vpk"),
        };

        var deleted = VpkCleaner.Clean(_root);

        Assert.Equal(doomed.OrderBy(p => p, StringComparer.OrdinalIgnoreCase), deleted.OrderBy(p => p, StringComparer.OrdinalIgnoreCase));
        Assert.All(doomed, path => Assert.False(File.Exists(path)));
        Assert.All(kept, path => Assert.True(File.Exists(path)));
    }

    [Fact]
    public void Clean_ReturnsEmpty_WhenMapDirectoriesMissing()
    {
        CreateDir("game");

        Assert.Empty(VpkCleaner.Clean(_root));
    }

    private string CreateDir(params string[] parts)
    {
        var path = Path.Combine([_root, .. parts]);
        Directory.CreateDirectory(path);
        return path;
    }

    private static string CreateFile(string directory, string name)
    {
        var path = Path.Combine(directory, name);
        File.WriteAllText(path, "stub");
        return path;
    }
}
