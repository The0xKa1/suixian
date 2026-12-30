"""Recheck frozen images, requests, archived responses and scores offline."""
import argparse
import base64
import csv
import hashlib
import io
import json
import math
import re
import zipfile
from collections import defaultdict
from functools import lru_cache
from pathlib import Path
from urllib.parse import urlsplit

HERE = Path(__file__).resolve().parent
CACHE = HERE.parents[1] / '.omr-cache'
D = CACHE / '004-align-voices'
OLD = CACHE / '003-tab-rhythm'
LOCKS = {
    'base': '66266dad25185dfb98cbe5d4c4d0b27e7e57c787c3540ee34d12250dd8969998',
    'current': 'a15cf52c82caa6a61329628c1ab0906c685e883f07a387fa826b55baf517c8db',
    'release': '9c98f4eef7d8f85faafaf004ef66bad3f922c9be9a1906214857f4669c78a09d',
}
LABELS = {
    'art': '114b559dff4172a19de0bfa6d996db000096b4a85af83372104b9b438212fddc',
    'beam': '4671d2ede0f7a73215325d84929cb1208b6796bbc301d2db3e3fdfb6b5acf482',
    'check': '092e514bd151b0952c823246c02d7f3a0297c628e86dd4d968db8753441fcfd5',
    'extra': 'e3ab04ba1bb0cc3028d10bf044d6425636d2eb9f72426a3932e392ec25d1f503',
    'independent': '70beadc7dd44c598212fcf15f80b9d02c7e56505072d870df52363b68bd9f46b',
    'related': 'bc8ac411069454c0d0c8c4ae02e88c4104a2073bad571d7d75a7b6b2405019b2',
    'stems': 'd6df230a667c648feb5ca25a40b776919beb62d0aded77620fb2eac5ad896053',
    'third': 'e587037304855c27b51ad932eca81b9b75e5b71dec6387ecb574992c8a8eb6a3',
    'unseen': '8ba054879d4650d6289ace24281f396c460a825ba2b84fe8185eab3a7174b392',
    'setA': 'c5f9ccd375418ac8a91d9fe76498885ceacaeab357e3eca0643c32c6151ae1f8',
    'setB': 'adb1f7029779fdb6e67a2f3699f49d3e6575fffd6158a9c3676ff8dd75d1024c',
    'setC': '0f079ba3ef859eb67eb96f6b586e05e4bf922c121cb7a1b1cfd4c79edf846ce1',
    'setD': '10c5e2ab9232462f796de5f24bf43faca0ed93a2be163018fce274d0007449d2',
    'setE': 'b9cde79c433154574efdc91d318c405bb82e0d66e01ee1d0a42f9d2c7de09d76',
    'setF': 'aa500fa9caff5de50ebe0908d2858c6ceb871338a7dd4920b2a1553fe13e9811',
    'setG': 'b944464fec985da2711ffc08038a6c8b28e4fbcf8c72bd1ff41003e773a65ca0'
}
LEGACY = {
    '001-local-omr/guitar.json': 'ef6d96c36a27f9e96030fd91c2dad919dc192d0301ca09d124e5b84e266d366b',
    '002-guitar-tab/sources/art/gt.json': '87c9b602178651b8188a94586897fc6f9fe380bbfc821c45d517232458bfcc99',
    '002-guitar-tab/sources/extra/gt.json': '6c5f21c451d30adbc0a890a217cf252aacf51847049ce0dccfc85725e1ba0f54',
    '002-guitar-tab/sources/fresh/gt.json': 'f5b35d17fbabf045596b2d63292c2b8ed86f8dca68c6e9bc55b7f64df49ab132',
    '002-guitar-tab/sources/last/gt.json': '820d8d9031e9e9f4b05871bca20bf5c77b8253ecd231972c18131c288a9eee13',
    '002-guitar-tab/sources/more/gt.json': '83c457ca8e144c8de6b653d649791b923e96cef3453cb4f49a71c45584768ac8'
}
CSVS = {
    '001-local-omr': '05317d726e1972e0c2a65248eac66ef890d4cd2f2da74bf18fe9750076b11d23',
    '002-guitar-tab': '86e3ba0fd851b3cbbf7563591f65250c40448c3e90a5321c91d6f6b6e62ffa6a',
    '003-tab-rhythm': '60887356acb2471cc73f20638babc95aa07c86ebf2cd0601244773a75e62f50b'
}
OLD_BATCHES = {'eval': ('extra', 'art', 'third'), 'final': ('check', 'independent'),
               'supplement': ('stems', 'beam'), 'confirm': ('unseen', 'related')}
