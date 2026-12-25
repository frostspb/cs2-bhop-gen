using BhopLauncher.Launcher;

namespace BhopLauncher.Tests;

public sealed class StageParserTests
{
    [Fact]
    public void Labels_MatchSpec()
    {
        Assert.Equal("Готов к работе", BuildStage.Idle.DisplayName());
        Assert.Equal("Генерация", BuildStage.Generating.DisplayName());
        Assert.Equal("Проверка досягаемости", BuildStage.Validating.DisplayName());
        Assert.Equal("Геометрия", BuildStage.Geometry.DisplayName());
        Assert.Equal("Видимость (VIS3)", BuildStage.Visibility.DisplayName());
        Assert.Equal("Запекание света vrad3", BuildStage.Baking.DisplayName());
        Assert.Equal("Упаковка .vpk", BuildStage.Packing.DisplayName());
        Assert.Equal("Локальная копия в game/csgo/maps", BuildStage.PublishingLocal.DisplayName());
        Assert.Equal("Готово", BuildStage.Done.DisplayName());
    }

    [Fact]
    public void IdleStage_HasZeroProgress_AndDoneEndsAtHundred()
    {
        Assert.Equal(0, BuildStages.Progress(BuildCommand.All, BuildStage.Idle));
        Assert.Equal(0, BuildStages.Progress(BuildCommand.Generate, BuildStage.Idle));
        Assert.Equal(0, BuildStages.Progress(BuildCommand.All, BuildStage.Generating));
        Assert.Equal(100, BuildStages.Progress(BuildCommand.All, BuildStage.Done));
        Assert.Equal(100, BuildStages.Progress(BuildCommand.Compile, BuildStage.Done));
        Assert.Equal(100, BuildStages.Progress(BuildCommand.Generate, BuildStage.Done));
    }

    [Fact]
    public void All_AdvancesThroughEveryRealMarkerInOrder()
    {
        var now = new DateTimeOffset(2026, 12, 26, 0, 0, 0, TimeSpan.Zero);
        var parser = new StageParser(BuildCommand.All, () => now);

        Assert.Equal(BuildStage.Generating, parser.Stage);
        parser.OnLine("theme: hazard_industrial");
        Assert.Equal(BuildStage.Generating, parser.Stage);
        Assert.Equal("theme: hazard_industrial", parser.Detail);
        parser.OnLine("time: day");
        Assert.Equal(BuildStage.Generating, parser.Stage);

        parser.OnLine("reachability: 0 violation(s)");
        Assert.Equal(BuildStage.Validating, parser.Stage);
        Assert.Equal("reachability: 0 violation(s)", parser.Detail);

        parser.OnLine(@"wrote C:\maps\bhop_gen.vmap (1234 bytes)");
        Assert.Equal(BuildStage.Validating, parser.Stage);

        parser.OnLine(@"preview: C:\maps\bhop_gen.preview.json");
        Assert.Equal(@"preview: C:\maps\bhop_gen.preview.json", parser.Detail);

        parser.OnLine(@"Building map ""maps\bhop_gen""...");
        Assert.Equal(BuildStage.Geometry, parser.Stage);
        Assert.Equal(@"Building map ""maps\bhop_gen""...", parser.Detail);

        parser.OnLine("... Building 'world'");
        Assert.Equal(BuildStage.Geometry, parser.Stage);
        Assert.Equal("... Building 'world'", parser.Detail);
        parser.OnLine("Building ray trace environment...");
        Assert.Equal(BuildStage.Geometry, parser.Stage);

        parser.OnLine("Building map visibility");
        Assert.Equal(BuildStage.Visibility, parser.Stage);
        var visibilityStart = BuildStages.Progress(BuildCommand.All, BuildStage.Visibility);
        Assert.Equal(visibilityStart, parser.Progress, 6);

        parser.OnLine("Voxelize (8 units) took 12.3s");
        Assert.Equal("Voxelize (8 units) took 12.3s", parser.Detail);
        parser.OnLine("Merge vis clusters ...");
        Assert.Equal("Merge vis clusters ...", parser.Detail);
        parser.OnLine("CBoundaryPointsRayGenerator pass 1: done");
        parser.OnLine("ClusterCenterRayGenerator pass 1: done");
        parser.OnLine("Merged to 42 clusters");
        Assert.Equal("Merged to 42 clusters", parser.Detail);
        parser.OnLine("MergeClusterSet costs after first pass   min: 1");
        parser.OnLine("Visibility complete in 886.18s.");
        Assert.Equal(BuildStage.Visibility, parser.Stage);
        parser.OnLine("Building path trace scene info...");
        Assert.Equal(BuildStage.Visibility, parser.Stage);

        parser.OnLine("Bake Lighting");
        Assert.Equal(BuildStage.Baking, parser.Stage);

        parser.OnLine("Charting 58 unique meshes");
        Assert.Equal("Charting 58 unique meshes", parser.Detail);
        parser.OnLine("Packing 352 UV charts onto atlas...");
        parser.OnLine("==== Baking 4096 x 4096 lightmap ====");
        parser.OnLine("VRAD3-GPU   VRAD3 - Distributed Lighting Tool");
        parser.OnLine("Compute block 4/64 on GPU");
        Assert.Equal("Compute block 4/64 on GPU", parser.Detail);
        var bakingStart = BuildStages.Progress(BuildCommand.All, BuildStage.Baking);
        var bakingWidth = BuildStages.WeightPercent(BuildCommand.All, BuildStage.Baking);
        Assert.Equal(bakingStart + ((4.0 / 64.0) * bakingWidth), parser.Progress, 6);
        parser.OnLine("Compute block 64/64 on GPU");
        Assert.Equal(bakingStart + bakingWidth, parser.Progress, 6);
        parser.OnLine("Baked Lighting Total Time : (0 hrs 0 mins 30 seconds)");
        Assert.Equal("Baked Lighting Total Time : (0 hrs 0 mins 30 seconds)", parser.Detail);
        parser.OnLine("Building render clusters... 48 meshes, 343 triangles... 1 clusters (0.00 seconds)");
        parser.OnLine("--> Map build finished.");
        Assert.Equal(BuildStage.Baking, parser.Stage);

        parser.OnLine(@"Pack bhop_gen.vpk (C:\maps)");
        Assert.Equal(BuildStage.Packing, parser.Stage);
        parser.OnLine(@"VPK: Wrote file C:\maps\bhop_gen.vpk Length 1234");
        Assert.Equal(@"VPK: Wrote file C:\maps\bhop_gen.vpk Length 1234", parser.Detail);
        parser.OnLine("OK: 29 compiled, 0 failed, 0 skipped, 15m:20s");
        parser.OnLine("compiled: 3");
        Assert.Equal(BuildStage.Packing, parser.Stage);

        parser.OnLine(@"published: C:\maps\bhop_gen.vpk");
        Assert.Equal(BuildStage.PublishingLocal, parser.Stage);
        Assert.Equal(@"published: C:\maps\bhop_gen.vpk", parser.Detail);

        parser.OnExit(0);
        Assert.Equal(BuildStage.Done, parser.Stage);
        Assert.Equal(100, parser.Progress, 6);
    }

