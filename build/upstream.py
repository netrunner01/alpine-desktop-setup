"""Alpine's mkimage scripts: pinned by URL and SHA-256, fetched when needed.

This repository records where each script comes from and its hash
(alpine-mkimage.json) but does not carry the scripts: Alpine's aports
repository states no license for them.

    python3 -m build.upstream fetch FOLDER

downloads the missing scripts into FOLDER/scripts and checks every hash.
"""
import hashlib,json,sys,urllib.request
from pathlib import Path

MANIFEST=Path(__file__).resolve().parent/'alpine-mkimage.json'


def download(url):
    with urllib.request.urlopen(url,timeout=120) as response:
        return response.read()


def pinned_scripts(source,fetch=False,download=download,manifest=None,hint='python3 -m build.upstream fetch FOLDER'):
    """Return {file name: bytes} for the pinned scripts under SOURCE, each checked.

    A file already on disk is never replaced. A missing one is downloaded only
    when fetch is true, and is written only after its hash matches.
    """
    listed=json.loads((source/'manifest.json' if manifest is None else manifest).read_text())
    scripts={}
    for entry in listed['sources']:
        if not entry['path'].startswith('scripts/'):continue
        path=source/entry['path']
        if path.exists():
            raw=path.read_bytes()
            if hashlib.sha256(raw).hexdigest()!=entry['sha256']:
                raise ValueError('Pinned upstream source changed: '+entry['path'])
        elif not fetch:
            raise FileNotFoundError(f'{path} is not present. Download the pinned Alpine scripts with: {hint}')
        else:
            raw=download(entry['url'])
            if hashlib.sha256(raw).hexdigest()!=entry['sha256']:
                raise ValueError('Downloaded upstream source does not match its pinned hash: '+entry['path'])
            path.parent.mkdir(parents=True,exist_ok=True)
            path.write_bytes(raw)
        scripts[path.name]=raw
    return scripts


def main(arguments=None):
    arguments=sys.argv[1:] if arguments is None else arguments
    if len(arguments)!=2 or arguments[0]!='fetch':
        print('usage: python3 -m build.upstream fetch FOLDER',file=sys.stderr);raise SystemExit(2)
    folder=Path(arguments[1])
    try:
        for name in sorted(pinned_scripts(folder,fetch=True,manifest=MANIFEST)):print('verified',folder/'scripts'/name)
    except (ValueError,OSError) as error:
        print('FAIL:',error,file=sys.stderr);raise SystemExit(1)

if __name__=='__main__':main()
