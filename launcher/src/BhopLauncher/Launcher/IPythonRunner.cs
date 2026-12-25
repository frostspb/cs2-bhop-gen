namespace BhopLauncher.Launcher;

public interface IPythonRunner
{
    Task<ProcessResult> RunModuleAsync(IReadOnlyList<string> moduleArguments, Action<string> onOutput, CancellationToken ct);
}
