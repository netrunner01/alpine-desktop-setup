#!/usr/bin/python3 -I
"""Alpine Desktop Setup: Software and updates.

A small window for finding, installing, removing and updating software. It is
not a package manager: every change is made by Alpine's own "apk", which keeps
dependency solving and signature checking. Reading (search, what is installed)
needs no password. Changing anything runs one fixed helper through pkexec,
which asks for an administrator password each time.
"""
import os
import re
import subprocess
import sys

HELPER = '/usr/local/libexec/alpine-desktop-software-helper'
RECORD = '/var/lib/alpine-desktop/software-installed'
NAME = re.compile(r'[a-z0-9][a-z0-9+._-]{0,63}')
# Parts of a package that are not applications; hidden from search results.
SUBPACKAGE = re.compile(r'-(doc|dev|dbg|lang|static|openrc|pyc|libs|bash-completion|zsh-completion|fish-completion)$')


class Refused(ValueError):
    """Something this tool will not do; the message is shown to the person."""


def check_names(names):
    names = list(names)
    if not 1 <= len(names) <= 20:
        raise Refused('Choose between 1 and 20 packages.')
    for name in names:
        if not isinstance(name, str) or not NAME.fullmatch(name):
            raise Refused('Not a package name: {!r}'.format(name))
    return names


def helper_command(action, names=()):
    """The exact command run with administrator rights."""
    if action in ('check', 'upgrade'):
        if names:
            raise Refused('That action takes no package names.')
        return ['pkexec', HELPER, action]
    if action in ('add', 'del'):
        return ['pkexec', HELPER, action] + check_names(names)
    raise Refused('Unknown action.')


def split_package(text):
    """'mousepad-0.7.0-r0' -> ('mousepad', '0.7.0-r0'). Versions start with a digit."""
    match = re.fullmatch(r'(.+?)-([0-9][^-]*(?:-r[0-9]+)?)', text)
    if not match:
        return text, ''
    return match.group(1), match.group(2)


def parse_search(output, limit=200, *, term=""):
    """Lines of 'apk search -v -d TERM': 'name-version - description'."""
    found, seen = [], set()
    for line in output.splitlines():
        package, separator, description = line.partition(' - ')
        if not separator:
            continue
        name, version = split_package(package.strip())
        if not NAME.fullmatch(name) or name in seen or SUBPACKAGE.search(name):
            continue
        seen.add(name)
        item = dict(name=name, version=version, description=description.strip())
        # The GUI selects the first row. An exact name outranks description matches.
        if name == term:
            found.insert(0, item)
        elif len(found) < limit:
            found.append(item)
        if len(found) >= limit and (not term or term in seen):
            break
    return found[:limit]


def parse_upgradable(output):
    """Lines of 'apk list --upgradable': 'name-new arch {origin} (license) [upgradable from: name-old]'."""
    updates = []
    for line in output.splitlines():
        match = re.match(r'(\S+)\s.*\[upgradable from: (\S+)\]', line)
        if not match:
            continue
        name, new = split_package(match.group(1))
        _, old = split_package(match.group(2))
        if NAME.fullmatch(name):
            updates.append(dict(name=name, old=old, new=new))
    return updates


def parse_check(output):
    """Updates listed after the helper's '== UPDATES' marker."""
    _, marker, listing = output.partition('== UPDATES')
    if not marker:
        return None
    return parse_upgradable(listing)


def not_authorized(exit_status, output):
    """(state, message) when pkexec did not run the helper, else None.

    pkexec exits 126 when the password prompt was dismissed, and 127 both when
    the password was not accepted and when the helper could not be started.
    Some desktops' prompts (XFCE, LXQt) report a dismissed prompt as "Not
    authorized" with 127 as well, so the two cannot be told apart there.
    """
    if exit_status == 126:
        return 'canceled', 'No changes made: the administrator password was not given.'
    if exit_status == 127:
        if 'Not authorized' in output:
            return 'denied', 'No changes made: the administrator password was not given or was not accepted.'
        if 'Error ' in output or 'No such file' in output:
            return 'failed', 'Could not start the helper that makes changes. The messages below say why; nothing was changed.'
        return 'denied', 'No changes made: administrator rights were not granted.'
    return None


def describe_check(exit_status, output):
    """Plain-language result of a check. Never claims 'up to date' unless that was established."""
    refused = not_authorized(exit_status, output)
    if refused:
        return refused[0], refused[1], []
    updates = parse_check(output) if exit_status == 0 else None
    if updates is None:
        return 'failed', 'Could not check for updates. The messages below say why; nothing was changed.', []
    if not updates:
        return 'current', 'This computer is up to date.', []
    return 'available', '{} update{} available.'.format(len(updates), '' if len(updates) == 1 else 's'), updates


