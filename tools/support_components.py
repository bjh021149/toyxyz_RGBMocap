"""Fetch pinned upstream support archives and stage them without touching active files."""
from pathlib import Path, PurePosixPath
from urllib.error import HTTPError
import hashlib, json, os, shutil, stat, zipfile

ROOT=Path(__file__).resolve().parents[1]

def digest(path):
    h=hashlib.sha256()
    with path.open('rb') as f:
        for block in iter(lambda:f.read(1024*1024),b''):h.update(block)
    return h.hexdigest()

def valid(path,spec):
    return path.is_file() and path.stat().st_size==spec['bytes'] and digest(path)==spec['sha256']

def download(cache,name,spec):
    from tools.pinned_download import download as fetch
    return fetch(cache,name,spec)

def safe_members(archive,root):
    total=0
    for count,item in enumerate(archive.infolist(),1):
        if count>100000:raise ValueError('Support archive has too many files')
        name=item.filename
        path=PurePosixPath(name)
        if '\\' in name or path.is_absolute() or '..' in path.parts or not path.parts or path.parts[0]!=root or ':' in name:
            raise ValueError('Unsafe support archive member: '+name)
        if stat.S_ISLNK(item.external_attr >> 16):raise ValueError('Archive links are not allowed')
        total+=item.file_size
        if total>3*1024**3:raise ValueError('Support archive is too large')
        yield item,path

def extract(archive_path,root,destination,select):
    count=0
    with zipfile.ZipFile(archive_path) as archive:
        for item,path in safe_members(archive,root):
            if item.is_dir() or not select(path.parts[1:]):continue
            relative=Path(*path.parts[1:]); target=destination/relative
            target.parent.mkdir(parents=True,exist_ok=True)
            with archive.open(item) as src,target.open('wb') as out:shutil.copyfileobj(src,out,1024*1024)
            count+=1
    if not count:raise ValueError('Support archive contained no expected files')

def system_ffmpeg_folder():
    """Preinstalled ffmpeg/ffprobe pair, used only when the pinned ZIP is absent."""
    exe=shutil.which('ffmpeg.exe') or shutil.which('ffmpeg')
    probe=shutil.which('ffprobe.exe') or shutil.which('ffprobe')
    if not exe or not probe:return None
    folder=Path(exe).resolve().parent
    return folder if Path(probe).resolve().parent==folder else None


def stage(destination,cache,lock):
    cache.mkdir(parents=True,exist_ok=True)
    native=ROOT/lock['correction']['path']
    if not valid(native,lock['correction']):raise ValueError('Prebuilt motion correction module is missing or has the wrong hash')
    blender_name = 'blender-4.5.0'
    blender_spec = lock['blender']
    try:
        blender = download(cache, blender_name, blender_spec)
    except HTTPError as exc:
        if exc.code != 403:
            raise
        raise RuntimeError(
            'The Blender download was denied (HTTP 403 Forbidden). To continue:\n'
            '  1. Open the official Blender download page in your browser:\n'
            '     https://mirror.blender.org/release/Blender4.5/\n'
            f"  2. Download {blender_spec['archive_root']}.zip. Keep it as a ZIP.\n"
            '  3. Save it under this exact name and path:\n'
            f'     {cache / (blender_name + ".zip")}\n'
            '  4. Run install.cmd again. Setup will verify and reuse the ZIP.'
        ) from None
    ffmpeg_name='ffmpeg-7.1.1'
    pinned=cache/(ffmpeg_name+'.zip')
    local_ffmpeg=system_ffmpeg_folder() if not valid(pinned,lock['ffmpeg']) else None
    ffmpeg=None if local_ffmpeg else download(cache,ffmpeg_name,lock['ffmpeg'])
    out=destination/'runtime_character'; extract(blender,lock['blender']['archive_root'],out,lambda parts:bool(parts))
    if not (out/'blender.exe').is_file():raise ValueError('Blender executable missing in archive')
    binout=destination/'tools/bin';binout.mkdir(parents=True)
    if local_ffmpeg:
        print('Using preinstalled ffmpeg from '+str(local_ffmpeg)+' (pinned ZIP not cached).',flush=True)
        for path in local_ffmpeg.iterdir():
            if path.is_file() and (path.suffix.lower()=='.dll' or path.name.lower() in ('ffmpeg.exe','ffprobe.exe')):
                shutil.copy2(path,binout/path.name)
    else:
        ffroot=destination/'ffmpeg-stage'; extract(ffmpeg,lock['ffmpeg']['archive_root'],ffroot,lambda p:bool(p) and (p[-1] in ('ffmpeg.exe','ffprobe.exe') or p[-1].lower() in ('license','license.txt','copying','readme.txt')))
        for name in ('ffmpeg.exe','ffprobe.exe'):
            matches=list(ffroot.rglob(name))
            if len(matches)!=1:raise ValueError('Expected one '+name+' in archive')
            shutil.copy2(matches[0],binout/name)
        notices=binout/'notices';notices.mkdir()
        for path in ffroot.rglob('*'):
            if path.is_file() and path.name not in ('ffmpeg.exe','ffprobe.exe'):
                shutil.copy2(path,notices/path.name)
    target=destination/'third_party/KimodoMotionCorrection/bin';target.mkdir(parents=True)
    shutil.copy2(native,target/native.name)
    print('Upstream support archives verified and staged.',flush=True)
