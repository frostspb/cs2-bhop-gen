using System.Globalization;
using System.Windows;
using System.Windows.Media;
using BhopLauncher.Launcher;

namespace BhopLauncher.Controls;

/// <summary>
/// Renders the trajectory preview as two labelled panels ("Сверху" and "Сбоку") in
/// <see cref="OnRender"/>. Frozen <see cref="DrawingGroup"/> caches in normalised 0..1
/// coordinates are scaled into each panel: no per-item layout or visual tree, so 200 items
/// cost only a few hundred rectangle commands per frame.
/// </summary>
public sealed class CoursePreview : FrameworkElement
{
    public static readonly DependencyProperty PreviewProperty = DependencyProperty.Register(
        nameof(Preview),
        typeof(TrajectoryPreview),
        typeof(CoursePreview),
        new FrameworkPropertyMetadata(null, FrameworkPropertyMetadataOptions.AffectsRender, OnPreviewChanged));

    private static readonly Brush BackgroundBrush = CreateBrush(22, 24, 28);
    private static readonly Brush PanelBrush = CreateBrush(31, 34, 40);
    private static readonly Pen PanelPen = CreatePen(70, 76, 88, 0.0025, 255);
    private static readonly Brush LabelBrush = CreateBrush(214, 219, 228);
    private static readonly Pen ItemPen = CreatePen(0, 0, 0, 0.0015, 120);
    private static readonly Dictionary<PreviewItemKind, Brush> KindBrushes = CreateKindBrushes();
    private static readonly Typeface LabelTypeface = new("Segoe UI");

    private DrawingGroup? _topDrawing;
    private DrawingGroup? _sideDrawing;

    public TrajectoryPreview? Preview
    {
        get => (TrajectoryPreview?)GetValue(PreviewProperty);
        set => SetValue(PreviewProperty, value);
    }

    protected override void OnRender(DrawingContext drawingContext)
    {
        base.OnRender(drawingContext);
        var width = ActualWidth;
        var height = ActualHeight;
        if (width <= 0 || height <= 0)
        {
            return;
        }

        drawingContext.DrawRectangle(BackgroundBrush, null, new Rect(0, 0, width, height));
        var half = width / 2;
        DrawPanel(drawingContext, new Rect(0, 0, half, height), "Сверху", _topDrawing);
        DrawPanel(drawingContext, new Rect(half, 0, width - half, height), "Сбоку", _sideDrawing);
    }

    private static void OnPreviewChanged(DependencyObject d, DependencyPropertyChangedEventArgs e)
    {
        var control = (CoursePreview)d;
        control.Rebuild((TrajectoryPreview?)e.NewValue);
    }

    private void Rebuild(TrajectoryPreview? preview)
    {
        _topDrawing = BuildDrawing(preview?.TopView);
        _sideDrawing = BuildDrawing(preview?.SideView);
        InvalidateVisual();
    }

    private static DrawingGroup? BuildDrawing(IReadOnlyList<PreviewRect>? rects)
    {
        if (rects is null || rects.Count == 0)
        {
            return null;
        }

        var group = new DrawingGroup();
        using (var context = group.Open())
        {
            foreach (var rect in rects)
            {
                var brush = KindBrushes[rect.Kind];
                var shape = new Rect(rect.X, rect.Y, Math.Max(rect.Width, 0.001), Math.Max(rect.Height, 0.001));
                context.DrawRectangle(brush, ItemPen, shape);
            }
        }

        group.Freeze();
        return group;
    }

    private void DrawPanel(DrawingContext drawingContext, Rect area, string title, DrawingGroup? drawing)
    {
        var inset = new Rect(
            area.X + 2,
            area.Y + 2,
            Math.Max(0, area.Width - 4),
            Math.Max(0, area.Height - 4));
        drawingContext.DrawRectangle(PanelBrush, PanelPen, inset);

        var pixelsPerDip = VisualTreeHelper.GetDpi(this).PixelsPerDip;
        var text = new FormattedText(
            title,
            CultureInfo.InvariantCulture,
            FlowDirection.LeftToRight,
            LabelTypeface,
            12,
            LabelBrush,
            pixelsPerDip);
        drawingContext.DrawText(text, new Point(inset.X + 6, inset.Y + 4));

        var contentTop = inset.Y + 8 + text.Height;
        var contentWidth = inset.Width - 12;
        var contentHeight = inset.Bottom - 8 - contentTop;
        if (drawing is null || contentWidth <= 0 || contentHeight <= 0)
        {
            return;
        }

        var side = Math.Min(contentWidth, contentHeight);
        var originX = inset.X + 6 + ((contentWidth - side) / 2);
        var originY = contentTop + ((contentHeight - side) / 2);
        drawingContext.PushTransform(new TranslateTransform(originX, originY));
        drawingContext.PushTransform(new ScaleTransform(side, side));
        drawingContext.DrawDrawing(drawing);
        drawingContext.Pop();
        drawingContext.Pop();
    }

    private static SolidColorBrush CreateBrush(byte red, byte green, byte blue)
    {
        var brush = new SolidColorBrush(Color.FromRgb(red, green, blue));
        brush.Freeze();
        return brush;
    }

    private static Pen CreatePen(byte red, byte green, byte blue, double thickness, byte opacity)
    {
        var brush = new SolidColorBrush(Color.FromArgb(opacity, red, green, blue));
        brush.Freeze();
        var pen = new Pen(brush, thickness);
        pen.Freeze();
        return pen;
    }

    private static Dictionary<PreviewItemKind, Brush> CreateKindBrushes()
    {
        var result = new Dictionary<PreviewItemKind, Brush>();
        foreach (var kind in Enum.GetValues<PreviewItemKind>())
        {
            var color = TrajectoryPreview.Palette(kind);
            result[kind] = CreateBrush(color.Red, color.Green, color.Blue);
        }

        return result;
    }
}
