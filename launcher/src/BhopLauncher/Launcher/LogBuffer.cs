using System.Text;

namespace BhopLauncher.Launcher;

/// <summary>Thread-safe append-only text buffer backing the log view.</summary>
public sealed class LogBuffer
{
    private readonly StringBuilder _builder = new();
    private readonly object _lock = new();

    public string Text
    {
        get
        {
            lock (_lock)
            {
                return _builder.ToString();
            }
        }
    }

    public void AppendLine(string formattedLine)
    {
        lock (_lock)
        {
            _builder.AppendLine(formattedLine);
        }
    }
}
