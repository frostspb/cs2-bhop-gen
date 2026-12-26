using System.IO;
using BhopLauncher.Launcher;

namespace BhopLauncher.Tests;

public sealed class VpkResolverTests : IDisposable
{
    private static readonly DateTime BaseTime = new(2026, 1, 1, 0, 0, 0, DateTimeKind.Utc);
    private readonly string _root = Path.Combine(Path.GetTempPath(), "BhopLauncherTests", Guid.NewGuid().ToString("N"));

    public VpkResolverTests() => Directory.CreateDirectory(_root);

    public void Dispose()
    {
        if (Directory.Exists(_root))
        {
            Directory.Delete(_root, recursive: true);
        }
    }

    [Fact]
    public void EnsurePublished_OnlyBuiltVpk_CopiesToTarget()
    {
        var paths = Cs2Locator.Locate(_root, "bhop_map");
        CreateVpk(paths.BuiltVpkPath, "built", BaseTime.AddMinutes(5));

        var result = VpkResolver.EnsurePublished(paths);

        Assert.Equal(paths.TargetVpkPath, result);
        Assert.True(File.Exists(paths.TargetVpkPath));
        Assert.Equal("built", File.ReadAllText(paths.TargetVpkPath));
    }

    [Fact]
    public void EnsurePublished_TargetOlderThanBuilt_OverwritesTarget()
    {
        var paths = Cs2Locator.Locate(_root, "bhop_map");
        CreateVpk(paths.BuiltVpkPath, "built", BaseTime.AddMinutes(10));
        CreateVpk(paths.TargetVpkPath, "old-target", BaseTime.AddMinutes(5));

        var result = VpkResolver.EnsurePublished(paths);

        Assert.Equal(paths.TargetVpkPath, result);
        Assert.Equal("built", File.ReadAllText(paths.TargetVpkPath));
    }

    [Fact]
    public void EnsurePublished_TargetNewest_KeepsTargetUntouched()
    {
        var paths = Cs2Locator.Locate(_root, "bhop_map");
        CreateVpk(paths.BuiltVpkPath, "built", BaseTime.AddMinutes(5));
        CreateVpk(paths.AddonVpkPath, "content", BaseTime.AddMinutes(10));
        CreateVpk(paths.TargetVpkPath, "newest-target", BaseTime.AddMinutes(15));

        var result = VpkResolver.EnsurePublished(paths);

        Assert.Equal(paths.TargetVpkPath, result);
        Assert.Equal("newest-target", File.ReadAllText(paths.TargetVpkPath));
    }

    [Fact]
    public void EnsurePublished_OnlyContentAddonVpk_CopiesToTarget()
    {
        var paths = Cs2Locator.Locate(_root, "bhop_map");
        CreateVpk(paths.AddonVpkPath, "content", BaseTime.AddMinutes(5));

        var result = VpkResolver.EnsurePublished(paths);

        Assert.Equal(paths.TargetVpkPath, result);
        Assert.Equal("content", File.ReadAllText(paths.TargetVpkPath));
    }

    [Fact]
    public void EnsurePublished_NoVpkAnywhere_ReturnsNullWithoutCreatingTarget()
    {
        var paths = Cs2Locator.Locate(_root, "bhop_map");

        var result = VpkResolver.EnsurePublished(paths);

        Assert.Null(result);
        Assert.False(Directory.Exists(paths.TargetMapsDirectory));
        Assert.False(File.Exists(paths.TargetVpkPath));
    }

    [Fact]
    public void Locate_ExposesBuiltVpkPath_AndMapDirectoriesListsItOnce()
    {
        var paths = Cs2Locator.Locate(_root, "bhop_map");
        var builtDir = Path.Combine(_root, "game", "csgo_addons", "bhop_ai", "maps");

        Assert.Equal(builtDir, Cs2Locator.BuiltVpkDirectory(_root));
        Assert.Equal(Path.Combine(builtDir, "bhop_map.vpk"), paths.BuiltVpkPath);
        Assert.Equal(1, Cs2Locator.MapDirectories(_root).Count(dir => dir == builtDir));
    }

    private static void CreateVpk(string path, string content, DateTime lastWriteUtc)
    {
        Directory.CreateDirectory(Path.GetDirectoryName(path)!);
        File.WriteAllText(path, content);
        File.SetLastWriteTimeUtc(path, lastWriteUtc);
    }
}