GROUPS = {'old': [g for groups in OLD_BATCHES.values() for g in groups],
          'first': ['setA', 'setB', 'setC'], 'holdout': ['setD', 'setE'], 'extra_holdout': ['setF','setG']}


def sha(data):
    return hashlib.sha256(data).hexdigest()


@lru_cache(None)
def digest(path):
    return sha(path.read_bytes())


def read(path):
    return json.loads(path.read_bytes())


def records(path):
    data = read(path)
    return list(data.values()) if isinstance(data, dict) else data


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


def grade(truth, folder, post, browser):
    row = read(folder/'row.json')
    reply = read(folder/'reply.json')
    assert row['file'] == truth['file'] and row['file_sha256'] == truth['sha256'], folder
    assert row['post_sha256'] == digest(post) and row['requests'] == 1, folder
    assert row.get('same_post') is not False
    assert row['status'] in (200,422) and not row.get('backend_exception'), folder
    assert (row['status'] == 422) == bool(reply.get('error')), folder
    if browser:
        assert digest(folder/'post.json') == digest(post)
        assert not row['page_errors'] and not row.get('exception') and not row.get('upload_error'), folder
    else:
        assert row['same_post'] and row['ui_checked'] is False and row['follow'] is None
        assert (CACHE/row['post_path']).resolve() == post.resolve(), folder
    payload = read(post)
    assert set(payload) == {'pages'} and len(payload['pages']) == 1
    page, = payload['pages']
    assert set(page) == {'width','height','src'} and page['src'].startswith('data:image/')
    image = base64.b64decode(page['src'].split(',')[1], validate=True)
    assert row['pages'] == [dict(size=[page['width'],page['height']], sha256=sha(image))]
    cols = reply.get('tabPreview') or reply.get('reference',{}).get('events',[])
    if not all(c.get('frets') for c in cols):
        cols = []
    expected = [sorted(e) for e in truth['events']]
    actual = [sorted(c['frets']) for c in cols]
    hits = list(align(expected, actual))
    assert len(hits) == row['lcs'] and len(cols) == row['pred_columns']
    assert len(expected) == row['gt_columns'] and row['fret_exact'] == (actual == expected)
    steps = truth['steps']
    assert len(steps) == len(expected) and all(math.isfinite(t) and t > 0 for t in steps)
    pred = [e.get('rhythm',{}).get('step') for e in cols]
    count = sum(t is not None for t in pred)
    if browser and cols:
        assert row['shown_columns'] == len(cols) == len(row['shown'])
        assert sum('间隔 ' in x for x in row['shown']) == count
    if count:
        assert reply['reviewRequired'] and row['review']
        if browser:
            assert row['follow'] is False
        if count == len(cols) and 'reference' in reply:
            beat = 0
            for e in cols:
                r = e['rhythm']
                assert e['beat'] == beat and e['durationBeats'] == r['step']-r.get('rest',0)
                beat += r['step']
    # Interval alone: credit only identical column counts, using original indices.
    # Joint metric: credit only matched fret chords, never legacy fallback beats.
    same = len(pred) == len(steps)
    return dict(browser=int(browser), status=row['status'], exact=int(actual==expected),
                hit=len(hits), returned=len(cols), rejected=int(not actual), same_length=int(same),
                interval_hit=sum(x==y for x,y in zip(pred,steps)) if same else 0,
                rhythm_hit=sum(steps[i]==pred[j] for i,j in hits), rhythm_returned=count,
                rhythm_aligned=sum(pred[j] is not None for i,j in hits),
                timed_exact=int(actual==expected and pred==steps),
                rests=sum('rest' in c.get('rhythm',{}) for c in cols), error=reply.get('error',''),
                post=digest(post), page_sha256=sha(image), reply_sha256=digest(folder/'reply.json'),
                row_sha256=digest(folder/'row.json'))


