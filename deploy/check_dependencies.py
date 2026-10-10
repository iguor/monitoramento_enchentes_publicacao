"""Valida apenas a árvore de dependências do projeto, inclusive pacotes do apt usados por ele."""
from importlib import import_module, metadata
from pathlib import Path
import argparse
from packaging.requirements import Requirement
from packaging.utils import canonicalize_name

ROOT=Path(__file__).resolve().parents[1]


def requirements(path,seen=None):
    seen=set() if seen is None else seen
    path=Path(path).resolve()
    if path in seen:
        return []
    seen.add(path)
    output=[]
    for line in path.read_text(encoding='utf-8-sig').splitlines():
        line=line.split('#',1)[0].strip()
        if not line:
            continue
        if line.startswith('-r'):
            output.extend(requirements(path.parent/line[2:].strip(),seen))
        else:
            output.append(Requirement(line))
    return output


def check(roots,distribution=metadata.distribution):
    pending=list(roots)
    expanded=set()
    checked=set()
    errors=set()
    while pending:
        requirement=pending.pop()
        if requirement.marker and not requirement.marker.evaluate({'extra':''}):
            continue
        name=canonicalize_name(requirement.name)
        try:
            package=distribution(name)
        except metadata.PackageNotFoundError:
            errors.add(f'{requirement.name}: dependência não instalada')
            continue
        checked.add(name)
        if requirement.specifier and not requirement.specifier.contains(package.version,prereleases=True):
            errors.add(f'{requirement.name}: versão {package.version}, exigido {requirement.specifier}')
        # Reavalia a árvore quando outro pacote pede extras adicionais (ex.: grpc).
        for extra in ('',*sorted(requirement.extras)):
            key=(name,extra)
            if key in expanded:
                continue
            expanded.add(key)
            for value in package.requires or ():
                dependency=Requirement(value)
                if dependency.marker and not dependency.marker.evaluate({'extra':extra}):
                    continue
                # O marker já foi avaliado no contexto do pacote que o declarou.
                dependency.marker=None
                pending.append(dependency)
    return sorted(errors),checked


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--camera',action='store_true',help='Confere também o import do Picamera2 instalado pelo apt')
    args=parser.parse_args()
    errors,checked=check(requirements(ROOT/'deploy/requirements-raspberry.txt'))
    if errors:
        for error in errors:
            print(error)
        return 1
    print(f'Dependências do projeto verificadas: {len(checked)} pacotes. Pacotes externos ao projeto não bloqueiam a instalação.')
    modules=['streamlit','pandas','numpy','PIL','firebase_admin','ai_edge_litert.interpreter']
    if args.camera:
        modules.append('picamera2')
    for name in modules:
        try:
            import_module(name)
        except Exception as exc:
            print(f'Não foi possível carregar {name}: {type(exc).__name__}: {exc}')
            return 1
    print('Bibliotecas de execução carregadas; detecção física da câmera é feita pelo coletor.')
    return 0


if __name__=='__main__':
    raise SystemExit(main())
