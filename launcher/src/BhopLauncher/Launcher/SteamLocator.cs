using System.IO;
using System.Text.RegularExpressions;
using Microsoft.Win32;

namespace BhopLauncher.Launcher;

/// <summary>Finds the CS2 installation by scanning Steam library folders.</summary>
public static partial class SteamLocator
{
    private const string SteamRegistryKey = @"Software\Valve\Steam";
    private const string SteamRegistryValue = "SteamPath";
    private const string LibraryFoldersRelativePath = @"steamapps\libraryfolders.vdf";
    private const string Cs2FolderName = "Counter-Strike Global Offensive";
    private const string Cs2ExeRelativePath = @"game\bin\win64\cs2.exe";

    /// <summary>
    /// Locates the CS2 root via the Steam registry entry and every library listed in
    /// <c>libraryfolders.vdf</c>. Returns <see langword="null"/> when no library contains CS2.
    /// </summary>
    /// <param name="readSteamPath">Override for reading the Steam path; receives the registry subkey path.</param>
    /// <param name="readLibraryFile">Override for reading a library VDF file; returns <see langword="null"/> when unavailable.</param>
    public static string? FindCs2Root(
        Func<string, string?>? readSteamPath = null,
        Func<string, string?>? readLibraryFile = null)
    {
        var steamPath = (readSteamPath ?? ReadSteamPathFromRegistry)(SteamRegistryKey);
        if (string.IsNullOrWhiteSpace(steamPath))
        {
            return null;
        }

        var normalizedSteam = NormalizePath(steamPath);
        var libraryFileReader = readLibraryFile ?? ReadAllTextOrNull;
        var vdf = libraryFileReader(Path.Combine(normalizedSteam, LibraryFoldersRelativePath));
        var libraries = new List<string> { normalizedSteam };
        if (!string.IsNullOrEmpty(vdf))
        {
            foreach (var library in ParseLibraryPaths(vdf))
            {
                var normalized = NormalizePath(library);
                if (normalized.Length > 0 && !libraries.Contains(normalized, StringComparer.OrdinalIgnoreCase))
                {
                    libraries.Add(normalized);
                }
            }
        }

        foreach (var library in libraries)
        {
            var cs2Root = Path.Combine(library, "steamapps", "common", Cs2FolderName);
            if (File.Exists(Path.Combine(cs2Root, Cs2ExeRelativePath)))
            {
                return cs2Root;
            }
        }

        return null;
    }

    /// <summary>Extracts every <c>"path" "..."</c> value from a VDF file, unescaping backslash pairs.</summary>
    public static IReadOnlyList<string> ParseLibraryPaths(string vdf)
    {
        if (string.IsNullOrEmpty(vdf))
        {
            return [];
        }

        var paths = new List<string>();
        foreach (Match match in PathEntryPattern().Matches(vdf))
        {
            var value = Unescape(match.Groups[1].Value);
            if (!string.IsNullOrWhiteSpace(value))
            {
                paths.Add(value);
            }
        }

        return paths;
    }

    [GeneratedRegex("\"path\"\\s+\"((?:[^\"\\\\]|\\\\.)*)\"", RegexOptions.IgnoreCase | RegexOptions.CultureInvariant)]
    private static partial Regex PathEntryPattern();

    private static string? ReadSteamPathFromRegistry(string subKeyPath)
    {
        try
        {
            using var key = Registry.CurrentUser.OpenSubKey(subKeyPath);
            return key?.GetValue(SteamRegistryValue) as string;
        }
        catch (Exception exception) when (exception is System.Security.SecurityException or UnauthorizedAccessException or IOException)
        {
            return null;
        }
    }

    private static string? ReadAllTextOrNull(string path)
    {
        try
        {
            return File.Exists(path) ? File.ReadAllText(path) : null;
        }
        catch (Exception exception) when (exception is IOException or UnauthorizedAccessException)
        {
            return null;
        }
    }

    private static string NormalizePath(string path) => path.Trim().TrimEnd('\\', '/');

    private static string Unescape(string value) => value.Replace("\\\\", "\\", StringComparison.Ordinal).Replace("\\\"", "\"", StringComparison.Ordinal);
}
