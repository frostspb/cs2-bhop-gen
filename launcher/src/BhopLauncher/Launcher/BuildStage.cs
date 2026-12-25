using System.Globalization;

namespace BhopLauncher.Launcher;

public enum BuildStage
{
    Idle,
    Generating,
    Validating,
    Geometry,
    Visibility,
    Baking,
    Packing,
    PublishingLocal,
    Done,
}

public enum BuildCommand
{
    Generate,
    Compile,
    All,
}

public static class BuildStages
{
    public static string DisplayName(this BuildStage stage) => stage switch
    {
        BuildStage.Idle => "Готов к работе",
        BuildStage.Generating => "Генерация",
        BuildStage.Validating => "Проверка досягаемости",
        BuildStage.Geometry => "Геометрия",
        BuildStage.Visibility => "Видимость (VIS3)",
        BuildStage.Baking => "Запекание света vrad3",
        BuildStage.Packing => "Упаковка .vpk",
        BuildStage.PublishingLocal => "Локальная копия в game/csgo/maps",
        BuildStage.Done => "Готово",
        _ => throw new ArgumentOutOfRangeException(nameof(stage), stage, null),
    };

    public static IReadOnlyList<BuildStage> StagesFor(BuildCommand command) => command switch
    {
        BuildCommand.Generate => [BuildStage.Generating, BuildStage.Validating, BuildStage.Done],
        BuildCommand.Compile =>
        [
            BuildStage.Geometry,
            BuildStage.Visibility,
            BuildStage.Baking,
            BuildStage.Packing,
            BuildStage.Done,
        ],
        BuildCommand.All =>
        [
            BuildStage.Generating,
            BuildStage.Validating,
            BuildStage.Geometry,
            BuildStage.Visibility,
            BuildStage.Baking,
            BuildStage.Packing,
            BuildStage.PublishingLocal,
            BuildStage.Done,
        ],
        _ => throw new ArgumentOutOfRangeException(nameof(command), command, null),
    };

    /// <summary>Relative duration weight of a stage; Done and Idle take no time.</summary>
    public static double Weight(BuildStage stage) => stage switch
    {
        BuildStage.Generating => 2,
        BuildStage.Validating => 2,
        BuildStage.Geometry => 4,
        BuildStage.Visibility => 50,
        BuildStage.Baking => 30,
        BuildStage.Packing => 6,
        BuildStage.PublishingLocal => 1,
        BuildStage.Done => 0,
        _ => 0,
    };

    public static double TotalWeight(BuildCommand command)
    {
        var total = 0.0;
        foreach (var stage in StagesFor(command))
        {
            total += Weight(stage);
        }

        return total;
    }

    /// <summary>Progress percentage at the start of <paramref name="stage"/>.</summary>
    public static double Progress(BuildCommand command, BuildStage stage)
    {
        if (stage == BuildStage.Idle)
        {
            return 0;
        }

        var stages = StagesFor(command);
        var total = TotalWeight(command);
        var before = 0.0;
        foreach (var candidate in stages)
        {
            if (candidate == stage)
            {
                return total > 0 ? before / total * 100.0 : 0;
            }

            before += Weight(candidate);
        }

        return 0;
    }

    /// <summary>Width of <paramref name="stage"/> in progress percentage points.</summary>
    public static double WeightPercent(BuildCommand command, BuildStage stage)
    {
        var total = TotalWeight(command);
        return total > 0 ? Weight(stage) / total * 100.0 : 0;
    }

    public static string FormatElapsed(TimeSpan elapsed)
    {
        var seconds = elapsed.Seconds.ToString("00", CultureInfo.InvariantCulture);
        var totalHours = (int)elapsed.TotalHours;
        if (totalHours >= 1)
        {
            var hours = totalHours.ToString("00", CultureInfo.InvariantCulture);
            var minutes = elapsed.Minutes.ToString("00", CultureInfo.InvariantCulture);
            return $"{hours}:{minutes}:{seconds}";
        }

        var totalMinutes = ((int)elapsed.TotalMinutes).ToString("00", CultureInfo.InvariantCulture);
        return $"{totalMinutes}:{seconds}";
    }
}
