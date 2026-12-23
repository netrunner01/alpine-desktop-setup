#!/usr/bin/python3 -I
"""JWM Ultralight: the network window behind the network button.

Runs only while open. It shows each wired connection (connected or not, its
address and the gateway) and, when the computer has a Wi-Fi device managed by
iwd, the networks in range with Connect and Disconnect. It reads /sys, ip and
iwctl; connecting goes through iwd, which allows members of the netdev group.
"""
import os
import re
import subprocess
import tkinter as tk
from tkinter import messagebox, simpledialog, ttk

ANSI = re.compile(r'\x1b\[[0-9;]*[A-Za-z]')


def run(args, timeout=20):
    try:
        done = subprocess.run(args, capture_output=True, text=True, timeout=timeout)
        return done.returncode, ANSI.sub('', done.stdout + done.stderr)
    except (OSError, subprocess.TimeoutExpired) as error:
        return 1, str(error)


def interfaces():
    """(wired, wireless) interface names from /sys, loopback and virtual devices left out."""
    wired, wireless = [], []
    for name in sorted(os.listdir('/sys/class/net')):
        base = '/sys/class/net/' + name
        if name == 'lo' or not os.path.exists(base + '/device'):
            continue
        (wireless if os.path.exists(base + '/wireless') or os.path.exists(base + '/phy80211') else wired).append(name)
    return wired, wireless


def wired_text(name):
    try:
        with open('/sys/class/net/%s/carrier' % name) as handle:
            carrier = handle.read().strip() == '1'
    except OSError:
        carrier = False
    address = re.findall(r'inet (\S+)', run(['ip', '-4', '-o', 'addr', 'show', 'dev', name])[1])
    route = re.search(r'default via (\S+)', run(['ip', '-4', 'route', 'show', 'default', 'dev', name])[1])
    if not carrier:
        return 'Cable not connected'
    if not address:
        return 'Waiting for an IP address'
    return 'Connected  -  address %s%s' % (', '.join(address), '  -  gateway ' + route.group(1) if route else '')


def wifi_networks(device):
    """[(name, security, signal)] from iwd after a fresh scan."""
    run(['iwctl', 'station', device, 'scan'])
    code, text = run(['iwctl', 'station', device, 'get-networks'])
    found = []
    for line in text.splitlines()[4:]:
        line = line.strip().lstrip('>').strip()
        parts = re.split(r'\s{2,}', line)
        if len(parts) >= 3 and parts[0] and not parts[0].startswith('-'):
            found.append((parts[0], parts[1], parts[2]))
    return found


def wifi_connected(device):
    text = run(['iwctl', 'station', device, 'show'])[1]
    match = re.search(r'Connected network\s+(.+)', text)
    return match.group(1).strip() if match else None


def connect_wifi(device, name, password):
    """Use a private terminal for iwctl's prompt. No password in process arguments."""
    import pty
    import select
    import time

    if not password:
        return run(['iwctl', 'station', device, 'connect', name], timeout=60)
    if not password.isprintable():
        return 1, 'Use a printable Wi-Fi password.'
    master, slave = pty.openpty()
    try:
        with subprocess.Popen(['iwctl', 'station', device, 'connect', name],
                              stdin=slave, stdout=slave, stderr=slave,
                              env=dict(os.environ, LC_ALL='C')) as child:
            try:
                end = time.monotonic() + 60
                output = b''
                sent = False
                while child.poll() is None and time.monotonic() < end:
                    if select.select([master], [], [], 0.2)[0]:
                        output = (output + os.read(master, 4096))[-4096:]
                        if not sent and b'passphrase' in output.lower():
                            os.write(master, password.encode() + b'\n')
                            sent = True
                if child.returncode is None:
                    return 1, 'Connection timed out.'
                return child.returncode, 'Check the Wi-Fi password and signal.'
            finally:
                if child.poll() is None:
                    child.kill()
    except OSError as error:
        return 1, str(error)
    finally:
        os.close(slave)
        os.close(master)


