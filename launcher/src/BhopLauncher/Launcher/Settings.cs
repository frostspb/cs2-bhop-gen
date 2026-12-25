namespace BhopLauncher.Launcher;

/// <summary>Persisted launcher settings; defaults match the generator defaults.</summary>
public sealed class LauncherSettings
{
    public string Cs2Root { get; set; } = Cs2Locator.DefaultRoot;

    public string MapName { get; set; } = "bhop_gen";

    public int Count { get; set; } = 12;

    public int Seed { get; set; }

    public string Preset { get; set; } = MapRequest.DefaultPreset;

    public string Theme { get; set; } = MapRequest.DefaultTheme;

    public string Time { get; set; } = MapRequest.DefaultTime;

    public string? SelectedMap { get; set; }
}
