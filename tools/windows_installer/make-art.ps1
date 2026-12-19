# Build a 4x working raster from the desktop brand, then downsample once.
$ErrorActionPreference = 'Stop'
Add-Type -AssemblyName System.Drawing
$root = [IO.Path]::GetFullPath((Join-Path $PSScriptRoot '..\..'))
$out = Join-Path $PSScriptRoot 'art'
$icon = [Drawing.Bitmap]::new((Join-Path $root 'apps\desktop\build\icon.png'))
$logo = [Drawing.Bitmap]::new((Join-Path $root 'apps\desktop\src\renderer\assets\logo-dark.png'))
function Color([string]$value) { [Drawing.ColorTranslator]::FromHtml("#$value") }
function Write-Art([bool]$header, [int]$width, [int]$height, [string]$name) {
  $scale=4
  $big=[Drawing.Bitmap]::new(($width*$scale),($height*$scale),[Drawing.Imaging.PixelFormat]::Format24bppRgb)
  $small=[Drawing.Bitmap]::new($width,$height,[Drawing.Imaging.PixelFormat]::Format24bppRgb)
  $g=[Drawing.Graphics]::FromImage($big)
  $final=[Drawing.Graphics]::FromImage($small)
  $path=[Drawing.Drawing2D.GraphicsPath]::new()
  $rect=[Drawing.Rectangle]::new(0,0,$width,$height)
  $toneA=if($header){Color 'FFFFFF'}else{Color '0B192C'}
  $toneB=if($header){Color 'DEF4F5'}else{Color '0E3144'}
  $bg=[Drawing.Drawing2D.LinearGradientBrush]::new($rect,$toneA,$toneB,48)
  $ribbon=[Drawing.SolidBrush]::new([Drawing.Color]::FromArgb(66,(Color '00B4D8')))
  $lower=[Drawing.SolidBrush]::new([Drawing.Color]::FromArgb(38,(Color '06D6A0')))
  try {
    $g.ScaleTransform($scale,$scale)
    $g.SmoothingMode=[Drawing.Drawing2D.SmoothingMode]::AntiAlias
    $g.InterpolationMode=[Drawing.Drawing2D.InterpolationMode]::HighQualityBicubic
    $g.PixelOffsetMode=[Drawing.Drawing2D.PixelOffsetMode]::HighQuality
    $g.FillRectangle($bg,$rect)
    if($header){
      $path.AddBezier(0,57,44,28,84,62,150,27)
      $path.AddLine(150,27,150,58)
      $path.AddLine(150,58,0,58)
      $g.FillPath($ribbon,$path)
      $g.DrawImage($icon,95,1,54,54)
    } else {
      # Two filled, broad bands rather than thin rings and multiple wires.
      $path.AddBezier(-12,247,43,203,103,276,175,219)
      $path.AddLine(175,219,175,298)
      $path.AddLine(175,298,-12,298)
      $g.FillPath($lower,$path)
      $path.Reset()
      $path.AddBezier(-12,275,48,233,115,288,175,248)
      $path.AddLine(175,248,175,298)
      $path.AddLine(175,298,-12,298)
      $g.FillPath($ribbon,$path)
      $g.DrawImage($logo,19,85,126,126)
    }
    $final.InterpolationMode=[Drawing.Drawing2D.InterpolationMode]::HighQualityBicubic
    $final.PixelOffsetMode=[Drawing.Drawing2D.PixelOffsetMode]::HighQuality
    $wrap=[Drawing.Imaging.ImageAttributes]::new()
    try {
      $wrap.SetWrapMode([Drawing.Drawing2D.WrapMode]::TileFlipXY)
      $final.DrawImage($big,$rect,0,0,$big.Width,$big.Height,[Drawing.GraphicsUnit]::Pixel,$wrap)
      $small.Save((Join-Path $out $name),[Drawing.Imaging.ImageFormat]::Bmp)
    } finally {$wrap.Dispose()}
  } finally {$lower.Dispose();$ribbon.Dispose();$bg.Dispose();$path.Dispose();$g.Dispose();$final.Dispose();$big.Dispose();$small.Dispose()}
}
try { Write-Art $false 165 290 'wizard.bmp'; Write-Art $true 150 57 'header.bmp' }
finally {$icon.Dispose();$logo.Dispose()}
