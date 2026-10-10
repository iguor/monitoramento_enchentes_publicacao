# Executar no Windows; a senha SSH é solicitada pelo OpenSSH, nunca pelo aplicativo.
param([string]$Destino='igornathan@raspberrypi4')
$ErrorActionPreference='Stop'
$projectRoot=(Resolve-Path (Join-Path $PSScriptRoot '../..')).Path
if ($Destino -notmatch '^[A-Za-z0-9_.-]+@[A-Za-z0-9_.-]+$') {throw 'Use usuario@hostname ou usuario@IPv4.'}
$python=Join-Path $projectRoot 'ia/.venv/Scripts/python.exe'
if (-not (Test-Path -LiteralPath $python)) {$python=Join-Path $projectRoot '.venv/Scripts/python.exe'}
function Invoke-Checked([string]$program,[string[]]$arguments) {
    & $program @arguments
    if ($LASTEXITCODE -ne 0) {throw "Etapa não concluída: $program"}
}
Invoke-Checked $python @((Join-Path $projectRoot 'deploy/package_raspberry.py'))
Invoke-Checked 'ssh' @($Destino,'mkdir -p ~/monitoramento_enchentes/runtime/firebase && chmod 700 ~/monitoramento_enchentes/runtime/firebase')
Invoke-Checked 'scp' @((Join-Path $projectRoot 'runtime/raspberry-application.tar.gz'),"${Destino}:~/monitoramento_enchentes/runtime/")
Invoke-Checked 'ssh' @($Destino,'cd ~/monitoramento_enchentes && tar -xzf runtime/raspberry-application.tar.gz')
# Transferência privada em etapa separada; esses arquivos não fazem parte do pacote Git.
$account=Join-Path $projectRoot 'runtime/firebase/service-account.json'
$config=Join-Path $projectRoot 'runtime/firebase-config.json'
if ((Test-Path -LiteralPath $account) -and (Test-Path -LiteralPath $config)) {
    Invoke-Checked 'scp' @($account,"${Destino}:~/monitoramento_enchentes/runtime/firebase/service-account.json")
    Invoke-Checked 'scp' @($config,"${Destino}:~/monitoramento_enchentes/runtime/firebase-config.json")
    Invoke-Checked 'ssh' @($Destino,'chmod 600 ~/monitoramento_enchentes/runtime/firebase/service-account.json ~/monitoramento_enchentes/runtime/firebase-config.json')
    # O config do Windows aponta para um caminho de Windows; na Raspberry o caminho da chave precisa ser o dela.
    $fix="python3 -c \"import json,os;p=os.path.expanduser('~/monitoramento_enchentes/runtime/firebase-config.json');d=json.load(open(p));d['service_account']=os.path.expanduser('~/monitoramento_enchentes/runtime/firebase/service-account.json');json.dump(d,open(p,'w'),indent=2)\""
    Invoke-Checked 'ssh' @($Destino,$fix)
    Invoke-Checked 'ssh' @($Destino,'sudo systemctl restart enchentes-painel enchentes-firebase')
}
Write-Host 'Arquivos enviados. Agora, na Raspberry:'
Write-Host 'cd ~/monitoramento_enchentes'
Write-Host 'python3 deploy/raspberry_setup.py --install --start --interval 120'
