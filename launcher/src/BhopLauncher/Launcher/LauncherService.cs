using System.Globalization;

namespace BhopLauncher.Launcher;

/// <summary>Builds the CLI arguments for one command and runs it through a <see cref="BuildPipeline"/>.</summary>
public sealed class LauncherService
{
    public const string MissingPythonMessage =
        @"Python не найден: ожидается <appDir>\python\python.exe с bhop_gen либо .venv в репозитории.";

    private readonly IPythonRunner? _runner;

    public LauncherService(IPythonRunner? runner)
    {
        _runner = runner;
    }

    public async Task<ProcessResult?> RunBuildAsync(
        BuildCommand command,
        MapRequest request,
        string cs2Root,
        Action<string> appendFormatted,
        Action<BuildStage> stageChanged,
        Action<string> detailChanged,
        Action<double> progressChanged,
        Action<string> previewAvailable,
        Action<TimeSpan> elapsed,
        CancellationToken ct)
    {
        ArgumentNullException.ThrowIfNull(request);
        ArgumentNullException.ThrowIfNull(appendFormatted);
        ArgumentNullException.ThrowIfNull(stageChanged);
        ArgumentNullException.ThrowIfNull(detailChanged);
        ArgumentNullException.ThrowIfNull(progressChanged);
        ArgumentNullException.ThrowIfNull(previewAvailable);
        ArgumentNullException.ThrowIfNull(elapsed);
        request.Validate();
        if (_runner is null)
        {
            appendFormatted(BuildPipeline.FormatLogLine(MissingPythonMessage));
            return null;
        }

        var arguments = BuildArguments(command, request, cs2Root);
        appendFormatted(BuildPipeline.FormatLogLine($"> bhop_gen {string.Join(' ', arguments)}"));
        var pipeline = new BuildPipeline(_runner, arguments, command);
        pipeline.StageChanged += stageChanged;
        pipeline.DetailChanged += detailChanged;
        pipeline.ProgressChanged += progressChanged;
        pipeline.PreviewAvailable += previewAvailable;
        pipeline.Elapsed += elapsed;
        pipeline.Log += appendFormatted;
        var result = await pipeline.RunAsync(ct).ConfigureAwait(false);
        var title = TitleFor(command);
        appendFormatted(BuildPipeline.FormatLogLine(result.WasCancelled
            ? $"{title}: отменено."
            : $"{title}: код выхода {result.ExitCode.ToString(CultureInfo.InvariantCulture)}."));
        return result;
    }

    private static IReadOnlyList<string> BuildArguments(BuildCommand command, MapRequest request, string cs2Root)
    {
        var root = Cs2Locator.NormalizeRoot(cs2Root);
        var paths = Cs2Locator.Locate(root, request.Name);
        var rootArgument = Cs2Locator.IsDefaultRoot(root) ? null : root;
        return command switch
        {
            BuildCommand.Generate => request.GenArguments(paths.AddonVmapPath),
            BuildCommand.Compile => request.CompileArguments(rootArgument),
            BuildCommand.All => request.AllArguments(paths.AddonVmapPath, rootArgument),
            _ => throw new ArgumentOutOfRangeException(nameof(command), command, null),
        };
    }

    private static string TitleFor(BuildCommand command) => command switch
    {
        BuildCommand.Generate => "Генерация .vmap",
        BuildCommand.Compile => "Сборка .vpk",
        BuildCommand.All => "Сборка всего",
        _ => throw new ArgumentOutOfRangeException(nameof(command), command, null),
    };
}