class Network(tk.Tk):
    def __init__(self):
        super().__init__()
        self.title('Network')
        self.resizable(False, False)
        style = ttk.Style(self)
        if 'clam' in style.theme_names():
            style.theme_use('clam')
        self.option_add('*Font', ('DejaVu Sans', 11))
        self.body = ttk.Frame(self, padding=14)
        self.body.grid()
        self.bind('<Escape>', lambda event: self.destroy())
        self.refresh()

    def refresh(self):
        for child in self.body.winfo_children():
            child.destroy()
        wired, wireless = interfaces()
        row = 0
        ttk.Label(self.body, text='Wired', font=('DejaVu Sans', 11, 'bold')).grid(row=row, column=0, sticky='w')
        row += 1
        if not wired:
            ttk.Label(self.body, text='No wired network adapter found.').grid(row=row, column=0, sticky='w')
            row += 1
        for name in wired:
            ttk.Label(self.body, text='%s:  %s' % (name, wired_text(name))).grid(row=row, column=0, sticky='w')
            row += 1
        ttk.Label(self.body, text='Wi-Fi', font=('DejaVu Sans', 11, 'bold')).grid(row=row, column=0, sticky='w',
                                                                                 pady=(12, 0))
        row += 1
        self.device = wireless[0] if wireless else None
        self.tree = None
        if not self.device:
            ttk.Label(self.body, text='No Wi-Fi adapter found on this computer.').grid(row=row, column=0, sticky='w')
            row += 1
        else:
            current = wifi_connected(self.device)
            ttk.Label(self.body, text='%s  -  %s' % (current, wired_text(self.device)) if current else 'Not connected').grid(
                row=row, column=0, sticky='w')
            row += 1
            self.tree = ttk.Treeview(self.body, columns=('security', 'signal'), height=8)
            self.tree.heading('#0', text='Network')
            self.tree.heading('security', text='Security')
            self.tree.heading('signal', text='Signal')
            self.tree.column('#0', width=240)
            self.tree.column('security', width=90)
            self.tree.column('signal', width=70)
            for name, security, signal in wifi_networks(self.device):
                self.tree.insert('', 'end', text=name, values=(security, signal))
            self.tree.grid(row=row, column=0, sticky='we', pady=6)
            row += 1
            buttons = ttk.Frame(self.body)
            buttons.grid(row=row, column=0, sticky='w')
            ttk.Button(buttons, text='Connect', command=self.connect).grid(row=0, column=0, padx=(0, 6))
            ttk.Button(buttons, text='Disconnect', command=self.disconnect).grid(row=0, column=1)
            row += 1
        bottom = ttk.Frame(self.body)
        bottom.grid(row=row, column=0, sticky='e', pady=(12, 0))
        ttk.Button(bottom, text='Refresh', command=self.refresh).grid(row=0, column=0, padx=(0, 6))
        ttk.Button(bottom, text='Close', command=self.destroy).grid(row=0, column=1)
        self.place_near_tray()

    def place_near_tray(self):
        self.update_idletasks()
        x = self.winfo_screenwidth() - self.winfo_reqwidth() - 20
        y = self.winfo_screenheight() - self.winfo_reqheight() - 70
        self.geometry('+%d+%d' % (max(x, 0), max(y, 0)))

    def connect(self):
        chosen = self.tree.selection() if self.tree else ()
        if not chosen:
            messagebox.showinfo('Network', 'Choose a network first.', parent=self)
            return
        name = self.tree.item(chosen[0], 'text')
        security = self.tree.item(chosen[0], 'values')[0]
        secret = None
        if security not in ('open', ''):
            secret = simpledialog.askstring('Network', 'Password for %s' % name, show='*', parent=self)
            if secret is None:
                return
        code, text = connect_wifi(self.device, name, secret)
        if code:
            messagebox.showerror('Network', 'Could not connect to %s.\n\n%s' % (name, text.strip()[-300:]), parent=self)
        self.refresh()

    def disconnect(self):
        run(['iwctl', 'station', self.device, 'disconnect'])
        self.refresh()


if __name__ == '__main__':
    Network().mainloop()
