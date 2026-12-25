using System.Collections.Concurrent;
using BhopLauncher.Launcher;

namespace BhopLauncher.Tests;

public sealed class BuildPipelineTests
{
    [Fact]
    public async Task RunAsync_All_RaisesEveryStageInOrderWithLinesAndLogs()
    {
        var lines = new[]
        {
            "theme: hazard_industrial",
            "time: day",
            "reachability: 0 violation(s)",
            @"wrote C:\maps\bhop_gen.vmap (1234 bytes)",
            "compiled: 3",
            "failed: 0",
            "duration: 1.0s",
            @"vpk: C:\out\bhop_gen.vpk",
            @"published: C:\maps\bhop_gen.vpk",
        };
        var runner = new FakePythonRunner
        {
            Handler = (_, onOutput, _) =>
            {
                foreach (var line in lines)
                {
                    onOutput(line);
                }

                return Task.FromResult(new ProcessResult(0, false));
            },
        };
        var pipeline = new BuildPipeline(runner, ["all", "--name", "bhop_gen"], BuildCommand.All);
        var stages = new List<BuildStage>();
        var received = new List<string>();
        var logs = new List<string>();
        pipeline.StageChanged += stages.Add;
        pipeline.LineReceived += received.Add;
        pipeline.Log += logs.Add;

        var result = await pipeline.RunAsync(CancellationToken.None);

        Assert.Equal(0, result.ExitCode);
        Assert.Equal(
            [BuildStage.Validating, BuildStage.Compiling, BuildStage.PublishingLocal, BuildStage.Done],
            stages);
        Assert.Equal(lines, received);
        Assert.Equal(lines.Length, logs.Count);
        Assert.All(logs, line => Assert.Matches(@"^\[\d{2}:\d{2}:\d{2}\] ", line));
        Assert.Equal(BuildStage.Done, pipeline.Stage);
    }

    [Fact]
    public async Task RunAsync_Gen_RaisesValidatingThenDone()
    {
        var runner = new FakePythonRunner
        {
            Handler = (_, onOutput, _) =>
            {
                onOutput("reachability: 0 violation(s)");
                onOutput(@"wrote C:\maps\bhop_gen.vmap (10 bytes)");
                return Task.FromResult(new ProcessResult(0, false));
            },
        };
        var pipeline = new BuildPipeline(runner, ["gen"], BuildCommand.Generate);
        var stages = new List<BuildStage>();
        pipeline.StageChanged += stages.Add;

        await pipeline.RunAsync(CancellationToken.None);

        Assert.Equal([BuildStage.Validating, BuildStage.Done], stages);
    }

    [Fact]
    public async Task RunAsync_Compile_SkipsPublishingStage()
    {
        var runner = new FakePythonRunner
        {
            Handler = (_, onOutput, _) =>
            {
                onOutput("compiled: 2");
                return Task.FromResult(new ProcessResult(0, false));
            },
        };
        var pipeline = new BuildPipeline(runner, ["compile"], BuildCommand.Compile);
        var stages = new List<BuildStage>();
        pipeline.StageChanged += stages.Add;

        await pipeline.RunAsync(CancellationToken.None);

        Assert.Equal([BuildStage.Done], stages);
    }

    [Fact]
    public async Task RunAsync_NonZeroExit_KeepsStageAndNeverRaisesDone()
    {
        var runner = new FakePythonRunner
        {
            Handler = (_, onOutput, _) =>
            {
                onOutput("reachability: 0 violation(s)");
                return Task.FromResult(new ProcessResult(1, false));
            },
        };
        var pipeline = new BuildPipeline(runner, ["all"], BuildCommand.All);
        var stages = new List<BuildStage>();
        pipeline.StageChanged += stages.Add;

        var result = await pipeline.RunAsync(CancellationToken.None);

        Assert.Equal(1, result.ExitCode);
        Assert.Equal([BuildStage.Validating], stages);
        Assert.Equal(BuildStage.Validating, pipeline.Stage);
    }

    [Fact]
    public async Task RunAsync_Elapsed_TicksAtLeastOnceAndStopsAfterCompletion()
    {
        var runner = new FakePythonRunner
        {
            Handler = async (_, _, ct) =>
            {
                await Task.Delay(1300, ct);
                return new ProcessResult(0, false);
            },
        };
        var pipeline = new BuildPipeline(runner, ["gen"], BuildCommand.Generate);
        var ticks = new ConcurrentQueue<TimeSpan>();
        pipeline.Elapsed += ticks.Enqueue;

        await pipeline.RunAsync(CancellationToken.None);

        Assert.NotEmpty(ticks);
        Assert.True(ticks.Last() >= TimeSpan.FromMilliseconds(900));
        var countAfterRun = ticks.Count;
        await Task.Delay(1300);
        Assert.Equal(countAfterRun, ticks.Count);
        Assert.Equal(BuildStage.Done, pipeline.Stage);
    }

    [Fact]
    public async Task RunAsync_Cancelled_StopsTimerAndRaisesNothingAfterCompletion()
    {
        var entered = new TaskCompletionSource(TaskCreationOptions.RunContinuationsAsynchronously);
        var runner = new FakePythonRunner
        {
            Handler = async (_, onOutput, ct) =>
            {
                onOutput("theme: hazard_industrial");
                entered.TrySetResult();
                try
                {
                    await Task.Delay(Timeout.Infinite, ct);
                    return new ProcessResult(0, false);
                }
                catch (OperationCanceledException)
                {
                    return new ProcessResult(-1, true);
                }
            },
        };
        var pipeline = new BuildPipeline(runner, ["all"], BuildCommand.All);
        var stages = new List<BuildStage>();
        var ticks = new ConcurrentQueue<TimeSpan>();
        var logs = new List<string>();
        pipeline.StageChanged += stages.Add;
        pipeline.Elapsed += ticks.Enqueue;
        pipeline.Log += logs.Add;
        using var cts = new CancellationTokenSource();

        var run = pipeline.RunAsync(cts.Token);
        await entered.Task;
        await cts.CancelAsync();
        var result = await run;

        Assert.True(result.WasCancelled);
        Assert.Empty(stages);
        Assert.Equal(BuildStage.Generating, pipeline.Stage);
        var stageCount = stages.Count;
        var tickCount = ticks.Count;
        var logCount = logs.Count;

        await Task.Delay(1300);

        Assert.Equal(stageCount, stages.Count);
        Assert.Equal(tickCount, ticks.Count);
        Assert.Equal(logCount, logs.Count);
    }
}
