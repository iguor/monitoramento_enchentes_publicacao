"""Instalação completa na Pi; preserva bancos, imagens e configuração anterior."""
import argparse
from datetime import datetime
import json
import os
from pathlib import Path
import platform
import shutil
import subprocess
import sys
import venv

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))
SERVICES=('enchentes-api','enchentes-coletor','enchentes-painel','enchentes-firebase')


def run(*args):
    subprocess.run([str(arg) for arg in args],check=True,cwd=ROOT)


def unit(name,user,root):
    python=root/'.venv/bin/python'
    commands={
        'api':f'"{python}" -u "{root}/backend/server.py"',
        'coletor':f'"{python}" -u "{root}/raspberry/main.py"',
        'painel':f'"{python}" -m streamlit run "{root}/app.py" --server.address 0.0.0.0 --server.port 8501 --server.headless true',
        'firebase':f'"{python}" -u "{root}/backend/firebase_sync.py"',
    }
    after='network.target' if name=='api' else 'network.target enchentes-api.service'
    # Estes campos recebem um caminho literal; aspas viram parte do caminho.
    # ExecStart e Environment usam outra sintaxe, que aceita aspas.
    extra=f'EnvironmentFile={root}/runtime/raspberry.env\n'
    if name=='painel':
        extra+='Environment=MONITORAMENTO_AUTH=prototype\nEnvironment=MONITORAMENTO_FONTE=api\nEnvironment=MONITORAMENTO_API_URL=http://127.0.0.1:8000\n'
        extra+=f'Environment="MONITORAMENTO_API_TOKEN_FILE={root}/backend/runtime/control-token.txt"\nEnvironment="MONITORAMENTO_IA_PYTHON={python}"\n'
    return f'''[Unit]
Description=IARAH - {name}
After={after}
StartLimitIntervalSec=0

[Service]
Type=simple
User={user}
WorkingDirectory={root}
{extra}ExecStart={commands[name]}
Restart=on-failure
RestartSec=10
TimeoutStopSec=30
UMask=0077
NoNewPrivileges=true

[Install]
WantedBy=multi-user.target
'''


def configure(root,source,interval):
    from ia.calibration import DEFAULT
    runtime=root/'runtime'; runtime.mkdir(parents=True,exist_ok=True)
    config=root/'raspberry/config.json'
    old=json.loads(config.read_text(encoding='utf-8-sig')) if config.exists() else {}
    if config.exists():
        folder=runtime/'install';folder.mkdir(exist_ok=True)
        shutil.copy2(config,folder/f'config-{datetime.now():%Y%m%d-%H%M%S-%f}.json')
    data=dict(device_id='pi-001',interval_seconds=120,critical_level_cm=270,hysteresis_cm=10,scenario='normal',runtime_dir='runtime')
    data.update(old)
    data.update(source_mode=source,input_dir='../runtime/input',analysis_database='../runtime/analyses.sqlite3',
                api_url='http://127.0.0.1:8000',firebase_project_id='iarah-c569a')
    # Não há calibração física neste protótipo. Mantém os parâmetros, desativa alturas.
    data['calibration']=dict(data.get('calibration',DEFAULT),enabled=False)
    if interval is not None:
        data['interval_seconds']=interval
    config.write_text(json.dumps(data,indent=2,ensure_ascii=False),encoding='utf-8')
    firebase=root/'runtime/firebase-config.json'
    account=root/'runtime/firebase/service-account.json'
    if firebase.exists() and account.exists():
        settings=json.loads(firebase.read_text(encoding='utf-8-sig'))
        settings['service_account']=str(account)
        firebase.write_text(json.dumps(settings,indent=2),encoding='utf-8')
        os.chmod(account,0o600);os.chmod(firebase,0o600)
        data['firebase_project_id']=settings['project_id']
        config.write_text(json.dumps(data,indent=2,ensure_ascii=False),encoding='utf-8')
    env=runtime/'raspberry.env'
    if not env.exists():
        env.write_text(f'MONITORAMENTO_DEVICE_ID={data["device_id"]}\nPROTOTIPO_USUARIO=prototipo@iarah.local\nPROTOTIPO_SENHA=Iarah@2026\n',encoding='utf-8')
        os.chmod(env,0o600)
    return firebase.exists() and account.exists()


def prepare_inputs():
    sys.path.insert(0,str(ROOT/'painel'))
    from services.test_results import samples,input_bytes
    folder=ROOT/'runtime/input';folder.mkdir(parents=True,exist_ok=True)
    for path in samples():
        (folder/('teste-'+path.name)).write_bytes(input_bytes(path))
    if not list(folder.glob('*.png')):
        raise RuntimeError('As imagens de teste não foram incluídas no projeto.')


def panel_addresses(port=8501):
    """Endereços do painel: por IP, que funciona em qualquer rede; o nome nem sempre é resolvido pelo Windows."""
    try:
        result=subprocess.run(['hostname','-I'],capture_output=True,text=True,timeout=5)
        ips=[ip for ip in result.stdout.split() if '.' in ip]
    except (OSError,subprocess.SubprocessError):
        ips=[]
    urls=[f'http://{ip}:{port}' for ip in ips]+[f'http://{platform.node()}:{port}']
    return ' ou '.join(urls)

