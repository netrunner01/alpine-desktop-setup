"""The Openbox Lite Applications menu lists what is installed, as valid XML."""
import hashlib
import importlib.util
import subprocess
import sys
import tempfile
import unittest
import xml.etree.ElementTree as ET
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location('appmenu', ROOT / 'modules/openbox-appmenu.py')
appmenu = importlib.util.module_from_spec(spec)
spec.loader.exec_module(appmenu)

MOUSEPAD = '''[Desktop Entry]
Name=Mousepad
Name[de]=Mauspad
Exec=mousepad %U
Type=Application
Categories=Utility;TextEditor;GTK;

[Desktop Action new-window]
Name=New Window
Exec=mousepad --window
'''


class AppMenuTests(unittest.TestCase):
    def tree(self, files, extra=None):
        with tempfile.TemporaryDirectory() as tmp:
            first = Path(tmp) / 'system'
            first.mkdir()
            for name, text in files.items():
                (first / name).write_text(text, encoding='utf-8')
            second = Path(tmp) / 'user'
            second.mkdir()
            for name, text in (extra or {}).items():
                (second / name).write_text(text, encoding='utf-8')
            return appmenu.collect((str(first), str(second), str(Path(tmp) / 'absent')))

    def test_installed_program_appears_in_its_group(self):
        groups = self.tree({'org.xfce.mousepad.desktop': MOUSEPAD})
        self.assertEqual(groups, {'Accessories': [('Mousepad', 'mousepad')]})

    def test_only_the_main_section_and_untranslated_name_are_used(self):
        keys = appmenu.parse(MOUSEPAD)
        self.assertEqual(keys['Name'], 'Mousepad')
        self.assertEqual(keys['Exec'], 'mousepad %U')

    def test_placeholders_are_removed_from_the_command(self):
        self.assertEqual(appmenu.command('falkon %u'), 'falkon')
        self.assertEqual(appmenu.command('app --name %c --icon %i %F'), 'app --name --icon')
        self.assertEqual(appmenu.command('show 100%%'), 'show 100%')
        self.assertEqual(appmenu.command('%U'), '')

    def test_text_programs_open_in_a_terminal(self):
        groups = self.tree({'htop.desktop': '[Desktop Entry]\nName=Htop\nExec=htop\nTerminal=true\nCategories=System;Monitor;\n'})
        self.assertEqual(groups, {'System': [('Htop', 'lxterminal -e htop')]})

    def test_hidden_and_other_desktop_entries_are_left_out(self):
        base = '[Desktop Entry]\nName=X\nExec=x\n'
        groups = self.tree({
            'a.desktop': base + 'NoDisplay=true\n',
            'b.desktop': base + 'Hidden=true\n',
            'c.desktop': base + 'OnlyShowIn=XFCE;\n',
            'd.desktop': base + 'NotShowIn=Openbox;\n',
            'e.desktop': base + 'Type=Link\n',
            'f.desktop': '[Desktop Entry]\nName=No command\n',
            'g.txt': base,
        })
        self.assertEqual(groups, {})

    def test_the_running_panel_is_not_offered_but_its_settings_are(self):
        # Seen: choosing "Tint2" under System did nothing visible.
        groups = self.tree({
            'tint2.desktop': '[Desktop Entry]\nName=Tint2\nExec=tint2\nCategories=System;\n',
            'tint2conf.desktop': '[Desktop Entry]\nName=Tint2 Settings\nExec=tint2conf\nCategories=Settings;\n',
        })
        self.assertEqual(groups, {'Settings': [('Tint2 Settings', 'tint2conf')]})

    def test_unknown_category_goes_to_other_and_names_are_sorted(self):
        base = '[Desktop Entry]\nExec=x\n'
        groups = self.tree({'z.desktop': base + 'Name=zeta\n', 'a.desktop': base + 'Name=Alpha\nCategories=X-Odd;\n'})
        self.assertEqual(groups, {'Other': [('Alpha', 'x'), ('zeta', 'x')]})

    def test_a_persons_own_entry_replaces_or_hides_the_packaged_one(self):
        groups = self.tree({'m.desktop': MOUSEPAD}, {'m.desktop': '[Desktop Entry]\nName=My editor\nExec=mousepad --new\n'})
        self.assertEqual(groups, {'Other': [('My editor', 'mousepad --new')]})
        groups = self.tree({'m.desktop': MOUSEPAD}, {'m.desktop': '[Desktop Entry]\nHidden=true\n'})
        self.assertEqual(groups, {})

    def test_output_is_valid_xml_with_special_characters_kept(self):
        text = appmenu.render({'Office': [('R&D "notes" <new>_v2', 'sh -c "a && b"')], 'Other': [('Thing', 'thing')]})
        root = ET.fromstring(text)
        self.assertEqual(root.tag, 'openbox_pipe_menu')
        menus = root.findall('menu')
        self.assertEqual([menu.get('label') for menu in menus], ['Office', 'Other'])
        self.assertEqual(len({menu.get('id') for menu in menus}), 2)
        item = menus[0].find('item')
        self.assertEqual(item.get('label'), 'R&D "notes" <new>__v2')
        self.assertEqual(item.find('action').get('name'), 'Execute')
        self.assertEqual(item.find('action/command').text, 'sh -c "a && b"')

    def test_empty_result_still_shows_one_line(self):
        root = ET.fromstring(appmenu.render({}))
        self.assertEqual([item.get('label') for item in root], ['No applications found'])

    def test_runs_as_a_program_and_survives_a_broken_file(self):
        with tempfile.TemporaryDirectory() as tmp:
            apps = Path(tmp) / '.local/share/applications'
            apps.mkdir(parents=True)
            (apps / 'good.desktop').write_text(MOUSEPAD, encoding='utf-8')
            (apps / 'bad.desktop').write_bytes(b'\xff\xfe[Desktop Entry\nName\n=\n')
            (apps / 'folder.desktop').mkdir()
            p = subprocess.run([sys.executable, str(ROOT / 'modules/openbox-appmenu.py')], capture_output=True,
                               text=True, env={'HOME': tmp, 'PATH': '/usr/bin:/bin'}, timeout=20)
        self.assertEqual(p.returncode, 0, p.stderr)
        labels = [item.get('label') for item in ET.fromstring(p.stdout).iter('item')]
        self.assertIn('Mousepad', labels)

    def test_openbox_output_is_unchanged_by_the_jwm_additions(self):
        # The digest is the output of the v3.0.0 program for these files.
        files = {
            'org.xfce.mousepad.desktop': MOUSEPAD,
            'firefox.desktop': '[Desktop Entry]\nName=Firefox\nExec=firefox %u\nIcon=firefox\nCategories=Network;WebBrowser;\n',
            'htop.desktop': '[Desktop Entry]\nName=Htop\nExec=htop\nTerminal=true\nIcon=htop\nCategories=System;Monitor;\n',
            'pcmanfm-desktop-pref.desktop': '[Desktop Entry]\nName=Desktop Preferences\nExec=pcmanfm --desktop-pref\n'
                                            'Icon=user-desktop\nCategories=Settings;DesktopSettings;\n',
            'tint2.desktop': '[Desktop Entry]\nName=Tint2\nExec=tint2\nCategories=System;\n',
            'odd.desktop': '[Desktop Entry]\nName=R&D_notes <1>\nExec=sh -c "a && b" %F\n',
            'jwm.desktop': '[Desktop Entry]\nName=Only JWM\nExec=onlyjwm\nOnlyShowIn=JWM;\n',
        }
        text = appmenu.render(self.tree(files))
        self.assertEqual(hashlib.sha256(text.encode()).hexdigest(), '5ef5705e507533b3ceab7c70da753e7ada2988cf9b269badb54103a5a80fde0f')

    def test_menu_file_has_the_applications_entry_after_terminal(self):
        tree = ET.parse(ROOT / 'modules/openbox-menu.xml')
        ns = '{http://openbox.org/3.4/menu}'
        rows = list(tree.getroot().find(ns + 'menu'))
        # The first-login harness clicks "Terminal" as the third row.
        self.assertEqual(rows[2].get('label'), 'Terminal')
        self.assertEqual(rows[3].tag, ns + 'menu')
        self.assertEqual(rows[3].get('label'), 'Applications')
        self.assertEqual(rows[3].get('execute'), 'alpine-desktop-appmenu')


if __name__ == '__main__':
    unittest.main()
