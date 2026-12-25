namespace BhopLauncher.Launcher;

public enum PythonInstallationKind
{
    Embedded,
    VirtualEnvironment,
}

/// <summary>Resolved interpreter plus the environment needed to import <c>bhop_gen</c>.</summary>
public sealed record PythonLocation(string PythonExePath, string InstallDirectory, PythonInstallationKind Kind)
{
    /// <summary>
    /// Extra environment variables the process runner must set for this interpreter.
    /// Both layouts need none: the embedded distribution relies on its <c>python._pth</c>
    /// (which lists <c>.</c>, so the sibling <c>bhop_gen</c> directory is importable),
    /// and the repository virtual environment already has the editable package installed.
    /// </summary>
    public IReadOnlyDictionary<string, string> EnvironmentVariables { get; } = new Dictionary<string, string>();
}
