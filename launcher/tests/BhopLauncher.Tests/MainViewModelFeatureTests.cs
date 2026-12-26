using System.IO;
using BhopLauncher.Launcher;

namespace BhopLauncher.Tests;

public sealed class MainViewModelFeatureTests : IDisposable
{
    private readonly string _temp = Path.Combine(Path.GetTempPath(), "BhopLauncherTests", Guid.NewGuid().ToString("N"));

    public MainViewModelFeatureTests() => Directory.CreateDirectory(_temp);

    public void Dispose()
    {
        if (Directory.Exists(_temp))
        {
            Directory.Delete(_temp, recursive: true);
        }
    }

    [Fact]
    public async Task BuildAllAsync_DisablesInputWhileBusy_AndReenablesAfter()
    {
        using var scope = new NoSyncContext();
        var entered = new TaskCompletionSource(TaskCreationOptions.RunContinuationsAsynchronously);
        var release = new TaskCompletionSource(TaskCreationOptions.RunContinuationsAsynchronously);
        var runner = new FakePythonRunner
        {
            Handler = async (_, onOutput, _) =>
            {
                onOutput("theme: hazard_industrial");
                entered.TrySetResult();
                await release.Task;
                onOutput("compiled: 2");
                return new ProcessResult(0, false);
            },
        };
        var vm = new MainViewModel(runner) { Seed = 7 };

        var run = vm.BuildAllAsync();
        await entered.Task;

        Assert.True(vm.IsBusy);
        Assert.False(vm.IsInputEnabled);
        Assert.False(vm.BuildAllCommand.CanExecute(null));
        Assert.False(vm.GenerateVmapCommand.CanExecute(null));
        Assert.False(vm.CompileVpkCommand.CanExecute(null));
        Assert.True(vm.CancelCommand.CanExecute(null));
        Assert.False(vm.IsStageIndeterminate);

        _ = release.TrySetResult();
        await run;

        Assert.False(vm.IsBusy);
        Assert.True(vm.IsInputEnabled);
        Assert.True(vm.BuildAllCommand.CanExecute(null));
        Assert.False(vm.CancelCommand.CanExecute(null));
        var vmap = Cs2Locator.Locate(Cs2Locator.DefaultRoot, "bhop_gen").AddonVmapPath;
        var expected = new MapRequest("bhop_gen", 12, 7, "medium", "hazard_industrial", "day").AllArguments(vmap);
        Assert.Single(runner.Calls);
        Assert.Equal(expected, runner.Calls[0]);
        Assert.Equal(BuildStage.Done, vm.Stage);
        Assert.Equal("Готово", vm.StageName);
        Assert.Equal(100, vm.StageProgress);
        Assert.False(vm.IsStageIndeterminate);
        Assert.Contains("Сборка всего: код выхода 0", vm.Log);
    }

    [Fact]
    public async Task BuildAllAsync_AutoSelectsFreshlyBuiltMap_AndSavesSettings()
    {
        using var scope = new NoSyncContext();
        var store = new SettingsStore(Path.Combine(_temp, "settings.json"));
        var paths = Cs2Locator.Locate(_temp, "bhop_fresh");
        var runner = new FakePythonRunner
        {
            Handler = async (_, _, ct) =>
            {
                Directory.CreateDirectory(paths.AddonMapsDirectory);
                await File.WriteAllTextAsync(paths.AddonVpkPath, "stub", ct);
                return new ProcessResult(0, false);
            },
        };
        var vm = new MainViewModel(runner, null, _temp, store) { MapName = "bhop_fresh" };

        await vm.BuildAllAsync();

        Assert.Equal("bhop_fresh", vm.MapName);
        var entry = Assert.Single(vm.Maps);
        Assert.Equal("bhop_fresh", entry.Name);
        Assert.Same(entry, vm.SelectedMapEntry);
        Assert.True(File.Exists(Path.Combine(_temp, "settings.json")));
        var saved = store.Load();
        Assert.Equal("bhop_fresh", saved.MapName);
        Assert.Equal("bhop_fresh", saved.SelectedMap);
        Assert.Equal(_temp, saved.Cs2Root);
    }