def describe_change(action, names, exit_status, output=''):
    """Plain-language result of an install, removal or upgrade."""
    what = {'add': 'install ' + ', '.join(names), 'del': 'remove ' + ', '.join(names), 'upgrade': 'install the updates'}[action]
    refused = not_authorized(exit_status, output)
    if refused:
        return refused
    if exit_status == 0:
        done = {'add': 'Installed ' + ', '.join(names) + '.', 'del': 'Removed ' + ', '.join(names) + '.',
                'upgrade': 'The updates are installed. Restart the computer if the system asks you to.'}[action]
        return 'done', done
    return 'failed', 'Could not {}. The messages below say why.'.format(what)


def removable(record_text, installed):
    """Packages this tool installed that are still installed; only these may be removed here."""
    recorded = [line.strip() for line in record_text.splitlines() if NAME.fullmatch(line.strip())]
    return [name for name in recorded if name in installed]


def run(command, timeout=3600):
    """Run a command, returning (exit status, combined output). Never raises for a failed command."""
    try:
        completed = subprocess.run(command, text=True, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                                   stdin=subprocess.DEVNULL, timeout=timeout)
        return completed.returncode, completed.stdout
    except FileNotFoundError as error:
        return 127, str(error)
    except subprocess.TimeoutExpired:
        return 124, 'The command took too long and was stopped.'


def search(term):
    term = term.strip()
    if not re.fullmatch(r'[A-Za-z0-9+._ -]{2,40}', term):
        raise Refused('Type at least two letters or digits to search.')
    # apk 3: -d also searches descriptions, -v prints "name-version - description".
    # Without -v only names are printed and nothing can be shown.
    code, output = run(['apk', 'search', '-v', '-d', '--', term], timeout=120)
    if code:
        raise Refused('Search failed: ' + output.strip()[-300:])
    return parse_search(output, term=term.lower())


def repository_hosts(text):
    """Host names of the configured HTTPS repositories."""
    hosts = []
    for line in text.splitlines():
        match = re.match(r'\s*https://([A-Za-z0-9.-]+)(?::[0-9]+)?/', line)
        if match and match.group(1) not in hosts:
            hosts.append(match.group(1))
    return hosts


def unreachable(read=None, connect=None):
    """None when a configured repository answers, else a plain-language reason.

    Asked before anything that needs the repository, so that nobody is asked
    for a password for something that cannot work.
    """
    import socket
    try:
        if read is None:
            with open('/etc/apk/repositories', encoding='utf-8') as handle:
                text = handle.read()
        else:
            text = read()
    except OSError:
        return 'The list of package repositories could not be read.'
    hosts = repository_hosts(text)
    if not hosts:
        return 'No HTTPS package repository is configured.'
    connect = connect or (lambda host: socket.create_connection((host, 443), timeout=8).close())
    for host in hosts:
        try:
            connect(host)
            return None
        except OSError:
            continue
    return ('The package repository ({}) cannot be reached. Check the network connection and try again. '
            'Nothing was changed.'.format(hosts[0]))


def installed_names():
    code, output = run(['apk', 'info'], timeout=120)
    return set(output.split()) if code == 0 else set()


def read_record():
    try:
        with open(RECORD, encoding='utf-8') as handle:
            return handle.read()
    except OSError:
        return ''


