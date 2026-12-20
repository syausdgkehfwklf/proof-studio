#Requires -Version 7.0
# Offline only. A catalog discrepancy still permits checking this run's messages.
$ErrorActionPreference = 'Stop'
$PSNativeCommandUseErrorActionPreference = $false
Push-Location -LiteralPath (Split-Path -Parent $PSScriptRoot)
try {
    & .\.venv\Scripts\python.exe -m pytest -q tests/test_visual_22a06.py --tb=short
    if ($LASTEXITCODE -ne 0) { throw '隔离交接失败，停止读取旧记录。' }

    node frontend/visual-acceptance-test.mjs
    $browserStatus = $LASTEXITCODE
    if ($browserStatus -notin @(0, 2)) { throw '浏览器验证未完成，停止读取旧记录。' }

    $messages = Get-Content -LiteralPath .runtime/visual-22a06/messages.json -Raw |
        ConvertFrom-Json -AsHashtable -Depth 64
    $schema = 'docs/visual-tools/tool.schema.json'
    foreach ($message in $messages) {
        $json = ConvertTo-Json -InputObject $message -Compress -Depth 64
        if (-not (Test-Json -Json $json -SchemaFile $schema)) {
            throw "消息不符合 visual/1 结构 $($message.tool) $($message.kind) $($message.event_id)"
        }
    }
    Write-Output "$($messages.Count) 条消息通过 visual/1 结构校验。"
    if ($browserStatus -eq 2) { throw '轮次与预设不一致，详见 .runtime/visual-22a06/report.json' }
    node frontend/grouping-upgrade-test.mjs
    if ($LASTEXITCODE -ne 0) { throw '分组页旧进度恢复验证失败。' }
} finally {
    Pop-Location
}
