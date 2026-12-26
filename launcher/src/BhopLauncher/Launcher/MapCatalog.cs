using System.IO;

namespace BhopLauncher.Launcher;

public sealed record MapEntry(string Name, string? AddonVpkPath, string? GameVpkPath, DateTime BuiltAtUtc)
{
    public bool IsLaunchable => GameVpkPath is not null || AddonVpkPath is not null;
}

/// <summary>Scans the addon and published map directories for VPK files.</summary>
public static class MapCatalog
{
    private const string PublishedPattern = "bhop_*.vpk";
    private const string AddonPattern = "*.vpk";

    public static IReadOnlyList<MapEntry> Scan(string cs2Root)
    {
        var directories = Cs2Locator.MapDirectories(cs2Root);
        var builtFiles = CollectFiles(directories[0], AddonPattern);
        var addonFiles = IndexByName([.. builtFiles, .. CollectFiles(directories[1], AddonPattern)]);
        var gameFiles = IndexByName(CollectFiles(directories[2], PublishedPattern));

        var names = new HashSet<string>(addonFiles.Keys, StringComparer.OrdinalIgnoreCase);
        names.UnionWith(gameFiles.Keys);

        var entries = new List<MapEntry>(names.Count);
        foreach (var name in names)
        {
            addonFiles.TryGetValue(name, out var addon);
            gameFiles.TryGetValue(name, out var game);
            var timestamps = new List<DateTime>(2);
            if (addon is not null)
            {
                timestamps.Add(addon.LastWriteTimeUtc);
            }

            if (game is not null)
            {
                timestamps.Add(game.LastWriteTimeUtc);
            }

            entries.Add(new MapEntry(
                name,
                addon?.FullName,
                game?.FullName,
                timestamps.Count == 0 ? DateTime.MinValue : timestamps.Max()));
        }

        return entries
            .OrderByDescending(entry => entry.BuiltAtUtc)
            .ThenBy(entry => entry.Name, StringComparer.OrdinalIgnoreCase)
            .ToList();
    }

    private static List<FileInfo> CollectFiles(string directory, string pattern)
    {
        var files = new List<FileInfo>();
        if (!Directory.Exists(directory))
        {
            return files;
        }

        List<string> paths;
        try
        {
            paths = [.. Directory.EnumerateFiles(directory, pattern, SearchOption.TopDirectoryOnly)];
        }
        catch (Exception exception) when (exception is IOException or UnauthorizedAccessException)
        {
            return files;
        }

        foreach (var path in paths)
        {
            try
            {
                var info = new FileInfo(path);
                if (info.Exists)
                {
                    files.Add(info);
                }
            }
            catch (Exception exception) when (exception is IOException or UnauthorizedAccessException)
            {
                // One unreadable entry must not hide the rest of the catalog.
            }
        }

        return files;
    }

    private static Dictionary<string, FileInfo> IndexByName(IEnumerable<FileInfo> files)
    {
        var result = new Dictionary<string, FileInfo>(StringComparer.OrdinalIgnoreCase);
        foreach (var file in files)
        {
            var name = Path.GetFileNameWithoutExtension(file.Name);
            if (!result.TryGetValue(name, out var existing) || file.LastWriteTimeUtc > existing.LastWriteTimeUtc)
            {
                result[name] = file;
            }
        }

        return result;
    }
}
