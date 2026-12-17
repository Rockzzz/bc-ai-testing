# Raw-view walk of one browser render widget. Read-only: no clicks, no keys.
# Writes one JSON object to -OutFile. The hwnd is the verified Business Central window.
param([Int64]$HwndValue, [string]$OutFile, [string]$PreferText = "")
[Console]::OutputEncoding = New-Object System.Text.UTF8Encoding $false
$ErrorActionPreference = "Stop"
Add-Type -AssemblyName UIAutomationClient
Add-Type -AssemblyName UIAutomationTypes
Add-Type @"
using System;
using System.Text;
using System.Collections.Generic;
using System.Runtime.InteropServices;
public class RenderWidgetFind {
  public delegate bool EnumProc(IntPtr hWnd, IntPtr lParam);
  [DllImport("user32.dll")] public static extern bool EnumWindows(EnumProc lpEnumFunc, IntPtr lParam);
  [DllImport("user32.dll")] public static extern bool EnumChildWindows(IntPtr hWnd, EnumProc lpEnumFunc, IntPtr lParam);
  [DllImport("user32.dll")] public static extern int GetClassName(IntPtr hWnd, StringBuilder lpClassName, int nMaxCount);
  [DllImport("user32.dll")] public static extern bool IsWindowVisible(IntPtr hWnd);
  [DllImport("user32.dll")] public static extern uint GetWindowThreadProcessId(IntPtr hWnd, out uint pid);
  [DllImport("user32.dll")] public static extern int GetWindowText(IntPtr hWnd, StringBuilder lpString, int nMaxCount);
  public static IntPtr Found = IntPtr.Zero;
  public static IntPtr Any = IntPtr.Zero;
  public static uint ProcessId;
  public static List<IntPtr> Tops = new List<IntPtr>();
  public static List<IntPtr> Renders = new List<IntPtr>();
  public static bool Visit(IntPtr hWnd, IntPtr lParam) {
    var sb = new StringBuilder(256);
    GetClassName(hWnd, sb, sb.Capacity);
    if (sb.ToString() != "Chrome_RenderWidgetHostHWND") return true;
    if (Any == IntPtr.Zero) Any = hWnd;
    if (Found == IntPtr.Zero && IsWindowVisible(hWnd)) Found = hWnd;
    return true;
  }
  public static bool Top(IntPtr hWnd, IntPtr lParam) {
    uint pid;
    GetWindowThreadProcessId(hWnd, out pid);
    if (pid == ProcessId) Tops.Add(hWnd);
    return true;
  }
  public static bool Render(IntPtr hWnd, IntPtr lParam) {
    var sb = new StringBuilder(256);
    GetClassName(hWnd, sb, sb.Capacity);
    if (sb.ToString() == "Chrome_RenderWidgetHostHWND") Renders.Add(hWnd);
    return true;
  }
  public static string Title(IntPtr hWnd) {
    var sb = new StringBuilder(512);
    GetWindowText(hWnd, sb, sb.Capacity);
    return sb.ToString();
  }
}
"@

function Stem([string]$text) {
  $cut = $text
  foreach ($sep in @(" ∙ ", " · ", " • ", " - Brave")) {
    $index = $cut.IndexOf($sep)
    if ($index -gt 0) { $cut = $cut.Substring(0, $index) }
  }
  return $cut.Trim()
}

function Widget-HasText([IntPtr]$widget, [string]$needle) {
  if (-not $needle) { return $true }
  $pattern = "(^|[^\w])" + [regex]::Escape($needle) + "([^\w]|$)"
  $walker = [System.Windows.Automation.TreeWalker]::RawViewWalker
  $root = [System.Windows.Automation.AutomationElement]::FromHandle($widget)
  $stack = New-Object System.Collections.Generic.Stack[object]
  $stack.Push($root)
  $seen = 0
  while ($stack.Count -gt 0 -and $seen -lt 500) {
    $el = $stack.Pop()
    $seen++
    $name = ""
    try { $name = [string]$el.Current.Name } catch { $name = "" }
    if ($name -and ($name -match $pattern)) { return $true }
    $batch = New-Object System.Collections.Generic.List[object]
    $child = $null
    try { $child = $walker.GetFirstChild($el) } catch { $child = $null }
    $guard = 0
    while ($null -ne $child -and $guard -lt 40) {
      $batch.Add($child) | Out-Null
      try { $child = $walker.GetNextSibling($child) } catch { break }
      $guard++
    }
    for ($i = $batch.Count - 1; $i -ge 0; $i--) { $stack.Push($batch[$i]) }
  }
  return $false
}

function Emit([bool]$widgetFound, [bool]$truncated, [int]$rawNodes, $nodes) {
  $payload = [ordered]@{
    widget_found = $widgetFound
    truncated = $truncated
    raw_nodes = $rawNodes
    nodes = @($nodes)
  }
  $json = $payload | ConvertTo-Json -Compress -Depth 4
  [System.IO.File]::WriteAllText($OutFile, $json, (New-Object System.Text.UTF8Encoding $false))
}

