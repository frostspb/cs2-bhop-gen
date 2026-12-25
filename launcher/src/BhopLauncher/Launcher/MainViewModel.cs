using System.ComponentModel;
using System.Globalization;
using System.Runtime.CompilerServices;
using System.Security.Cryptography;
using System.Text;

namespace BhopLauncher.Launcher;

public sealed class MainViewModel : INotifyPropertyChanged
{
    private readonly IPythonRunner? _runner;
    private readonly Func<string, bool>? _confirm;
    private readonly SynchronizationContext? _syncContext;
    private readonly RelayCommand[] _commands;
    private readonly StringBuilder _log = new();
    private readonly object _logLock = new();
    private CancellationTokenSource? _cts;
    private string _mapName = "bhop_gen";
    private int _count = 12;
    private int _seed;
    private string _preset = MapRequest.DefaultPreset;
    private string _theme = MapRequest.DefaultTheme;
    private string _time = MapRequest.DefaultTime;
    private string _cs2Root;
    private bool _isBusy;

    public MainViewModel(IPythonRunner? runner, Func<string, bool>? confirm = null, string? cs2Root = null)
    {
        _runner = runner;
        _confirm = confirm;
        _syncContext = SynchronizationContext.Current;
        _cs2Root = Cs2Locator.NormalizeRoot(cs2Root);

        RandomizeSeedCommand = new RelayCommand(RandomizeSeed, () => !IsBusy);
        GenerateVmapCommand = new RelayCommand(() => _ = GenerateVmapAsync(), () => !IsBusy);
        CompileVpkCommand = new RelayCommand(() => _ = CompileVpkAsync(), () => !IsBusy);
        LaunchCs2Command = new RelayCommand(() => _ = LaunchCs2Async(), () => !IsBusy);
        CleanVpkCommand = new RelayCommand(() => _ = CleanVpkAsync(), () => !IsBusy);
        CancelCommand = new RelayCommand(Cancel, () => IsBusy);
        _commands =
        [
            RandomizeSeedCommand,
            GenerateVmapCommand,
            CompileVpkCommand,
            LaunchCs2Command,
            CleanVpkCommand,
            CancelCommand,
        ];
    }

    public event PropertyChangedEventHandler? PropertyChanged;

    public string MapName
    {
        get => _mapName;
        set => SetField(ref _mapName, value ?? string.Empty);
    }

    public int Count
    {
        get => _count;
        set => SetField(ref _count, value);
    }

    public int Seed
    {
        get => _seed;
        set => SetField(ref _seed, value);
    }

    public string Preset
    {
        get => _preset;
        set => SetField(ref _preset, value ?? string.Empty);
    }

    public string Theme
    {
        get => _theme;
        set => SetField(ref _theme, value ?? string.Empty);
    }

    public string Time
    {
        get => _time;
        set => SetField(ref _time, value ?? string.Empty);
    }

    public string Cs2Root
    {
        get => _cs2Root;
        set => SetField(ref _cs2Root, value ?? string.Empty);
    }

    public string Log
    {
        get
        {
            lock (_logLock)
            {
                return _log.ToString();
            }
        }
    }

    public bool IsBusy
    {
        get => _isBusy;
        private set
        {
            if (!SetField(ref _isBusy, value))
            {
                return;
            }

            foreach (var command in _commands)
            {
                command.NotifyCanExecuteChanged();
            }
        }
    }

    public RelayCommand RandomizeSeedCommand { get; }

    public RelayCommand GenerateVmapCommand { get; }

    public RelayCommand CompileVpkCommand { get; }

    public RelayCommand LaunchCs2Command { get; }

    public RelayCommand CleanVpkCommand { get; }

    public RelayCommand CancelCommand { get; }

    public Task GenerateVmapAsync() => RunPipelineAsync(async ct =>
    {
        var request = BuildRequest();
        request.Validate();
        var paths = Cs2Locator.Locate(Cs2Root, request.Name);
        await RunPythonAsync(request.GenArguments(paths.AddonVmapPath), "Генерация .vmap", ct);
    });

    public Task CompileVpkAsync() => RunPipelineAsync(async ct =>
    {
        var request = BuildRequest();
        request.Validate();
        var cs2Root = Cs2Locator.IsDefaultRoot(Cs2Root) ? null : Cs2Root;
        await RunPythonAsync(request.CompileArguments(cs2Root), "Сборка .vpk", ct);
    });

    public Task LaunchCs2Async() => RunPipelineAsync(ct =>
    {
        var request = BuildRequest();
        request.Validate();
        using var process = Cs2Launcher.Launch(Cs2Root, request.Name, ct);
        AppendLog($"CS2 запущен (PID {process.Id.ToString(CultureInfo.InvariantCulture)}) с картой {request.Name}.");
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

        return Task.CompletedTask;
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

    private async Task RunPythonAsync(IReadOnlyList<string> arguments, string title, CancellationToken ct)
    {
        if (_runner is null)
        {
            AppendLog("Python не найден: ожидается <appDir>\\python\\python.exe с bhop_gen либо .venv в репозитории.");
            return;
        }

        AppendLog($"> bhop_gen {string.Join(' ', arguments)}");
        var result = await _runner.RunModuleAsync(arguments, AppendLog, ct);
        AppendLog(result.WasCancelled
            ? $"{title}: отменено."
            : $"{title}: код выхода {result.ExitCode.ToString(CultureInfo.InvariantCulture)}.");
    }

    private MapRequest BuildRequest() => new(MapName.Trim(), Count, Seed, Preset, Theme, Time);

    private void RandomizeSeed() => Seed = RandomNumberGenerator.GetInt32(0, 1_000_000);

    private void Cancel() => _cts?.Cancel();

    private void AppendLog(string line)
    {
        if (_syncContext is null || SynchronizationContext.Current == _syncContext)
        {
            AppendLogCore(line);
            return;
        }

        _syncContext.Post(state => AppendLogCore((string)state!), line);
    }

    private void AppendLogCore(string line)
    {
        var stamp = DateTime.Now.ToString("HH:mm:ss", CultureInfo.InvariantCulture);
        lock (_logLock)
        {
            _log.Append('[').Append(stamp).Append("] ").AppendLine(line);
        }

        OnPropertyChanged(nameof(Log));
    }

    private bool SetField<T>(ref T field, T value, [CallerMemberName] string? propertyName = null)
    {
        if (EqualityComparer<T>.Default.Equals(field, value))
        {
            return false;
        }

        field = value;
        OnPropertyChanged(propertyName);
        return true;
    }

    private void OnPropertyChanged([CallerMemberName] string? propertyName = null) =>
        PropertyChanged?.Invoke(this, new PropertyChangedEventArgs(propertyName));
}
