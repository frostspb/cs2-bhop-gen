using System.IO;

namespace BhopLauncher.Launcher;

public static class VpkCleaner
{
    public const string Pattern = "bhop_*.vpk";

    /// <summary>
    /// Deletes every <c>bhop_*.vpk</c> in the addon maps directory and in <c>game\csgo\maps</c>.
    /// Returns the deleted paths in ordinal-ignore-case order. Pure filesystem logic, no UI.
    /// </summary>
    public static IReadOnlyList<string> Clean(string? cs2Root)
    {
        var deleted = new List<string>();
        foreach (var directory in Cs2Locator.MapDirectories(cs2Root))
        {
            if (!Directory.Exists(directory))
            {
                continue;
            }

            var matches = Directory
                .EnumerateFiles(directory, Pattern, SearchOption.TopDirectoryOnly)
                .OrderBy(path => path, StringComparer.OrdinalIgnoreCase);
            foreach (var file in matches)
            {
                File.Delete(file);
                deleted.Add(file);
            }
        }

        return deleted;
    }
}
