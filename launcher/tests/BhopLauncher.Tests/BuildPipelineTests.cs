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
            @"preview: C:\maps\bhop_gen.preview.json",
            @"Building map ""maps\bhop_gen""...",
            "... Building 'world'",
            "Building ray trace environment...",
            "Building map visibility",
            "Voxelize (8 units) took 12.3s",
            "Merge vis clusters ...",
            "Visibility complete in 886.18s.",
            "Bake Lighting",
            "Charting 58 unique meshes",
            "Packing 352 UV charts onto atlas...",
            "Compute block 4/64 on GPU",
            "Baked Lighting Total Time : (0 hrs 0 mins 30 seconds)",
            "Building render clusters... 48 meshes, 343 triangles... 1 clusters (0.00 seconds)",
            "--> Map build finished.",
            @"Pack bhop_gen.vpk (C:\maps)",
            @"VPK: Wrote file C:\maps\bhop_gen.vpk Length 1234",
            "OK: 29 compiled, 0 failed, 0 skipped, 15m:20s",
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
        var details = new List<string>();
        var progress = new List<double>();
        var previews = new List<string>();
        pipeline.StageChanged += stages.Add;
        pipeline.LineReceived += received.Add;
        pipeline.Log += logs.Add;
        pipeline.DetailChanged += details.Add;
        pipeline.ProgressChanged += progress.Add;
        pipeline.PreviewAvailable += previews.Add;

        var result = await pipeline.RunAsync(CancellationToken.None);

        Assert.Equal(0, result.ExitCode);
        Assert.Equal(
            [
                BuildStage.Validating,
                BuildStage.Geometry,
                BuildStage.Visibility,
                BuildStage.Baking,
                BuildStage.Packing,
                BuildStage.PublishingLocal,
                BuildStage.Done,
            ],
            stages);
        Assert.Equal(lines, received);
        Assert.Equal(lines.Length, logs.Count);
        Assert.All(logs, line => Assert.Matches(@"^\[\d{2}:\d{2}:\d{2}\] ", line));
        Assert.Contains("Compute block 4/64 on GPU", details);
        Assert.Contains("Merge vis clusters ...", details);
        Assert.Contains(@"VPK: Wrote file C:\maps\bhop_gen.vpk Length 1234", details);
        Assert.NotEmpty(progress);
        Assert.All(progress, value => Assert.InRange(value, 0, 100));
        Assert.Equal(100, progress[^1], 6);
        Assert.Equal([@"C:\maps\bhop_gen.preview.json"], previews);
        Assert.Equal(BuildStage.Done, pipeline.Stage);
    }

    [Fact]
    public async Task RunAsync_ManualRunner_EmitsLinesOneByOneAndStageChangesBetween()
    {
        var runner = new FakePythonRunner { Manual = true };
        var pipeline = new BuildPipeline(runner, ["all"], BuildCommand.All);
        var geometry = new TaskCompletionSource(TaskCreationOptions.RunContinuationsAsynchronously);
        var visibility = new TaskCompletionSource(TaskCreationOptions.RunContinuationsAsynchronously);
        var baking = new TaskCompletionSource(TaskCreationOptions.RunContinuationsAsynchronously);
        var packing = new TaskCompletionSource(TaskCreationOptions.RunContinuationsAsynchronously);
        var detailChanged = new TaskCompletionSource<string>(TaskCreationOptions.RunContinuationsAsynchronously);
        pipeline.StageChanged += stage =>
        {
            if (stage == BuildStage.Geometry)
            {
                geometry.TrySetResult();
            }
            else if (stage == BuildStage.Visibility)
            {
                visibility.TrySetResult();
            }
            else if (stage == BuildStage.Baking)
            {
                baking.TrySetResult();
            }
            else if (stage == BuildStage.Packing)
            {
                packing.TrySetResult();
            }
        };
        pipeline.DetailChanged += detail =>
        {
            if (detail == "Compute block 2/4 on GPU")
            {
                detailChanged.TrySetResult(detail);
            }
        };

        var run = pipeline.RunAsync(CancellationToken.None);
        await runner.Started;
        Assert.Equal(BuildStage.Generating, pipeline.Stage);

        runner.Emit(@"Building map ""maps\bhop_gen""...");
        await geometry.Task.WaitAsync(TimeSpan.FromSeconds(5));
        Assert.Equal(BuildStage.Geometry, pipeline.Stage);

        runner.Emit("Building map visibility");
        await visibility.Task.WaitAsync(TimeSpan.FromSeconds(5));
        Assert.Equal(BuildStage.Visibility, pipeline.Stage);

        runner.Emit("Bake Lighting");
        await baking.Task.WaitAsync(TimeSpan.FromSeconds(5));
        Assert.Equal(BuildStage.Baking, pipeline.Stage);

        runner.Emit("Compute block 2/4 on GPU");
        Assert.Equal("Compute block 2/4 on GPU", await detailChanged.Task.WaitAsync(TimeSpan.FromSeconds(5)));

        runner.Emit(@"Pack bhop_gen.vpk (C:\maps)");
        await packing.Task.WaitAsync(TimeSpan.FromSeconds(5));
        Assert.Equal(BuildStage.Packing, pipeline.Stage);

        runner.Complete(0);
        var result = await run.WaitAsync(TimeSpan.FromSeconds(5));
        Assert.Equal(0, result.ExitCode);
        Assert.Equal(BuildStage.Done, pipeline.Stage);
        Assert.Equal(100, pipeline.Progress, 6);
    }

    [Fact]
    public async Task RunAsync_ProgressReadsInjectedClockDuringVisibility()
    {
        var now = new DateTimeOffset(2026, 12, 26, 0, 0, 0, TimeSpan.Zero);
        var runner = new FakePythonRunner { Manual = true };
        var pipeline = new BuildPipeline(runner, ["all"], BuildCommand.All, () => now);
        var visibility = new TaskCompletionSource(TaskCreationOptions.RunContinuationsAsynchronously);
        pipeline.StageChanged += stage =>
        {
            if (stage == BuildStage.Visibility)
            {
                visibility.TrySetResult();
            }
        };

        var run = pipeline.RunAsync(CancellationToken.None);
        await runner.Started;
        runner.Emit("Building map visibility");
        await visibility.Task.WaitAsync(TimeSpan.FromSeconds(5));

        var start = BuildStages.Progress(BuildCommand.All, BuildStage.Visibility);
        var width = BuildStages.WeightPercent(BuildCommand.All, BuildStage.Visibility);
        now = now.AddSeconds(300);
        Assert.Equal(start + (0.5 * width), pipeline.Progress, 6);
        now = now.AddSeconds(300);
        Assert.Equal(start + (0.9 * width), pipeline.Progress, 6);
        now = now.AddSeconds(1200);
        Assert.Equal(start + (0.9 * width), pipeline.Progress, 6);

        runner.Complete(0);
        await run.WaitAsync(TimeSpan.FromSeconds(5));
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
    public async Task RunAsync_Compile_ReportsEveryCompilerStage()
    {
        var lines = new[]
        {
            @"Building map ""maps\bhop_gen""...",
            "Building map visibility",
            "Bake Lighting",
            @"Pack bhop_gen.vpk (C:\out)",
            "OK: 1 compiled, 0 failed, 0 skipped, 0m:01s",
            "compiled: 1",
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
        var pipeline = new BuildPipeline(runner, ["compile"], BuildCommand.Compile);
        var stages = new List<BuildStage>();
        pipeline.StageChanged += stages.Add;

        await pipeline.RunAsync(CancellationToken.None);

        Assert.Equal(
            [BuildStage.Visibility, BuildStage.Baking, BuildStage.Packing, BuildStage.Done],
            stages);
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
