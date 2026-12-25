param(
    [string]$OutputPath = (Join-Path (Split-Path -Parent $PSScriptRoot) "src\BhopLauncher\Assets\AppIcon.ico")
)

# Draws the application icon (hazard_industrial style: dark metal, yellow/black hazard
# stripes, white surf-ramp silhouette and a jump arc) and writes a multi-size .ico
# with PNG-compressed frames (16 / 32 / 48 / 256 px). Each size is drawn from the same
# vector description at its own scale, not downscaled, so the small frames stay crisp.

$ErrorActionPreference = "Stop"
Set-StrictMode -Version Latest
Add-Type -AssemblyName System.Drawing

$sizes = @(16, 32, 48, 256)
$metalDark = [Drawing.Color]::FromArgb(255, 34, 38, 44)
$metalLight = [Drawing.Color]::FromArgb(255, 62, 68, 78)
$hazard = [Drawing.Color]::FromArgb(255, 245, 197, 24)
$black = [Drawing.Color]::FromArgb(255, 18, 18, 18)
$white = [Drawing.Color]::FromArgb(255, 240, 243, 246)

function New-Frame {
    param([int]$Size)
    $u = $Size / 256.0
    $bmp = [Drawing.Bitmap]::new($Size, $Size, [Drawing.Imaging.PixelFormat]::Format32bppArgb)
    $g = [Drawing.Graphics]::FromImage($bmp)
    try {
        $g.SmoothingMode = [Drawing.Drawing2D.SmoothingMode]::AntiAlias
        $g.PixelOffsetMode = [Drawing.Drawing2D.PixelOffsetMode]::HighQuality
        $g.Clear([Drawing.Color]::Transparent)

        # Units-to-pixels helper (NOT named R: `r` is the built-in Invoke-History alias).
        function ConvertTo-Rect([float]$x, [float]$y, [float]$w, [float]$h) {
            [Drawing.RectangleF]::new($x * $u, $y * $u, $w * $u, $h * $u)
        }

        # Tile: dark metal with a subtle top-to-bottom gradient.
        $shape = [Drawing.Drawing2D.GraphicsPath]::new()
        $d = 44 * $u
        $shape.AddArc((ConvertTo-Rect (0) (0) ($d) ($d)), 180, 90)
        $shape.AddArc((ConvertTo-Rect (212) (0) ($d) ($d)), 270, 90)
        $shape.AddArc((ConvertTo-Rect (212) (212) ($d) ($d)), 0, 90)
        $shape.AddArc((ConvertTo-Rect (0) (212) ($d) ($d)), 90, 90)
        $shape.CloseFigure()
        $brush = [Drawing.Drawing2D.LinearGradientBrush]::new((ConvertTo-Rect (0) (0) (256) (256)), $metalLight, $metalDark, 90.0)
        $g.FillPath($brush, $shape)

        # Hazard band along the bottom: yellow base, black diagonal stripes clipped to it.
        $bandTop = 196
        $g.SetClip((ConvertTo-Rect (0) ($bandTop) (256) (60)))
        $g.FillRectangle([Drawing.SolidBrush]::new($hazard), (ConvertTo-Rect (0) ($bandTop) (256) (60)))
        $stripe = [Drawing.SolidBrush]::new($black)
        for ($x = -120; $x -lt 300; $x += 64) {
            $pts = @(
                [Drawing.PointF]::new($x * $u, 256 * $u),
                [Drawing.PointF]::new(($x + 32) * $u, 256 * $u),
                [Drawing.PointF]::new(($x + 92) * $u, $bandTop * $u),
                [Drawing.PointF]::new(($x + 60) * $u, $bandTop * $u)
            )
            $g.FillPolygon($stripe, $pts)
        }
        $g.ResetClip()

        # Surf ramp: a white wedge rising left-to-right.
        $ramp = @(
            [Drawing.PointF]::new(34 * $u, 184 * $u),
            [Drawing.PointF]::new(148 * $u, 96 * $u),
            [Drawing.PointF]::new(148 * $u, 184 * $u)
        )
        $g.FillPolygon([Drawing.SolidBrush]::new($white), $ramp)

        # Landing platform.
        $g.FillRectangle([Drawing.SolidBrush]::new($white), (ConvertTo-Rect (182) (74) (52) (18)))

        # Jump arc from the ridge top to the platform (dashed; solid on tiny frames).
        $pen = [Drawing.Pen]::new($hazard, [Math]::Max(1.0, 9 * $u))
        $pen.StartCap = $pen.EndCap = [Drawing.Drawing2D.LineCap]::Round
        if ($Size -ge 32) { $pen.DashPattern = @(1.0, 1.0) }
        $g.DrawBezier($pen,
            [Drawing.PointF]::new(150 * $u, 100 * $u),
            [Drawing.PointF]::new(160 * $u, 40 * $u),
            [Drawing.PointF]::new(196 * $u, 34 * $u),
            [Drawing.PointF]::new(206 * $u, 70 * $u))

        $shape.Dispose(); $brush.Dispose(); $stripe.Dispose(); $pen.Dispose()
        $stream = [IO.MemoryStream]::new()
        $bmp.Save($stream, [Drawing.Imaging.ImageFormat]::Png)
        return ,$stream.ToArray()
    } finally {
        $g.Dispose(); $bmp.Dispose()
    }
}

$frames = [Collections.Generic.List[byte[]]]::new()
foreach ($size in $sizes) {
    # Cast collapses a possible double wrap into the raw PNG bytes.
    $frames.Add([byte[]](New-Frame -Size $size))
}

# ICO container: 6-byte header, one 16-byte directory entry per frame, then PNG data.
$out = [IO.MemoryStream]::new()
$writer = [IO.BinaryWriter]::new($out)
$writer.Write([uint16]0); $writer.Write([uint16]1); $writer.Write([uint16]$sizes.Count)
$offset = 6 + 16 * $sizes.Count
for ($i = 0; $i -lt $sizes.Count; $i++) {
    $dim = if ($sizes[$i] -eq 256) { 0 } else { $sizes[$i] }
    $writer.Write([byte]$dim); $writer.Write([byte]$dim)
    $writer.Write([byte]0); $writer.Write([byte]0)
    $writer.Write([uint16]1); $writer.Write([uint16]32)
    $writer.Write([uint32]$frames[$i].Length); $writer.Write([uint32]$offset)
    $offset += $frames[$i].Length
}
foreach ($frame in $frames) { $writer.Write($frame) }
$writer.Flush()

$dir = Split-Path -Parent $OutputPath
New-Item -ItemType Directory -Path $dir -Force | Out-Null
[IO.File]::WriteAllBytes($OutputPath, $out.ToArray())
Write-Host "Wrote $OutputPath ($((Get-Item $OutputPath).Length) bytes, frames: $($sizes -join '/'))"
