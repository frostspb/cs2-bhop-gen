using System.Globalization;

namespace BhopLauncher.Launcher;

public enum BuildStage
{
    Idle,
    Generating,
    Validating,
    Compiling,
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
        BuildStage.Compiling => "Компиляция .vpk",
        BuildStage.PublishingLocal => "Локальная копия в game/csgo/maps",
        BuildStage.Done => "Готово",
        _ => throw new ArgumentOutOfRangeException(nameof(stage), stage, null),
    };

    public static IReadOnlyList<BuildStage> StagesFor(BuildCommand command) => command switch
    {
        BuildCommand.Generate => [BuildStage.Generating, BuildStage.Validating, BuildStage.Done],
        BuildCommand.Compile => [BuildStage.Compiling, BuildStage.Done],
        BuildCommand.All =>
        [
            BuildStage.Generating,
            BuildStage.Validating,
            BuildStage.Compiling,
            BuildStage.PublishingLocal,
            BuildStage.Done,
        ],
        _ => throw new ArgumentOutOfRangeException(nameof(command), command, null),
    };

    public static double Progress(BuildCommand command, BuildStage stage)
    {
        var stages = StagesFor(command);
        var index = -1;
        for (var i = 0; i < stages.Count; i++)
        {
            if (stages[i] == stage)
            {
                index = i;
                break;
            }
        }

        if (index < 0 || stages.Count < 2)
        {
            return 0;
        }

        return index * 100.0 / (stages.Count - 1);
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
