#!/usr/bin/python3 -I
"""Trusted entry TEMPLATE. Render with an authorized key; never fetch-and-execute.

Invoke with /usr/bin/python3 -I /trusted/bootstrap.py. No production key is
provisioned in this repository. Offline authenticates delivery, not APK availability.
"""
import argparse
import contextlib
import hashlib
import io
import json
import os
from pathlib import Path
import re
import shutil
import signal
import stat
import subprocess
import tarfile
import tempfile
from urllib.parse import urlsplit

PUBLIC_KEY = 'RWRcedujWiUbF/iQpOflJ2owm9rdIGYSfqsQIoUj1lz0XpFzZj2jM8SI'  # RELEASE_KEY
IDENTITY = 'TEST_ONLY'  # RELEASE_IDENTITY
VERSION = '3.1.0'  # PROJECT_VERSION
# A release is made for one of these; main() refuses one made for another machine.
ARCHITECTURES = ('x86_64','x86')
FILES = ('setup-xfce.sh','setup-lxqt.sh','setup-openbox.sh','setup-mate.sh','setup-jwm.sh',
         'modules/jwm64.sh','modules/jwm64.jwmrc','modules/jwm64-settings.py',
         'modules/jwm64-volume.py','modules/jwm64-network.py', 'modules/jwm64-wifi.py',
         'modules/jwm.sh','modules/jwm-autostart.sh','modules/jwm-system.jwmrc',
         'modules/jwm-ultralight.desktop','modules/jwm-wallpaper.sh','modules/jwm-wallpaper-action.desktop',
         'modules/jwm-applications.menu','modules/jwm-display.sh','modules/jwm-archiver.sh',
         'modules/audio.sh','modules/desktop.sh','modules/memory.sh',
         'modules/network.sh','modules/network-interfaces.awk','modules/storage.sh',
         'modules/openbox.sh','modules/openbox-autostart.sh','modules/openbox-menu.xml',
         'modules/openbox-appmenu.py',
         'modules/openbox-lite.desktop','modules/lxqt-completed.desktop',
         'modules/software.sh','modules/software.py','modules/software-helper.sh')
LIMIT = 2 * 1024 * 1024
ENV = {'PATH':'/usr/sbin:/usr/bin:/sbin:/bin','LC_ALL':'C'}

def canonical(data):
    return (json.dumps(data,sort_keys=True,separators=(',',':'),ensure_ascii=True)+'\n').encode('ascii')

def parse_descriptor(raw):
    if len(raw)>4096:raise ValueError('Descriptor too large')
    def unique(pairs):
        result={}
        for key,value in pairs:
            if key in result:raise ValueError('Duplicate descriptor field')
            result[key]=value
        return result
    try:d=json.loads(raw.decode('ascii'),object_pairs_hook=unique)
    except (UnicodeError,json.JSONDecodeError) as exc:raise ValueError('Malformed descriptor') from exc
    expected={'format','branch','architecture','release','bundle','sha256','size','entry'}
    if not isinstance(d,dict) or set(d)!=expected or canonical(d)!=raw:raise ValueError('Noncanonical descriptor')
    if (d['format'],d['branch'],d['bundle'],d['entry']) != ('alpine-desktop-1','v3.24','desktop.tar','setup-{profile}.sh') or d['architecture'] not in ARCHITECTURES:raise ValueError('Unsupported release compatibility')
    if not isinstance(d['release'],str) or not re.fullmatch(r'[a-zA-Z0-9][a-zA-Z0-9.-]{0,63}',d['release']):raise ValueError('Invalid release identity')
    if not isinstance(d['sha256'],str) or not re.fullmatch('[a-f0-9]{64}',d['sha256']):raise ValueError('Invalid SHA256')
    if type(d['size']) is not int or not 1024<=d['size']<=LIMIT:raise ValueError('Invalid bundle length')
    return d

def check_platform(release,arch):
    if not re.fullmatch(r'3\.24\.[0-9]+',release) or arch not in ARCHITECTURES:raise ValueError('Requires Alpine v3.24 stable x86_64 or x86')

def read_regular(path,limit):
    fd=os.open(path,os.O_RDONLY|os.O_NOFOLLOW|os.O_NONBLOCK)
    with os.fdopen(fd,'rb') as source:
        if not stat.S_ISREG(os.fstat(source.fileno()).st_mode):raise ValueError('Expected regular input')
        data=source.read(limit+1)
    if len(data)>limit:raise ValueError('Input exceeds bound')
    return data