def verify_builds(partial):
    for build, lock in LOCKS.items():
        if partial and build=='release':
            continue
        p = D/(build+'.sha256')
        assert digest(p) == lock, p
        manifest = {}
        for line in p.read_text().splitlines():
            h, name = line.split('  ',1)
            assert name not in manifest and digest(D/build/name) == h, name
            manifest[name] = h
        files = {n:h for n,h in manifest.items() if n.startswith(('dist/','server/'))}
        assert read(D/'bench'/build/'files.json') == files, build
        if build == 'base':
            assert digest(OLD/'current.sha256') == lock
            for batch in OLD_BATCHES:
                version = 'new' if batch=='confirm' else 'current'
                assert read(OLD/batch/version/'files.json') == files, batch
        else:
            root = D/('regression' if build=='current' else 'regression-release')
            service = {n:h for n,h in files.items() if n.startswith('server/') and n.endswith('.py')}
            assert read(root/'files.json') == service, root


def fingerprint(truth):
    return tuple(tuple(sorted(map(tuple,column))) for column in truth['events'])


def hosts(url):
    return {(urlsplit(x).hostname or '').lower().removeprefix('www.')
            for x in re.findall(r'https?://[^\s,]+',url or '')}


def legacy():
    domains, images, sequences = set(), set(), set()
    for study, lock in CSVS.items():
        path = HERE.parent/study/'comparison.csv'
        assert digest(path) == lock
        for r in csv.DictReader(io.StringIO(path.read_text(encoding='utf-8-sig'))):
            for key in ('来源','许可链接','source','image'):
                domains.update(hosts(r.get(key)))
            for key in ('SHA256','文件SHA256','sha256'):
                if r.get(key):
                    images.add(r[key])
    for label, lock in LEGACY.items():
        path = CACHE/label
        assert digest(path) == lock
        for truth in records(path):
            sequences.add(fingerprint(truth))
    return domains, images, sequences


def verify_source(folder, truth):
    image = folder/truth['file']
    assert digest(image) == truth['sha256'], image
    if truth.get('source_file'):
        assert digest(folder/truth['source_file']) == truth['source_sha256'], image
    elif folder.name == 'related':
        assert digest(OLD/'sources/stems/source/wizard.pdf') == truth['source_sha256']
    if truth.get('archive_file'):
        archive = folder/truth['archive_file']
        assert digest(archive) == truth['archive_sha256']
        if truth.get('gp_member'):
            with zipfile.ZipFile(archive) as z:
                assert sha(z.read(truth['gp_member'])) == truth['gp_sha256']
    assert sum(truth.get('bar_columns') or truth.get('barColumns') or [len(truth['events'])]) == len(truth['events'])


def feature(truth, key, *fallback):
    for name in (key, *fallback):
        value = truth.get(name)
        if value is not None:
            if isinstance(value,str) and value.lower() in ('false','no','0'):
                return 0
            return int(bool(value))
    return ''


