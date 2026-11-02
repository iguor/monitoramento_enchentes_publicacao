# Executar no Windows; a senha SSH é solicitada pelo OpenSSH, nunca pelo aplicativo.
# -ComModelo: envia também ia/unet_iarah_resnet_final.tflite (fora do pacote padrão) e confere o SHA-256 na Pi.
param([string]$Destino='igornathan@raspberrypi4',[switch]$ComModelo)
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
if ($ComModelo) {
    $modelo=Join-Path $projectRoot 'ia/unet_iarah_resnet_final.tflite'
    $contrato=Get-Content -Raw -Encoding UTF8 (Join-Path $projectRoot 'ia/unet_iarah_resnet_final.json') | ConvertFrom-Json
    if (-not (Test-Path -LiteralPath $modelo)) {throw 'Modelo final ausente em ia/; copie-o de C:\Users\fabia\Downloads\final-keras (ver CLAUDE.md).'}
    if ((Get-FileHash -Algorithm SHA256 -LiteralPath $modelo).Hash.ToLower() -ne $contrato.sha256) {throw 'SHA-256 do modelo local não confere com o contrato.'}
    if ($contrato.sha256 -notmatch '^[0-9a-f]{64}$') {throw 'SHA-256 inválido no contrato.'}
    # Envia com nome temporário e só renomeia depois de conferir o SHA na Pi.
    Invoke-Checked 'scp' @($modelo,"${Destino}:~/monitoramento_enchentes/ia/unet_iarah_resnet_final.tflite.part")
    Invoke-Checked 'ssh' @($Destino,"cd ~/monitoramento_enchentes/ia && echo '$($contrato.sha256)  unet_iarah_resnet_final.tflite.part' | sha256sum -c && mv unet_iarah_resnet_final.tflite.part unet_iarah_resnet_final.tflite")
    Write-Host 'Modelo final enviado e SHA-256 conferido na Raspberry.'
}
# Transferência privada em etapa separada; esses arquivos não fazem parte do pacote Git.
$account=Join-Path $projectRoot 'runtime/firebase/service-account.json'
$config=Join-Path $projectRoot 'runtime/firebase-config.json'
if ((Test-Path -LiteralPath $account) -and (Test-Path -LiteralPath $config)) {
    Invoke-Checked 'scp' @($account,"${Destino}:~/monitoramento_enchentes/runtime/firebase/service-account.json")
    Invoke-Checked 'scp' @($config,"${Destino}:~/monitoramento_enchentes/runtime/firebase-config.json")
    Invoke-Checked 'ssh' @($Destino,'chmod 600 ~/monitoramento_enchentes/runtime/firebase/service-account.json ~/monitoramento_enchentes/runtime/firebase-config.json')
    # O config do Windows aponta para um caminho de Windows; na Raspberry o caminho da chave precisa ser o dela.
    Invoke-Checked 'ssh' @($Destino,'python3 ~/monitoramento_enchentes/deploy/raspberry_fix_config.py')
    Invoke-Checked 'ssh' @('-t',$Destino,'sudo systemctl restart enchentes-painel enchentes-firebase')
}
Write-Host 'Arquivos enviados. Agora, na Raspberry:'
Write-Host 'cd ~/monitoramento_enchentes'
Write-Host 'python3 deploy/raspberry_setup.py --install --start --interval 120'