    [Fact]
    public void Visibility_ProgressUsesElapsedNudgeCappedAtNinetyPercent()
    {
        var now = new DateTimeOffset(2026, 12, 26, 0, 0, 0, TimeSpan.Zero);
        var parser = new StageParser(BuildCommand.All, () => now);
        parser.OnLine("Building map visibility");
        var start = BuildStages.Progress(BuildCommand.All, BuildStage.Visibility);
        var width = BuildStages.WeightPercent(BuildCommand.All, BuildStage.Visibility);

        Assert.Equal(start, parser.Progress, 6);
        now = now.AddSeconds(300);
        Assert.Equal(start + (0.5 * width), parser.Progress, 6);
        now = now.AddSeconds(300);
        Assert.Equal(start + (0.9 * width), parser.Progress, 6);
        now = now.AddSeconds(5000);
        Assert.Equal(start + (0.9 * width), parser.Progress, 6);

        parser.OnLine("Bake Lighting");
        now = now.AddSeconds(120);
        Assert.Equal(BuildStages.Progress(BuildCommand.All, BuildStage.Baking), parser.Progress, 6);
    }

    [Fact]
    public void Baking_ProgressIsLinearInComputeBlockFraction()
    {
        var parser = new StageParser(BuildCommand.All);
        parser.OnLine("Bake Lighting");
        var start = BuildStages.Progress(BuildCommand.All, BuildStage.Baking);
        var width = BuildStages.WeightPercent(BuildCommand.All, BuildStage.Baking);

        parser.OnLine("Compute block 1/4 on GPU");
        Assert.Equal(start + (0.25 * width), parser.Progress, 6);
        parser.OnLine("Compute block 2/4 on GPU");
        Assert.Equal(start + (0.5 * width), parser.Progress, 6);
        parser.OnLine("Compute block 4/4 on GPU");
        Assert.Equal(start + width, parser.Progress, 6);
    }

    [Fact]
    public void Gen_WroteLineMeansDone()
    {
        var parser = new StageParser(BuildCommand.Generate);

        parser.OnLine("reachability: 0 violation(s)");
        Assert.Equal(BuildStage.Validating, parser.Stage);

        parser.OnLine(@"wrote C:\maps\bhop_gen.vmap (1234 bytes)");
        Assert.Equal(BuildStage.Done, parser.Stage);
        Assert.Equal(100, parser.Progress, 6);
    }