def install_services(root,user,firebase,start=False):
    folder=root/'runtime/systemd';folder.mkdir(parents=True,exist_ok=True)
    selected=list(SERVICES) if firebase else list(SERVICES[:-1])
    paths=[]
    for service in selected:
        target=folder/(service+'.service')
        target.write_text(unit(service.removeprefix('enchentes-'),user,root),encoding='utf-8')
        paths.append(target)
    # Validação nativa antes de parar serviços ou substituir arquivos instalados.
    run('systemd-analyze','verify',*paths)
    for service in SERVICES:
        state=subprocess.run(['systemctl','show',service,'-p','ActiveState','--value'],
                             capture_output=True,text=True).stdout.strip()
        if state in ('active','activating','deactivating','reloading'):
            run('sudo','systemctl','stop',service)
    for target in paths:
        run('sudo','install','-m','644',target,'/etc/systemd/system/'+target.name)
    # Atualiza o override de Python usado na instalação anterior.
    drop=Path('/etc/systemd/system/enchentes-coletor.service.d/ia.conf')
    if drop.exists():
        override=folder/'ia.conf'
        command=unit('coletor',user,root).split('ExecStart=')[1].splitlines()[0]
        override.write_text('[Service]\nExecStart=\nExecStart='+command+'\n',encoding='utf-8')
        run('sudo','install','-m','644',override,drop)
    run('sudo','systemctl','daemon-reload')
    # Verifica novamente incluindo os overrides da instalação em /etc.
    run('sudo','systemd-analyze','verify',*('/etc/systemd/system/'+path.name for path in paths))
    run('sudo','systemctl','enable',*selected)
    if start:
        run('sudo','systemctl','start',*selected)
        run('systemctl','is-active',*selected)


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    mode=parser.add_mutually_exclusive_group(required=True)
    mode.add_argument('--install',action='store_true')
    mode.add_argument('--repair-services',action='store_true',help='Regrava e valida apenas os serviços; aproveita o ambiente já instalado')
    parser.add_argument('--start',action='store_true')
    parser.add_argument('--source',choices=('auto','images','camera'),default='auto')
    parser.add_argument('--interval',type=int,default=None)
    args=parser.parse_args()
    if platform.system()!='Linux' or platform.machine() not in ('aarch64','arm64') or sys.maxsize<2**32:
        parser.error('Instalador destinado à Raspberry Pi OS de 64 bits (ARM64).')
    if os.geteuid()==0:
        parser.error('Execute como seu usuário normal; o instalador usa sudo quando necessário.')
    if not (3,11)<=sys.version_info[:2]<=(3,13):
        parser.error('Use Python 3.11, 3.12 ou 3.13.')
    if args.interval is not None and not 1<=args.interval<=86400:
        parser.error('Intervalo deve estar entre 1 e 86400 segundos.')
    if any(character in str(ROOT) for character in ('"','%','\n')):
        parser.error('Use um caminho sem aspas, porcentagens ou quebras de linha.')
    try:
        if args.repair_services:
            for relative in ('.venv/bin/python','raspberry/config.json','runtime/raspberry.env'):
                if not (ROOT/relative).is_file():
                    raise RuntimeError('Instalação anterior incompleta. Use --install antes de --repair-services.')
            import pwd
            firebase=(ROOT/'runtime/firebase-config.json').is_file() and (ROOT/'runtime/firebase/service-account.json').is_file()
            install_services(ROOT,pwd.getpwuid(os.getuid()).pw_name,firebase,args.start)
            print(f'Serviços reparados. Abra {panel_addresses()} — prototipo@iarah.local / Iarah@2026')
            return 0
        run('sudo','apt-get','update')
        run('sudo','apt-get','install','-y','python3-venv','python3-picamera2','libopenblas0')
        environment=ROOT/'.venv'
        if not (environment/'bin/python').exists():
            venv.EnvBuilder(with_pip=True,system_site_packages=True).create(environment)
        # Picamera2 é mantido pelo apt; disponibiliza-o em um venv anterior também.
        config=environment/'pyvenv.cfg'
        value=config.read_text().replace('include-system-site-packages = false','include-system-site-packages = true')
        config.write_text(value)
        python=environment/'bin/python'
        run(python,'-m','pip','install','-r',ROOT/'deploy/requirements-raspberry.txt')
        # system-site-packages é necessário para Picamera2. pip check global
        # também acusa pacotes Debian/types-* alheios ao projeto em Pi OS Lite.
        run(python,ROOT/'deploy/check_dependencies.py','--camera')
        # Preparo usa o Python do ambiente recém-instalado.
        run(python,'-c','from deploy.raspberry_setup import prepare_inputs; prepare_inputs()')
        run(python,ROOT/'ia/verify.py','--output',ROOT/'runtime/verification-pi.json')
        print('Dependências e inferência verificadas; atualizando apenas os serviços IARAH.',flush=True)
        firebase=configure(ROOT,args.source,args.interval)
        import pwd
        user=pwd.getpwuid(os.getuid()).pw_name
        install_services(ROOT,user,firebase,args.start)
        print(f'Abra {panel_addresses()} na mesma rede. Login: prototipo@iarah.local / Iarah@2026')
        print('Estado e logs: python3 deploy/controle.py')
        if not firebase:
            print('Firebase não configurado nesta Pi: painel local disponível, envio à nuvem desativado.')
        return 0
    except (OSError,ValueError,RuntimeError,subprocess.CalledProcessError) as exc:
        print('Instalação não concluída:',type(exc).__name__,'— confira a etapa acima.',file=sys.stderr)
        return 1


if __name__=='__main__':
    raise SystemExit(main())
