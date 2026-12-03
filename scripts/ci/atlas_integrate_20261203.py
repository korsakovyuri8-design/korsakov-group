#!/usr/bin/env python3
"""One-shot verified import: Atlas 0.2.1 source and native 0.4.0, never deploy."""
from __future__ import annotations
import base64, hashlib, io, json, os, re, subprocess, tempfile, zipfile
from pathlib import Path

ROOT=Path.cwd().resolve()
BRANCH='atlas/integration-2026-12-03'
BASE='be6753366df8fa12a6014dd31a6652ab1ce051e7'
BUNDLE_SHA='35c8c2accad34c44c85ac7b3a93e3c1c25e5c0aabde3593357e3917a5145b4e5'
PLAN_SHA='4594b6d007317fa88afa7e5c00b71b293a332447'
RU_REF='69019e2eefca3a9ac65710efda2f1720d6e1a600'

def run(*args):
    print('$',' '.join(str(a) for a in args),flush=True)
    subprocess.run(args,check=True)

def output(*args):
    return subprocess.check_output(args).decode('utf-8').strip()

def sha(data):
    return hashlib.sha256(data).hexdigest()

def safe_path(name):
    p=Path(name)
    return bool(name) and not p.is_absolute() and '..' not in p.parts and '\\' not in name

