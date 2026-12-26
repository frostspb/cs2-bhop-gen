using System.IO;

namespace BhopLauncher.Launcher;

public sealed record Cs2Paths(
    string Root,
    string ExePath,
    string AddonMapsDirectory,
    string AddonVmapPath,
    string AddonVpkPath,
    string BuiltVpkPath,
    string TargetMapsDirectory,
    string TargetVpkPath);

public static class Cs2Locator
{
    public const string DefaultRoot = @"C:\Program Files (x86)\Steam\steamapps\common\Counter-Strike Global Offensive";
    public const string AddonName = "bhop_ai";

    public static string NormalizeRoot(string? root) =>
        string.IsNullOrWhiteSpace(root) ? DefaultRoot : root.Trim().TrimEnd('\\', '/');

    public static bool IsDefaultRoot(string? root) =>
        string.Equals(NormalizeRoot(root), DefaultRoot, StringComparison.OrdinalIgnoreCase);

    /// <summary>Addon map source directory (<c>content\csgo_addons\bhop_ai\maps</c>).</summary>
    public static string AddonMapsDirectory(string? root) =>
        Path.Combine(NormalizeRoot(root), "content", "csgo_addons", AddonName, "maps");

    /// <summary>
    /// Directory where resourcecompiler writes compiled VPKs
    /// (<c>game\csgo_addons\bhop_ai\maps</c>, see <c>src/bhop_gen/compiler/runner.py</c>, <c>vpk_path</c>).
    /// </summary>
    public static string BuiltVpkDirectory(string? root) =>
        Path.Combine(NormalizeRoot(root), "game", "csgo_addons", AddonName, "maps");

    /// <summary>Directories that hold compiled / addon / published VPK files, in lookup order.</summary>
    public static IReadOnlyList<string> MapDirectories(string? root)
    {
        var normalized = NormalizeRoot(root);
        return
        [
            BuiltVpkDirectory(normalized),
            AddonMapsDirectory(normalized),
            Path.Combine(normalized, "game", "csgo", "maps"),
        ];
    }

    public static Cs2Paths Locate(string? root, string mapName)
    {
        ArgumentException.ThrowIfNullOrWhiteSpace(mapName);
        var normalized = NormalizeRoot(root);
        var addonMaps = AddonMapsDirectory(normalized);
        var builtMaps = BuiltVpkDirectory(normalized);
        var targetMaps = Path.Combine(normalized, "game", "csgo", "maps");
        return new Cs2Paths(
            normalized,
            Path.Combine(normalized, "game", "bin", "win64", "cs2.exe"),
            addonMaps,
            Path.Combine(addonMaps, mapName + ".vmap"),
            Path.Combine(addonMaps, mapName + ".vpk"),
            Path.Combine(builtMaps, mapName + ".vpk"),
            targetMaps,
            Path.Combine(targetMaps, mapName + ".vpk"));
    }
}
