#!/usr/bin/python3 -I
"""On-demand JWM preferences. Restore runs once per login and exits."""
import json
import os
from pathlib import Path
import re
import subprocess
import sys
import tempfile
import tkinter as tk
from tkinter import ttk, messagebox

CONFIG = Path(os.getenv('XDG_CONFIG_HOME') or Path.home() / '.config') / 'jwm'
SETTINGS = CONFIG / 'settings.json'
DISPLAY = CONFIG / 'display.json'


def command(*args):
    result = subprocess.run(args, text=True, capture_output=True, timeout=8)
    if result.returncode:
        raise ValueError(result.stderr.strip() or args[0] + ' failed')
    return result.stdout


def save(path, data):
    CONFIG.mkdir(mode=0o700, parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile(dir=CONFIG, mode='w', delete=False) as f:
        f.write(data)
    os.replace(f.name, path)


def read(path):
    try:
        obj = json.loads(path.read_text())
        if isinstance(obj, dict):
            return obj
    except (ValueError, OSError):
        pass
    return {}


def screen(text):
    # The safe preview supports one active, unrotated monitor.
    outputs = re.split(r'(?m)^(?=\S+ (?:dis)?connected\b)', text)
    active = [s for s in outputs if re.match(r'\S+ connected (?:primary )?\d+x\d+\+', s)]
    if len(active) != 1:
        raise ValueError('Select one active monitor in ARandR before changing scaling.')
    body = active[0]
    name = body.split()[0]
    if not re.search(r'\snormal\s\(', body.splitlines()[0]):
        raise ValueError('Use ARandR for rotated screens.')
    modes = re.findall(r'(?m)^  (\d+x\d+)\s+\(0x[0-9a-f]+\).*$', body)
    current = re.search(r'(?m)^  (\d+x\d+)\s+.*\*current', body)
    transform = re.search(r'Transform:\s+([\d.]+)', body)
    if not current or not transform or not float(transform[1]):
        raise ValueError('Could not read the display mode or scale.')
    return name, list(dict.fromkeys(modes)), current[1], round(100 / float(transform[1]))


def state():
    return screen(command('xrandr', '--current', '--verbose'))


def set_mode(output, mode, percent):
    if not 50 <= percent <= 250 or not re.fullmatch(r'\d+x\d+', mode):
        raise ValueError('Invalid resolution or scale.')
    _, _, current, scale = state()
    if (current, scale) == (mode, percent):
        return
    if current != mode:
        # Change physical mode first. Clear a previous transform only if needed.
        clear = ['--scale', '1x1'] if scale != 100 else []
        command('xrandr', '--output', output, '--mode', mode, *clear)
        scale = 100
    if percent != scale:
        factor = format(100 / percent, '.6f')
        command('xrandr', '--output', output, '--scale', factor + 'x' + factor)
    # Expose the desktop and visible windows without painting over the background.
    command('xrefresh', '-none')
    now = state()
    if (now[0], now[2], now[3]) != (output, mode, percent):
        raise ValueError('The display driver did not accept that mode and scale.')


def restore():
    saved = read(DISPLAY)
    if not saved:
        return
    output, modes, mode, scale = state()
    if output != saved.get('output') or saved.get('mode') not in modes:
        return
    try:
        set_mode(output, saved['mode'], int(saved['scale']))
    except (ValueError, OSError, subprocess.TimeoutExpired, KeyError, TypeError):
        set_mode(output, mode, scale)
        raise


def combo(frame, row, label, values, initial):
    ttk.Label(frame, text=label).grid(row=row, column=0, sticky='w', padx=6, pady=6)
    field = ttk.Combobox(frame, state='readonly', values=values, width=22)
    field.set(initial)
    field.grid(row=row, column=1, sticky='ew', padx=6, pady=6)
    return field


def preview(root, output, old_mode, old_scale, mode, scale):
    # Closing the dialog, timeout, an unsupported mode or a failed save reverts.
    kept = False
    try:
        set_mode(output, mode, scale)
        dialog = tk.Toplevel(root)
        dialog.title('Keep display settings?')
        dialog.transient(root)
        dialog.geometry('+30+30')
        label = ttk.Label(dialog, padding=14)
        label.pack()
        answer = tk.BooleanVar(value=False)

        def keep():
            answer.set(True)
            dialog.destroy()

        def tick(n):
            if n == 0:
                dialog.destroy()
                return
            label.config(text=f'Restoring previous settings in {n} seconds.')
            dialog.after(1000, tick, n - 1)

        ttk.Button(dialog, text='Keep settings', command=keep).pack(side='left', padx=12, pady=12)
        ttk.Button(dialog, text='Revert', command=dialog.destroy).pack(side='right', padx=12)
        dialog.bind('<Escape>', lambda e: dialog.destroy())
        dialog.grab_set()
        tick(15)
        root.wait_window(dialog)
        if answer.get():
            save(DISPLAY, json.dumps(dict(output=output, mode=mode, scale=scale)))
            kept = True
    finally:
        if not kept:
            set_mode(output, old_mode, old_scale)


def display(root):
    root.title('Display and scaling')
    panel = ttk.Frame(root, padding=12)
    panel.pack()
    output, modes, mode, scale = state()
    resolution = combo(panel, 0, 'Resolution', modes, mode)
    zoom = combo(panel, 1, 'Scale', ['75%', '100%', '110%', '125%', '150%', '175%', '200%'], f'{scale}%')

    def apply():
        name, available, old, previous = state()
        if name != output or resolution.get() not in available:
            raise ValueError('Display changed. Reopen settings.')
        preview(root, name, old, previous, resolution.get(), int(zoom.get()[:-1]))
        _, _, actual, percent = state()
        resolution.set(actual)
        zoom.set(f'{percent}%')

    ttk.Label(panel, text=output + '   •   Reverts after 15 seconds unless kept').grid(row=2, columnspan=2, pady=8)
    ttk.Button(panel, text='Close', command=root.destroy).grid(row=3, column=0)
    ttk.Button(panel, text='Apply', command=apply).grid(row=3, column=1)


def choices():
    themes = sorted(p.name for p in Path('/usr/share/themes').glob('*') if (p/'gtk-3.0').is_dir())
    icons = sorted(p.name for p in Path('/usr/share/icons').glob('*') if (p/'index.theme').is_file())
    layouts = sorted(p.name for p in Path('/usr/share/X11/xkb/symbols').glob('*')
                     if p.is_file() and re.fullmatch('[a-z]{2}', p.name))
    return {
        'Theme': list(dict.fromkeys(['Adwaita', 'Adwaita-dark'] + themes)),
        'Icons': list(dict.fromkeys(['mate', 'Adwaita'] + icons)),
        'Font': ['DejaVu Sans', 'DejaVu Serif', 'DejaVu Sans Mono'],
        'Font size': ['10', '9', '11', '12', '14', '16', '18'],
        'Keyboard layout': ['System default'] + layouts,
        'Key repeat': ['System default', 'Slow', 'Normal', 'Fast', 'Off'],
        'Mouse speed': ['System default', 'Slow', 'Normal', 'Fast'],
        'Mouse buttons': ['System default', 'Right handed', 'Left handed'],
    }


def input_settings(values):
    layout = values['Keyboard layout']
    if layout != 'System default':
        command('setxkbmap', '-layout', layout)
    repeat = values['Key repeat']
    if repeat == 'Off':
        command('xset', 'r', 'off')
    elif repeat != 'System default':
        command('xset', 'r', 'on')
        command('xset', 'r', 'rate', '500', {'Slow':'15', 'Normal':'25', 'Fast':'40'}[repeat])
    speed, hand = values['Mouse speed'], values['Mouse buttons']
    if speed == hand == 'System default':
        return
    for line in command('xinput', 'list', '--short').splitlines():
        match = re.search(r'id=(\d+).*slave\s+pointer', line)
        if not match or 'XTEST' in line:
            continue
        device = match[1]
        props = command('xinput', 'list-props', device)
        if 'libinput Accel Speed (' in props and speed != 'System default':
            command('xinput', 'set-prop', device, 'libinput Accel Speed',
                    {'Slow':'-0.5', 'Normal':'0', 'Fast':'0.5'}[speed])
        if 'libinput Left Handed Enabled (' in props and hand != 'System default':
            command('xinput', 'set-prop', device, 'libinput Left Handed Enabled',
                    '1' if hand == 'Left handed' else '0')


def preferences(root=None):
    options = choices()
    data = read(SETTINGS)
    values = {k: data[k] if data.get(k) in v else v[0] for k, v in options.items()}
    if root is None:
        if data:
            input_settings(values)
        return
    root.title('Appearance, mouse and keyboard')
    frame = ttk.Frame(root, padding=12)
    frame.pack()
    fields = {k: combo(frame, i, k, opts, values[k]) for i, (k, opts) in enumerate(options.items())}

    def apply():
        selected = {k: item.get() for k, item in fields.items()}
        input_settings(selected)
        save(CONFIG / 'xsettingsd.conf',
             'Net/ThemeName "{Theme}"\nNet/IconThemeName "{Icons}"\n'
             'Gtk/FontName "{Font} {Font size}"\nGtk/CursorThemeName "Adwaita"\n'.format(**selected))
        save(SETTINGS, json.dumps(selected))
        command('pkill', '-HUP', '-u', str(os.getuid()), '-x', 'xsettingsd')
        root.destroy()

    ttk.Label(frame, text='System defaults take effect at next login.').grid(row=8, columnspan=2, pady=8)
    ttk.Button(frame, text='Close', command=root.destroy).grid(row=9, column=0)
    ttk.Button(frame, text='Apply', command=apply).grid(row=9, column=1)


def main(action):
    if action == 'restore':
        for callback in (restore, preferences):
            try:
                callback()
            except (OSError, ValueError, subprocess.TimeoutExpired) as error:
                print(error, file=sys.stderr)
        return
    root = tk.Tk()
    root.report_callback_exception = lambda typ, err, tb: messagebox.showerror('Settings', str(err), parent=root)
    root.bind('<Escape>', lambda event: root.destroy())
    try:
        {'display': display, 'controls': preferences}[action](root)
    except (OSError, ValueError, subprocess.TimeoutExpired) as error:
        root.withdraw()
        messagebox.showerror('Settings', str(error), parent=root)
        return
    root.mainloop()


if __name__ == '__main__':
    main(sys.argv[1])