class Window:
    """The screens. Commands run in a worker thread; results arrive through a queue."""

    def __init__(self, root, run_command=run, do_search=search, get_installed=installed_names, get_record=read_record,
                 offline=unreachable):
        import queue
        import tkinter as tk
        from tkinter import ttk
        self.tk, self.ttk, self.root = tk, ttk, root
        self.run_command, self.do_search, self.get_installed, self.get_record = run_command, do_search, get_installed, get_record
        self.offline = offline
        self.queue = queue.Queue()
        self.busy = False
        self.updates = []
        self.results = []
        self.last = None
        root.title('Software and updates')
        root.minsize(720, 520)
        tabs = ttk.Notebook(root)
        tabs.pack(fill='both', expand=True, padx=10, pady=(10, 4))
        self.tabs = tabs

        updates = ttk.Frame(tabs)
        tabs.add(updates, text='Updates', underline=0)
        self.update_status = ttk.Label(updates, text='Press "Check for updates". You will be asked for an administrator password.',
                                       wraplength=660, justify='left')
        self.update_status.pack(anchor='w', padx=8, pady=8)
        row = ttk.Frame(updates)
        row.pack(anchor='w', padx=8)
        self.check_button = ttk.Button(row, text='Check for updates', underline=0, command=self.check)
        self.check_button.pack(side='left')
        self.upgrade_button = ttk.Button(row, text='Install updates', underline=8, command=self.upgrade, state='disabled')
        self.upgrade_button.pack(side='left', padx=8)
        self.update_list = tk.Listbox(updates, height=10)
        self.update_list.pack(fill='both', expand=True, padx=8, pady=8)

        find = ttk.Frame(tabs)
        tabs.add(find, text='Find software', underline=0)
        row = ttk.Frame(find)
        row.pack(fill='x', padx=8, pady=8)
        self.term = tk.StringVar(root)
        entry = ttk.Entry(row, textvariable=self.term, width=40)
        entry.pack(side='left')
        entry.bind('<Return>', lambda event: self.find())
        self.term_entry = entry
        self.find_button = ttk.Button(row, text='Search', underline=0, command=self.find)
        self.find_button.pack(side='left', padx=8)
        self.find_status = ttk.Label(find, text='Type a name or a word, for example "editor".', wraplength=660, justify='left')
        self.find_status.pack(anchor='w', padx=8)
        self.result_list = tk.Listbox(find, height=10)
        self.result_list.pack(fill='both', expand=True, padx=8, pady=8)
        self.install_button = ttk.Button(find, text='Install selected', underline=1, command=self.install)
        self.install_button.pack(anchor='w', padx=8, pady=(0, 8))

        mine = ttk.Frame(tabs)
        tabs.add(mine, text='Installed by me', underline=0)
        ttk.Label(mine, text='Software installed with this tool. Only these can be removed here; the rest of the '
                              'system is left alone.', wraplength=660, justify='left').pack(anchor='w', padx=8, pady=8)
        self.mine_list = tk.Listbox(mine, height=10)
        self.mine_list.pack(fill='both', expand=True, padx=8, pady=8)
        self.remove_button = ttk.Button(mine, text='Remove selected', underline=0, command=self.remove)
        self.remove_button.pack(anchor='w', padx=8, pady=(0, 8))

        ttk.Label(root, text='Messages from apk:').pack(anchor='w', padx=10)
        self.log = tk.Text(root, height=8, state='disabled', wrap='word')
        self.log.pack(fill='both', padx=10, pady=(0, 10))
        self.buttons = (self.check_button, self.upgrade_button, self.find_button, self.install_button, self.remove_button)
        self.find_tab, self.mine_tab, self.updates_tab = find, mine, updates
        # Alt plus the underlined letter, as on the buttons.
        for key, action in (('c', self.shortcut_check), ('u', self.shortcut_upgrade), ('s', self.shortcut_search),
                            ('n', self.shortcut_install), ('r', self.shortcut_remove)):
            root.bind('<Alt-{}>'.format(key), lambda event, action=action: action())
        self.refresh_mine()
        self.poll()

    # -- keyboard
    def shortcut_check(self):
        self.tabs.select(self.updates_tab)
        self.check_button.invoke()

    def shortcut_upgrade(self):
        self.tabs.select(self.updates_tab)
        self.upgrade_button.invoke()

    def shortcut_search(self):
        self.tabs.select(self.find_tab)
        self.term_entry.focus_set()

    def shortcut_install(self):
        self.tabs.select(self.find_tab)
        self.install_button.invoke()

    def shortcut_remove(self):
        self.tabs.select(self.mine_tab)
        self.remove_button.invoke()

    def note(self):
        """Leave the last outcome where support (and the test harness) can read it. No secrets."""
        folder = os.environ.get('XDG_RUNTIME_DIR')
        if not folder or self.last is None:
            return
        try:
            with open(os.path.join(folder, 'alpine-desktop-software.last'), 'w', encoding='utf-8') as handle:
                handle.write('{}|{}'.format(self.last[0], self.last[1]))
        except OSError:
            pass

    def networked(self, command):
        """Run a helper command that needs the repository, unless it cannot be reached.

        Returns (exit status, output) either way; status 1 with the reason when
        offline, so it is reported as a failure and no password is asked for.
        """
        reason = self.offline()
        if reason:
            return 1, reason
        return self.run_command(command)

    # -- shared plumbing
    def say(self, text):
        self.log.configure(state='normal')
        self.log.insert('end', text.rstrip() + '\n')
        self.log.see('end')
        self.log.configure(state='disabled')

    def start(self, kind, work):
        import threading
        if self.busy:
            return False
        self.busy = True
        for button in self.buttons:
            button.configure(state='disabled')

        def worker():
            try:
                self.queue.put((kind, work()))
            except Refused as refusal:
                self.queue.put(('refused', str(refusal)))
            except Exception as error:  # shown, never swallowed
                self.queue.put(('refused', 'Unexpected error: ' + str(error)))
        threading.Thread(target=worker, daemon=True).start()
        return True

    def poll(self):
        import queue
        try:
            while True:
                kind, payload = self.queue.get_nowait()
                self.busy = False
                for button in self.buttons:
                    button.configure(state='normal')
                getattr(self, 'done_' + kind)(payload)
                self.note()
                self.upgrade_button.configure(state='normal' if self.updates else 'disabled')
        except queue.Empty:
            pass
        self.timer = self.root.after(150, self.poll)

    def stop(self):
        """Cancel the pending poll before the window is closed."""
        try:
            self.root.after_cancel(self.timer)
        except (AttributeError, self.tk.TclError):
            pass

    def done_refused(self, message):
        self.last = ('refused', message)
        self.say(message)

    # -- updates
    def check(self):
        self.update_status.configure(text='Checking...')
        self.start('check', lambda: self.networked(helper_command('check')))

    def done_check(self, outcome):
        code, output = outcome
        state, message, updates = describe_check(code, output)
        self.last = (state, message)
        self.updates = updates
        self.update_status.configure(text=message)
        self.update_list.delete(0, 'end')
        for update in updates:
            self.update_list.insert('end', '{name}   {old}  ->  {new}'.format(**update))
        self.say(output if output.strip() else message)

    def upgrade(self):
        if not self.updates:
            return
        self.update_status.configure(text='Installing updates. Do not switch the computer off.')
        self.start('upgrade', lambda: self.networked(helper_command('upgrade')))

    def done_upgrade(self, outcome):
        code, output = outcome
        state, message = describe_change('upgrade', [], code, output)
        self.last = (state, message)
        if state == 'done':
            self.updates = []
            self.update_list.delete(0, 'end')
        self.update_status.configure(text=message)
        self.say(output if output.strip() else message)

    # -- find and install
    def find(self):
        term = self.term.get()
        self.find_status.configure(text='Searching...')
        self.start('find', lambda: self.do_search(term))

    def done_find(self, results):
        self.results = results
        self.last = ('found', len(results))
        self.result_list.delete(0, 'end')
        for result in results:
            self.result_list.insert('end', '{name}   {description}'.format(**result))
        self.find_status.configure(text='{} result{}.'.format(len(results), '' if len(results) == 1 else 's')
                                   if results else 'Nothing found. Try another word.')
        if results:
            # The first result is selected so search-then-install works from the keyboard.
            self.result_list.selection_set(0)

    def install(self):
        chosen = self.result_list.curselection()
        if not chosen:
            self.find_status.configure(text='Select something in the list first.')
            return
        name = self.results[chosen[0]]['name']
        self.find_status.configure(text='Installing {}...'.format(name))
        self.start('install', lambda: (name, self.networked(helper_command('add', [name]))))

    def done_install(self, outcome):
        name, (code, output) = outcome
        state, message = describe_change('add', [name], code, output)
        self.last = (state, message)
        self.find_status.configure(text=message)
        self.say(output if output.strip() else message)
        self.refresh_mine()

    # -- installed by me
    def refresh_mine(self):
        self.mine = removable(self.get_record(), self.get_installed())
        self.mine_list.delete(0, 'end')
        for name in self.mine:
            self.mine_list.insert('end', name)
        if self.mine:
            self.mine_list.selection_set(0)

    def remove(self):
        chosen = self.mine_list.curselection()
        if not chosen:
            return
        name = self.mine[chosen[0]]
        self.start('remove', lambda: (name, self.run_command(helper_command('del', [name]))))

    def done_remove(self, outcome):
        name, (code, output) = outcome
        state, message = describe_change('del', [name], code, output)
        self.last = (state, message)
        self.say(output if output.strip() else message)
        self.say(message)
        self.refresh_mine()


def main():
    import tkinter as tk
    root = tk.Tk()
    window = Window(root)
    root.protocol('WM_DELETE_WINDOW', lambda: (window.stop(), root.destroy()))
    root.mainloop()
    return 0


if __name__ == '__main__':
    sys.exit(main())
