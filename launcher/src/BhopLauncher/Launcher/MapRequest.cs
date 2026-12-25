using System.Globalization;
using System.Text.RegularExpressions;

namespace BhopLauncher.Launcher;

public sealed partial record MapRequest(string Name, int Count, int Seed, string Preset, string Theme, string Time)
{
    public const int MinCount = 4;
    public const int MaxCount = 200;
    public const string DefaultPreset = "medium";
    public const string DefaultTheme = "hazard_industrial";
    public const string DefaultTime = "day";
    public const string RandomTheme = "random";

    public static IReadOnlyList<string> Presets { get; } = ["easy", "medium", "hard"];

    public static IReadOnlyList<string> Themes { get; } =
        ["greybox_dev", "flat_plastic_lab", "concrete_facility", "hazard_industrial"];

    public static IReadOnlyList<string> Times { get; } = ["day", "night"];

    [GeneratedRegex("^[a-z][a-z0-9_]{0,31}$", RegexOptions.CultureInvariant)]
    private static partial Regex NamePattern();

    public void Validate()
    {
        if (Name is null || !NamePattern().IsMatch(Name))
        {
            throw new ArgumentException("Map name must match ^[a-z][a-z0-9_]{0,31}$.", nameof(Name));
        }

        if (Count is < MinCount or > MaxCount)
        {
            throw new ArgumentOutOfRangeException(
                nameof(Count),
                Count,
                $"Count must be between {MinCount.ToString(CultureInfo.InvariantCulture)} and {MaxCount.ToString(CultureInfo.InvariantCulture)}.");
        }

        if (Preset is null || !Presets.Contains(Preset))
        {
            throw new ArgumentException($"Preset must be one of: {string.Join(", ", Presets)}.", nameof(Preset));
        }

        if (Theme is null || (!Themes.Contains(Theme) && Theme != RandomTheme))
        {
            throw new ArgumentException($"Theme must be one of: {string.Join(", ", Themes)}, {RandomTheme}.", nameof(Theme));
        }

        if (Time is null || !Times.Contains(Time))
        {
            throw new ArgumentException($"Time must be one of: {string.Join(", ", Times)}.", nameof(Time));
        }
    }

    public IReadOnlyList<string> GenArguments(string vmapPath)
    {
        Validate();
        ArgumentException.ThrowIfNullOrWhiteSpace(vmapPath);
        return ["gen", "--name", Name, "--out", vmapPath, .. LayoutArguments()];
    }

    public IReadOnlyList<string> CompileArguments(string? cs2Root = null)
    {
        Validate();
        var arguments = new List<string> { "compile", "--name", Name };
        if (!string.IsNullOrWhiteSpace(cs2Root))
        {
            arguments.Add("--cs2-root");
            arguments.Add(cs2Root);
        }

        return arguments;
    }

    public IReadOnlyList<string> AllArguments(string vmapPath, string? cs2Root = null)
    {
        Validate();
        ArgumentException.ThrowIfNullOrWhiteSpace(vmapPath);
        var arguments = new List<string> { "all", "--name", Name, "--out", vmapPath };
        arguments.AddRange(LayoutArguments());
        if (!string.IsNullOrWhiteSpace(cs2Root))
        {
            arguments.Add("--cs2-root");
            arguments.Add(cs2Root);
        }

        return arguments;
    }

    private IReadOnlyList<string> LayoutArguments() =>
    [
        "--count", Count.ToString(CultureInfo.InvariantCulture),
        "--seed", Seed.ToString(CultureInfo.InvariantCulture),
        "--preset", Preset,
        "--theme", Theme,
        "--time", Time,
    ];
}
