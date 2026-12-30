"""Recompute paired scores from frozen browser evidence. No network or model."""
import argparse
import csv
import hashlib
import io
import json
from collections import defaultdict
from pathlib import Path

HERE = Path(__file__).resolve().parent
CACHE = HERE.parents[1] / '.omr-cache' / '003-tab-rhythm'
LOCKS = {
    'base': 'aa08ca4b7ff72e7e483b107bd0037918e5ef108a0b0c4fdb3c27d50fbe5dda55',
    'new': '7f8541571c8cc747fb4555564027e30e22aaa9647785b40a9c4862efc70d6a76',
    'release': '0557fb9888921ab786bb80387e158d394ccd6ee8d16e0398fce81c4d5ccb8680',
    'current': '66266dad25185dfb98cbe5d4c4d0b27e7e57c787c3540ee34d12250dd8969998',
}
LABEL_LOCKS = {
    'eval': 'd4039c02a707cf0b7639bf1cba850ac473799457bf25e49a13966d184b17249e',
    'final': '17a3fe7f7ab972401d259bcc3af99c61d9d914c95b5e880887d3696df9e6e253',
    'supplement': '641dfc694e6dfc10276095a8be8856bed8e826801bfdb0d5aca9c4120e0f0aaa',
    'confirm': 'b3b3e99c22802e18a08d67894e627d23e4efa81c1ce32d18dedf39887c529228',
}
BATCHES = [
    ('eval', ('extra','art','third','sim'), ('base','new','release','current')),
    ('final', ('check','independent','sim'), ('base','new','current')),
    ('supplement', ('stems','beam','sim'), ('base','new','current')),
    ('confirm', ('unseen','related','sim'), ('base','new')),
]


def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def read(path):
    return json.loads(path.read_bytes())


def align(a, b):
    f = [[0]*(len(b)+1) for _ in range(len(a)+1)]
    for i in reversed(range(len(a))):
        for j in reversed(range(len(b))):
            f[i][j] = 1+f[i+1][j+1] if a[i]==b[j] else max(f[i+1][j],f[i][j+1])
    i = j = 0
    while i < len(a) and j < len(b):
        if a[i] == b[j]:
            yield i,j
            i += 1
            j += 1
        elif f[i][j+1] >= f[i+1][j]:
            j += 1
        else:
            i += 1


def grade(truth, folder, post, image_hash, browser=True):
    reply = read(folder/'reply.json')
    row = read(folder/'row.json')
    assert row['file_sha256'] == image_hash and row['post_sha256'] == post
    if browser:
        assert digest(folder/'post.json') == post and row['requests'] == 1
        assert not row['page_errors'] and not row.get('exception')
    assert row['status'] in (200,422) and not row.get('backend_exception')
    cols = reply.get('tabPreview') or reply.get('reference',{}).get('events',[])
    if not all(c.get('frets') for c in cols):
        cols = []
    expected = [sorted(e) for e in truth['events']]
    actual = [sorted(c['frets']) for c in cols]
    hits = list(align(expected, actual))
    assert len(hits) == row['lcs'] and len(cols) == row['pred_columns']
    if browser and cols:
        assert row['shown_columns'] == len(cols)
    steps = truth['steps']
    assert len(steps) == len(expected) and all(t > 0 for t in steps)
    # Missing steps cannot earn points even when the legacy placeholder is 1.
    pred = [e.get('rhythm',{}).get('step') for e in cols]
    correct = sum(steps[i] == pred[j] for i,j in hits)
    count = sum(t is not None for t in pred)
    if count:
        assert reply['reviewRequired']
        if browser:
            assert not row['follow']
            assert sum('间隔 ' in item for item in row['shown']) == count
        if count == len(cols) and 'reference' in reply:
            beat = 0
            for e in cols:
                r = e['rhythm']
                assert e['beat'] == beat and e['durationBeats'] == r['step']-r.get('rest',0)
                beat += r['step']
    return dict(exact=int(actual==expected), hit=len(hits), returned=len(actual),
                rejected=int(not actual), rhythm_hit=correct, rhythm_returned=count,
                timed_exact=int(actual==expected and pred==steps),
                rests=sum('rest' in e.get('rhythm',{}) for e in cols),
                error=reply.get('error',''))


