#!/usr/bin/python3 -I
"""Alpine Desktop Setup: the Applications part of the Openbox Lite menu.

Openbox has no list of installed programs of its own. Its menu file names this
program as a "pipe menu": each time the Applications entry is opened, Openbox
runs it and shows what it prints. It reads the standard application entries
(.desktop files) that packages install, so a program appears as soon as it is
installed and goes away when it is removed. It only reads; it changes nothing.

With --jwm it prints the same menu for JWM Ultralight, whose system.jwmrc runs
it as a Dynamic menu, again each time the menu is opened.
"""
import os
import re
import sys
from xml.sax.saxutils import escape, quoteattr

# Later directories win when two entries have the same file name, so a
# person's own entry replaces the packaged one.
DIRECTORIES = ('/usr/share/applications', '/usr/local/share/applications',
               os.path.join(os.environ.get('HOME', ''), '.local/share/applications'))
TERMINAL = 'lxterminal -e '
# First match decides the group; anything else goes to "Other".
GROUPS = (('Settings', 'Settings'), ('Network', 'Internet'), ('Office', 'Office'),
          ('Graphics', 'Graphics'), ('AudioVideo', 'Multimedia'), ('Audio', 'Multimedia'),
          ('Video', 'Multimedia'), ('Development', 'Development'), ('Game', 'Games'),
          ('Education', 'Education'), ('System', 'System'), ('Utility', 'Accessories'))
ORDER = ('Accessories', 'Development', 'Education', 'Games', 'Graphics', 'Internet',
         'Multimedia', 'Office', 'Settings', 'System', 'Other')
# Parts of the desktop that are already running. Starting the panel a second
# time shows nothing new, so its entry only looks broken.
ALREADY_RUNNING = ('tint2.desktop',)
# JWM Ultralight only. Desktop icons are off there, so their settings page does
# nothing visible; the others are in the main menu already, under plainer names.
# "Settings" would repeat the main menu's own Settings.
JWM_HIDDEN = ('pcmanfm-desktop-pref.desktop', 'firefox.desktop', 'pcmanfm.desktop', 'lxterminal.desktop',
              'nm-connection-editor.desktop', 'org.pulseaudio.pavucontrol.desktop', 'alpine-desktop-software.desktop')
JWM_LABELS = {'Settings': 'Preferences'}
FIELD_CODE =re.compile(r'%[a-zA-Z]')


def parse(text):
    """Keys of the [Desktop Entry] section, without translated names."""
    keys, inside = {}, False
    for line in text.splitlines():
        line = line.strip()
        if line.startswith('['):
            inside = line == '[Desktop Entry]'
        elif inside and '=' in line and not line.startswith('#'):
            key, value = line.split('=', 1)
            keys.setdefault(key.strip(), value.strip())
    return keys


def command(exec_line, terminal=False):
    """The Exec line without its placeholders such as %U; '' if nothing is left."""
    words = FIELD_CODE.sub('', exec_line.replace('%%', '\0')).replace('\0', '%').split()
    text = ' '.join(words)
    return TERMINAL + text if text and terminal else text


def group(categories):
    listed = [item for item in categories.split(';') if item]
    for category, label in GROUPS:
        if category in listed:
            return label
    return 'Other'


def entry(keys, desktop='Openbox'):
    """(group, name, command) for an entry that belongs in the menu, else None."""
    if keys.get('Type', 'Application') != 'Application':
        return None
    if keys.get('NoDisplay', '').lower() == 'true' or keys.get('Hidden', '').lower() == 'true':
        return None
    # Entries made for one other desktop only, such as its own settings pages.
    if 'OnlyShowIn' in keys and desktop not in keys['OnlyShowIn'].split(';'):
        return None
    if desktop in keys.get('NotShowIn', '').split(';'):
        return None
    name = keys.get('Name', '')
    line = command(keys.get('Exec', ''), keys.get('Terminal', '').lower() == 'true')
    if not name or not line:
        return None
    return group(keys.get('Categories', '')), name, line


def collect(directories=DIRECTORIES, desktop='Openbox', hidden=ALREADY_RUNNING, icons=False):
    """Entries by group, each sorted by name. Unreadable files are skipped.

    With icons, each entry also carries the name of its icon ('' if none).
    """
    found = {}
    for directory in directories:
        try:
            names = sorted(os.listdir(directory))
        except OSError:
            continue
        for name in names:
            if not name.endswith('.desktop') or name in hidden:
                continue
            try:
                with open(os.path.join(directory, name), encoding='utf-8', errors='replace') as handle:
                    keys = parse(handle.read())
            except OSError:
                continue
            found[name] = entry(keys, desktop)
            if icons and found[name]:
                found[name] += (keys.get('Icon', ''),)
    groups = {}
    for item in found.values():
        if item:
            groups.setdefault(item[0], []).append(item[1:])
    return {label: sorted(set(items), key=lambda item: item[0].lower()) for label, items in groups.items()}


def label(text):
    # Openbox reads one underscore as "underline the next letter".
    return quoteattr(text.replace('_', '__'))


def render(groups):
    lines = ['<?xml version="1.0" encoding="UTF-8"?>', '<openbox_pipe_menu>']
    for number, name in enumerate(ORDER):
        if name not in groups:
            continue
        lines.append('  <menu id="alpine-desktop-applications-%d" label=%s>' % (number, label(name)))
        for title, line in groups[name]:
            lines.append('    <item label=%s><action name="Execute"><command>%s</command></action></item>'
                         % (label(title), escape(line)))
        lines.append('  </menu>')
    if len(lines) == 2:
        lines.append('  <item label="No applications found"/>')
    lines.append('</openbox_pipe_menu>')
    return '\n'.join(lines) + '\n'


def render_jwm(groups):
    # JWM uses no underscore shortcuts; its Program text is a shell command.
    lines = ['<?xml version="1.0"?>', '<JWM>']
    for name in ORDER:
        if name not in groups:
            continue
        lines.append('  <Menu label=%s>' % quoteattr(JWM_LABELS.get(name, name)))
        for title, line, *icon in groups[name]:
            picture = ' icon=%s' % quoteattr(icon[0]) if icon and icon[0] else ''
            lines.append('    <Program label=%s%s>%s</Program>' % (quoteattr(title), picture, escape(line)))
        lines.append('  </Menu>')
    if len(lines) == 2:
        lines.append('  <Program label="No applications found">true</Program>')
    lines.append('</JWM>')
    return '\n'.join(lines) + '\n'


if __name__ == '__main__':
    if sys.argv[1:] == ['--jwm']:
        sys.stdout.write(render_jwm(collect(desktop='JWM', hidden=JWM_HIDDEN, icons=True)))
    else:
        sys.stdout.write(render(collect()))
