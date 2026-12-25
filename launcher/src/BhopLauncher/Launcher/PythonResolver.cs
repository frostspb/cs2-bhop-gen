using System.IO;

namespace BhopLauncher.Launcher;

public static class PythonResolver
{
    public const string EmbeddedPythonRelativePath = @"python\python.exe";
    public const string EmbeddedPackageDirectoryName = "bhop_gen";
    public const string VenvPythonRelativePath = @".venv\Scripts\python.exe";
    public const string RepoPackageRelativePath = @"src\bhop_gen";
    public const string RepoMarkerFileName = "pyproject.toml";

    /// <summary>
    /// Finds the Python interpreter and package layout:
    /// (1) embedded distribution next to the launcher, (2) repository virtual environment.
    /// Returns <see langword="null"/> when neither layout is complete.
    /// </summary>
    public static PythonLocation? Resolve(string appDir, string? repoDir)
    {
        if (string.IsNullOrWhiteSpace(appDir))
        {
            return null;
        }

        var embedded = TryResolveEmbedded(appDir);
        if (embedded is not null)
        {
            return embedded;
        }

        var repository = string.IsNullOrWhiteSpace(repoDir) ? FindRepoDirectory(appDir) : repoDir;
        return repository is null ? null : TryResolveVenv(repository);
    }

    /// <summary>Walks up from <paramref name="startDir"/> to the first directory containing <c>pyproject.toml</c>.</summary>
    public static string? FindRepoDirectory(string startDir)
    {
        if (string.IsNullOrWhiteSpace(startDir))
        {
            return null;
        }

        var directory = new DirectoryInfo(Path.GetFullPath(startDir));
        while (directory is not null)
        {
            if (File.Exists(Path.Combine(directory.FullName, RepoMarkerFileName)))
            {
                return directory.FullName;
            }

            directory = directory.Parent;
        }

        return null;
    }

    private static PythonLocation? TryResolveEmbedded(string appDir)
    {
        var pythonExe = Path.Combine(appDir, EmbeddedPythonRelativePath);
        var packageDir = Path.Combine(appDir, EmbeddedPackageDirectoryName);
        return File.Exists(pythonExe) && Directory.Exists(packageDir)
            ? new PythonLocation(pythonExe, appDir, PythonInstallationKind.Embedded)
            : null;
    }

    private static PythonLocation? TryResolveVenv(string repoDir)
    {
        var pythonExe = Path.Combine(repoDir, VenvPythonRelativePath);
        var packageDir = Path.Combine(repoDir, RepoPackageRelativePath);
        return File.Exists(pythonExe) && Directory.Exists(packageDir)
            ? new PythonLocation(pythonExe, repoDir, PythonInstallationKind.VirtualEnvironment)
            : null;
    }
}
