using System.IO;
using System.Text.Json;

namespace BhopLauncher.Launcher;

public enum PreviewItemKind
{
    Start,
    Platform,
    Ramp,
    Chute,
    Push,
    Finish,
}

public readonly record struct PreviewColor(byte Red, byte Green, byte Blue);

public sealed record PreviewItem(
    PreviewItemKind Kind,
    int Segment,
    double CenterX,
    double CenterY,
    double CenterZ,
    double SizeX,
    double SizeY,
    double SizeZ,
    double Yaw);

/// <summary>Item rectangle mapped into normalised 0..1 view coordinates (origin top-left).</summary>
public readonly record struct PreviewRect(PreviewItemKind Kind, double X, double Y, double Width, double Height);

/// <summary>
/// Pure, WPF-free parser and projector for the `<name>.preview.json` sidecar written by the
/// generator. Produces normalised top and side view rectangles with uniform scale and margins.
/// </summary>
public sealed class TrajectoryPreview
{
    public const double Margin = 0.06;
    private const double MinExtent = 1e-6;

    private TrajectoryPreview(
        IReadOnlyList<PreviewItem> items,
        IReadOnlyList<PreviewRect> topView,
        IReadOnlyList<PreviewRect> sideView)
    {
        Items = items;
        TopView = topView;
        SideView = sideView;
    }

    public IReadOnlyList<PreviewItem> Items { get; }

    public IReadOnlyList<PreviewRect> TopView { get; }

    public IReadOnlyList<PreviewRect> SideView { get; }

    public static PreviewColor Palette(PreviewItemKind kind) => kind switch
    {
        PreviewItemKind.Start => new PreviewColor(46, 204, 113),
        PreviewItemKind.Platform => new PreviewColor(96, 125, 139),
        PreviewItemKind.Ramp => new PreviewColor(230, 126, 34),
        PreviewItemKind.Chute => new PreviewColor(26, 188, 156),
        PreviewItemKind.Push => new PreviewColor(155, 89, 182),
        PreviewItemKind.Finish => new PreviewColor(241, 196, 15),
        _ => throw new ArgumentOutOfRangeException(nameof(kind), kind, null),
    };

    public static TrajectoryPreview? TryLoad(string? path)
    {
        if (string.IsNullOrWhiteSpace(path))
        {
            return null;
        }

        try
        {
            return TryParse(File.ReadAllText(path));
        }
        catch (Exception)
        {
            return null;
        }
    }

    public static TrajectoryPreview? TryParse(string? json)
    {
        if (string.IsNullOrWhiteSpace(json))
        {
            return null;
        }

        try
        {
            using var document = JsonDocument.Parse(json);
            var root = document.RootElement;
            if (root.ValueKind != JsonValueKind.Object
                || !root.TryGetProperty("bounds", out var bounds)
                || bounds.ValueKind != JsonValueKind.Object
                || !TryReadVector(bounds, "min", out var minX, out var minY, out var minZ)
                || !TryReadVector(bounds, "max", out var maxX, out var maxY, out var maxZ)
                || !root.TryGetProperty("items", out var itemsElement)
                || itemsElement.ValueKind != JsonValueKind.Array)
            {
                return null;
            }

            var items = new List<PreviewItem>();
            foreach (var element in itemsElement.EnumerateArray())
            {
                if (element.ValueKind == JsonValueKind.Object && TryReadItem(element, out var item))
                {
                    items.Add(item);
                }
            }

            return Create(
                items,
                Math.Min(minX, maxX),
                Math.Min(minY, maxY),
                Math.Min(minZ, maxZ),
                Math.Max(minX, maxX),
                Math.Max(minY, maxY),
                Math.Max(minZ, maxZ));
        }
        catch (Exception)
        {
            return null;
        }
    }

