using System.IO;

namespace BhopLauncher.Launcher;

/// <summary>Finds the newest compiled VPK and publishes it into <c>game\csgo\maps</c>.</summary>
public static class VpkResolver
{
    /// <summary>
    /// Picks the existing VPK among built (<c>game\csgo_addons</c>), content addon and target
    /// with the greatest <see cref="FileSystemInfo.LastWriteTimeUtc"/>, or null when none exists.
    /// </summary>
    public static string? NewestSource(Cs2Paths paths)
    {
        string? newest = null;
        DateTime newestTime = DateTime.MinValue;
        string?[] candidates = [paths.BuiltVpkPath, paths.AddonVpkPath, paths.TargetVpkPath];
        foreach (var candidate in candidates)
        {
            if (!File.Exists(candidate))
            {
                continue;
            }

            var timestamp = File.GetLastWriteTimeUtc(candidate);
            if (newest is null || timestamp > newestTime)
            {
                newest = candidate;
                newestTime = timestamp;
            }
        }

        return newest;
    }

    /// <summary>
    /// Returns the VPK path CS2 should load (<see cref="Cs2Paths.TargetVpkPath"/>), copying the
    /// newest source there when it is missing or older. Returns null when no VPK exists anywhere.
    /// </summary>
    public static string? EnsurePublished(Cs2Paths paths)
    {
        var source = NewestSource(paths);
        if (source is null)
        {
            return null;
        }

        if (string.Equals(Path.GetFullPath(source), Path.GetFullPath(paths.TargetVpkPath), StringComparison.OrdinalIgnoreCase))
        {
            return paths.TargetVpkPath;
        }

        if (!File.Exists(paths.TargetVpkPath)
            || File.GetLastWriteTimeUtc(paths.TargetVpkPath) < File.GetLastWriteTimeUtc(source))
        {
            Directory.CreateDirectory(paths.TargetMapsDirectory);
            File.Copy(source, paths.TargetVpkPath, overwrite: true);
        }

        return paths.TargetVpkPath;
    }
}
