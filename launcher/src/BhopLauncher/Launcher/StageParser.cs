using System.Text.RegularExpressions;

namespace BhopLauncher.Launcher;

/// <summary>Derives the build stage from the generator CLI log lines.</summary>
public static partial class StageParser
{
    public static BuildStage OnLine(BuildStage current, string line, bool isAllCommand)
    {
        if (string.IsNullOrEmpty(line))
        {
            return current;
        }

        if (ReachabilityPattern().IsMatch(line))
        {
            return Advance(current, BuildStage.Validating);
        }

        if (WrotePattern().IsMatch(line))
        {
            return Advance(current, isAllCommand ? BuildStage.Compiling : BuildStage.Done);
        }

        if (CompiledPattern().IsMatch(line))
        {
            return Advance(current, isAllCommand ? BuildStage.PublishingLocal : BuildStage.Done);
        }

        if (PublishedPattern().IsMatch(line))
        {
            return Advance(current, BuildStage.Done);
        }

        return current;
    }

    public static BuildStage OnExit(BuildStage current, int exitCode) =>
        exitCode == 0 ? Advance(current, BuildStage.Done) : current;

    private static BuildStage Advance(BuildStage current, BuildStage target) =>
        target > current ? target : current;

    [GeneratedRegex(@"^\s*(?:\[[^\]\r\n]*\]\s*)*reachability\b", RegexOptions.CultureInvariant)]
    private static partial Regex ReachabilityPattern();

    [GeneratedRegex(@"^\s*(?:\[[^\]\r\n]*\]\s*)*wrote\s+\S", RegexOptions.CultureInvariant)]
    private static partial Regex WrotePattern();

    [GeneratedRegex(@"^\s*(?:\[[^\]\r\n]*\]\s*)*compiled:", RegexOptions.CultureInvariant)]
    private static partial Regex CompiledPattern();

    [GeneratedRegex(@"^\s*(?:\[[^\]\r\n]*\]\s*)*published:", RegexOptions.CultureInvariant)]
    private static partial Regex PublishedPattern();
}