    [Fact]
    public void Compile_RunsGeometryToPacking_ThenExitMovesToDone()
    {
        var parser = new StageParser(BuildCommand.Compile);
        Assert.Equal(BuildStage.Geometry, parser.Stage);

        parser.OnLine(@"Building map ""maps\bhop_gen""...");
        Assert.Equal(BuildStage.Geometry, parser.Stage);
        parser.OnLine("Building map visibility");
        Assert.Equal(BuildStage.Visibility, parser.Stage);
        parser.OnLine("Bake Lighting");
        Assert.Equal(BuildStage.Baking, parser.Stage);
        parser.OnLine(@"Pack bhop_gen.vpk (C:\out)");
        Assert.Equal(BuildStage.Packing, parser.Stage);
        parser.OnLine("compiled: 2");
        Assert.Equal(BuildStage.Packing, parser.Stage);

        parser.OnExit(0);
        Assert.Equal(BuildStage.Done, parser.Stage);
    }

    [Theory]
    [InlineData("mapping platforms")]
    [InlineData("error: reachability failed")]
    [InlineData("failed: 0")]
    [InlineData("duration: 1.0s")]
    [InlineData("wrote")]
    [InlineData("write: C:\\x.vmap")]
    [InlineData("")]
    public void NoiseLines_DoNotChangeStage(string line)
    {
        var parsing = new StageParser(BuildCommand.All);
        var validating = new StageParser(BuildCommand.All);
        validating.OnLine("reachability: ok");
        var baking = new StageParser(BuildCommand.All);
        baking.OnLine("Bake Lighting");

        parsing.OnLine(line);
        validating.OnLine(line);
        baking.OnLine(line);

        Assert.Equal(BuildStage.Generating, parsing.Stage);
        Assert.Equal(BuildStage.Validating, validating.Stage);
        Assert.Equal(BuildStage.Baking, baking.Stage);
    }

    [Fact]
    public void PrefixedAndCaseInsensitiveLines_AreRecognized()
    {
        var parser = new StageParser(BuildCommand.All);
        parser.OnLine("[12:34:56] reachability: ok");
        Assert.Equal(BuildStage.Validating, parser.Stage);

        parser.OnLine("  [bhop] BUILDING MAP \"maps\\x\"...");
        Assert.Equal(BuildStage.Geometry, parser.Stage);

        parser.OnLine("BUILDING MAP VISIBILITY");
        Assert.Equal(BuildStage.Visibility, parser.Stage);

        parser.OnLine("BAKE LIGHTING");
        Assert.Equal(BuildStage.Baking, parser.Stage);

        parser.OnLine("  [compiler] PACK BHOP.VPK (C:\\OUT)");
        Assert.Equal(BuildStage.Packing, parser.Stage);

        parser.OnLine("[12:34:57] published: /tmp/x.vpk");
        Assert.Equal(BuildStage.PublishingLocal, parser.Stage);
    }

    [Fact]
    public void StagesNeverMoveBackwards()
    {
        var parser = new StageParser(BuildCommand.All);
        parser.OnLine("published: C:\\x.vpk");
        Assert.Equal(BuildStage.PublishingLocal, parser.Stage);

        parser.OnLine("reachability: ok");
        parser.OnLine(@"Building map ""maps\x""...");
        parser.OnLine("Bake Lighting");
        Assert.Equal(BuildStage.PublishingLocal, parser.Stage);

        parser.OnExit(0);
        Assert.Equal(BuildStage.Done, parser.Stage);
        parser.OnLine("Building map visibility");
        Assert.Equal(BuildStage.Done, parser.Stage);
    }

    [Theory]
    [InlineData(BuildStage.Generating)]
    [InlineData(BuildStage.Validating)]
    [InlineData(BuildStage.Geometry)]
    [InlineData(BuildStage.Visibility)]
    [InlineData(BuildStage.Baking)]
    [InlineData(BuildStage.Packing)]
    [InlineData(BuildStage.PublishingLocal)]
    public void OnExit_NonZeroKeepsCurrentStage(BuildStage current)
    {
        var parser = new StageParser(BuildCommand.All);
        var lines = new Dictionary<BuildStage, string[]>
        {
            [BuildStage.Generating] = [],
            [BuildStage.Validating] = ["reachability: ok"],
            [BuildStage.Geometry] = [@"Building map ""maps\x""..."],
            [BuildStage.Visibility] = ["Building map visibility"],
            [BuildStage.Baking] = ["Bake Lighting"],
            [BuildStage.Packing] = [@"Pack x.vpk (C:\out)"],
            [BuildStage.PublishingLocal] = ["published: C:\\x.vpk"],
        };
        foreach (var line in lines[current])
        {
            parser.OnLine(line);
        }

        Assert.Equal(current, parser.Stage);
        parser.OnExit(1);
        Assert.Equal(current, parser.Stage);
    }
}