def items():
    images, scores = set(), set()
    for batch, groups, versions in BATCHES:
        root = CACHE/batch
        labels = b''.join(p.read_bytes() for p in sorted(root.glob('*-gt.json')))
        assert hashlib.sha256(labels).hexdigest() == LABEL_LOCKS[batch]
        builds = {v:v for v in versions}
        if batch != 'eval':
            builds['new'] = 'current' if batch == 'confirm' else 'release'
        for version, build in builds.items():
            manifest = read(root/version/'files.json')
            assert manifest and all(digest(CACHE/build/f)==h for f,h in manifest.items())
        for group in groups:
            folder = root/'sim' if group=='sim' else CACHE/'sources'/group
            assert digest(folder/'gt.json') == digest(root/(group+'-gt.json'))
            data = read(folder/'gt.json')
            for v in data.values() if isinstance(data,dict) else data:
                name = v['file']
                h = digest(folder/name)
                assert v.get('sha256',h) == h
                if group != 'sim':
                    score = tuple(tuple(sorted(map(tuple, x))) for x in v['events'])
                    assert h not in images and score not in scores
                    images.add(h)
                    scores.add(score)
                else:
                    assert v['parent_sha256'] in images
                post = digest(root/'base'/group/name/'post.json')
                for version, build in builds.items():
                    result = grade(v,root/version/group/name,post,h)
                    yield dict(batch=batch,medium='sim' if group=='sim' else 'digital',
                               group=v.get('parent_group',group),file=name,build=build,
                               columns=len(v['events']),frets=sum(map(len,v['events'])),
                               multi=sum(len(chord)>1 for chord in v['events']),
                               **result,sha256=h,post=post,source=v.get('notation_source') or v.get('url'),
                               image=v.get('imageUrl') or v.get('url'),credit=v.get('author'),
                               rights=v.get('license'),notes=v.get('note'))


def previous_cases():
    # 002 release (saved as blind/new) is exactly this round's baseline.
    earlier = CACHE.parent/'002-guitar-tab'/'blind'
    current = CACHE/'replay-current'
    labels = b''.join(p.read_bytes() for p in sorted(earlier.glob('*-gt.json')))
    assert hashlib.sha256(labels).hexdigest() == 'bcff5885936ba4db92e900b9c952784a5476b1ecdc94dad5426436b8bc3677c1'
    assert digest(earlier.parent/'release.sha256') == LOCKS['base']
    versions = [('base', earlier/'new'), ('current', current)]
    for build, path in versions:
        manifest = read(path/'files.json')
        assert manifest and all(digest(CACHE/build/f) == h for f,h in manifest.items())
    # Independently marked quarter-note units, repeated within each drill.
    patterns = {'z82':[.5,.5,1], 'z83':[.5], 'z85':[1,.5,.5], 'z86':[1],
                'z88':[1], 'z89':[.5], 'z810':[.5,.5,1], 'z811':[.5],
                'z812':[.5,.5,1], 'z814':[1], 'z815':[1,.5,.5]}
    for group in ('last','sim'):
        folder = earlier/'sim' if group=='sim' else earlier.parent/'sources'/'last'
        for v in read(earlier/(group+'-gt.json')):
            name = v['file']
            h = digest(folder/name)
            assert v['sha256'] == h
            pattern = patterns[Path(v.get('parent_file',name)).stem]
            v['steps'] = [pattern[i % len(pattern)] for i in range(len(v['events']))]
            post = digest(earlier/'base'/group/name/'post.json')
            for build, path in versions:
                result = grade(v,path/group/name,post,h,browser=build=='base')
                yield dict(batch='legacy',medium='sim' if group=='sim' else 'digital',
                           group='last',file=name,build=build,columns=len(v['events']),
                           frets=sum(map(len,v['events'])),multi=sum(len(e)>1 for e in v['events']),
                           **result,sha256=h,post=post,source=v['url'],
                           image=v.get('imageUrl') or v['url'],credit=v['author'],
                           rights=v['license'],notes=v['note'])


def main():
    if not __debug__:
        raise RuntimeError('Run without -O so all integrity checks are enabled.')
    parser = argparse.ArgumentParser()
    parser.add_argument('--write',action='store_true')
    args = parser.parse_args()
    for build, checksum in LOCKS.items():
        path = CACHE/(build+'.sha256')
        assert digest(path)==checksum
        for line in path.read_text().splitlines():
            h, name = line.split('  ',1)
            assert digest(CACHE/build/name)==h
    rows = [*items(), *previous_cases()]
    groups = defaultdict(list)
    for row in rows:
        groups[row['batch'],row['medium'],row['build']].append(row)
    for key, part in groups.items():
        print(*key,len(part),{k:sum(r[k] for r in part) for k in
            ('exact','hit','returned','columns','rejected','rhythm_hit','rhythm_returned','timed_exact','rests')})
    out = io.StringIO()
    writer = csv.DictWriter(out,fieldnames=list(rows[0]),lineterminator='\n')
    writer.writeheader()
    writer.writerows(rows)
    csv_path = HERE/'comparison.csv'
    if args.write:
        csv_path.write_text(out.getvalue(),encoding='utf-8-sig')
    assert csv_path.read_text(encoding='utf-8-sig') == out.getvalue()


if __name__ == '__main__':
    main()
