using System.IO;
using BhopLauncher.Launcher;

namespace BhopLauncher.Tests;

public sealed class TrajectoryPreviewTests
{
    private const string SampleJson = """
        {"version":1,"coordinate_note":"Source 2 units; z up; platform top = center z",
         "bounds":{"min":[0,0,0],"max":[200,100,50]},
         "items":[
          {"kind":"start","segment":0,"center":[10,10,5],"size":[20,20,10]},
          {"kind":"platform","segment":1,"center":[50,50,10],"size":[40,20,8]},
          {"kind":"ramp","segment":1,"center":[100,50,20],"size":[30,20,16],"yaw":45.0},
          {"kind":"chute","segment":2,"center":[140,50,15],"size":[30,30,30]},
          {"kind":"push","segment":2,"center":[170,80,25],"size":[10,10,10]},
          {"kind":"finish","segment":3,"center":[195,90,45],"size":[10,10,10]}
         ]}
        """;

    [Fact]
    public void TryParse_ReadsItemsAndDefaultsMissingYawToZero()
    {
        var preview = TrajectoryPreview.TryParse(SampleJson);

        Assert.NotNull(preview);
        Assert.Equal(6, preview.Items.Count);
        Assert.Equal(PreviewItemKind.Start, preview.Items[0].Kind);
        Assert.Equal(0, preview.Items[0].Yaw);
        Assert.Equal(45.0, preview.Items[2].Yaw);
        Assert.Equal(3, preview.Items[5].Segment);
        Assert.Equal(6, preview.TopView.Count);
        Assert.Equal(6, preview.SideView.Count);
    }

    [Fact]
    public void Projection_AllRectanglesStayWithinNormalizedUnitRange()
    {
        var preview = TrajectoryPreview.TryParse(SampleJson);

        Assert.NotNull(preview);
        foreach (var rect in preview.TopView.Concat(preview.SideView))
        {
            Assert.InRange(rect.X, 0, 1);
            Assert.InRange(rect.Y, 0, 1);
            Assert.InRange(rect.X + rect.Width, 0, 1);
            Assert.InRange(rect.Y + rect.Height, 0, 1);
            Assert.True(rect.Width >= 0);
            Assert.True(rect.Height >= 0);
        }
    }

    [Fact]
    public void Projection_BoundsMapToTheFullInsetRange()
    {
        var preview = TrajectoryPreview.TryParse(SampleJson);
        Assert.NotNull(preview);
        var firstTop = preview.TopView[0];
        var lastTop = preview.TopView[^1];
        var firstSide = preview.SideView[0];
        var lastSide = preview.SideView[^1];

        Assert.Equal(TrajectoryPreview.Margin, firstTop.X, 6);
        Assert.Equal(1 - TrajectoryPreview.Margin, lastTop.X + lastTop.Width, 6);
        Assert.Equal(TrajectoryPreview.Margin, firstSide.X, 6);
        Assert.Equal(1 - TrajectoryPreview.Margin, lastSide.X + lastSide.Width, 6);
    }

    [Fact]
    public void Projection_TallMapKeepsAspectRatioInSideView()
    {
        const string tallJson = """
            {"version":1,"bounds":{"min":[0,0,0],"max":[100,100,400]},
             "items":[{"kind":"start","segment":0,"center":[50,50,200],"size":[100,100,400]}]}
            """;

        var preview = TrajectoryPreview.TryParse(tallJson);

        Assert.NotNull(preview);
        var top = Assert.Single(preview.TopView);
        var side = Assert.Single(preview.SideView);
        Assert.Equal(1 - (2 * TrajectoryPreview.Margin), top.Width, 6);
        Assert.Equal(1 - (2 * TrajectoryPreview.Margin), top.Height, 6);
        Assert.Equal(1 - (2 * TrajectoryPreview.Margin), side.Height, 6);
        Assert.True(side.Width < side.Height);
        Assert.Equal(0.25, side.Width / side.Height, 6);
        Assert.InRange(side.X, 0, 1);
        Assert.InRange(side.X + side.Width, 0, 1);
    }

    [Theory]
    [InlineData("not json at all")]
    [InlineData("{}")]
    [InlineData("[]")]
    [InlineData("{\"bounds\":{\"min\":[0,0,0],\"max\":[1,1,1]}}")]
    [InlineData("{\"bounds\":{\"min\":[0,0],\"max\":[1,1,1]},\"items\":[]}")]
    [InlineData("{\"bounds\":{\"min\":[0,0,0],\"max\":[1,1,1]},\"items\":[{")]
    public void TryParse_CorruptOrIncompleteJson_ReturnsNull(string json)
    {
        Assert.Null(TrajectoryPreview.TryParse(json));
        Assert.Null(TrajectoryPreview.TryParse((string?)null));
    }

    [Fact]
    public void TryLoad_MissingOrCorruptFile_ReturnsNull()
    {
        var temp = Path.Combine(Path.GetTempPath(), "BhopLauncherTests", Guid.NewGuid().ToString("N"));
        Directory.CreateDirectory(temp);
        try
        {
            Assert.Null(TrajectoryPreview.TryLoad(Path.Combine(temp, "missing.preview.json")));
            var corrupt = Path.Combine(temp, "corrupt.preview.json");
            File.WriteAllText(corrupt, "{ broken");
            Assert.Null(TrajectoryPreview.TryLoad(corrupt));
            var valid = Path.Combine(temp, "valid.preview.json");
            File.WriteAllText(valid, SampleJson);
            Assert.NotNull(TrajectoryPreview.TryLoad(valid));
        }
        finally
        {
            Directory.Delete(temp, recursive: true);
        }
    }

    [Fact]
    public void Palette_GivesDistinctColorsPerKind()
    {
        var colors = Enum.GetValues<PreviewItemKind>().Select(TrajectoryPreview.Palette).ToList();

        Assert.Equal(6, colors.Distinct().Count());
        Assert.Equal(new PreviewColor(46, 204, 113), TrajectoryPreview.Palette(PreviewItemKind.Start));
        Assert.Equal(new PreviewColor(241, 196, 15), TrajectoryPreview.Palette(PreviewItemKind.Finish));
    }
}