def main():
    if output('git','branch','--show-current')!=BRANCH:
        raise RuntimeError('STOP: incorrect branch')
    if output('git','status','--porcelain'):
        raise RuntimeError('STOP: dirty checkout')
    run('git','merge-base','--is-ancestor',BASE,'HEAD')
    parts=[]
    for i in range(1,10):
        file=ROOT/'atlas-integration-payload'/f'part-{i:02d}.b64'
        text=file.read_text(encoding='ascii')
        if not re.fullmatch(r'[A-Za-z0-9+/=\n]+',text):
            raise RuntimeError('STOP: invalid base64 part')
        parts.append(text.replace('\n',''))
    payload=base64.b64decode(''.join(parts),validate=True)
    if sha(payload)!=BUNDLE_SHA:
        raise RuntimeError('STOP: integration bundle SHA mismatch')
    print('PASS bundle checksum',len(payload),sha(payload))
    with zipfile.ZipFile(io.BytesIO(payload)) as z:
        if z.testzip() is not None or any(not safe_path(f.filename) for f in z.infolist()):
            raise RuntimeError('STOP: invalid ZIP')
        manifest=json.loads(z.read('provenance/manifest.json'))
        if manifest['base_commit']!=BASE or len(manifest['source_files'])!=795 or len(manifest['native_files'])!=46:
            raise RuntimeError('STOP: invalid source provenance manifest')
        with tempfile.TemporaryDirectory() as td:
            for name in ('Atlas_source_from_be675336_2026-12-02.patch','Atlas_0.2.1_launch_fix.patch'):
                patch=z.read('patches/'+name)
                if sha(patch)!=manifest['patches_sha256'][name]:
                    raise RuntimeError('STOP: patch checksum '+name)
                dest=Path(td)/name
                dest.write_bytes(patch)
                run('git','apply','--check','--whitespace=nowarn',str(dest))
                run('git','apply','--whitespace=nowarn',str(dest))
            mismatches=[name for name,want in manifest['source_files'].items()
                        if not safe_path(name) or not (ROOT/name).is_file()
                        or sha((ROOT/name).read_bytes())!=want]
            if mismatches:
                raise RuntimeError('STOP: source hash mismatch '+str(mismatches[:15]))
            print('PASS 795 source file hashes')
            native_zip=z.read('native/Korsakov_Atlas_NATIVE_0.4.0_SOURCE_2026-12-03.zip')
            if sha(native_zip)!=manifest['native_archive_sha256']:
                raise RuntimeError('STOP: native ZIP checksum mismatch')
            if (ROOT/'atlas-android-native').exists():
                raise RuntimeError('STOP: native directory already exists')
            with zipfile.ZipFile(io.BytesIO(native_zip)) as nz:
                if nz.testzip() is not None:
                    raise RuntimeError('STOP: native ZIP CRC failed')
                for entry in nz.infolist():
                    if entry.filename not in manifest['native_files']:
                        continue
                    if not safe_path(entry.filename):
                        raise RuntimeError('STOP: unsafe native filename')
                    content=nz.read(entry)
                    if sha(content)!=manifest['native_files'][entry.filename]:
                        raise RuntimeError('STOP: native hash mismatch')
                    dest=ROOT/entry.filename
                    dest.parent.mkdir(parents=True,exist_ok=True)
                    dest.write_bytes(content)
                    dest.chmod(((entry.external_attr>>16)&0o777) or 0o644)
            count=sum(f.is_file() for f in (ROOT/'atlas-android-native').rglob('*'))
            if count!=46:
                raise RuntimeError('STOP: native count '+str(count))
            print('PASS 46 native source file hashes')
    plan=ROOT/'hotelbot/app/journey/parsers/plan.py'
    if output('git','hash-object',str(plan))!=PLAN_SHA:
        raise RuntimeError('STOP: baseline plan.py diverged')
    run('git','fetch','--no-tags','origin','atlas/ru-stated-trip-plans:refs/remotes/origin/atlas/ru-stated-trip-plans')
    ru_branch='origin/atlas/ru-stated-trip-plans'
    if output('git','rev-parse',ru_branch)!=RU_REF:
        raise RuntimeError('STOP: RU plan branch moved')
    for name in ('hotelbot/app/journey/parsers/plan.py','hotelbot/tests/test_ru_stated_plans.py'):
        (ROOT/name).write_bytes(subprocess.check_output(['git','show',f'{ru_branch}:{name}']))
    if '_russian_plan' not in plan.read_text():
        raise RuntimeError('STOP: missing RU grammar')
    settings=ROOT/'atlas-android-native/settings.gradle'
    s=settings.read_text()
    old='        mavenCentral()\n'
    mirror='        maven { url "https://maven-central.storage-download.googleapis.com/maven2/" }\n'
    if s.count(old)!=2:
        raise RuntimeError('STOP: unexpected Maven configuration')
    settings.write_text(s.replace(old,mirror+old))
    activity=ROOT/'atlas-android-native/app/src/main/java/com/korsakovgroup/atlas/MainActivity.java'
    s=activity.read_text()
    old='    @Override public void onBackPressed() { handleBack(); }'
    new='    // API 33+ uses OnBackInvokedCallback; pre-33 uses this fallback.\n'+'    @android.annotation.SuppressLint("GestureBackNavigation")\n'+old
    if s.count(old)!=1 or 'registerOnBackInvokedCallback' not in s:
        raise RuntimeError('STOP: unexpected Android back handler')
    activity.write_text(s.replace(old,new))
    android=(ROOT/'atlas-android-native/app/src/main/java/com/korsakovgroup/atlas/data/AtlasApi.java').read_text()
    backend=(ROOT/'hotelbot/app/atlas_web/app.py').read_text()
    api_paths=sorted(set(re.findall(r'"(/demo/[^"]+)"',android)))
    for path in api_paths:
        if path not in backend:
            raise RuntimeError('STOP: Android API missing from backend: '+path)
    print('PASS native-backend endpoint paths',api_paths)
    docs=ROOT/'docs'
    docs.mkdir(parents=True,exist_ok=True)
    provenance={
        'base_commit':BASE,
        'source_archive_sha256':manifest['source_archive_sha256'],
        'source_verified_files':795,
        'native_archive_sha256':manifest['native_archive_sha256'],
        'native_verified_files':46,
        'russian_plan_commit':RU_REF,
        'native_backend_route_declarations':api_paths,
        'working_server_deployed':False,
        'play_store_updated':False,
        'notes':'Original source hashes verified before applying RU plan and Android build fixes.'
    }
    (docs/'ATLAS_INTEGRATION_PROVENANCE_2026-12-03.json').write_text(
        json.dumps(provenance,ensure_ascii=False,indent=2)+'\n')
    (docs/'ATLAS_SOURCE_OF_TRUTH.md').write_text(
        '# Korsakov Atlas — unified source of truth\n\n'
        'This branch contains the checksum-verified Atlas 0.2.1 backend/frontend source '
        '(795 source files) plus native Android 0.4.0 source (46 files) in '
        '`atlas-android-native/`. The RU stated-plan change comes from the previously '
        'reviewed branch. No features were silently replaced. Source package checksums '
        'are in `docs/ATLAS_INTEGRATION_PROVENANCE_2026-12-03.json`.\n\n'
        'The legacy Android TWA under `atlas-android/` remains for historical reference '
        'only. The native Android source is the target of new builds.\n\n'
        'No deployment to production or submission to Google Play happened in this import. '
        'A green isolated integration CI run, real device smoke test, current production '
        'commit inspection, schema/retention check and rollback plan are required '
        'before deployment.\n',encoding='utf-8')
    # GitHub Actions' GITHUB_TOKEN cannot push workflow-file changes; those two
    # verified YAML files are submitted separately by the connected GitHub App.
    # Keep them out of this runner's commit rather than weakening permissions.
    for name in ('.github/workflows/atlas-android.yml',
                 '.github/workflows/atlas-web.yml'):
        workflow_file=ROOT/name
        if not workflow_file.is_file():
            raise RuntimeError('STOP: expected canonical workflow missing '+name)
        workflow_file.unlink()
    print('PASS: canonical workflows staged for separate GitHub App upload')

    run('git','rm','-r','-f','--','atlas-integration-payload')
    # Keep the verified one-shot import workflow as an audit record; its push trigger
    # is limited to changes of that workflow file, not ordinary source commits.
    run('git','add','-A')
    print('Staged changes:',len(output('git','status','--short').splitlines()))
    run('git','config','user.name','github-actions[bot]')
    run('git','config','user.email','41898282+github-actions[bot]@users.noreply.github.com')
    run('git','commit','-m','feat(atlas): integrate verified 0.2.1 backend frontend and native 0.4.0')
    run('git','push','origin','HEAD:'+BRANCH)
    print('INTEGRATION SUCCESS',output('git','rev-parse','HEAD'))

if __name__=='__main__':
    main()
