using System.Globalization;
using System.IO;
using System.Security.Cryptography;

namespace BhopLauncher.Launcher;

public sealed partial class MainViewModel
{
    public Task GenerateVmapAsync() => RunBuildAsync(BuildCommand.Generate);

    public Task CompileVpkAsync() => RunBuildAsync(BuildCommand.Compile);

    public Task BuildAllAsync() => RunBuildAsync(BuildCommand.All);

    public Task LaunchCs2Async() => RunPipelineAsync(ct =>
    {
        var request = BuildRequest();
        request.Validate();
        var paths = Cs2Locator.Locate(Cs2Root, request.Name);
        var vpkPath = File.Exists(paths.AddonVpkPath)
            ? paths.AddonVpkPath
            : File.Exists(paths.TargetVpkPath) ? paths.TargetVpkPath : null;
        if (vpkPath is null)
        {
            AppendLog($"Ошибка: .vpk для карты {request.Name} не найден ({paths.AddonVpkPath} или {paths.TargetVpkPath}). Сначала соберите карту.");
            return Task.CompletedTask;
        }

        using var process = Cs2Launcher.Launch(Cs2Root, request.Name, vpkPath, ct);
        AppendLog($"CS2 запущен (PID {process.Id.ToString(CultureInfo.InvariantCulture)}) с картой {request.Name}.");
        RefreshMaps();
        SelectMap(request.Name);
        SaveSettings();
        return Task.CompletedTask;
    });

    public Task CleanVpkAsync() => RunPipelineAsync(_ =>
    {
        const string question = @"Удалить все bhop_*.vpk из addon и game\csgo\maps?";
        if (_confirm is null || !_confirm(question))
        {
            AppendLog("Очистка отменена.");
            return Task.CompletedTask;
        }

        var deleted = VpkCleaner.Clean(Cs2Root);
        AppendLog(deleted.Count == 0
            ? "Старые .vpk не найдены."
            : $"Удалено файлов: {deleted.Count.ToString(CultureInfo.InvariantCulture)}.");
        foreach (var path in deleted)
        {
            AppendLog($"  {path}");
        }

        RefreshMaps();
        return Task.CompletedTask;
    });

    public void LoadSettings()
    {
        var saved = _settings?.Load() ?? new LauncherSettings();
        var root = saved.Cs2Root;
        if (string.IsNullOrWhiteSpace(root) || !Directory.Exists(root))
        {
            root = _locateCs2Root() ?? Cs2Locator.DefaultRoot;
        }

        Cs2Root = Cs2Locator.NormalizeRoot(root);
        MapName = string.IsNullOrWhiteSpace(saved.MapName) ? "bhop_gen" : saved.MapName;
        Count = saved.Count;
        Seed = saved.Seed;
        Preset = string.IsNullOrWhiteSpace(saved.Preset) ? MapRequest.DefaultPreset : saved.Preset;
        Theme = string.IsNullOrWhiteSpace(saved.Theme) ? MapRequest.DefaultTheme : saved.Theme;
        Time = string.IsNullOrWhiteSpace(saved.Time) ? MapRequest.DefaultTime : saved.Time;
        RefreshMaps();
        SelectMap(saved.SelectedMap);
    }

    public void SaveSettings()
    {
        if (_settings is null)
        {
            return;
        }

        try
        {
            _settings.Save(new LauncherSettings
            {
                Cs2Root = Cs2Root,
                MapName = MapName,
                Count = Count,
                Seed = Seed,
                Preset = Preset,
                Theme = Theme,
                Time = Time,
                SelectedMap = SelectedMapEntry?.Name,
            });
        }
        catch (Exception exception) when (exception is IOException or UnauthorizedAccessException or NotSupportedException)
        {
            AppendLog($"Не удалось сохранить настройки: {exception.Message}");
        }
    }

