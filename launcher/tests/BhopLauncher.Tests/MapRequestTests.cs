using BhopLauncher.Launcher;

namespace BhopLauncher.Tests;

public sealed class MapRequestTests
{
    private const string Vmap = @"C:\cs2\content\csgo_addons\bhop_ai\maps\bhop_gen.vmap";
    private const string Root = @"D:\CS2";

    private static MapRequest Sample() =>
        new("bhop_gen", 12, 0, "medium", "hazard_industrial", "day");

    [Fact]
    public void GenArguments_ReturnsExactList()
    {
        var request = Sample() with { Count = 24, Seed = 7, Preset = "hard", Theme = "greybox_dev", Time = "night" };

        var args = request.GenArguments(Vmap);

        Assert.Equal(
            [
                "gen", "--name", "bhop_gen", "--out", Vmap,
                "--count", "24", "--seed", "7", "--preset", "hard", "--theme", "greybox_dev", "--time", "night",
            ],
            args);
    }

    [Fact]
    public void CompileArguments_ReturnsExactList()
    {
        var request = Sample();

        Assert.Equal(["compile", "--name", "bhop_gen"], request.CompileArguments());
        Assert.Equal(
            ["compile", "--name", "bhop_gen", "--cs2-root", Root],
            request.CompileArguments(Root));
    }

    [Fact]
    public void AllArguments_ReturnsExactList()
    {
        var request = Sample() with { Seed = 3 };

        Assert.Equal(
            [
                "all", "--name", "bhop_gen", "--out", Vmap,
                "--count", "12", "--seed", "3", "--preset", "medium", "--theme", "hazard_industrial", "--time", "day",
                "--cs2-root", Root,
            ],
            request.AllArguments(Vmap, Root));
        Assert.Equal(
            [
                "all", "--name", "bhop_gen", "--out", Vmap,
                "--count", "12", "--seed", "3", "--preset", "medium", "--theme", "hazard_industrial", "--time", "day",
            ],
            request.AllArguments(Vmap));
    }

    [Theory]
    [InlineData("")]
    [InlineData("Bhop")]
    [InlineData("1bhop")]
    [InlineData("bhop-gen")]
    [InlineData("bhop gen")]
    public void Validate_RejectsBadName(string name)
    {
        var request = Sample() with { Name = name };

        Assert.ThrowsAny<ArgumentException>(() => request.Validate());
    }

    [Fact]
    public void Validate_RejectsTooLongName()
    {
        var request = Sample() with { Name = new string('a', 33) };

        Assert.ThrowsAny<ArgumentException>(() => request.Validate());
    }

    [Theory]
    [InlineData(3)]
    [InlineData(201)]
    public void Validate_RejectsCountOutOfRange(int count)
    {
        var request = Sample() with { Count = count };

        Assert.ThrowsAny<ArgumentException>(() => request.Validate());
    }

    [Theory]
    [InlineData("insane", "hazard_industrial", "day")]
    [InlineData("medium", "space", "day")]
    [InlineData("medium", "hazard_industrial", "dusk")]
    public void Validate_RejectsUnknownOptions(string preset, string theme, string time)
    {
        var request = Sample() with { Preset = preset, Theme = theme, Time = time };

        Assert.ThrowsAny<ArgumentException>(() => request.Validate());
    }

    [Fact]
    public void Validate_AcceptsBoundariesAndRandomTheme()
    {
        var min = Sample() with { Name = new string('a', 32), Count = 4, Theme = "random" };
        var max = Sample() with { Count = 200 };

        min.Validate();
        max.Validate();
    }
}
