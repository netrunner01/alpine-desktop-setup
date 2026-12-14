import hashlib,io,json,tarfile,tempfile,unittest
from pathlib import Path
import bootstrap as b
from build.release import assemble,source_manifest

class BootstrapTests(unittest.TestCase):
    def descriptor(self,**changes):
        d=dict(format='alpine-desktop-1',branch='v3.24',architecture='x86_64',release='test-1',bundle='desktop.tar',sha256='a'*64,size=10240,entry='setup-{profile}.sh')
        d.update(changes);return (json.dumps(d,sort_keys=True,separators=(',',':'))+'\n').encode()
    def test_descriptor_strict(self):
        self.assertEqual(b.parse_descriptor(self.descriptor())['branch'],'v3.24')
        for change in [dict(branch='edge'),dict(branch='v3.23'),dict(architecture='aarch64'),dict(size=True),dict(size=0),dict(sha256='G'*64),dict(bundle='../x'),dict(entry='/bin/sh'),dict(extra='x'),dict(format='2')]:
            with self.subTest(change=change),self.assertRaises(ValueError):b.parse_descriptor(self.descriptor(**change))
        with self.assertRaises(ValueError):b.parse_descriptor(b'{"format":"a","format":"b"}\n')
        with self.assertRaises(ValueError):b.parse_descriptor(self.descriptor().replace(b'\n',b'\r\n'))
    def archive(self,alter=None):
        out=io.BytesIO()
        with tarfile.open(fileobj=out,mode='w',format=tarfile.USTAR_FORMAT) as tf:
            for name in b.FILES+('RELEASE',):
                data=b'v3.24\nx86_64\ntest-1\n' if name=='RELEASE' else b'echo safe\n'
                t=tarfile.TarInfo(name);t.size=len(data);t.mode=0o644
                if alter and name==b.FILES[0]:alter(t)
                tf.addfile(t,io.BytesIO(data) if t.isreg() else None)
        return out.getvalue()
    def test_archive_structure(self):
        good=self.archive();d=b.parse_descriptor(self.descriptor(size=len(good),sha256=hashlib.sha256(good).hexdigest()))
        self.assertEqual(set(b.inspect_archive(good,d)),set(b.FILES+('RELEASE',)))
        mutations=[lambda t:setattr(t,'name','/escape'),lambda t:setattr(t,'name','../escape'),lambda t:setattr(t,'mode',0o4755),lambda t:setattr(t,'uid',1000)]
        mutations += [lambda t,kind=k:setattr(t,'type',kind) for k in (tarfile.SYMTYPE,tarfile.LNKTYPE,tarfile.FIFOTYPE,tarfile.CHRTYPE)]
        for mutate in mutations:
            with self.assertRaises(ValueError):b.inspect_archive(self.archive(mutate),d)
        with self.assertRaises(ValueError):b.inspect_archive(good[:800],d)
    def test_platform(self):
        for release,arch in [('3.23.1','x86_64'),('edge','x86_64'),('3.24.0_rc1','x86_64'),('3.24.1','aarch64')]:
            with self.assertRaises(ValueError):b.check_platform(release,arch)
        b.check_platform('3.24.3','x86_64')
        b.check_platform('3.24.3','x86')
    def test_a_release_names_one_architecture_and_its_bundle_must_agree(self):
        # 32-bit x86 spike: the signed descriptor and the bundle both carry the architecture.
        self.assertEqual(b.parse_descriptor(self.descriptor(architecture='x86'))['architecture'],'x86')
        good=self.archive()
        for architecture,accepted in (('x86_64',True),('x86',False)):
            d=b.parse_descriptor(self.descriptor(architecture=architecture,size=len(good),sha256=hashlib.sha256(good).hexdigest()))
            if accepted:b.inspect_archive(good,d)
            else:
                with self.assertRaises(ValueError):b.inspect_archive(good,d)
        root=Path(__file__).resolve().parents[1]
        with tempfile.TemporaryDirectory() as directory:
            directory=Path(directory);manifest=source_manifest(root)
            made=assemble(root,directory/'x86','test-1',manifest,'x86')
            self.assertEqual(made['architecture'],'x86')
            self.assertEqual(assemble(root,directory/'default','test-1',manifest)['architecture'],'x86_64')
            self.assertNotEqual(made['sha256'],b.parse_descriptor((directory/'default/release.json').read_bytes())['sha256'])
            members=b.inspect_archive((directory/'x86/desktop.tar').read_bytes(),made)
            self.assertEqual(members['RELEASE'],b'v3.24\nx86\ntest-1\n')
    def test_a_release_for_another_architecture_is_refused_before_its_bundle_is_read(self):
        source=(Path(__file__).resolve().parents[1]/'bootstrap.py').read_text()
        check=source.index("if descriptor['architecture']!=arch:raise ValueError")
        self.assertLess(source.index('descriptor=verify(work)'),check)
        self.assertLess(check,source.index("payload=read_regular(args.offline/'desktop.tar'"))
    def test_reproducible_source_bound_assembly(self):
        root=Path(__file__).resolve().parents[1]
        with tempfile.TemporaryDirectory() as directory:
            directory=Path(directory);manifest=source_manifest(root)
            first=assemble(root,directory/'a','test-1',manifest)
            second=assemble(root,directory/'b','test-1',manifest)
            self.assertEqual(first,second)
            self.assertEqual((directory/'a/desktop.tar').read_bytes(),(directory/'b/desktop.tar').read_bytes())
            manifest[b.FILES[0]]='0'*64
            with self.assertRaises(ValueError):assemble(root,directory/'c','test-1',manifest)
    def test_production_template_has_no_test_default(self):
        self.assertIsNone(b.PUBLIC_KEY)
        self.assertEqual(b.IDENTITY,'UNPROVISIONED')
    def test_noncanonical_and_duplicate_fields(self):
        raw=self.descriptor()
        for bad in [raw.replace(b'"size":10240',b'"size":10240,"size":10240'),raw.replace(b':',b': ',1),b'\xef\xbb\xbf'+raw,raw.replace(b'"release":"test-1"',b'"release":"../bad"')]:
            with self.assertRaises(ValueError):b.parse_descriptor(bad)
        missing=json.loads(raw);missing.pop('sha256')
        with self.assertRaises(ValueError):b.parse_descriptor(b.canonical(missing))
    def test_archive_identity_and_padding(self):
        raw=self.archive();d=b.parse_descriptor(self.descriptor())
        d['release']='other'
        with self.assertRaises(ValueError):b.inspect_archive(raw,d)
        d['release']='test-1'
        with self.assertRaises(ValueError):b.inspect_archive(raw[:-1]+b'x',d)

if __name__=='__main__':unittest.main()
