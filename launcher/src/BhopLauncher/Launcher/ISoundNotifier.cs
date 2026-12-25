namespace BhopLauncher.Launcher;

/// <summary>End-of-operation audio feedback; implementations play exactly one cue per call.</summary>
public interface ISoundNotifier
{
    void Success();

    void Failure();
}
