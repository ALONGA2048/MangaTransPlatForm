"""Package code only from a verified migration release, excluding library snapshots."""
from pathlib import Path
from hashlib import sha256
import tempfile,sys,tarfile,shutil
kit=Path(__file__).resolve().parent
source=Path(sys.argv[1])
out=Path(sys.argv[2])
out.parent.mkdir(parents=True,exist_ok=True)
expected={row.split()[1]:row.split()[0] for row in (source/'SHA256SUMS').read_text().splitlines()}
with tempfile.TemporaryDirectory() as tmp:
    stage=Path(tmp)
    for name in ('workbench.tar.gz','cotrans-update.tar.gz'):
        assert sha256((source/name).read_bytes()).hexdigest()==expected[name]
        shutil.copyfile(source/name,stage/name)
    for name in ('stage-existing.sh','update-existing.sh'):
        (stage/name).write_bytes((kit/name).read_bytes().replace(b'\r\n',b'\n'))
    (stage/'SHA256SUMS').write_text(''.join(f'{sha256(p.read_bytes()).hexdigest()}  {p.name}\n' for p in sorted(stage.iterdir())),encoding='ascii',newline='\n')
    with tarfile.open(out,'w:gz',format=tarfile.USTAR_FORMAT) as tar:
        for f in stage.iterdir():
            tar.add(f,arcname=f.name)
    with tarfile.open(out) as tar:
        assert set(tar.getnames())=={f.name for f in stage.iterdir()}
        for n in tar.getnames():
            assert tar.extractfile(n).read()==(stage/n).read_bytes()
print(out, sha256(out.read_bytes()).hexdigest())
