namespace BhopLauncher.Launcher;

public sealed class PythonRunner : IPythonRunner
{
    private readonly PythonLocation _location;

    public PythonRunner(PythonLocation location)
    {
        _location = location ?? throw new ArgumentNullException(nameof(location));
    }

    public Task<ProcessResult> RunModuleAsync(
        IReadOnlyList<string> moduleArguments,
        Action<string> onOutput,
        CancellationToken ct)
    {
        ArgumentNullException.ThrowIfNull(moduleArguments);
        var arguments = new List<string> { "-u", "-m", "bhop_gen" };
        arguments.AddRange(moduleArguments);
        var environment = new Dictionary<string, string>(StringComparer.OrdinalIgnoreCase);
        foreach (var pair in _location.EnvironmentVariables)
        {
            environment[pair.Key] = pair.Value;
        }

        environment["PYTHONUNBUFFERED"] = "1";
        return ProcessRunner.RunAsync(
            _location.PythonExePath,
            arguments,
            _location.InstallDirectory,
            onOutput,
            environment,
            ct);
    }
}
