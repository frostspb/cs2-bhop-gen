using System.IO;
using BhopLauncher.Launcher;

namespace BhopLauncher.Tests;

public sealed class PythonResolverTests : IDisposable
{
    private readonly string _root = Path.Combine(Path.GetTempPath(), "BhopLauncherTests", Guid.NewGuid().ToString("N"));

    public PythonResolverTests() => Directory.CreateDirectory(_root);

    public void Dispose()
    {
        if (Directory.Exists(_root))
        {
            Directory.Delete(_root, recursive: true);
        }
    }

    [Fact]
    public void Resolve_PrefersEmbedded_WhenBothLayoutsExist()
    {
        var appDir = CreateDir("embedded_app");
        var exe = CreateFile("embedded_app", "python", "python.exe");
        CreateDir("embedded_app", "bhop_gen");
        var repo = CreateDir("repo");
        CreateFile("repo", "pyproject.toml");
        CreateFile("repo", ".venv", "Scripts", "python.exe");
        CreateDir("repo", "src", "bhop_gen");

        var location = PythonResolver.Resolve(appDir, repo);

        Assert.NotNull(location);
        Assert.Equal(PythonInstallationKind.Embedded, location.Kind);
        Assert.Equal(exe, location.PythonExePath);
        Assert.Equal(appDir, location.InstallDirectory);
        Assert.Empty(location.EnvironmentVariables);
    }

    [Fact]
    public void Resolve_UsesVenvFallback_WithExplicitRepoDir()
    {
        var appDir = CreateDir("app_without_python");
        var repo = CreateDir("repo");
        var exe = CreateFile("repo", ".venv", "Scripts", "python.exe");
        CreateDir("repo", "src", "bhop_gen");

        var location = PythonResolver.Resolve(appDir, repo);

        Assert.NotNull(location);
        Assert.Equal(PythonInstallationKind.VirtualEnvironment, location.Kind);
        Assert.Equal(exe, location.PythonExePath);
        Assert.Equal(repo, location.InstallDirectory);
        Assert.Empty(location.EnvironmentVariables);
    }

    [Fact]
    public void Resolve_FindsRepoDir_InAncestorWithPyproject()
    {
        var repo = CreateDir("repo");
        CreateFile("repo", "pyproject.toml");
        var exe = CreateFile("repo", ".venv", "Scripts", "python.exe");
        CreateDir("repo", "src", "bhop_gen");
        var appDir = CreateDir("repo", "launcher", "bin", "Debug");

        var location = PythonResolver.Resolve(appDir, null);

        Assert.NotNull(location);
        Assert.Equal(PythonInstallationKind.VirtualEnvironment, location.Kind);
        Assert.Equal(exe, location.PythonExePath);
        Assert.Equal(repo, location.InstallDirectory);
    }

    [Fact]
    public void Resolve_ReturnsNull_WhenNothingFound()
    {
        var appDir = CreateDir("empty_app");

        Assert.Null(PythonResolver.Resolve(appDir, null));
        Assert.Null(PythonResolver.Resolve(appDir, CreateDir("empty_repo")));
    }

    [Fact]
    public void Resolve_IgnoresEmbeddedExe_WhenPackageDirMissing()
    {
        var appDir = CreateDir("app_missing_pkg");
        CreateFile("app_missing_pkg", "python", "python.exe");
        var repo = CreateDir("repo");
        var venvExe = CreateFile("repo", ".venv", "Scripts", "python.exe");
        CreateDir("repo", "src", "bhop_gen");

        var location = PythonResolver.Resolve(appDir, repo);

        Assert.NotNull(location);
        Assert.Equal(PythonInstallationKind.VirtualEnvironment, location.Kind);
        Assert.Equal(venvExe, location.PythonExePath);
    }

    [Fact]
    public void Resolve_IgnoresVenv_WhenPackageDirMissing()
    {
        var appDir = CreateDir("app");
        var repo = CreateDir("repo_missing_pkg");
        CreateFile("repo_missing_pkg", ".venv", "Scripts", "python.exe");

        Assert.Null(PythonResolver.Resolve(appDir, repo));
    }

    private string CreateDir(params string[] parts)
    {
        var path = Path.Combine([_root, .. parts]);
        Directory.CreateDirectory(path);
        return path;
    }

    private string CreateFile(params string[] parts)
    {
        var path = Path.Combine([_root, .. parts]);
        Directory.CreateDirectory(Path.GetDirectoryName(path)!);
        File.WriteAllText(path, string.Empty);
        return path;
    }
}
