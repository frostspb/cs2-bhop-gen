using System.Globalization;
using System.Text.RegularExpressions;

namespace BhopLauncher.Launcher;

/// <summary>
/// Derives the live build stage, last detail line and weighted progress from generator CLI
/// and resourcecompiler output. Time-based interpolation uses the injected clock only.
/// </summary>
public sealed partial class StageParser
{
    public const double VisibilityNudgeSeconds = 600.0;
    public const double VisibilityNudgeCap = 0.9;

    private readonly BuildCommand _command;
    private readonly Func<DateTimeOffset> _clock;
    private readonly IReadOnlyList<BuildStage> _stages;
    private BuildStage _stage;
    private DateTimeOffset _stageStartedAt;
    private string? _detail;
    private double _fraction;

    public StageParser(BuildCommand command, Func<DateTimeOffset>? clock = null)
    {
        _command = command;
        _clock = clock ?? (() => DateTimeOffset.UtcNow);
        _stages = BuildStages.StagesFor(command);
        _stage = _stages[0];
        _stageStartedAt = _clock();
    }

    public BuildStage Stage => _stage;

    public string? Detail => _detail;

    public double Progress => ProgressAt(_clock());

    public double ProgressAt(DateTimeOffset now)
    {
        var start = BuildStages.Progress(_command, _stage);
        var width = BuildStages.WeightPercent(_command, _stage);
        var fraction = _stage switch
        {
            BuildStage.Visibility => VisibilityFraction(now),
            BuildStage.Baking => _fraction,
            _ => 0,
        };

        return Math.Clamp(start + Math.Clamp(fraction, 0, 1) * width, 0, 100);
    }

    public void OnLine(string line)
    {
        if (string.IsNullOrWhiteSpace(line))
        {
            return;
        }

        var text = Normalize(line);
        if (text.Length == 0)
        {
            return;
        }

        if (HasPrefix(text, "theme:") || HasPrefix(text, "time:"))
        {
            _detail = text;
            return;
        }

        if (HasPrefix(text, "reachability"))
        {
            Advance(BuildStage.Validating);
            _detail = text;
            return;
        }

        if (HasPrefix(text, "wrote "))
        {
            _detail = text;
            if (_command == BuildCommand.Generate)
            {
                Advance(BuildStage.Done);
            }

            return;
        }

        if (HasPrefix(text, "preview:"))
        {
            _detail = text;
            return;
        }

        if (HasPrefix(text, "published:"))
        {
            Advance(BuildStage.PublishingLocal);
            _detail = text;
            return;
        }

        if (HasPrefix(text, "Building map visibility"))
        {
            Advance(BuildStage.Visibility);
            _detail = text;
            return;
        }

        if (HasPrefix(text, "Building map"))
        {
            Advance(BuildStage.Geometry);
            _detail = text;
            return;
        }

        if (HasPrefix(text, "Building ray trace environment"))
        {
            Advance(BuildStage.Geometry);
            _detail = text;
            return;
        }

        if (HasPrefix(text, "Bake Lighting"))
        {
            Advance(BuildStage.Baking);
            _detail = text;
            return;
        }

        if (PackPattern().IsMatch(text))
        {
            Advance(BuildStage.Packing);
            _detail = text;
            return;
        }

        if (HasPrefix(text, "compiled:")
            || HasPrefix(text, "failed:")
            || HasPrefix(text, "duration:")
            || HasPrefix(text, "vpk:")
            || HasPrefix(text, "OK:"))
        {
            _detail = text;
            return;
        }

        if (_stage == BuildStage.Visibility && IsVisibilityDetail(text))
        {
            _detail = text;
            return;
        }

        if (_stage == BuildStage.Baking)
        {
            var match = ComputeBlockPattern().Match(text);
            if (match.Success)
            {
                _detail = text;
                var current = int.Parse(match.Groups[1].Value, CultureInfo.InvariantCulture);
                var total = int.Parse(match.Groups[2].Value, CultureInfo.InvariantCulture);
                if (total > 0)
                {
                    _fraction = Math.Clamp((double)current / total, 0, 1);
                }

                return;
            }

            if (HasPrefix(text, "Baked Lighting Total Time"))
            {
                _detail = text;
                _fraction = 1;
                return;
            }

            if (IsBakingDetail(text))
            {
                _detail = text;
                return;
            }
        }

        if (_stage == BuildStage.Packing && IsPackingDetail(text))
        {
            _detail = text;
            return;
        }

        if (IsGenericDetail(text))
        {
            _detail = text;
        }
    }

    public void OnExit(int exitCode)
    {
        if (exitCode == 0)
        {
            Advance(BuildStage.Done);
        }
    }

    private double VisibilityFraction(DateTimeOffset now)
    {
        var elapsed = (now - _stageStartedAt).TotalSeconds;
        if (elapsed <= 0)
        {
            return 0;
        }

        return Math.Min(elapsed / VisibilityNudgeSeconds, VisibilityNudgeCap);
    }

    private void Advance(BuildStage target)
    {
        var targetIndex = IndexOf(target);
        if (targetIndex < 0 || targetIndex <= IndexOf(_stage))
        {
            return;
        }

        _stage = target;
        _stageStartedAt = _clock();
        _fraction = 0;
    }

    private int IndexOf(BuildStage stage)
    {
        for (var i = 0; i < _stages.Count; i++)
        {
            if (_stages[i] == stage)
            {
                return i;
            }
        }

        return -1;
    }

    private static string Normalize(string line)
    {
        var text = line.Trim();
        while (text.Length > 0 && text[0] == '[')
        {
            var close = text.IndexOf(']', 1);
            if (close < 0)
            {
                break;
            }

            text = text[(close + 1)..].TrimStart();
        }

        return text;
    }

    private static bool HasPrefix(string text, string prefix) =>
        text.StartsWith(prefix, StringComparison.OrdinalIgnoreCase);

    private static bool IsVisibilityDetail(string text) =>
        HasPrefix(text, "Voxelize")
        || HasPrefix(text, "Merge vis clusters")
        || HasPrefix(text, "CBoundaryPointsRayGenerator")
        || HasPrefix(text, "ClusterCenterRayGenerator")
        || HasPrefix(text, "Merged to")
        || HasPrefix(text, "MergeClusterSet")
        || HasPrefix(text, "Visibility complete")
        || HasPrefix(text, "Building path trace scene info");

    private static bool IsBakingDetail(string text) =>
        HasPrefix(text, "Charting")
        || HasPrefix(text, "Packing ")
        || HasPrefix(text, "==== Baking")
        || HasPrefix(text, "VRAD3")
        || HasPrefix(text, "Building render clusters")
        || HasPrefix(text, "-->");

    private static bool IsPackingDetail(string text) =>
        HasPrefix(text, "Pack ")
        || HasPrefix(text, "VPK:")
        || HasPrefix(text, "OK:");

    private static bool IsGenericDetail(string text) =>
        HasPrefix(text, "Building ")
        || HasPrefix(text, "...")
        || HasPrefix(text, "=>")
        || HasPrefix(text, "-->");

    [GeneratedRegex(@"^Pack\s+\S+\.vpk\b", RegexOptions.IgnoreCase | RegexOptions.CultureInvariant)]
    private static partial Regex PackPattern();

    [GeneratedRegex(@"^Compute block\s+(\d+)\s*/\s*(\d+)", RegexOptions.IgnoreCase | RegexOptions.CultureInvariant)]
    private static partial Regex ComputeBlockPattern();
}