    public void SetCs2Root(string path)
    {
        Cs2Root = Cs2Locator.NormalizeRoot(path);
        RefreshMaps();
        SaveSettings();
    }

    public void RefreshMaps()
    {
        var selectedName = _selectedMapEntry?.Name;
        Maps.Clear();
        foreach (var entry in MapCatalog.Scan(Cs2Root))
        {
            Maps.Add(entry);
        }

        SelectMap(selectedName);
    }

    private Task RunBuildAsync(BuildCommand command) => RunPipelineAsync(async ct =>
    {
        var request = BuildRequest();
        request.Validate();
        BeginStage(command);
        var result = await _service.RunBuildAsync(
            command,
            request,
            Cs2Root,
            AppendFormatted,
            stage => Post(() => ApplyStage(stage)),
            elapsed => Post(() => Elapsed = elapsed),
            ct);
        if (result is { WasCancelled: false, ExitCode: 0 })
        {
            RefreshMaps();
            SelectMap(request.Name);
            SaveSettings();
        }
    });

    private async Task RunPipelineAsync(Func<CancellationToken, Task> pipeline)
    {
        if (IsBusy)
        {
            return;
        }

        using var cts = new CancellationTokenSource();
        _cts = cts;
        IsBusy = true;
        try
        {
            await pipeline(cts.Token);
        }
        catch (OperationCanceledException)
        {
            AppendLog("Операция отменена.");
        }
        catch (Exception ex)
        {
            AppendLog($"Ошибка: {ex.Message}");
        }
        finally
        {
            _cts = null;
            IsBusy = false;
        }
    }

    private void BeginStage(BuildCommand command)
    {
        _activeCommand = command;
        _stage = BuildStages.StagesFor(command)[0];
        _elapsed = TimeSpan.Zero;
        OnPropertyChanged(nameof(Stage));
        OnPropertyChanged(nameof(StageName));
        OnPropertyChanged(nameof(StageProgress));
        OnPropertyChanged(nameof(IsStageIndeterminate));
        OnPropertyChanged(nameof(Elapsed));
        OnPropertyChanged(nameof(ElapsedText));
    }

    private void ApplyStage(BuildStage stage)
    {
        if (_stage == stage)
        {
            return;
        }

        _stage = stage;
        OnPropertyChanged(nameof(Stage));
        OnPropertyChanged(nameof(StageName));
        OnPropertyChanged(nameof(StageProgress));
    }

    private void SelectMap(string? name)
    {
        var match = string.IsNullOrWhiteSpace(name)
            ? null
            : Maps.FirstOrDefault(entry => string.Equals(entry.Name, name, StringComparison.OrdinalIgnoreCase));
        if (match is not null)
        {
            SelectedMapEntry = match;
            return;
        }

        if (_selectedMapEntry is not null)
        {
            _selectedMapEntry = null;
            OnPropertyChanged(nameof(SelectedMapEntry));
        }
    }

    private MapRequest BuildRequest() => new(MapName.Trim(), Count, Seed, Preset, Theme, Time);

    private void RandomizeSeed() => Seed = RandomNumberGenerator.GetInt32(0, 1_000_000);

    private void Cancel() => _cts?.Cancel();

    private void Post(Action action)
    {
        if (_syncContext is null || SynchronizationContext.Current == _syncContext)
        {
            action();
            return;
        }

        _syncContext.Post(_ => action(), null);
    }

    private void AppendLog(string message) => AppendFormatted(BuildPipeline.FormatLogLine(message));

    private void AppendFormatted(string formattedLine)
    {
        if (_syncContext is null || SynchronizationContext.Current == _syncContext)
        {
            AppendFormattedCore(formattedLine);
            return;
        }

        _syncContext.Post(state => AppendFormattedCore((string)state!), formattedLine);
    }

    private void AppendFormattedCore(string formattedLine)
    {
        _log.AppendLine(formattedLine);
        OnPropertyChanged(nameof(Log));
    }
}