def inspect_archive(raw,descriptor):
    if len(raw)>LIMIT or len(raw)%512:raise ValueError('Invalid archive length')
    members={};offset=0
    try:
        with tarfile.open(fileobj=io.BytesIO(raw),mode='r:') as tf:
            for entry in tf:
                if entry.offset!=offset or entry.offset_data!=offset+512:raise ValueError('Archive extension header rejected')
                header=raw[offset:offset+512]
                if header[257:265]!=b'ustar\x0000':raise ValueError('Only POSIX USTAR accepted')
                if entry.name not in FILES+('RELEASE',) or entry.name in members:raise ValueError('Unexpected or duplicate path')
                if entry.type!=tarfile.REGTYPE or entry.linkname or entry.pax_headers:raise ValueError('Only plain regular files accepted')
                if entry.mode!=0o644 or entry.uid or entry.gid or entry.uname or entry.gname or entry.devmajor or entry.devminor:raise ValueError('Unsafe archive metadata')
                if not 0<entry.size<=256*1024:raise ValueError('Invalid member size')
                data=tf.extractfile(entry).read()
                if len(data)!=entry.size:raise ValueError('Truncated member')
                members[entry.name]=data
                end=offset+512+entry.size;offset=(end+511)//512*512
                if any(raw[end:offset]):raise ValueError('Nonzero member padding')
    except (tarfile.TarError,EOFError) as exc:raise ValueError('Malformed archive') from exc
    if set(members)!=set(FILES+('RELEASE',)):raise ValueError('Incomplete archive inventory')
    if len(raw)-offset<1024 or any(raw[offset:]):raise ValueError('Invalid archive trailer')
    if members['RELEASE']!=f"v3.24\n{descriptor['architecture']}\n{descriptor['release']}\n".encode():raise ValueError('Bundle identity mismatch')
    return members

def emit(stage,**fields):
    print(json.dumps(dict(stage=stage,**fields),sort_keys=True),flush=True)

def verify(directory):
    if not PUBLIC_KEY:raise ValueError('Production signing identity is not provisioned')
    signature=read_regular(directory/'release.minisig',2048)
    # -H rejects legacy signatures; no untrusted comment is used as policy.
    result=subprocess.run(['/usr/bin/minisign','-V','-H','-q','-P',PUBLIC_KEY,
                           '-m',str(directory/'release.json'),'-x',str(directory/'release.minisig')],
                          env=ENV,stdout=subprocess.PIPE,stderr=subprocess.PIPE,timeout=15)
    if result.returncode:raise ValueError('Descriptor authentication failed')
    raw=read_regular(directory/'release.json',4096)
    d=parse_descriptor(raw)
    emit('authentication',status='PASS',identity=IDENTITY,descriptor_sha256=hashlib.sha256(raw).hexdigest(),signature_sha256=hashlib.sha256(signature).hexdigest())
    return d

def download(url,destination,limit):
    parsed=urlsplit(url)
    if parsed.scheme!='https' or not parsed.hostname or parsed.username or parsed.password or parsed.query or parsed.fragment:raise ValueError('Only explicit HTTPS artifact URLs accepted')
    # Disable curl config, proxies, redirects and environment CA overrides.
    command=['/usr/bin/curl','-q','--fail','--silent','--show-error','--proto','=https',
             '--noproxy','*','--connect-timeout','10','--max-time','60','--max-filesize',str(limit),
             '--output',str(destination),'--write-out','%{http_code}',url]
    result=subprocess.run(command,env=ENV,stdout=subprocess.PIPE,stderr=subprocess.PIPE,timeout=65)
    if result.returncode or result.stdout!=b'200':raise ValueError('HTTPS acquisition failed; no automatic fallback')
    data=read_regular(destination,limit)
    return data

@contextlib.contextmanager
def workspace():
    # Fixed root-owned sticky /tmp; TMPDIR is never consulted. Sticky ownership
    # prevents another UID replacing the exclusively created directory/lock.
    parent=Path('/tmp');info=parent.lstat()
    if not stat.S_ISDIR(info.st_mode) or info.st_uid!=0 or not info.st_mode & stat.S_ISVTX:raise ValueError('Unsafe temporary parent')
    lock=parent/f'alpine-desktop-bootstrap-{os.getuid()}.lock'
    os.mkdir(lock,0o700)  # Existing locks, including symlinks, always refuse.
    try:
        with tempfile.TemporaryDirectory(prefix='alpine-desktop-',dir=lock) as name:
            yield Path(name)
    finally:lock.rmdir()  # Only our successfully created lock; never stale removal.

def extract(members,destination):
    destination.mkdir(mode=0o700)
    (destination/'modules').mkdir(mode=0o700)
    for name,data in members.items():
        with (destination/name).open('xb') as output:output.write(data)
        (destination/name).chmod(0o600)
    expected=set(members)|{'modules'}
    if {p.relative_to(destination).as_posix() for p in destination.rglob('*')}!=expected:raise ValueError('Extracted inventory mismatch')
    for name,data in members.items():
        path=destination/name;info=path.lstat()
        if not stat.S_ISREG(info.st_mode) or info.st_uid!=os.getuid() or stat.S_IMODE(info.st_mode)!=0o600 or read_regular(path,256*1024)!=data:raise ValueError('Extracted tree changed')

