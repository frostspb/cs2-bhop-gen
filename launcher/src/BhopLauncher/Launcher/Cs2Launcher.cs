using System.Diagnostics;
using System.IO;

namespace BhopLauncher.Launcher;

public static class Cs2Launcher
{
    /// <summary>Local launch only: the VPK is copied into <c>game\csgo\maps</c>, never uploaded to Steam Workshop.</summary>
    public static IReadOnlyList<string> BuildArguments(string mapName)
    {
        ArgumentException.ThrowIfNullOrWhiteSpace(mapName);
        return
        [
            "-insecure", "-novid", "-console",
            "+map", mapName,
            "+sv_cheats", "1",
            "+sv_autobunnyhopping", "1",
            "+sv_enablebunnyhopping", "1",
            "+sv_airaccelerate", "1000",
            "+sv_maxspeed", "3500",
        ];
    }

    public static Process Launch(string? cs2Root, string mapName, CancellationToken ct)
    {
        ct.ThrowIfCancellationRequested();
        var paths = Cs2Locator.Locate(cs2Root, mapName);
        var vpkPath = VpkResolver.EnsurePublished(paths);
        if (vpkPath is null)
        {
            throw new FileNotFoundException(
                $"Compiled VPK not found. Checked: {paths.BuiltVpkPath}, {paths.AddonVpkPath}, {paths.TargetVpkPath}",
                paths.BuiltVpkPath);
        }

        return Launch(cs2Root, mapName, vpkPath, ct);
    }

    /// <summary>Launches CS2 from an explicit VPK source, copying it into <c>game\csgo\maps</c> unless already there.</summary>
    public static Process Launch(string? cs2Root, string mapName, string vpkPath, CancellationToken ct)
    {
        ct.ThrowIfCancellationRequested();
        ArgumentException.ThrowIfNullOrWhiteSpace(vpkPath);
        var paths = Cs2Locator.Locate(cs2Root, mapName);
        if (!File.Exists(vpkPath))
        {
            throw new FileNotFoundException($"Compiled VPK not found: {vpkPath}", vpkPath);
        }

        if (!File.Exists(paths.ExePath))
        {
            throw new FileNotFoundException($"CS2 executable not found: {paths.ExePath}", paths.ExePath);
        }

        if (!string.Equals(Path.GetFullPath(vpkPath), Path.GetFullPath(paths.TargetVpkPath), StringComparison.OrdinalIgnoreCase))
        {
            Directory.CreateDirectory(paths.TargetMapsDirectory);
            File.Copy(vpkPath, paths.TargetVpkPath, overwrite: true);
        }

        var startInfo = new ProcessStartInfo
        {
            FileName = paths.ExePath,
            WorkingDirectory = paths.Root,
            UseShellExecute = false,
        };
        foreach (var argument in BuildArguments(mapName))
        {
            startInfo.ArgumentList.Add(argument);
        }

        ct.ThrowIfCancellationRequested();
        return Process.Start(startInfo) ?? throw new InvalidOperationException("Failed to start CS2.");
    }
}
