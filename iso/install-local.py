"""Explicitly copy an already trusted media distribution after native installation.
Requires native prerequisites. Does not install packages or touch any disk layout.
"""
import hashlib,importlib.util,os,shutil,stat,subprocess,sys,tempfile
from pathlib import Path

def main():
    if os.getuid()!=0:raise ValueError('Run this explicit copy operation as root')
    source=Path(__file__).resolve().parent
    expected={'bootstrap.py','release.json','release.minisig','desktop.tar','desktop-media.sh','recon.py','install-local.py','README.txt'}
    if {p.name for p in source.iterdir()}!=expected or any(p.is_symlink() or not p.is_file() for p in source.iterdir()):raise ValueError('Unexpected media distribution contents')
    # This helper and bootstrap are trusted through the initial ISO identity, not
    # merely because they are on a mounted filesystem. bootstrap.py owns payload verification.
    spec=importlib.util.spec_from_file_location('trusted_media_bootstrap',source/'bootstrap.py');b=importlib.util.module_from_spec(spec);spec.loader.exec_module(b)
    if b.IDENTITY not in ('TEST_ONLY','UNOFFICIAL','PRODUCTION'):raise ValueError('Only TEST_ONLY, UNOFFICIAL and PRODUCTION distributions are accepted')
    arch=subprocess.check_output(['/sbin/apk','--print-arch'],text=True).strip()
    b.check_platform(Path('/etc/alpine-release').read_text().strip(),arch)
    with b.workspace() as work:
        for name in ('release.json','release.minisig','desktop.tar'):(work/name).write_bytes(b.read_regular(source/name,b.LIMIT))
        descriptor=b.verify(work);raw=(work/'desktop.tar').read_bytes()
        if len(raw)!=descriptor['size'] or hashlib.sha256(raw).hexdigest()!=descriptor['sha256']:raise ValueError('Payload digest mismatch')
        b.inspect_archive(raw,descriptor)
        target=Path('/opt/alpine-desktop')
        if Path('/opt').is_symlink() or target.is_symlink():raise ValueError('Unsafe installation path')
        if Path('/opt').exists() and (Path('/opt').stat().st_uid!=0 or Path('/opt').stat().st_mode & 0o022):raise ValueError('Untrusted installation parent')
        if target.exists():
            if target.stat().st_uid!=0 or target.stat().st_mode & 0o022:raise ValueError('Untrusted existing distribution directory')
            if not target.is_dir() or {p.name for p in target.iterdir()}!=expected:raise ValueError('Existing custom distribution preserved')
            if any(p.is_symlink() or not p.is_file() or p.stat().st_uid!=0 or p.stat().st_mode & 0o022 or p.read_bytes()!=(source/p.name).read_bytes() for p in target.iterdir()):raise ValueError('Existing custom distribution preserved')
        else:
            # Private sibling staging, atomic rename; no overwrite or permanent service.
            Path('/opt').mkdir(exist_ok=True)
            with tempfile.TemporaryDirectory(prefix='.desktop-stage-',dir='/opt') as temporary:
                staging=Path(temporary)/'release';staging.mkdir(mode=0o755)
                for name in expected:
                    path=staging/name;path.write_bytes((source/name).read_bytes());path.chmod(0o644)
                staging.rename(target)
    print('PASS: verified '+b.IDENTITY+' distribution available at /opt/alpine-desktop')
    print('Invoke: sh /opt/alpine-desktop/desktop-media.sh offline PROFILE ACTION [INTERFACE]')
    print('UNVERIFIED: this copies delivery files; it does not install or qualify a desktop')

if __name__=='__main__':
    try:main()
    except (ValueError,OSError,subprocess.SubprocessError) as exc:print('FAIL:',exc,file=sys.stderr);raise SystemExit(1)