def items(partial):
    domains, images, sequences = legacy()
    current_images, current_scores = set(), {}
    variants = set()
    for split, groups in GROUPS.items():
        if partial and split.endswith('holdout'):
            continue
        seen, size = set(), 0
        for group in groups:
            old = split=='old'
            batch = next(b for b,v in OLD_BATCHES.items() if group in v) if old else 'bench'
            root = OLD if old else D
            folder = root/'sources'/group
            labels = root/batch/(group+'-gt.json')
            assert digest(folder/'gt.json') == digest(labels) == LABELS[group], labels
            for truth in records(labels):
                size += 1
                name = truth['file']
                verify_source(folder, truth)
                h, score = truth['sha256'], fingerprint(truth)
                assert h not in current_images, ('duplicate image',group,name)
                current_images.add(h)
                # Two holdout drills print the same sequence of new attacks
                # against different syncopations. Retain the variant and
                # additionally report a fret-only deduplicated comparison.
                first = current_scores.get(score)
                if first:
                    assert first[0] == group and first[2] != truth['steps'], ('duplicate',group,name)
                    variants.add((group, first[1], name))
                else:
                    current_scores[score] = group, name, truth['steps']
                source = truth.get('notation_source') or truth['url']
                image = truth.get('imageUrl') or truth['url']
                urls = hosts(source) | hosts(image) | hosts(truth.get('license_url') or truth.get('licenseUrl'))
                assert urls
                if not old:
                    assert h not in images and score not in sequences, ('legacy duplicate',group,name)
                    assert not urls.intersection(domains), ('source overlap',group,name,urls.intersection(domains))
                seen.update(urls)
                post = root/batch/'base'/group/name/'post.json'
                if old:
                    version = 'new' if batch=='confirm' else 'current'
                    builds = {'base': OLD/batch/version,'current': D/'regression','release': D/'regression-release'}
                else:
                    builds = {k:D/'bench'/k for k in LOCKS if not split.endswith('holdout') or k!='current'}
                for build, target in builds.items():
                    if partial and build=='release':
                        continue
                    stats = grade(truth, target/group/name, post, browser=not old or build=='base')
                    yield dict(split=split, batch=batch, group=group, file=name, build=build,
                               same_frets_as=first[1] if first else '',
                               columns=len(score), frets=sum(map(len,score)), multi=sum(len(c)>1 for c in score),
                               **stats, voice_type=truth.get('voice_type',''),
                               alternating_bass=feature(truth,'alternating_bass','alternatingBass'),
                               has_tie=feature(truth,'has_tie','ties','tie_positions'),
                               has_rest=feature(truth,'has_rest','rests','rest_positions'),
                               sha256=h, source=source, image=image, credit=truth.get('author'),
                               rights=truth.get('license'), notes=truth.get('note'))
        assert size == {'old':77,'first':36,'holdout':20,'extra_holdout':11}[split]
        domains.update(seen)
    assert variants == (set() if partial else {('setD','D04.png','D05.png')})


def main():
    if not __debug__:
        raise RuntimeError('Run without -O for integrity checks.')
    parser = argparse.ArgumentParser(description=__doc__)
    modes = parser.add_mutually_exclusive_group()
    modes.add_argument('--write',action='store_true',help='Write full verified CSV')
    modes.add_argument('--partial',action='store_true',help='Check only old + first, base + current. No CSV I/O.')
    args = parser.parse_args()
    verify_builds(args.partial)
    rows = list(items(args.partial))
    groups = defaultdict(list)
    for r in rows:
        groups[r['split'],r['build']].append(r)
        if r['split'].endswith('holdout'):
            groups['all_holdout',r['build']].append(r)
            if not r['same_frets_as']:
                groups['distinct_frets',r['build']].append(r)
            for field in ('has_rest','has_tie','alternating_bass'):
                if r[field]==1:
                    groups[field,r['build']].append(r)
    for (split,build), part in groups.items():
        print(split,build,len(part),{k:sum(r[k] for r in part) for k in
              ('exact','hit','returned','columns','rejected','same_length','interval_hit','rhythm_hit',
               'rhythm_returned','rhythm_aligned','timed_exact','rests')})
    if args.partial:
        return
    stream = io.StringIO()
    writer = csv.DictWriter(stream,fieldnames=list(rows[0]),lineterminator='\n')
    writer.writeheader()
    writer.writerows(rows)
    expected = stream.getvalue().encode('utf-8-sig')
    path = HERE/'comparison.csv'
    if args.write:
        path.write_bytes(expected)
    assert path.read_bytes()==expected, path
    print(len(rows),'rows',digest(path))


if __name__=='__main__':
    main()
