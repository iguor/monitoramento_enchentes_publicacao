# Executar no Windows; a senha SSH é solicitada pelo OpenSSH, nunca pelo aplicativo.
# Envio comum: pacote do commit (sem os .tflite), conferência do PACOTE.sha256 e do SHA-256 dos modelos
# já instalados na Pi. Não reinicia serviços: no fim, mostra o comando do reinício controlado.
# -ComModelo: envia também os dois modelos (final e antigo), cada um como .part, e só renomeia depois
# de conferir o SHA-256 na Pi. Pela 4G, cada envio de modelo pesa no chip: use só quando o modelo mudar.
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
Invoke-Checked 'ssh' @($Destino,'cd ~/monitoramento_enchentes && sha256sum -c --quiet PACOTE.sha256 && echo "PACOTE.sha256: pacote ok"')
# Modelos: fora do pacote. Com -ComModelo, envia e confere; sem, só confere o que está instalado na Pi.
foreach ($nome in 'unet_iarah_resnet_final','unet_iarah_model') {
    $contrato=Get-Content -Raw -Encoding UTF8 (Join-Path $projectRoot "ia/$nome.json") | ConvertFrom-Json
    if ($contrato.sha256 -notmatch '^[0-9a-f]{64}$') {throw "SHA-256 inválido no contrato ia/$nome.json."}
    if ($ComModelo) {
        $modelo=Join-Path $projectRoot "ia/$nome.tflite"
        if (-not (Test-Path -LiteralPath $modelo)) {throw "Modelo ia/$nome.tflite ausente no Windows (ver CLAUDE.md)."}
        if ((Get-FileHash -Algorithm SHA256 -LiteralPath $modelo).Hash.ToLower() -ne $contrato.sha256) {throw "SHA-256 de ia/$nome.tflite não confere com o contrato."}
        Invoke-Checked 'scp' @($modelo,"${Destino}:~/monitoramento_enchentes/ia/$nome.tflite.part")
        Invoke-Checked 'ssh' @($Destino,"cd ~/monitoramento_enchentes/ia && echo '$($contrato.sha256)  $nome.tflite.part' | sha256sum -c --quiet && mv $nome.tflite.part $nome.tflite")
        Write-Host "Modelo $nome.tflite enviado e SHA-256 conferido na Raspberry."
    } else {
        & 'ssh' @($Destino,"cd ~/monitoramento_enchentes/ia && echo '$($contrato.sha256)  $nome.tflite' | sha256sum -c --quiet")
        if ($LASTEXITCODE -ne 0) {throw "Modelo ia/$nome.tflite ausente ou diferente do contrato na Raspberry; envie com -ComModelo."}
        Write-Host "Modelo $nome.tflite na Raspberry confere com o contrato (não reenviado)."
    }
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
}
Write-Host ''
Write-Host 'Arquivos enviados e conferidos. Os serviços ainda rodam o código anterior.'
Write-Host 'Reinício controlado dos quatro serviços (pede a senha do sudo):'
Write-Host "  ssh -t $Destino `"sudo systemctl restart enchentes-api enchentes-coletor enchentes-firebase enchentes-painel && systemctl is-active enchentes-api enchentes-coletor enchentes-firebase enchentes-painel`""
Write-Host 'raspberry_setup.py --install é só para a instalação inicial (docs/RASPBERRY_COMPLETA.md), não para um envio comum.'
