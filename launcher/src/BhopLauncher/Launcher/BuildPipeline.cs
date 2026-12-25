using System.Diagnostics;
using System.Diagnostics.CodeAnalysis;
using System.Globalization;
using System.Text.RegularExpressions;

namespace BhopLauncher.Launcher;

/// <summary>Runs one generator CLI command, exposing stage transitions, details, progress, raw lines, formatted log lines and elapsed ticks.</summary>
public sealed partial class BuildPipeline
{
    private readonly IPythonRunner _runner;
    private readonly IReadOnlyList<string> _arguments;
    private readonly StageParser _parser;
    private double _lastProgress;

    public BuildPipeline(
        IPythonRunner runner,
        IReadOnlyList<string> arguments,
        BuildCommand command,
        Func<DateTimeOffset>? clock = null)
    {
        _runner = runner ?? throw new ArgumentNullException(nameof(runner));
        _arguments = arguments ?? throw new ArgumentNullException(nameof(arguments));
        _parser = new StageParser(command, clock);
        _lastProgress = _parser.Progress;
    }

    [SuppressMessage("Design", "CA1003:Use generic event handler instances", Justification = "Pipeline callbacks use Action<T> payloads as specified; no sender/EventArgs needed.")]
    public event Action<BuildStage>? StageChanged;

    [SuppressMessage("Design", "CA1003:Use generic event handler instances", Justification = "Pipeline callbacks use Action<T> payloads as specified; no sender/EventArgs needed.")]
    public event Action<string>? LineReceived;

    [SuppressMessage("Design", "CA1003:Use generic event handler instances", Justification = "Pipeline callbacks use Action<T> payloads as specified; no sender/EventArgs needed.")]
    public event Action<string>? Log;

    [SuppressMessage("Design", "CA1003:Use generic event handler instances", Justification = "Pipeline callbacks use Action<T> payloads as specified; no sender/EventArgs needed.")]
    public event Action<TimeSpan>? Elapsed;

    [SuppressMessage("Design", "CA1003:Use generic event handler instances", Justification = "Pipeline callbacks use Action<T> payloads as specified; no sender/EventArgs needed.")]
    public event Action<string>? DetailChanged;

    [SuppressMessage("Design", "CA1003:Use generic event handler instances", Justification = "Pipeline callbacks use Action<T> payloads as specified; no sender/EventArgs needed.")]
    public event Action<double>? ProgressChanged;

    [SuppressMessage("Design", "CA1003:Use generic event handler instances", Justification = "Pipeline callbacks use Action<T> payloads as specified; no sender/EventArgs needed.")]
    public event Action<string>? PreviewAvailable;

    public BuildStage Stage => _parser.Stage;

    public string? Detail => _parser.Detail;

    public double Progress => _parser.Progress;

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
                var stageBefore = _parser.Stage;
                var detailBefore = _parser.Detail;
                _parser.OnExit(result.ExitCode);
                PublishChanges(stageBefore, detailBefore, _lastProgress);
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
                var progress = _parser.Progress;
                if (Math.Abs(progress - _lastProgress) > 1e-6)
                {
                    _lastProgress = progress;
                    ProgressChanged?.Invoke(progress);
                }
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
        if (TryExtractPreview(line, out var previewPath))
        {
            PreviewAvailable?.Invoke(previewPath);
        }

        var stageBefore = _parser.Stage;
        var detailBefore = _parser.Detail;
        _parser.OnLine(line);
        PublishChanges(stageBefore, detailBefore, _lastProgress);
    }

    private void PublishChanges(BuildStage stageBefore, string? detailBefore, double progressBefore)
    {
        var stageAfter = _parser.Stage;
        if (stageAfter != stageBefore)
        {
            StageChanged?.Invoke(stageAfter);
        }

        if (!string.Equals(_parser.Detail, detailBefore, StringComparison.Ordinal))
        {
            DetailChanged?.Invoke(_parser.Detail ?? string.Empty);
        }

        var progressAfter = _parser.Progress;
        if (Math.Abs(progressAfter - progressBefore) > 1e-6)
        {
            _lastProgress = progressAfter;
            ProgressChanged?.Invoke(progressAfter);
        }
    }

    private static bool TryExtractPreview(string line, out string path)
    {
        var match = PreviewPattern().Match(line);
        if (match.Success)
        {
            path = match.Groups["path"].Value.Trim();
            return path.Length > 0;
        }

        path = string.Empty;
        return false;
    }

    [GeneratedRegex(@"^\s*(?:\[[^\]\r\n]*\]\s*)*preview:\s*(?<path>.+?)\s*$", RegexOptions.IgnoreCase | RegexOptions.CultureInvariant)]
    private static partial Regex PreviewPattern();
}