    private static TrajectoryPreview Create(
        List<PreviewItem> items,
        double minX,
        double minY,
        double minZ,
        double maxX,
        double maxY,
        double maxZ)
    {
        foreach (var item in items)
        {
            var halfX = Math.Abs(item.SizeX) / 2;
            var halfY = Math.Abs(item.SizeY) / 2;
            var halfZ = Math.Abs(item.SizeZ) / 2;
            minX = Math.Min(minX, item.CenterX - halfX);
            maxX = Math.Max(maxX, item.CenterX + halfX);
            minY = Math.Min(minY, item.CenterY - halfY);
            maxY = Math.Max(maxY, item.CenterY + halfY);
            minZ = Math.Min(minZ, item.CenterZ - halfZ);
            maxZ = Math.Max(maxZ, item.CenterZ + halfZ);
        }

        var extentX = maxX - minX;
        var extentY = maxY - minY;
        var extentZ = maxZ - minZ;
        var inner = 1.0 - (2 * Margin);

        var topScale = inner / Math.Max(Math.Max(extentX, extentY), MinExtent);
        var topOffsetX = Margin + ((inner - (extentX * topScale)) / 2);
        var topOffsetY = Margin + ((inner - (extentY * topScale)) / 2);

        var useX = extentX >= extentY;
        var hMin = useX ? minX : minY;
        var hMax = useX ? maxX : maxY;
        var hExtent = hMax - hMin;
        var sideScale = inner / Math.Max(Math.Max(hExtent, extentZ), MinExtent);
        var sideOffsetH = Margin + ((inner - (hExtent * sideScale)) / 2);
        var sideOffsetZ = Margin + ((inner - (extentZ * sideScale)) / 2);

        var top = new List<PreviewRect>(items.Count);
        var side = new List<PreviewRect>(items.Count);
        foreach (var item in items)
        {
            var sx = Math.Abs(item.SizeX);
            var sy = Math.Abs(item.SizeY);
            var sz = Math.Abs(item.SizeZ);

            var left = topOffsetX + ((item.CenterX - (sx / 2) - minX) * topScale);
            var bottom = topOffsetY + ((item.CenterY - (sy / 2) - minY) * topScale);
            top.Add(new PreviewRect(item.Kind, left, bottom, sx * topScale, sy * topScale));

            var centerH = useX ? item.CenterX : item.CenterY;
            var sizeH = useX ? sx : sy;
            var sideLeft = sideOffsetH + ((centerH - (sizeH / 2) - hMin) * sideScale);
            var zLow = sideOffsetZ + ((item.CenterZ - (sz / 2) - minZ) * sideScale);
            var zHigh = sideOffsetZ + ((item.CenterZ + (sz / 2) - minZ) * sideScale);
            side.Add(new PreviewRect(item.Kind, sideLeft, 1 - zHigh, sizeH * sideScale, zHigh - zLow));
        }

        return new TrajectoryPreview(items, top, side);
    }

    private static bool TryReadItem(JsonElement element, out PreviewItem item)
    {
        item = null!;
        if (!element.TryGetProperty("kind", out var kindElement)
            || kindElement.ValueKind != JsonValueKind.String
            || !TryParseKind(kindElement.GetString(), out var kind)
            || !TryReadVector(element, "center", out var cx, out var cy, out var cz)
            || !TryReadVector(element, "size", out var sx, out var sy, out var sz))
        {
            return false;
        }

        var segment = 0;
        if (element.TryGetProperty("segment", out var segmentElement)
            && segmentElement.ValueKind == JsonValueKind.Number
            && segmentElement.TryGetInt32(out var parsedSegment))
        {
            segment = parsedSegment;
        }

        var yaw = 0.0;
        if (element.TryGetProperty("yaw", out var yawElement)
            && yawElement.ValueKind == JsonValueKind.Number
            && yawElement.TryGetDouble(out var parsedYaw)
            && double.IsFinite(parsedYaw))
        {
            yaw = parsedYaw;
        }

        item = new PreviewItem(kind, segment, cx, cy, cz, sx, sy, sz, yaw);
        return true;
    }

    private static bool TryParseKind(string? value, out PreviewItemKind kind)
    {
        kind = default;
        if (string.IsNullOrWhiteSpace(value))
        {
            return false;
        }

        foreach (var candidate in Enum.GetValues<PreviewItemKind>())
        {
            if (string.Equals(candidate.ToString(), value, StringComparison.OrdinalIgnoreCase))
            {
                kind = candidate;
                return true;
            }
        }

        return false;
    }

    private static bool TryReadVector(JsonElement owner, string name, out double x, out double y, out double z)
    {
        x = 0;
        y = 0;
        z = 0;
        if (!owner.TryGetProperty(name, out var array)
            || array.ValueKind != JsonValueKind.Array
            || array.GetArrayLength() < 3
            || !TryReadNumber(array[0], out x)
            || !TryReadNumber(array[1], out y)
            || !TryReadNumber(array[2], out z))
        {
            return false;
        }

        return true;
    }

    private static bool TryReadNumber(JsonElement element, out double value)
    {
        value = 0;
        if (element.ValueKind != JsonValueKind.Number
            || !element.TryGetDouble(out value)
            || !double.IsFinite(value))
        {
            return false;
        }

        return true;
    }
}
