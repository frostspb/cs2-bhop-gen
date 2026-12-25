using System.Diagnostics;
using System.Diagnostics.CodeAnalysis;
using System.Globalization;

namespace BhopLauncher.Launcher;

/// <summary>Runs one generator CLI command, exposing stage transitions, raw lines, formatted log lines and elapsed ticks.</summary>
public sealed class BuildPipeline
{
    private readonly IPythonRunner _runner;
    private readonly IReadOnlyList<string> _arguments;
    private readonly bool _isAllCommand;
    private BuildStage _stage;

    public BuildPipeline(IPythonRunner runner, IReadOnlyList<string> arguments, BuildCommand command)
    {
        _runner = runner ?? throw new ArgumentNullException(nameof(runner));
        _arguments = arguments ?? throw new ArgumentNullException(nameof(arguments));
        _isAllCommand = command == BuildCommand.All;
        _stage = BuildStages.StagesFor(command)[0];
    }

    [SuppressMessage("Design", "CA1003:Use generic event handler instances", Justification = "Pipeline callbacks use Action<T> payloads as specified; no sender/EventArgs needed.")]
    public event Action<BuildStage>? StageChanged;

    [SuppressMessage("Design", "CA1003:Use generic event handler instances", Justification = "Pipeline callbacks use Action<T> payloads as specified; no sender/EventArgs needed.")]
    public event Action<string>? LineReceived;

    [SuppressMessage("Design", "CA1003:Use generic event handler instances", Justification = "Pipeline callbacks use Action<T> payloads as specified; no sender/EventArgs needed.")]
    public event Action<string>? Log;

    [SuppressMessage("Design", "CA1003:Use generic event handler instances", Justification = "Pipeline callbacks use Action<T> payloads as specified; no sender/EventArgs needed.")]
    public event Action<TimeSpan>? Elapsed;

    public BuildStage Stage => _stage;

    public static string FormatLogLine(string line) =>
        $"[{DateTime.Now.ToString("HH:mm:ss", CultureInfo.InvariantCulture)}] {line}";

    public async Task<ProcessResult> RunAsync(CancellationToken ct)
    {
        using var timerCts = CancellationTokenSource.CreateLinkedTokenSource(ct);
        var stopwatch = Stopwatch.StartNew();
        var timerTask = RunTimerAsync(stopwatch, timerCts.Token);
        try
        {
            var result = await _runner.RunModuleAsync(_arguments, OnOutput, ct).ConfigureAwait(false);
            if (!result.WasCancelled)
            {
                Advance(StageParser.OnExit(_stage, result.ExitCode));
            }

            return result;
        }
        finally
        {
            stopwatch.Stop();
            await timerCts.CancelAsync().ConfigureAwait(false);
            await timerTask.ConfigureAwait(false);
        }
    }

    private async Task RunTimerAsync(Stopwatch stopwatch, CancellationToken ct)
    {
        using var timer = new PeriodicTimer(TimeSpan.FromSeconds(1));
        try
        {
            while (await timer.WaitForNextTickAsync(ct).ConfigureAwait(false))
            {
                Elapsed?.Invoke(stopwatch.Elapsed);
            }
        }
        catch (OperationCanceledException)
        {
            // The pipeline completed or was cancelled; the timer stops here.
        }
    }

    private void OnOutput(string line)
    {
        LineReceived?.Invoke(line);
        Log?.Invoke(FormatLogLine(line));
        Advance(StageParser.OnLine(_stage, line, _isAllCommand));
    }

    private void Advance(BuildStage next)
    {
        if (next == _stage)
        {
            return;
        }

        _stage = next;
        StageChanged?.Invoke(next);
    }
}
