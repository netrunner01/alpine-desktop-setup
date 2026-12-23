#!/usr/bin/python3 -I
"""JWM Ultralight: the volume window behind the speaker button.

Runs only while open. It drives ALSA's own mixer through amixer: one slider
for the main playback control, a mute switch and a test tone. No sound server
is involved. Escape or Close ends it.
"""
import re
import subprocess
import tkinter as tk
from tkinter import ttk, messagebox

CONTROLS = ('Master', 'PCM', 'Speaker', 'Headphone')


def amixer(*args):
    try:
        return subprocess.run(['amixer', '-M'] + list(args), capture_output=True, text=True, timeout=5).stdout
    except (OSError, subprocess.TimeoutExpired):
        return ''


def playback_control():
    """The first control from CONTROLS that the default card has with a playback volume."""
    listed = re.findall(r"Simple mixer control '([^']+)',0", amixer('scontrols'))
    for name in CONTROLS:
        if name in listed and 'pvolume' in amixer('sget', name):
            return name
    for name in listed:
        if 'pvolume' in amixer('sget', name):
            return name
    return None


def state(control):
    """(percent, muted) of a control, read from amixer's first channel line."""
    text = amixer('sget', control)
    level = re.search(r'\[(\d+)%\]', text)
    switch = re.search(r'\[(on|off)\]', text)
    return (int(level.group(1)) if level else 0), (switch is not None and switch.group(1) == 'off')


class Volume(tk.Tk):
    def __init__(self):
        super().__init__()
        self.title('Volume')
        self.resizable(False, False)
        style = ttk.Style(self)
        if 'clam' in style.theme_names():
            style.theme_use('clam')
        self.option_add('*Font', ('DejaVu Sans', 11))
        self.control = playback_control()
        body = ttk.Frame(self, padding=14)
        body.grid()
        if self.control is None:
            ttk.Label(body, text='No sound card with a volume control was found.').grid(pady=8)
            ttk.Button(body, text='Close', command=self.destroy).grid()
        else:
            level, muted = state(self.control)
            self.level = tk.IntVar(value=level)
            self.muted = tk.BooleanVar(value=muted)
            self.shown = ttk.Label(body, width=5, anchor='e')
            ttk.Label(body, text='Volume').grid(row=0, column=0, sticky='w')
            self.shown.grid(row=0, column=2, sticky='e')
            ttk.Scale(body, from_=0, to=100, length=260, variable=self.level,
                      command=self.moved).grid(row=1, column=0, columnspan=3, pady=8)
            ttk.Checkbutton(body, text='Mute', variable=self.muted, command=self.mute).grid(row=2, column=0, sticky='w')
            ttk.Button(body, text='Test sound', command=self.test).grid(row=2, column=1, padx=6)
            ttk.Button(body, text='Close', command=self.destroy).grid(row=2, column=2, sticky='e')
            self.show()
        self.bind('<Escape>', lambda event: self.destroy())
        self.place_near_tray()

    def place_near_tray(self):
        self.update_idletasks()
        x = self.winfo_screenwidth() - self.winfo_reqwidth() - 20
        y = self.winfo_screenheight() - self.winfo_reqheight() - 70
        self.geometry('+%d+%d' % (max(x, 0), max(y, 0)))

    def show(self):
        self.shown.configure(text='%d%%' % self.level.get())

    def moved(self, _value):
        amixer('-q', 'sset', self.control, '%d%%' % self.level.get())
        self.show()

    def mute(self):
        amixer('-q', 'sset', self.control, 'mute' if self.muted.get() else 'unmute')

    def test(self):
        if getattr(self, 'player', None) and self.player.poll() is None:
            return
        try:
            self.player = subprocess.Popen(
                ['aplay', '-q', '-t', 'raw', '-f', 'S16_LE', '-r', '48000', '-c', '2'],
                stdin=subprocess.PIPE)
            self.player.stdin.write(tone())
            self.player.stdin.close()
            self.after(100, self.check_player)
        except OSError as error:
            messagebox.showerror('Test sound', str(error), parent=self)

    def check_player(self):
        if self.player.poll() is None:
            self.after(100, self.check_player)
        elif self.player.returncode:
            messagebox.showerror('Test sound', 'ALSA could not play the tone.', parent=self)


def tone():
    """One 400 ms A4 tone. Both channels start together with a 20 ms fade."""
    import math
    import struct
    frames = bytearray()
    for i in range(19200):
        envelope = min(i, 19199 - i, 960) / 960
        sample = round(6400 * envelope * math.sin(2 * math.pi * 440 * i / 48000))
        frames.extend(struct.pack('<hh', sample, sample))
    return frames


if __name__ == '__main__':
    Volume().mainloop()
