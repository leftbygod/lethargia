import string
import unittest
from unittest.mock import patch

import language


class Localization(unittest.TestCase):
    def test_templates_match(self):
        def fields(text):
            return sorted(key for _, key, _, _ in string.Formatter().parse(text) if key is not None)

        for code, (_, translations) in language.LANGUAGES.items():
            for key, text in translations.items():
                with self.subTest(language=code, key=key):
                    self.assertEqual(fields(key), fields(text))

    def test_component_and_mod_removal(self):
        for code, uninstall, remove in [('en', 'Uninstall', 'Remove'), ('ru', 'Удалить', 'Удалить')]:
            with patch.object(language, 'LANGUAGE', code):
                self.assertEqual(language.tr_msg('component.uninstall'), uninstall)
                self.assertEqual(language.tr_msg('Удалить'), remove)

    def test_partial_translation_and_external_data(self):
        catalog = {'Включено, {name}': '{name} aktiv'}
        name = 'Карта {name} & Play'
        with patch.dict(language.LANGUAGES, {'de': ('Deutsch', catalog)}), patch.object(language, 'LANGUAGE', 'de'):
            self.assertEqual(language.tr_msg('Включено, {name}', name=name), name + ' aktiv')
            self.assertEqual(language.tr_msg('Играть'), 'Play')
