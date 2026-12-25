using System.Collections.ObjectModel;
using BhopLauncher.Launcher;

namespace BhopLauncher.Tests;

public sealed class FakePythonRunner : IPythonRunner
{
    public Collection<IReadOnlyList<string>> Calls { get; } = [];

    public Func<IReadOnlyList<string>, Action<string>, CancellationToken, Task<ProcessResult>>? Handler { get; init; }

    public Task<ProcessResult> RunModuleAsync(
        IReadOnlyList<string> moduleArguments,
        Action<string> onOutput,
        CancellationToken ct)
    {
        Calls.Add([.. moduleArguments]);
        return Handler is null
            ? Task.FromResult(new ProcessResult(0, false))
            : Handler(moduleArguments, onOutput, ct);
    }
}
