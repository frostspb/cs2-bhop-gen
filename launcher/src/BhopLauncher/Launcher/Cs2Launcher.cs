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
        if (!File.Exists(paths.AddonVpkPath))
        {
            throw new FileNotFoundException($"Compiled addon VPK not found: {paths.AddonVpkPath}", paths.AddonVpkPath);
        }

        if (!File.Exists(paths.ExePath))
        {
            throw new FileNotFoundException($"CS2 executable not found: {paths.ExePath}", paths.ExePath);
        }

        Directory.CreateDirectory(paths.TargetMapsDirectory);
        File.Copy(paths.AddonVpkPath, paths.TargetVpkPath, overwrite: true);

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
