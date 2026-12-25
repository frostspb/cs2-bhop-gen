using BhopLauncher.Launcher;

namespace BhopLauncher.Tests;

public sealed class StageParserTests
{
    [Fact]
    public void IdleStage_HasDisplayNameAndZeroProgress()
    {
        Assert.Equal("Готов к работе", BuildStage.Idle.DisplayName());
        Assert.Equal(0, BuildStages.Progress(BuildCommand.All, BuildStage.Idle));
        Assert.Equal(0, BuildStages.Progress(BuildCommand.Generate, BuildStage.Idle));
    }

    [Fact]
    public void Idle_ReachabilityLineAdvancesToValidating()
    {
        Assert.Equal(
            BuildStage.Validating,
            StageParser.OnLine(BuildStage.Idle, "reachability: 0 violation(s)", isAllCommand: true));
        Assert.Equal(
            BuildStage.Validating,
            StageParser.OnLine(BuildStage.Idle, "[12:34:56] reachability: ok", isAllCommand: false));
    }

    [Fact]
    public void All_AdvancesThroughEveryPrintedStage()
    {
        var stage = BuildStage.Generating;

        stage = StageParser.OnLine(stage, "theme: hazard_industrial", isAllCommand: true);
        Assert.Equal(BuildStage.Generating, stage);

        stage = StageParser.OnLine(stage, "reachability: 0 violation(s)", isAllCommand: true);
        Assert.Equal(BuildStage.Validating, stage);

        stage = StageParser.OnLine(stage, @"wrote C:\maps\bhop_gen.vmap (1234 bytes)", isAllCommand: true);
        Assert.Equal(BuildStage.Compiling, stage);

        stage = StageParser.OnLine(stage, "compiled: 3", isAllCommand: true);
        Assert.Equal(BuildStage.PublishingLocal, stage);

        stage = StageParser.OnLine(stage, @"published: C:\maps\bhop_gen.vpk", isAllCommand: true);
        Assert.Equal(BuildStage.Done, stage);
    }

    [Fact]
    public void Gen_WroteLineMeansDone()
    {
        var stage = BuildStage.Generating;

        stage = StageParser.OnLine(stage, "reachability: 0 violation(s)", isAllCommand: false);
        Assert.Equal(BuildStage.Validating, stage);

        stage = StageParser.OnLine(stage, @"wrote C:\maps\bhop_gen.vmap (1234 bytes)", isAllCommand: false);
        Assert.Equal(BuildStage.Done, stage);
    }

    [Fact]
    public void Compile_CompiledLineMeansDone_SkippingPublishingStage()
    {
        var stage = BuildStage.Compiling;

        stage = StageParser.OnLine(stage, "compiled: 3", isAllCommand: false);
        Assert.Equal(BuildStage.Done, stage);
    }

    [Theory]
    [InlineData("theme: hazard_industrial")]
    [InlineData("time: day")]
    [InlineData("failed: 0")]
    [InlineData("duration: 1.0s")]
    [InlineData("vpk: C:\\out\\bhop_gen.vpk")]
    [InlineData("error: reachability failed")]
    [InlineData("wrote")]
    [InlineData("write: C:\\x.vmap")]
    [InlineData("")]
    public void NoiseLines_AreIgnored(string line)
    {
        Assert.Equal(BuildStage.Generating, StageParser.OnLine(BuildStage.Generating, line, isAllCommand: true));
        Assert.Equal(BuildStage.Validating, StageParser.OnLine(BuildStage.Validating, line, isAllCommand: true));
        Assert.Equal(BuildStage.Compiling, StageParser.OnLine(BuildStage.Compiling, line, isAllCommand: false));
    }

    [Fact]
    public void PrefixedLines_AreRecognized()
    {
        var stage = StageParser.OnLine(BuildStage.Generating, "[12:34:56] reachability: ok", isAllCommand: true);
        Assert.Equal(BuildStage.Validating, stage);

        stage = StageParser.OnLine(stage, "  [bhop] wrote /tmp/x.vmap (1 bytes)", isAllCommand: true);
        Assert.Equal(BuildStage.Compiling, stage);

        stage = StageParser.OnLine(stage, "[12:34:57] compiled: 1", isAllCommand: true);
        Assert.Equal(BuildStage.PublishingLocal, stage);
    }

    [Fact]
    public void StagesNeverMoveBackwards()
    {
        Assert.Equal(BuildStage.PublishingLocal, StageParser.OnLine(BuildStage.PublishingLocal, "reachability: ok", isAllCommand: true));
        Assert.Equal(BuildStage.Done, StageParser.OnLine(BuildStage.Done, @"wrote C:\x.vmap (1 bytes)", isAllCommand: true));
    }

    [Theory]
    [InlineData(BuildStage.Generating)]
    [InlineData(BuildStage.Validating)]
    [InlineData(BuildStage.Compiling)]
    [InlineData(BuildStage.PublishingLocal)]
    public void OnExit_NonZeroKeepsCurrentStage(BuildStage current)
    {
        Assert.Equal(current, StageParser.OnExit(current, 1));
        Assert.Equal(current, StageParser.OnExit(current, 2));
    }

    [Fact]
    public void OnExit_ZeroMovesToDone()
    {
        Assert.Equal(BuildStage.Done, StageParser.OnExit(BuildStage.Generating, 0));
        Assert.Equal(BuildStage.Done, StageParser.OnExit(BuildStage.PublishingLocal, 0));
    }
}
