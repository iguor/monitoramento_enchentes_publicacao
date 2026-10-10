# Janela interativa controla somente os processos iniciados nesta execução.
$ErrorActionPreference = 'Stop'
$projectRoot = (Resolve-Path (Join-Path $PSScriptRoot '../..')).Path
$configPath = Join-Path $PSScriptRoot 'config.local.json'
if (-not (Test-Path -LiteralPath $configPath)) {
    Copy-Item -LiteralPath (Join-Path $PSScriptRoot 'config.example.json') -Destination $configPath
}
$tunnelProcess = $null
$panelProcess = $null
$oldApi = $env:MONITORAMENTO_API_URL
$oldDevice = $env:MONITORAMENTO_DEVICE_ID
function Test-Port([int]$port) {
    $client = New-Object System.Net.Sockets.TcpClient
    try { $client.Connect('127.0.0.1', $port); return $true }
    catch { return $false }
    finally { $client.Dispose() }
}
function Stop-OwnedProcess($process) {
    if ($null -ne $process) {
        # O objeto mantém a identidade/handle do processo criado, sem buscar por nome.
        try { if (-not $process.HasExited) { $process.Kill(); $process.WaitForExit(5000) | Out-Null } }
        catch { Write-Warning "Não foi possível encerrar o processo iniciado: $_" }
        finally { $process.Dispose() }
    }
}
try {
    $settings = Get-Content -LiteralPath $configPath -Raw | ConvertFrom-Json
    if ($settings.ssh_target -notmatch '^[A-Za-z0-9_.-]+@[A-Za-z0-9_.-]+$') { throw 'Destino SSH inválido: use usuario@hostname ou usuario@IPv4.' }
    foreach ($field in @('local_api_port','remote_api_port','panel_port')) {
        $value = 0
        if (-not [int]::TryParse([string]$settings.$field, [ref]$value) -or $value -lt 1024 -or $value -gt 65535) { throw "Porta inválida: $field" }
    }
    if ($settings.local_api_port -eq $settings.panel_port) { throw 'As portas locais precisam ser diferentes.' }
    $python = Join-Path $projectRoot 'ia/.venv/Scripts/python.exe'
    if (-not (Test-Path -LiteralPath $python)) { $python = Join-Path $projectRoot '.venv/Scripts/python.exe' }
    if (-not (Test-Path -LiteralPath $python)) { throw 'Ambiente .venv não encontrado. Siga a instalação no README.' }
    $ssh = (Get-Command ssh.exe -ErrorAction Stop).Source
    foreach ($port in @($settings.local_api_port, $settings.panel_port)) {
        if (Test-Port $port) { throw "Porta $port já está em uso. Feche o painel/túnel manual ou escolha outra porta no config.local.json. Nenhum processo existente será encerrado." }
    }
    $runtime = Join-Path $projectRoot 'runtime/windows'
    New-Item -ItemType Directory -Path $runtime -Force | Out-Null
    Write-Host 'Na janela SSH, confirme o servidor se necessário e informe a senha. Não feche essa janela.'
    # Janela visível necessária para autenticação interativa SSH; não guarda senhas.
    $forward = '{0}:127.0.0.1:{1}' -f $settings.local_api_port, $settings.remote_api_port
    $tunnelProcess = Start-Process -FilePath $ssh -ArgumentList @('-N','-o','ExitOnForwardFailure=yes','-o','ServerAliveInterval=15','-o','ServerAliveCountMax=3','-L',$forward,$settings.ssh_target) -PassThru
    $tunnelProcess.Handle | Out-Null
    $endpoint = 'http://127.0.0.1:{0}' -f $settings.local_api_port
    $deadline = (Get-Date).AddSeconds(90)
    $ready = $false
    while ((Get-Date) -lt $deadline -and -not $tunnelProcess.HasExited) {
        try {
            $health = Invoke-RestMethod -Uri "$endpoint/health" -TimeoutSec 2
            if ($health.status -eq 'ok') { $ready = $true; break }
        } catch { }
        Start-Sleep -Milliseconds 500
    }
    if (-not $ready) { throw 'API não respondeu. Confira a autenticação SSH e o serviço enchentes-api na Raspberry.' }
    $env:MONITORAMENTO_API_URL = $endpoint
    $env:MONITORAMENTO_DEVICE_ID = $settings.device_id
    $panelProcess = Start-Process -FilePath $python -WorkingDirectory $projectRoot -WindowStyle Hidden -ArgumentList @('-m','streamlit','run','app.py',"--server.port=$($settings.panel_port)",'--server.address=127.0.0.1','--server.headless=true') -RedirectStandardOutput (Join-Path $runtime 'painel.out.log') -RedirectStandardError (Join-Path $runtime 'painel.err.log') -PassThru
    $panelProcess.Handle | Out-Null
    $deadline = (Get-Date).AddSeconds(45)
    while (-not (Test-Port $settings.panel_port) -and (Get-Date) -lt $deadline -and -not $panelProcess.HasExited) { Start-Sleep -Milliseconds 500 }
    if ($panelProcess.HasExited -or -not (Test-Port $settings.panel_port)) { throw "Painel não iniciou. Consulte $runtime/painel.err.log" }
    Start-Process "http://127.0.0.1:$($settings.panel_port)"
    Write-Host 'Painel conectado. Mantenha esta janela e a janela SSH abertas.'
    Read-Host 'Pressione ENTER aqui para fechar o painel e o túnel. A Raspberry continuará coletando' | Out-Null
} catch {
    Write-Host "Não foi possível concluir: $_" -ForegroundColor Red
} finally {
    Stop-OwnedProcess $panelProcess
    Stop-OwnedProcess $tunnelProcess
    $env:MONITORAMENTO_API_URL = $oldApi
    $env:MONITORAMENTO_DEVICE_ID = $oldDevice
}
