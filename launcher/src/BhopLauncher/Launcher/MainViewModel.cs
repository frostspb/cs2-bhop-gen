using System.Collections.ObjectModel;
using System.ComponentModel;
using System.Runtime.CompilerServices;

namespace BhopLauncher.Launcher;

public sealed partial class MainViewModel : INotifyPropertyChanged
{
    private readonly Func<string, bool>? _confirm;
    private readonly SynchronizationContext? _syncContext;
    private readonly SettingsStore? _settings;
    private readonly Func<string?> _locateCs2Root;
    private readonly ISoundNotifier? _sound;
    private readonly LauncherService _service;
    private readonly LogBuffer _log = new();
    private readonly RelayCommand[] _commands;
    private CancellationTokenSource? _cts;
    private string _mapName = "bhop_gen";
    private int _count = 12;
    private int _seed;
    private string _preset = MapRequest.DefaultPreset;
    private string _theme = MapRequest.DefaultTheme;
    private string _time = MapRequest.DefaultTime;
    private string _cs2Root;
    private bool _isBusy;
    private BuildStage _stage = BuildStage.Idle;
    private BuildCommand _activeCommand = BuildCommand.Generate;
    private double _stageProgress;
    private string _stageDetail = string.Empty;
    private TrajectoryPreview? _preview;
    private TimeSpan _elapsed;
    private MapEntry? _selectedMapEntry;

    public MainViewModel(
        IPythonRunner? runner,
        Func<string, bool>? confirm = null,
        string? cs2Root = null,
        SettingsStore? settings = null,
        Func<string?>? locateCs2Root = null,
        ISoundNotifier? sound = null,
        Action<string>? openMapsFolder = null)
    {
        _confirm = confirm;
        _syncContext = SynchronizationContext.Current;
        _settings = settings;
        _locateCs2Root = locateCs2Root ?? (() => SteamLocator.FindCs2Root());
        _sound = sound;
        _openMapsFolder = openMapsFolder ?? MapsFolder.OpenDirectory;
        _service = new LauncherService(runner);
        _cs2Root = Cs2Locator.NormalizeRoot(cs2Root);

        RandomizeSeedCommand = new RelayCommand(RandomizeSeed, () => !IsBusy);
        OpenMapsFolderCommand = new RelayCommand(OpenMapsFolder, () => !IsBusy);
        GenerateVmapCommand = new RelayCommand(() => _ = GenerateVmapAsync(), () => !IsBusy);
        CompileVpkCommand = new RelayCommand(() => _ = CompileVpkAsync(), () => !IsBusy);
        BuildAllCommand = new RelayCommand(() => _ = BuildAllAsync(), () => !IsBusy);
        LaunchCs2Command = new RelayCommand(() => _ = LaunchCs2Async(), () => !IsBusy);
        CleanVpkCommand = new RelayCommand(() => _ = CleanVpkAsync(), () => !IsBusy);
        CancelCommand = new RelayCommand(Cancel, () => IsBusy);
        _commands =
        [
            RandomizeSeedCommand,
            OpenMapsFolderCommand,
            GenerateVmapCommand,
            CompileVpkCommand,
            BuildAllCommand,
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

    public string Log => _log.Text;

    public bool IsBusy
    {
        get => _isBusy;
        private set
        {
            if (!SetField(ref _isBusy, value))
            {
                return;
            }

            OnPropertyChanged(nameof(IsInputEnabled));
            OnPropertyChanged(nameof(IsStageIndeterminate));
            foreach (var command in _commands)
            {
                command.NotifyCanExecuteChanged();
            }
        }
    }

    public bool IsInputEnabled => !IsBusy;

    public BuildStage Stage => _stage;

    public string StageName => _stage.DisplayName();

    public double StageProgress => _stageProgress;

    public string StageDetail => _stageDetail;

    public TrajectoryPreview? Preview
    {
        get => _preview;
        private set => SetField(ref _preview, value);
    }

    public bool IsStageIndeterminate => IsBusy && _stage == BuildStage.Idle;

    public TimeSpan Elapsed
    {
        get => _elapsed;
        private set
        {
            if (!SetField(ref _elapsed, value))
            {
                return;
            }

            OnPropertyChanged(nameof(ElapsedText));
        }
    }

    public string ElapsedText => BuildStages.FormatElapsed(_elapsed);

    public ObservableCollection<MapEntry> Maps { get; } = [];

    public MapEntry? SelectedMapEntry
    {
        get => _selectedMapEntry;
        set
        {
            if (!SetField(ref _selectedMapEntry, value) || value is null)
            {
                return;
            }

            MapName = value.Name;
            SaveSettings();
        }
    }

    public RelayCommand RandomizeSeedCommand { get; }

    public RelayCommand GenerateVmapCommand { get; }

    public RelayCommand CompileVpkCommand { get; }

    public RelayCommand BuildAllCommand { get; }

    public RelayCommand LaunchCs2Command { get; }

    public RelayCommand CleanVpkCommand { get; }

    public RelayCommand CancelCommand { get; }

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