$hwnd = [IntPtr]$HwndValue
[RenderWidgetFind]::Found = [IntPtr]::Zero
[RenderWidgetFind]::Any = [IntPtr]::Zero
$cb = [RenderWidgetFind+EnumProc]{ param($h, $l) [RenderWidgetFind]::Visit($h, $l) }
[RenderWidgetFind]::EnumChildWindows($hwnd, $cb, [IntPtr]::Zero) | Out-Null
$candidates = New-Object System.Collections.Generic.List[IntPtr]
if ([RenderWidgetFind]::Found -ne [IntPtr]::Zero) {
  $candidates.Add([RenderWidgetFind]::Found) | Out-Null
} elseif ([RenderWidgetFind]::Any -ne [IntPtr]::Zero) {
  $candidates.Add([RenderWidgetFind]::Any) | Out-Null
}
# Chromium sometimes parents the page widget outside the top-level window, and a
# new tab can leave the previous record in another widget with the same title.
$proc = [uint32]0
[RenderWidgetFind]::GetWindowThreadProcessId($hwnd, [ref]$proc) | Out-Null
[RenderWidgetFind]::ProcessId = $proc
[RenderWidgetFind]::Tops.Clear()
[RenderWidgetFind]::Renders.Clear()
$top = [RenderWidgetFind+EnumProc]{ param($h, $l) [RenderWidgetFind]::Top($h, $l) }
$render = [RenderWidgetFind+EnumProc]{ param($h, $l) [RenderWidgetFind]::Render($h, $l) }
[RenderWidgetFind]::EnumWindows($top, [IntPtr]::Zero) | Out-Null
foreach ($w in [RenderWidgetFind]::Tops) {
  [RenderWidgetFind]::EnumChildWindows($w, $render, [IntPtr]::Zero) | Out-Null
}
$title = [RenderWidgetFind]::Title($hwnd)
$walkerPick = [System.Windows.Automation.TreeWalker]::RawViewWalker
foreach ($cand in [RenderWidgetFind]::Renders) {
  if ($candidates.Contains($cand)) { continue }
  $docName = ""
  try {
    $doc = $walkerPick.GetFirstChild(
      [System.Windows.Automation.AutomationElement]::FromHandle($cand)
    )
    if ($null -ne $doc) { $docName = [string]$doc.Current.Name }
  } catch { $docName = "" }
  # The window title and the document name use different bullet characters.
  if ((Stem $docName) -eq (Stem $title) -and (Stem $docName).Length -gt 4) {
    $candidates.Add($cand) | Out-Null
  }
}
$widgetHwnd = [IntPtr]::Zero
if ($PreferText) {
  foreach ($cand in $candidates) {
    if (Widget-HasText $cand $PreferText) { $widgetHwnd = $cand; break }
  }
}
if ($widgetHwnd -eq [IntPtr]::Zero -and $candidates.Count -gt 0) {
  $widgetHwnd = $candidates[0]
}

if ($widgetHwnd -eq [IntPtr]::Zero) {
  Emit $false $false 0 @()
  exit 0
}

$root = [System.Windows.Automation.AutomationElement]::FromHandle($widgetHwnd)
$walker = [System.Windows.Automation.TreeWalker]::RawViewWalker
$useful = @{
  "ControlType.Text" = "text"
  "ControlType.Button" = "button"
  "ControlType.Group" = "group"
  "ControlType.DataItem" = "dataitem"
}
$nodes = New-Object System.Collections.Generic.List[object]
$raw = 0
$truncated = $false
$stack = New-Object System.Collections.Generic.Stack[object]
$stack.Push(@{ El = $root; Depth = 0 })
while ($stack.Count -gt 0) {
  if ($raw -ge 3000) { $truncated = $true; break }
  $item = $stack.Pop()
  $el = $item.El
  $depth = [int]$item.Depth
  if ($null -eq $el) { continue }
  if ($depth -gt 40) { $truncated = $true; continue }
  $raw++
  try {
    $cur = $el.Current
    $isPassword = [bool]$cur.IsPassword
    $typeName = [string]$cur.ControlType.ProgrammaticName
    $name = [string]$cur.Name
  } catch {
    continue
  }
  if ($isPassword) { continue }
  $role = $useful[$typeName]
  if ($role -and $name) {
    if ($name.Length -gt 200) { $name = $name.Substring(0, 200) }
    $nodes.Add([ordered]@{ role = $role; name = $name }) | Out-Null
  }
  $child = $null
  try { $child = $walker.GetFirstChild($el) } catch { $child = $null }
  $batch = New-Object System.Collections.Generic.List[object]
  $guard = 0
  while ($null -ne $child -and $guard -lt 400) {
    $batch.Add($child) | Out-Null
    try { $child = $walker.GetNextSibling($child) } catch { $truncated = $true; break }
    $guard++
  }
  if ($guard -ge 400) { $truncated = $true }
  for ($i = $batch.Count - 1; $i -ge 0; $i--) {
    $stack.Push(@{ El = $batch[$i]; Depth = ($depth + 1) })
  }
}
Emit $true $truncated $raw @($nodes.ToArray())
exit 0
