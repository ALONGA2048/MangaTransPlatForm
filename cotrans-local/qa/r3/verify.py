"""Check freeze, deployed-source identity, code package and README checksum."""
import io,tarfile,hashlib,sys
from pathlib import Path
q=Path(__file__).resolve().parent
root=q.parents[1]
def sha(p):return hashlib.sha256(p.read_bytes()).hexdigest()
for name in ('frozen.sha256','locked.sha256'):
    for row in (q/name).read_text().splitlines():
        digest,relative=row.split('  ')
        assert sha(q/relative.replace(chr(92),'/'))==digest.lower(),relative
    print(name,'verified')
bundle=root/'release/hymt-code.tar.gz'
tag=sha(bundle)
assert tag in (root.parent/'AWS-HyMT.md').read_text(encoding='utf8')
expected=root/'local-app/manga_translator/translators/hymt_local.py'
assert sha(expected)==sha(q/('candidate.py' if '--adopt' in sys.argv else 'previous/hymt_local.py'))
with tarfile.open(bundle) as f:
    assert set(f.getnames())=={'stage-existing.sh','update-existing.sh','SHA256SUMS','workbench.tar.gz','cotrans-update.tar.gz'}
    for line in f.extractfile('SHA256SUMS').read().decode().splitlines():
        digest,path=line.split('  ')
        data=f.extractfile(path).read()
        assert hashlib.sha256(data).hexdigest()==digest
        if path.endswith('.sh'):assert data==(root/'migration'/path).read_bytes()
        if path=='cotrans-update.tar.gz':
            with tarfile.open(fileobj=io.BytesIO(data)) as worker:
                assert worker.extractfile('cotrans-update/app/manga_translator/translators/hymt_local.py').read()==expected.read_bytes()
                assert not any(n.endswith(('.gguf','.env','.sqlite3')) for n in worker.getnames())
        print(path,digest)
print('release',tag,'translator',sha(expected))
