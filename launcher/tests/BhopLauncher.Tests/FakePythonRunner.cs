using System.Collections.ObjectModel;
using System.Threading.Channels;
using BhopLauncher.Launcher;

namespace BhopLauncher.Tests;

/// <summary>
/// Scriptable runner. In <see cref="Manual"/> mode tests await <see cref="Started"/>, emit
/// lines one by one with <see cref="Emit"/>, observe the consuming pipeline between emissions,
/// and finish with <see cref="Complete"/>.
/// </summary>
public sealed class FakePythonRunner : IPythonRunner
{
    private readonly Channel<string> _lines = Channel.CreateUnbounded<string>();
    private readonly TaskCompletionSource<ProcessResult> _completion = new(TaskCreationOptions.RunContinuationsAsynchronously);
    private readonly TaskCompletionSource _started = new(TaskCreationOptions.RunContinuationsAsynchronously);

    public Collection<IReadOnlyList<string>> Calls { get; } = [];

    public Func<IReadOnlyList<string>, Action<string>, CancellationToken, Task<ProcessResult>>? Handler { get; init; }

    public bool Manual { get; init; }

    public Task Started => _started.Task;

    public void Emit(string line)
    {
        if (!Manual)
        {
            throw new InvalidOperationException("Emit requires Manual = true.");
        }

        if (!_lines.Writer.TryWrite(line))
        {
            throw new InvalidOperationException("The manual runner has already completed.");
        }
    }

    public void Complete(int exitCode = 0, bool cancelled = false)
    {
        if (!Manual)
        {
            throw new InvalidOperationException("Complete requires Manual = true.");
        }

        _completion.TrySetResult(new ProcessResult(exitCode, cancelled));
        _lines.Writer.TryComplete();
    }

    public Task<ProcessResult> RunModuleAsync(
        IReadOnlyList<string> moduleArguments,
        Action<string> onOutput,
        CancellationToken ct)
    {
        Calls.Add([.. moduleArguments]);
        if (Handler is not null)
        {
            return Handler(moduleArguments, onOutput, ct);
        }

        if (!Manual)
        {
            return Task.FromResult(new ProcessResult(0, false));
        }

        _started.TrySetResult();
        return PumpAsync(onOutput, ct);
    }

    private async Task<ProcessResult> PumpAsync(Action<string> onOutput, CancellationToken ct)
    {
        using var registration = ct.Register(() => _completion.TrySetResult(new ProcessResult(-1, true)));
        try
        {
            while (await _lines.Reader.WaitToReadAsync(ct).ConfigureAwait(false))
            {
                while (_lines.Reader.TryRead(out var line))
                {
                    onOutput(line);
                }
            }
        }
        catch (OperationCanceledException)
        {
            return new ProcessResult(-1, true);
        }

        return await _completion.Task.ConfigureAwait(false);
    }
}
