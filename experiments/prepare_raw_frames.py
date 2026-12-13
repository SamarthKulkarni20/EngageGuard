"""Inspect or package only the existing train/validation extracted frames."""
import argparse, csv, hashlib, json, re, zipfile
from pathlib import Path, PureWindowsPath


def scan(root):
    rows=[]; groups={}; ids={}; total=0
    for split, expected in [('train',5358),('validation',1429)]:
        with (root/split/'manifest.csv').open(encoding='utf-8-sig',newline='') as f:
            manifest=list(csv.DictReader(f))
        if len(manifest)!=expected: raise ValueError(f'{split}: unexpected clip count {len(manifest)}')
        groups[split]=set(); ids[split]=set(); counts=[0]*4; size=0; frames=0
        for i,r in enumerate(manifest):
            clip=PureWindowsPath(r['clip_id']).stem; video=PureWindowsPath(r['video_path'])
            subject=video.parent.parent.name
            if not (re.fullmatch(r'\d{6}',subject) and clip.startswith(subject) and video.stem==clip and video.parent.name==clip):
                raise ValueError(f'{split}: unverified subject folder for row {i}')
            if clip in ids[split]: raise ValueError('Duplicate clip')
            ids[split].add(clip); groups[split].add(subject)
            y=int(r['engagement']); paths=sorted(Path(r['frame_dir']).glob('frame_*.jpg'))
            if y not in range(4) or len(paths)!=int(r['frame_count']) or not 1<=len(paths)<=8:
                raise ValueError(f'{split}: invalid label or frame count for row {i}')
            counts[y]+=1; frames+=len(paths); size+=sum(p.stat().st_size for p in paths)
            rows.append((split,f'{split}_{i:05d}',subject,y,paths))
        total+=size
        print(f'{split}: clips={len(manifest)}, subjects={len(groups[split])}, frames={frames}, classes={counts}, JPEG bytes={size}, MiB={size/2**20:.2f}')
    if groups['train']&groups['validation'] or ids['train']&ids['validation']: raise ValueError('Split overlap')
    print(f'Total JPEG size: {total/2**30:.3f} GiB; train/validation separation passed; test not accessed.')
    return rows


def pack(rows,out):
    out.parent.mkdir(parents=True,exist_ok=True)
    if out.exists(): raise FileExistsError(out)
    # Aliases are not anonymization: images still contain personal information.
    aliases={s:f'subject_{i:03d}' for i,s in enumerate(sorted({r[2] for r in rows}))}
    manifest=[]
    try:
        with zipfile.ZipFile(out,'x',compression=zipfile.ZIP_STORED,allowZip64=True) as z:
            for split,clip,s,y,paths in rows:
                names=[]
                for i,p in enumerate(paths):
                    name=f'frames/{split}/{clip}/{i:02d}.jpg'; z.write(p,name); names.append(name)
                manifest.append(dict(split=split,clip_id=clip,subject_id=aliases[s],label=y,frames=names))
            z.writestr('manifest.json',json.dumps(manifest))
        with zipfile.ZipFile(out) as z:
            bad=z.testzip()
            if bad: raise IOError(f'CRC failed: {bad}')
        h=hashlib.sha256()
        with out.open('rb') as f:
            for block in iter(lambda:f.read(1024*1024),b''): h.update(block)
        print(f'Archive: {out}\nBytes: {out.stat().st_size}\nSHA256: {h.hexdigest()}')
    except BaseException:
        out.unlink(missing_ok=True); raise

if __name__=='__main__':
    p=argparse.ArgumentParser(); p.add_argument('--root',type=Path,default=Path(r'D:\EngageGuardData\processed\daisee')); p.add_argument('--output',type=Path); a=p.parse_args()
    rows=scan(a.root)
    if a.output: pack(rows,a.output)
