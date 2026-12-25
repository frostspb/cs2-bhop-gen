using System.Diagnostics;
using System.IO;
using BhopLauncher.Launcher;

namespace BhopLauncher.Tests;

public sealed class ProcessRunnerTests : IDisposable
{
    private readonly string _temp = Path.Combine(Path.GetTempPath(), "BhopLauncherTests", Guid.NewGuid().ToString("N"));

    public ProcessRunnerTests() => Directory.CreateDirectory(_temp);

    public void Dispose()
    {
        if (Directory.Exists(_temp))
        {
            Directory.Delete(_temp, recursive: true);
        }
    }

    [Fact]
    public async Task RunAsync_CapturesStdoutAndExitCode()
    {
        var lines = new List<string>();

        var result = await ProcessRunner.RunAsync(
            "cmd.exe",
            ["/c", "echo hello"],
            _temp,
            line =>
            {
                lock (lines)
                {
                    lines.Add(line);
                }
            },
            CancellationToken.None);

        Assert.Equal(0, result.ExitCode);
        Assert.False(result.WasCancelled);
        Assert.Contains("hello", lines);
    }

    [Fact]
    public async Task RunAsync_CapturesBothStdoutAndStderr()
    {
        var script = Path.Combine(_temp, "both.cmd");
        File.WriteAllLines(script, ["@echo out-line", "@echo err-line 1>&2"]);
        var lines = new List<string>();

        var result = await ProcessRunner.RunAsync(
            "cmd.exe",
            ["/c", script],
            _temp,
            line =>
            {
                lock (lines)
                {
                    lines.Add(line);
                }
            },
            CancellationToken.None);

        Assert.Equal(0, result.ExitCode);
        Assert.Contains("out-line", lines);
        Assert.Contains(lines, line => line.Trim() == "err-line");
    }

    [Fact]
    public async Task RunAsync_ReportsNonZeroExitCode()
    {
        var result = await ProcessRunner.RunAsync("cmd.exe", ["/c", "exit 7"], _temp, _ => { }, CancellationToken.None);

        Assert.Equal(7, result.ExitCode);
        Assert.False(result.WasCancelled);
    }

    [Fact]
    public async Task RunAsync_Cancellation_KillsProcessTreeAndFinishesQuickly()
    {
        using var cts = new CancellationTokenSource();
        var lines = new List<string>();
        var stopwatch = Stopwatch.StartNew();
        var run = ProcessRunner.RunAsync(
            "cmd.exe",
            ["/c", "ping -n 30 127.0.0.1"],
            _temp,
            line =>
            {
                lock (lines)
                {
                    lines.Add(line);
                }
            },
            cts.Token);
        await Task.Delay(500);
        await cts.CancelAsync();

        var result = await run.WaitAsync(TimeSpan.FromSeconds(15));
        stopwatch.Stop();

        Assert.True(result.WasCancelled);
        // ping would keep the inherited stdout pipe open for ~29 s if only cmd.exe were killed.
        Assert.True(stopwatch.Elapsed < TimeSpan.FromSeconds(12), $"Elapsed: {stopwatch.Elapsed}");
    }

    [Fact]
    public async Task RunAsync_WithAlreadyCancelledToken_Throws()
    {
        using var cts = new CancellationTokenSource();
        await cts.CancelAsync();

        await Assert.ThrowsAnyAsync<OperationCanceledException>(() =>
            ProcessRunner.RunAsync("cmd.exe", ["/c", "echo never"], _temp, _ => { }, cts.Token));
    }
}
