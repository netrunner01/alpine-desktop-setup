"""Validate an ISO distribution without executing its Python source."""
import ast,hashlib
from pathlib import Path
import bootstrap as b

def validate_distribution(directory,template):
    required={'bootstrap.py','release.json','release.minisig','desktop.tar'}
    if {p.name for p in directory.iterdir()}!=required:raise ValueError('Unexpected distribution paths')
    if any(p.is_symlink() or not p.is_file() for p in directory.iterdir()):raise ValueError('Distribution must contain plain files')
    source=(directory/'bootstrap.py').read_text(encoding='utf-8');values={}
    for node in ast.parse(source).body:
        if isinstance(node,ast.Assign) and len(node.targets)==1 and isinstance(node.targets[0],ast.Name) and node.targets[0].id in ('PUBLIC_KEY','IDENTITY'):
            values[node.targets[0].id]=ast.literal_eval(node.value)
    if values.get('IDENTITY') not in ('TEST_ONLY','UNOFFICIAL','PRODUCTION') or not isinstance(values.get('PUBLIC_KEY'),str):raise ValueError('Only explicitly provisioned TEST_ONLY, UNOFFICIAL or PRODUCTION images authorized')
    expected=template.read_text(encoding='utf-8').replace('PUBLIC_KEY = None  # RELEASE_KEY','PUBLIC_KEY = '+repr(values['PUBLIC_KEY'])+'  # RELEASE_KEY').replace("IDENTITY = 'UNPROVISIONED'  # RELEASE_IDENTITY",'IDENTITY = '+repr(values['IDENTITY'])+'  # RELEASE_IDENTITY')
    if source!=expected:raise ValueError('Untrusted bootstrap customization')
    descriptor=b.parse_descriptor((directory/'release.json').read_bytes())
    payload=(directory/'desktop.tar').read_bytes()
    if len(payload)!=descriptor['size'] or hashlib.sha256(payload).hexdigest()!=descriptor['sha256']:raise ValueError('Embedded payload mismatch')
    b.inspect_archive(payload,descriptor)
    return dict(identity=values['IDENTITY'],public_key=values['PUBLIC_KEY'],descriptor=descriptor,files={name:hashlib.sha256((directory/name).read_bytes()).hexdigest() for name in sorted(required)},signature='UNVERIFIED: native minisign verification required before build')
