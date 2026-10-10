from importlib import metadata
from types import SimpleNamespace
import unittest
from packaging.requirements import Requirement
from check_dependencies import check,requirements,ROOT


class DependencyTests(unittest.TestCase):
    def test_unrelated_debian_errors_do_not_block_project(self):
        packages={
            'streamlit':SimpleNamespace(version='1.65.0',requires=['requests>=2.27']),
            'requests':SimpleNamespace(version='2.34.2',requires=None),
            'apt-listchanges':SimpleNamespace(version='4.8',requires=['debconf']),
            'types-flask-cors':SimpleNamespace(version='5.0',requires=['flask']),
        }
        errors,checked=check([Requirement('streamlit>=1.57')],packages.__getitem__)
        self.assertFalse(errors)
        self.assertEqual(checked,{'streamlit','requests'})

    def test_used_system_package_and_transitive_extras_remain_checked(self):
        packages={
            'app':SimpleNamespace(version='1',requires=['sdk[grpc]', 'Pillow>=10']),
            'sdk':SimpleNamespace(version='1',requires=['grpcio>=1.59; extra == "grpc"','unused; extra == "optional"']),
            'pillow':SimpleNamespace(version='9',requires=None),
        }
        def lookup(name):
            if name not in packages:
                raise metadata.PackageNotFoundError(name)
            return packages[name]
        errors,checked=check([Requirement('app')],lookup)
        self.assertEqual(len(errors),2)
        self.assertTrue(any('grpcio' in value for value in errors))
        self.assertTrue(any('Pillow' in value for value in errors))
        self.assertFalse(any('unused' in value for value in errors))
        self.assertIn('pillow',checked)

    def test_nested_requirements_include_all_pi_roots(self):
        names={canonical.name for canonical in requirements(ROOT/'deploy/requirements-raspberry.txt')}
        self.assertTrue({'streamlit','firebase-admin','ai-edge-litert','numpy','Pillow'}<=names)