    [Fact]
    public async Task BuildAllAsync_CancelKeepsWorking()
    {
        using var scope = new NoSyncContext();
        var entered = new TaskCompletionSource(TaskCreationOptions.RunContinuationsAsynchronously);
        var runner = new FakePythonRunner
        {
            Handler = async (_, _, ct) =>
            {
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
        var vm = new MainViewModel(runner);

        var run = vm.BuildAllAsync();
        await entered.Task;
        vm.CancelCommand.Execute(null);
        await run;

        Assert.False(vm.IsBusy);
        Assert.True(vm.IsInputEnabled);
        Assert.True(vm.BuildAllCommand.CanExecute(null));
        Assert.NotEqual(BuildStage.Done, vm.Stage);
        Assert.Contains("отменено", vm.Log);
    }

    [Fact]
    public void LoadSettings_AppliesSavedValues()
    {
        using var scope = new NoSyncContext();
        var store = new SettingsStore(Path.Combine(_temp, "settings.json"));
        store.Save(new LauncherSettings
        {
            Cs2Root = _temp,
            MapName = "bhop_saved",
            Count = 30,
            Seed = 99,
            Preset = "hard",
            Theme = "greybox_dev",
            Time = "night",
            SelectedMap = "bhop_saved",
        });
        var paths = Cs2Locator.Locate(_temp, "bhop_saved");
        Directory.CreateDirectory(paths.AddonMapsDirectory);
        File.WriteAllText(paths.AddonVpkPath, "stub");
        var locatorCalls = 0;
        var vm = new MainViewModel(
            null,
            settings: store,
            locateCs2Root: () =>
            {
                locatorCalls++;
                return null;
            });

        vm.LoadSettings();

        Assert.Equal(0, locatorCalls);
        Assert.Equal(_temp, vm.Cs2Root);
        Assert.Equal("bhop_saved", vm.MapName);
        Assert.Equal(30, vm.Count);
        Assert.Equal(99, vm.Seed);
        Assert.Equal("hard", vm.Preset);
        Assert.Equal("greybox_dev", vm.Theme);
        Assert.Equal("night", vm.Time);
        Assert.Equal("bhop_saved", Assert.Single(vm.Maps).Name);
        Assert.Equal("bhop_saved", vm.SelectedMapEntry?.Name);
    }

    [Fact]
    public void LoadSettings_MissingFile_AppliesDefaults()
    {
        using var scope = new NoSyncContext();
        var store = new SettingsStore(Path.Combine(_temp, "missing.json"));
        var vm = new MainViewModel(null, settings: store, locateCs2Root: () => _temp);

        vm.LoadSettings();

        Assert.True(vm.Cs2Root == _temp || vm.Cs2Root == Cs2Locator.DefaultRoot);
        Assert.Equal("bhop_gen", vm.MapName);
        Assert.Equal(12, vm.Count);
        Assert.Equal(0, vm.Seed);
        Assert.Equal("medium", vm.Preset);
        Assert.Equal("hazard_industrial", vm.Theme);
        Assert.Equal("day", vm.Time);
        Assert.Null(vm.SelectedMapEntry);
    }

    [Fact]
    public void LoadSettings_SavedRootMissing_UsesLocatorThenDefault()
    {
        using var scope = new NoSyncContext();
        var store = new SettingsStore(Path.Combine(_temp, "settings.json"));
        store.Save(new LauncherSettings { Cs2Root = Path.Combine(_temp, "does_not_exist") });
        var calls = 0;
        var withLocator = new MainViewModel(
            null,
            settings: store,
            locateCs2Root: () =>
            {
                calls++;
                return _temp;
            });

        withLocator.LoadSettings();

        Assert.Equal(1, calls);
        Assert.Equal(_temp, withLocator.Cs2Root);

        var withoutLocator = new MainViewModel(null, settings: store, locateCs2Root: () => null);

        withoutLocator.LoadSettings();

        Assert.Equal(Cs2Locator.DefaultRoot, withoutLocator.Cs2Root);
    }

    [Fact]
    public async Task LaunchCs2Async_WhenNoVpk_LogsClearErrorWithoutLaunching()
    {
        using var scope = new NoSyncContext();
        var vm = new MainViewModel(null, null, _temp) { MapName = "bhop_missing" };

        await vm.LaunchCs2Async();

        Assert.Contains(".vpk для карты bhop_missing не найден", vm.Log);
        Assert.Contains(Cs2Locator.BuiltVpkDirectory(_temp), vm.Log);
        Assert.False(vm.IsBusy);
    }

    [Fact]
    public async Task LaunchCs2Async_WhenOnlyBuiltVpkExists_PublishesItBeforeLaunch()
    {
        using var scope = new NoSyncContext();
        var paths = Cs2Locator.Locate(_temp, "bhop_built");
        Directory.CreateDirectory(Path.GetDirectoryName(paths.BuiltVpkPath)!);
        await File.WriteAllTextAsync(paths.BuiltVpkPath, "built");
        var vm = new MainViewModel(null, null, _temp) { MapName = "bhop_built" };

        await vm.LaunchCs2Async();

        Assert.True(File.Exists(paths.TargetVpkPath));
        Assert.Equal("built", await File.ReadAllTextAsync(paths.TargetVpkPath));
        Assert.DoesNotContain(".vpk для карты bhop_built не найден", vm.Log);
        Assert.Contains("cs2.exe", vm.Log);
    }

    [Fact]
    public void Cs2Launcher_ExplicitGameVpkPath_ChecksExeWithoutRecopying()
    {
        var paths = Cs2Locator.Locate(_temp, "bhop_game");
        Directory.CreateDirectory(paths.TargetMapsDirectory);
        File.WriteAllText(paths.TargetVpkPath, "stub");

        var exception = Assert.Throws<FileNotFoundException>(
            () => Cs2Launcher.Launch(_temp, "bhop_game", paths.TargetVpkPath, CancellationToken.None));

        Assert.Contains("cs2.exe", exception.Message);
        Assert.True(File.Exists(paths.TargetVpkPath));
    }

    private sealed class NoSyncContext : IDisposable
    {
        private readonly SynchronizationContext? _previous = SynchronizationContext.Current;

        public NoSyncContext() => SynchronizationContext.SetSynchronizationContext(null);

        public void Dispose() => SynchronizationContext.SetSynchronizationContext(_previous);
    }
}
