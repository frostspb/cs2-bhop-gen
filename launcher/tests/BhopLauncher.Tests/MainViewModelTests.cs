using System.IO;
using BhopLauncher.Launcher;

namespace BhopLauncher.Tests;

public sealed class MainViewModelTests : IDisposable
{
    private readonly string _temp = Path.Combine(Path.GetTempPath(), "BhopLauncherTests", Guid.NewGuid().ToString("N"));

    public void Dispose()
    {
        if (Directory.Exists(_temp))
        {
            Directory.Delete(_temp, recursive: true);
        }
    }

    [Fact]
    public void Defaults_MatchSpec()
    {
        using var scope = new NoSyncContext();

        var vm = new MainViewModel(null);

        Assert.Equal("bhop_gen", vm.MapName);
        Assert.Equal(12, vm.Count);
        Assert.Equal(0, vm.Seed);
        Assert.Equal("medium", vm.Preset);
        Assert.Equal("hazard_industrial", vm.Theme);
        Assert.Equal("day", vm.Time);
        Assert.Equal(Cs2Locator.DefaultRoot, vm.Cs2Root);
        Assert.Equal(string.Empty, vm.Log);
        Assert.False(vm.IsBusy);
        Assert.True(vm.IsInputEnabled);
        Assert.Equal(BuildStage.Idle, vm.Stage);
        Assert.Equal("Готов к работе", vm.StageName);
        Assert.Equal(0, vm.StageProgress);
        Assert.False(vm.IsStageIndeterminate);
        Assert.Equal(TimeSpan.Zero, vm.Elapsed);
        Assert.Equal("00:00", vm.ElapsedText);
        Assert.Empty(vm.Maps);
        Assert.Null(vm.SelectedMapEntry);
    }

    [Fact]
    public async Task GenerateVmapAsync_RunsPythonWithGenArgumentsAndLogsOutput()
    {
        using var scope = new NoSyncContext();
        var runner = new FakeRunner
        {
            Handler = (_, onOutput, _) =>
            {
                onOutput("mapping platforms");
                return Task.FromResult(new ProcessResult(0, false));
            },
        };
        var vm = new MainViewModel(runner) { Seed = 42 };

        await vm.GenerateVmapAsync();

        var vmap = Cs2Locator.Locate(Cs2Locator.DefaultRoot, "bhop_gen").AddonVmapPath;
        var expected = new MapRequest("bhop_gen", 12, 42, "medium", "hazard_industrial", "day").GenArguments(vmap);
        Assert.Single(runner.Calls);
        Assert.Equal(expected, runner.Calls[0]);
        Assert.Contains("mapping platforms", vm.Log);
        Assert.Contains("код выхода 0", vm.Log);
        Assert.Matches(@"\[\d{2}:\d{2}:\d{2}\] ", vm.Log);
        Assert.False(vm.IsBusy);
    }

    [Fact]
    public async Task Busy_DisablesAllCommandsExceptCancel()
    {
        using var scope = new NoSyncContext();
        var entered = new TaskCompletionSource(TaskCreationOptions.RunContinuationsAsynchronously);
        var runner = new FakeRunner
        {
            Handler = async (args, onOutput, ct) =>
            {
                onOutput("started");
                _ = entered.TrySetResult();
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
        var vm = new MainViewModel(runner);

        var run = vm.GenerateVmapAsync();
        await entered.Task;

        Assert.True(vm.IsBusy);
        Assert.False(vm.GenerateVmapCommand.CanExecute(null));
        Assert.False(vm.CompileVpkCommand.CanExecute(null));
        Assert.False(vm.RandomizeSeedCommand.CanExecute(null));
        Assert.False(vm.CleanVpkCommand.CanExecute(null));
        Assert.True(vm.CancelCommand.CanExecute(null));

        vm.CancelCommand.Execute(null);
        await run;

        Assert.False(vm.IsBusy);
        Assert.True(vm.GenerateVmapCommand.CanExecute(null));
        Assert.False(vm.CancelCommand.CanExecute(null));
        Assert.Contains("отменено", vm.Log);
    }

    [Fact]
    public async Task CleanVpkAsync_RespectsConfirmation()
    {
        using var scope = new NoSyncContext();
        var addonMaps = Path.Combine(_temp, "content", "csgo_addons", "bhop_ai", "maps");
        Directory.CreateDirectory(addonMaps);
        var vpk = Path.Combine(addonMaps, "bhop_old.vpk");
        await File.WriteAllTextAsync(vpk, "stub");

        var declined = new MainViewModel(null, _ => false, _temp);
        await declined.CleanVpkAsync();
        Assert.True(File.Exists(vpk));
        Assert.Contains("отменена", declined.Log);

        var accepted = new MainViewModel(null, _ => true, _temp);
        await accepted.CleanVpkAsync();
        Assert.False(File.Exists(vpk));
        Assert.Contains("Удалено файлов: 1", accepted.Log);
    }

    [Fact]
    public async Task GenerateVmapAsync_WithoutPython_LogsErrorInsteadOfThrowing()
    {
        using var scope = new NoSyncContext();
        var vm = new MainViewModel(null);

        await vm.GenerateVmapAsync();

        Assert.Contains("Python не найден", vm.Log);
        Assert.False(vm.IsBusy);
    }

    [Fact]
    public async Task GenerateVmapAsync_InvalidName_LogsError()
    {
        using var scope = new NoSyncContext();
        var runner = new FakeRunner();
        var vm = new MainViewModel(runner) { MapName = "Bad Name" };

        await vm.GenerateVmapAsync();

        Assert.Empty(runner.Calls);
        Assert.Contains("Ошибка:", vm.Log);
    }

    private sealed class FakeRunner : IPythonRunner
    {
        public List<IReadOnlyList<string>> Calls { get; } = [];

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

    private sealed class NoSyncContext : IDisposable
    {
        private readonly SynchronizationContext? _previous = SynchronizationContext.Current;

        public NoSyncContext() => SynchronizationContext.SetSynchronizationContext(null);

        public void Dispose() => SynchronizationContext.SetSynchronizationContext(_previous);
    }
}