def handoff(command,tree,env):
    interrupted=[]
    signals=(signal.SIGTERM,signal.SIGHUP,signal.SIGINT)
    previous={sig:signal.getsignal(sig) for sig in signals}
    try:
        for sig in signals:signal.signal(sig,lambda signum,frame:interrupted.append(signum))
        child=subprocess.Popen(command,cwd=tree,env=env)
        code=child.wait()
    finally:
        for sig,handler in previous.items():signal.signal(sig,handler)
    if interrupted:raise InterruptedError('Interrupted handoff; approved child finished before cleanup')
    return code

def main():
    parser=argparse.ArgumentParser(description=__doc__)
    source=parser.add_mutually_exclusive_group(required=True)
    source.add_argument('--offline',type=Path);source.add_argument('--url')
    parser.add_argument('--profile',required=True,choices=('xfce','lxqt','openbox','mate','jwm'))
    parser.add_argument('--action',choices=('inspect','configure','verify'),default='inspect')
    parser.add_argument('--interface',default='eth0')
    args=parser.parse_args()
    if not re.fullmatch(r'[a-zA-Z0-9][a-zA-Z0-9_.-]{0,14}',args.interface) or args.interface=='lo':raise ValueError('Invalid interface')
    if not PUBLIC_KEY:raise ValueError('Production signing identity is not provisioned')
    release=read_regular('/etc/alpine-release',128).decode('ascii').strip()
    arch=subprocess.check_output(['/sbin/apk','--print-arch'],env=ENV,text=True,timeout=10).strip()
    check_platform(release,arch)
    emit('platform',release=release,architecture=arch,uid=os.getuid(),profile=args.profile)
    os.umask(0o077)
    for sig in (signal.SIGTERM,signal.SIGHUP,signal.SIGINT):signal.signal(sig,lambda signum,frame: (_ for _ in ()).throw(InterruptedError('Bootstrap interrupted')))
    with workspace() as work:
        for name,limit in [('release.json',4096),('release.minisig',2048)]:
            data=read_regular(args.offline/name,limit) if args.offline else download(args.url.rstrip('/')+'/'+name,work/name,limit)
            (work/name).write_bytes(data)
        descriptor=verify(work)
        if descriptor['architecture']!=arch:raise ValueError('This release was made for '+descriptor['architecture']+', not '+arch)
        payload=read_regular(args.offline/'desktop.tar',descriptor['size']) if args.offline else download(args.url.rstrip('/')+'/desktop.tar',work/'desktop.tar',descriptor['size'])
        if len(payload)!=descriptor['size'] or hashlib.sha256(payload).hexdigest()!=descriptor['sha256']:raise ValueError('Bundle size/SHA256 mismatch')
        emit('payload',status='PASS',sha256=descriptor['sha256'],size=len(payload),source='offline' if args.offline else 'online')
        members=inspect_archive(payload,descriptor)
        tree=work/'verified';extract(members,tree)
        emit('extraction',status='PASS',inventory={name:hashlib.sha256(data).hexdigest() for name,data in members.items()})
        entry=tree/f'setup-{args.profile}.sh'
        env=dict(ENV)
        # Preserve genuine caller session only; do not fabricate one or inherit
        # shell startup, loader, Python, proxy or tool override variables.
        import pwd
        env.update(HOME=pwd.getpwuid(os.getuid()).pw_dir,USER=pwd.getpwuid(os.getuid()).pw_name)
        if os.getuid()!=0:
            for key in ('DISPLAY','XAUTHORITY','XDG_SESSION_ID','XDG_RUNTIME_DIR','DBUS_SESSION_BUS_ADDRESS','XDG_CURRENT_DESKTOP','DESKTOP_SESSION','XDG_CONFIG_HOME'):
                if key in os.environ:env[key]=os.environ[key]
        emit('handoff',authenticated=True,verified=True,identity=IDENTITY,entry=entry.name,action=args.action,uid=os.getuid())
        code=handoff(['/bin/sh',str(entry),args.action,args.interface],tree,env)
        emit('outcome',exit_status=code,action_status='UNVERIFIED' if code==42 else 'PASS' if code==0 else 'FAIL',readiness='UNVERIFIED',scope='requested action only; no automatic network activation or reboot')
        return code

if __name__=='__main__':
    try:raise SystemExit(main())
    except (ValueError,OSError,subprocess.SubprocessError) as error:
        emit('rejected',status='FAIL',reason=str(error));raise SystemExit(1)
