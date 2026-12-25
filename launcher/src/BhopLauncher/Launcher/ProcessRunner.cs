using System.ComponentModel;
using System.Diagnostics;
using System.IO;
using System.Text;

namespace BhopLauncher.Launcher;

public sealed record ProcessResult(int ExitCode, bool WasCancelled);

public static class ProcessRunner
{
    public static Task<ProcessResult> RunAsync(
        string fileName,
        IReadOnlyList<string> args,
        string? workingDirectory,
        Action<string> onOutput,
        CancellationToken ct) =>
        RunAsync(fileName, args, workingDirectory, onOutput, null, ct);

    /// <summary>
    /// Runs a process, merging stdout and stderr line by line into <paramref name="onOutput"/>.
    /// Both streams are pumped concurrently so the child can never block on a full pipe.
    /// Cancellation kills the whole process tree and returns a result with
    /// <see cref="ProcessResult.WasCancelled"/> set instead of throwing.
    /// </summary>
    public static async Task<ProcessResult> RunAsync(
        string fileName,
        IReadOnlyList<string> args,
        string? workingDirectory,
        Action<string> onOutput,
        IReadOnlyDictionary<string, string>? environment,
        CancellationToken ct)
    {
        ArgumentException.ThrowIfNullOrWhiteSpace(fileName);
        ArgumentNullException.ThrowIfNull(args);
        ArgumentNullException.ThrowIfNull(onOutput);
        ct.ThrowIfCancellationRequested();

        var startInfo = new ProcessStartInfo
        {
            FileName = fileName,
            UseShellExecute = false,
            RedirectStandardOutput = true,
            RedirectStandardError = true,
            CreateNoWindow = true,
            StandardOutputEncoding = Encoding.UTF8,
            StandardErrorEncoding = Encoding.UTF8,
        };
        if (!string.IsNullOrWhiteSpace(workingDirectory))
        {
            startInfo.WorkingDirectory = workingDirectory;
        }

        if (environment is not null)
        {
            foreach (var pair in environment)
            {
                startInfo.Environment[pair.Key] = pair.Value;
            }
        }

        foreach (var arg in args)
        {
            startInfo.ArgumentList.Add(arg);
        }

        using var process = new Process { StartInfo = startInfo };
        if (!process.Start())
        {
            throw new InvalidOperationException($"Failed to start process '{fileName}'.");
        }

        var gate = new object();
        void Emit(string line)
        {
            lock (gate)
            {
                onOutput(line);
            }
        }

        var stdout = PumpAsync(process.StandardOutput, Emit);
        var stderr = PumpAsync(process.StandardError, Emit);
        using var registration = ct.Register(() => KillTree(process));

        var cancelled = false;
        try
        {
            await process.WaitForExitAsync(ct).ConfigureAwait(false);
        }
        catch (OperationCanceledException)
        {
            cancelled = true;
            KillTree(process);
            await process.WaitForExitAsync(CancellationToken.None).ConfigureAwait(false);
        }

        await Task.WhenAll(stdout, stderr).ConfigureAwait(false);
        return new ProcessResult(process.ExitCode, cancelled || ct.IsCancellationRequested);
    }

    private static async Task PumpAsync(StreamReader reader, Action<string> emit)
    {
        // Compiler progress bars use bare '\r' (and lines may carry '\r'); split on both
        // terminators and emit every non-empty segment immediately so stages update live.
        var buffer = new char[1024];
        var pending = new StringBuilder();
        while (true)
        {
            var read = await reader.ReadAsync(buffer.AsMemory()).ConfigureAwait(false);
            if (read == 0)
            {
                break;
            }

            for (var i = 0; i < read; i++)
            {
                var value = buffer[i];
                if (value is '\r' or '\n')
                {
                    if (pending.Length > 0)
                    {
                        emit(pending.ToString());
                        pending.Clear();
                    }
                }
                else
                {
                    pending.Append(value);
                }
            }
        }

        if (pending.Length > 0)
        {
            emit(pending.ToString());
        }
    }

    private static void KillTree(Process process)
    {
        try
        {
            if (!process.HasExited)
            {
                process.Kill(entireProcessTree: true);
            }
        }
        catch (InvalidOperationException)
        {
            // The process already exited between the checks.
        }
        catch (Win32Exception)
        {
            // The process exited while the kill request was in flight.
        }
        catch (NotSupportedException)
        {
            // Platform without process-tree support; nothing more can be done.
        }
    }
}
