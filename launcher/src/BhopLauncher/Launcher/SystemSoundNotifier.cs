using System.Media;

namespace BhopLauncher.Launcher;

/// <summary>Plays the standard Windows asterisk (success) and hand (failure) system sounds.</summary>
public sealed class SystemSoundNotifier : ISoundNotifier
{
    public void Success() => SystemSounds.Asterisk.Play();

    public void Failure() => SystemSounds.Hand.Play();
}
