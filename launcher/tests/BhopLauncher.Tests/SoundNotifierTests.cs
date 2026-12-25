using System.IO;
using BhopLauncher.Launcher;

namespace BhopLauncher.Tests;

public sealed class SoundNotifierTests
{
    [Fact]
    public async Task SuccessOperation_FiresExactlyOneAsterisk()
    {
        using var scope = new NoSyncContext();
        var notifier = new FakeSoundNotifier();
        var runner = new FakePythonRunner
        {
            Handler = (_, _, _) => Task.FromResult(new ProcessResult(0, false)),
        };
        var vm = new MainViewModel(runner, sound: notifier);

        await vm.GenerateVmapAsync();

        Assert.Equal(1, notifier.SuccessCount);
        Assert.Equal(0, notifier.FailureCount);
    }

    [Fact]
    public async Task NonZeroExit_FiresExactlyOneHand()
    {
        using var scope = new NoSyncContext();
        var notifier = new FakeSoundNotifier();
        var runner = new FakePythonRunner
        {
            Handler = (_, _, _) => Task.FromResult(new ProcessResult(2, false)),
        };
        var vm = new MainViewModel(runner, sound: notifier);

        await vm.GenerateVmapAsync();

        Assert.Equal(0, notifier.SuccessCount);
        Assert.Equal(1, notifier.FailureCount);
    }

    [Fact]
    public async Task Exception_FiresExactlyOneHand()
    {
        using var scope = new NoSyncContext();
        var notifier = new FakeSoundNotifier();
        var runner = new FakePythonRunner
        {
            Handler = (_, _, _) => throw new InvalidOperationException("boom"),
        };
        var vm = new MainViewModel(runner, sound: notifier);

        await vm.GenerateVmapAsync();

        Assert.Equal(0, notifier.SuccessCount);
        Assert.Equal(1, notifier.FailureCount);
        Assert.Contains("Ошибка: boom", vm.Log);
    }

    [Fact]
    public async Task CancelledOperation_FiresNoSound()
    {
        using var scope = new NoSyncContext();
        var notifier = new FakeSoundNotifier();
        var runner = new FakePythonRunner { Manual = true };
        var vm = new MainViewModel(runner, sound: notifier);

        var run = vm.GenerateVmapAsync();
        await runner.Started;
        vm.CancelCommand.Execute(null);
        await run;

        Assert.Equal(0, notifier.SuccessCount);
        Assert.Equal(0, notifier.FailureCount);
    }

    [Fact]
    public async Task MultiStageBuild_FiresNothingUntilCompletion_ThenOneAsterisk()
    {
        using var scope = new NoSyncContext();
        var temp = Path.Combine(Path.GetTempPath(), "BhopLauncherTests", Guid.NewGuid().ToString("N"));
        Directory.CreateDirectory(temp);
        try
        {
            var notifier = new FakeSoundNotifier();
            var runner = new FakePythonRunner { Manual = true };
            var vm = new MainViewModel(runner, null, temp, sound: notifier);

            var run = vm.BuildAllAsync();
            await runner.Started;

            var lines = new[]
            {
                "theme: hazard_industrial",
                "reachability: 0 violation(s)",
                @"wrote C:\maps\bhop_gen.vmap (1234 bytes)",
                @"Building map ""maps\bhop_gen""...",
                "Building map visibility",
                "Merge vis clusters ...",
                "Bake Lighting",
                "Compute block 4/64 on GPU",
                @"Pack bhop_gen.vpk (C:\maps)",
                "OK: 29 compiled, 0 failed, 0 skipped, 15m:20s",
                "compiled: 3",
                @"published: C:\maps\bhop_gen.vpk",
            };
            foreach (var line in lines)
            {
                runner.Emit(line);
                Assert.Equal(0, notifier.SuccessCount);
                Assert.Equal(0, notifier.FailureCount);
            }

            runner.Complete(0);
            await run.WaitAsync(TimeSpan.FromSeconds(5));

            Assert.Equal(1, notifier.SuccessCount);
            Assert.Equal(0, notifier.FailureCount);
        }
        finally
        {
            Directory.Delete(temp, recursive: true);
        }
    }

    [Fact]
    public async Task CleanAndMissingVpk_MapToOutcomeSounds()
    {
        using var scope = new NoSyncContext();
        var temp = Path.Combine(Path.GetTempPath(), "BhopLauncherTests", Guid.NewGuid().ToString("N"));
        Directory.CreateDirectory(temp);
        try
        {
            var declinedNotifier = new FakeSoundNotifier();
            var declined = new MainViewModel(null, _ => false, temp, sound: declinedNotifier);
            await declined.CleanVpkAsync();
            Assert.Equal(0, declinedNotifier.SuccessCount);
            Assert.Equal(0, declinedNotifier.FailureCount);

            var cleanedNotifier = new FakeSoundNotifier();
            var cleaned = new MainViewModel(null, _ => true, temp, sound: cleanedNotifier);
            await cleaned.CleanVpkAsync();
            Assert.Equal(1, cleanedNotifier.SuccessCount);
            Assert.Equal(0, cleanedNotifier.FailureCount);

            var missingNotifier = new FakeSoundNotifier();
            var missing = new MainViewModel(null, null, temp, sound: missingNotifier) { MapName = "bhop_missing" };
            await missing.LaunchCs2Async();
            Assert.Equal(0, missingNotifier.SuccessCount);
            Assert.Equal(1, missingNotifier.FailureCount);
        }
        finally
        {
            Directory.Delete(temp, recursive: true);
        }
    }

    private sealed class FakeSoundNotifier : ISoundNotifier
    {
        public int SuccessCount { get; private set; }

        public int FailureCount { get; private set; }

        public void Success() => SuccessCount++;

        public void Failure() => FailureCount++;
    }

    private sealed class NoSyncContext : IDisposable
    {
        private readonly SynchronizationContext? _previous = SynchronizationContext.Current;

        public NoSyncContext() => SynchronizationContext.SetSynchronizationContext(null);

        public void Dispose() => SynchronizationContext.SetSynchronizationContext(_previous);
    }
}
