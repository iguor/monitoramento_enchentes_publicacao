import unittest
from deploy.ajustar_rede import prefer_ipv4
from deploy.firebase_database import indexes


class NetworkPreferenceTests(unittest.TestCase):
    def test_defaults_preserved_and_repeat_is_idempotent(self):
        updated = prefer_ipv4('# configuração original\n')
        self.assertIn('precedence ::1/128 50', updated)
        self.assertIn('precedence ::ffff:0:0/96 100', updated)
        self.assertEqual(updated, prefer_ipv4(updated))

    def test_custom_priorities_and_other_rules_are_preserved(self):
        original = 'label ::/0 1\nprecedence 2001::/32 60\nprecedence ::ffff:0:0/96 10\n'
        result = prefer_ipv4(original)
        self.assertIn('label ::/0 1', result)
        self.assertIn('precedence 2001::/32 60', result)
        self.assertEqual(result.count('precedence ::ffff:0:0/96'), 1)

    def test_indexes_do_not_change_permissions_or_existing_indexes(self):
        current = {'rules': {'.read': False, '.write': False,
                            'medicoes': {'$device': {'.read': 'auth != null', '.indexOn': 'nivel_cm'}}}}
        result = indexes(current)
        self.assertFalse(result['rules']['.read'])
        self.assertFalse(result['rules']['.write'])
        self.assertEqual(result['rules']['medicoes']['$device']['.read'], 'auth != null')
        self.assertEqual(result['rules']['medicoes']['$device']['.indexOn'], ['nivel_cm', 'timestamp_ms'])
        self.assertEqual(result, indexes(result))

    def test_indexes_follow_the_rules_file_including_logs(self):
        from deploy.firebase_database import required_indexes
        required = required_indexes()
        self.assertEqual(required['alertas'], {'timestamp_ms'})
        self.assertEqual(required['eventos'], {'timestamp_ms'})
        self.assertEqual(required['galeria_tempos'], {'.value'})
        self.assertTrue({'analises', 'medicoes', 'galeria'} <= set(required))
        result = indexes({'rules': {'.read': False, '.write': False}})
        self.assertEqual(result['rules']['eventos']['$device']['.indexOn'], ['timestamp_ms'])
        self.assertFalse(result['rules']['.read'])
