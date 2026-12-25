using System.IO;
using BhopLauncher.Launcher;

namespace BhopLauncher.Tests;

public sealed class PreviewViewModelTests : IDisposable
{
    private const string SampleJson = """
        {"version":1,"bounds":{"min":[0,0,0],"max":[100,40,20]},
         "items":[
          {"kind":"start","segment":0,"center":[5,5,5],"size":[10,10,10]},
          {"kind":"platform","segment":1,"center":[50,20,10],"size":[30,20,8]},
          {"kind":"finish","segment":2,"center":[95,35,15],"size":[10,10,10]}
         ]}
        """;

    private readonly string _temp = Path.Combine(Path.GetTempPath(), "BhopLauncherTests", Guid.NewGuid().ToString("N"));

    public PreviewViewModelTests() => Directory.CreateDirectory(_temp);

    public void Dispose()
    {
        if (Directory.Exists(_temp))
        {
            Directory.Delete(_temp, recursive: true);
        }
    }

    [Fact]
    public async Task PreviewLine_LoadsSidecar_AndExposesPreviewOnViewModel()
    {
        using var scope = new NoSyncContext();
        var previewPath = Path.Combine(_temp, "bhop_gen.preview.json");
        await File.WriteAllTextAsync(previewPath, SampleJson);
        var runner = new FakePythonRunner
        {
            Handler = (_, onOutput, _) =>
            {
                onOutput(@"wrote C:\maps\bhop_gen.vmap (1234 bytes)");
                onOutput($"preview: {previewPath}");
                return Task.FromResult(new ProcessResult(0, false));
            },
        };
        var vm = new MainViewModel(runner);

        await vm.GenerateVmapAsync();

        Assert.NotNull(vm.Preview);
        Assert.Equal(3, vm.Preview.Items.Count);
        Assert.Equal(3, vm.Preview.TopView.Count);
        Assert.Contains("preview:", vm.StageDetail);
        Assert.Equal(BuildStage.Done, vm.Stage);
    }

    [Fact]
    public async Task PreviewLine_WithMissingOrCorruptFile_LeavesPreviewNull()
    {
        using var scope = new NoSyncContext();
        var missingRunner = new FakePythonRunner
        {
            Handler = (_, onOutput, _) =>
            {
                onOutput($"preview: {Path.Combine(_temp, "missing.preview.json")}");
                return Task.FromResult(new ProcessResult(0, false));
            },
        };
        var missingVm = new MainViewModel(missingRunner);
        await missingVm.GenerateVmapAsync();
        Assert.Null(missingVm.Preview);

        var corruptPath = Path.Combine(_temp, "corrupt.preview.json");
        await File.WriteAllTextAsync(corruptPath, "{ not-json");
        var corruptRunner = new FakePythonRunner
        {
            Handler = (_, onOutput, _) =>
            {
                onOutput($"preview: {corruptPath}");
                return Task.FromResult(new ProcessResult(0, false));
            },
        };
        var corruptVm = new MainViewModel(corruptRunner);
        await corruptVm.GenerateVmapAsync();
        Assert.Null(corruptVm.Preview);
    }

    [Fact]
    public async Task NewOperation_ClearsPreview_AndFailureClearsPreview()
    {
        using var scope = new NoSyncContext();
        var previewPath = Path.Combine(_temp, "bhop_gen.preview.json");
        await File.WriteAllTextAsync(previewPath, SampleJson);

        var firstRunner = new FakePythonRunner
        {
            Handler = (_, onOutput, _) =>
            {
                onOutput($"preview: {previewPath}");
                return Task.FromResult(new ProcessResult(0, false));
            },
        };
        var vm = new MainViewModel(firstRunner);
        await vm.GenerateVmapAsync();
        Assert.NotNull(vm.Preview);

        var secondRunner = new FakePythonRunner { Manual = true };
        var manualVm = new MainViewModel(secondRunner);
        var first = manualVm.GenerateVmapAsync();
        await secondRunner.Started;
        secondRunner.Emit($"preview: {previewPath}");
        await WaitUntilAsync(() => manualVm.Preview is not null, TimeSpan.FromSeconds(5));
        secondRunner.Complete(1);
        await first.WaitAsync(TimeSpan.FromSeconds(5));
        Assert.Null(manualVm.Preview);

        var thirdRunner = new FakePythonRunner { Manual = true };
        var clearingVm = new MainViewModel(thirdRunner);
        var setRun = clearingVm.GenerateVmapAsync();
        await thirdRunner.Started;
        thirdRunner.Emit($"preview: {previewPath}");
        await WaitUntilAsync(() => clearingVm.Preview is not null, TimeSpan.FromSeconds(5));
        thirdRunner.Complete(0);
        await setRun.WaitAsync(TimeSpan.FromSeconds(5));
        Assert.NotNull(clearingVm.Preview);

        var clearingRunner = new FakePythonRunner { Manual = true };
        var clearing = new MainViewModel(clearingRunner);
        var clearingRun = clearing.GenerateVmapAsync();
        await clearingRunner.Started;
        Assert.Null(clearing.Preview);
        clearingRunner.Complete(0);
        await clearingRun.WaitAsync(TimeSpan.FromSeconds(5));
    }

    private static async Task WaitUntilAsync(Func<bool> condition, TimeSpan timeout)
    {
        var deadline = DateTime.UtcNow + timeout;
        while (!condition())
        {
            if (DateTime.UtcNow >= deadline)
            {
                Assert.Fail("Condition was not met within the timeout.");
            }

            await Task.Delay(10);
        }
    }

    private sealed class NoSyncContext : IDisposable
    {
        private readonly SynchronizationContext? _previous = SynchronizationContext.Current;

        public NoSyncContext() => SynchronizationContext.SetSynchronizationContext(null);

        public void Dispose() => SynchronizationContext.SetSynchronizationContext(_previous);
    }
}
