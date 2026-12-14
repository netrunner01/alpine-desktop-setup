"""Deterministic release assembly and explicit public-key pinning; no publication.

assemble packs the delivered files, render writes a public key and a label into
bootstrap.py, and make does both, signs the result with minisign and checks it.
"""
import argparse,hashlib,io,json,re,shutil,subprocess,tempfile,tarfile
from pathlib import Path
import bootstrap as b
from .distribution import validate_distribution

def source_manifest(root):
    return {name:hashlib.sha256((root/name).read_bytes()).hexdigest() for name in b.FILES}

def assemble(root,destination,release,expected,architecture='x86_64'):
    if source_manifest(root)!=expected:raise ValueError('Source differs from reviewed manifest')
    if not re.fullmatch(r'[a-zA-Z0-9][a-zA-Z0-9.-]{0,63}',release):raise ValueError('Invalid release')
    destination.mkdir(parents=True,exist_ok=False)
    members={name:(root/name).read_bytes() for name in b.FILES}
    if {n:hashlib.sha256(v).hexdigest() for n,v in members.items()}!=expected:raise ValueError('Source changed during assembly')
    members['RELEASE']=f'v3.24\n{architecture}\n{release}\n'.encode()
    buffer=io.BytesIO()
    with tarfile.open(fileobj=buffer,mode='w',format=tarfile.USTAR_FORMAT) as tf:
        for name,data in sorted(members.items()):
            info=tarfile.TarInfo(name);info.mode=0o644;info.size=len(data)
            tf.addfile(info,io.BytesIO(data))
    raw=buffer.getvalue()
    descriptor=dict(format='alpine-desktop-1',branch='v3.24',architecture=architecture,release=release,bundle='desktop.tar',sha256=hashlib.sha256(raw).hexdigest(),size=len(raw),entry='setup-{profile}.sh')
    b.parse_descriptor(b.canonical(descriptor));b.inspect_archive(raw,descriptor)
    (destination/'desktop.tar').write_bytes(raw)
    (destination/'release.json').write_bytes(b.canonical(descriptor))
    (destination/'source-manifest.json').write_bytes(b.canonical(expected))
    return descriptor

def render(template,destination,key,identity):
    import base64
    try:decoded=base64.b64decode(key,validate=True)
    except ValueError as exc:raise ValueError('Invalid Minisign public key') from exc
    if len(decoded)!=42 or decoded[:2]!=b'Ed':raise ValueError('Invalid Minisign public key')
    if identity not in ('TEST_ONLY','UNOFFICIAL','PRODUCTION'):raise ValueError('Explicit identity required')
    text=template.read_text(encoding='utf-8')
    text=text.replace('PUBLIC_KEY = None  # RELEASE_KEY','PUBLIC_KEY = '+repr(key)+'  # RELEASE_KEY')
    text=text.replace("IDENTITY = 'UNPROVISIONED'  # RELEASE_IDENTITY",'IDENTITY = '+repr(identity)+'  # RELEASE_IDENTITY')
    with destination.open('x',encoding='utf-8',newline='\n') as output:output.write(text)

def public_key(path):
    lines=path.read_text().splitlines()
    if len(lines)!=2 or not lines[0].startswith('untrusted comment: '):raise ValueError('Expected native public key file')
    return lines[1]

def make(root,output,release,identity,public,secret,minisign='minisign',architecture='x86_64'):
    """Write a signed, checked distribution folder for the ISO from the source in ROOT."""
    key=public_key(public)
    output.mkdir(parents=True,exist_ok=False)
    with tempfile.TemporaryDirectory() as temporary:
        folder=Path(temporary)/'release'
        assemble(root,folder,release,source_manifest(root),architecture)
        document,signature=str(folder/'release.json'),str(folder/'release.minisig')
        subprocess.run([minisign,'-S','-s',str(secret),'-m',document,'-x',signature,'-t',identity+' '+release],check=True,stdout=subprocess.DEVNULL)
        subprocess.run([minisign,'-V','-H','-q','-P',key,'-m',document,'-x',signature],check=True)
        render(root/'bootstrap.py',output/'bootstrap.py',key,identity)
        for name in ('release.json','release.minisig','desktop.tar'):shutil.copyfile(folder/name,output/name)
    return validate_distribution(output,root/'bootstrap.py')

def main():
    p=argparse.ArgumentParser(description=__doc__)
    sub=p.add_subparsers(dest='command',required=True)
    a=sub.add_parser('assemble');a.add_argument('--source',type=Path,required=True);a.add_argument('--manifest',type=Path,required=True);a.add_argument('--output',type=Path,required=True);a.add_argument('--release',required=True)
    a=sub.add_parser('render');a.add_argument('--template',type=Path,required=True);a.add_argument('--public-key',type=Path,required=True);a.add_argument('--output',type=Path,required=True);a.add_argument('--identity',choices=('TEST_ONLY','PRODUCTION'),required=True)
    a=sub.add_parser('make');a.add_argument('--source',type=Path,required=True);a.add_argument('--output',type=Path,required=True);a.add_argument('--release',required=True);a.add_argument('--identity',choices=('TEST_ONLY','UNOFFICIAL'),required=True);a.add_argument('--public-key',type=Path,required=True);a.add_argument('--secret-key',type=Path,required=True);a.add_argument('--minisign',default='minisign');a.add_argument('--architecture',choices=b.ARCHITECTURES,default='x86_64')
    args=p.parse_args()
    if args.command=='make':
        checked=make(args.source,args.output,args.release,args.identity,args.public_key,args.secret_key,args.minisign,args.architecture)
        print(json.dumps(dict(identity=checked['identity'],release=checked['descriptor']['release'],sha256=checked['descriptor']['sha256'])))
    elif args.command=='assemble':print(json.dumps(assemble(args.source,args.output,args.release,json.loads(args.manifest.read_text()))))
    else:
        render(args.template,args.output,public_key(args.public_key),args.identity)

if __name__=='__main__':main()
