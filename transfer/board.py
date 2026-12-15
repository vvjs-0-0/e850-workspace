"""Run inside Debian via the USB console. Only temporary staging files are written."""
import base64, hashlib, os, platform, re, select, shutil, subprocess, sys
from pathlib import Path

FILES = {'boot.img', 'debian.tar.gz', 'storage.txt', 'kernel.txt',
         'packages.tsv', 'services.txt', 'tar.log'}
SYS_WARNING = 'tar: ./sys: file changed as we read it'

def say(*args):
    print(marker, *args, flush=True)

def command(*args):
    return subprocess.check_output(args, text=True).strip()

def digest(path):
    with path.open('rb') as f:
        return hashlib.file_digest(f, 'sha256').hexdigest()

def report_tar_log(root):
    log = root / 'tar.log'
    if log.is_file():
        with log.open('rb') as stream:
            stream.seek(max(0, log.stat().st_size - 2048))
            for line in stream.read().decode('utf-8', errors='replace').splitlines()[-8:]:
                say('TAR', line[:250])

def recover_archive(root, boot):
    if {p.name for p in root.iterdir()} != FILES:
        return False
    log = (root / 'tar.log').read_text(errors='replace').splitlines()
    if log != [SYS_WARNING]:
        return False
    saved_boot = root / 'boot.img'
    if saved_boot.stat().st_size != 104857600 or digest(saved_boot) != digest(boot):
        raise RuntimeError('Staged boot image does not match the current boot partition')
    archive = str(root / 'debian.tar.gz')
    say('CHECK', 'Checking compression integrity')
    subprocess.run(['gzip', '-t', '--', archive], check=True)
    say('CHECK', 'Checking required Debian files')
    paths = set(command('tar', '-tzf', archive).splitlines())
    required = {'./etc/debian_version', './var/lib/dpkg/status', './etc/systemd/system/'}
    if not required.issubset(paths) or any(path.startswith('./sys/') and path != './sys/' for path in paths):
        raise RuntimeError('The staged archive is missing required files or contains live sysfs entries')
    (root / 'complete').touch()
    say('CHECK', 'Staged archive verified. Resuming transfer')
    return True

def stage():
    if platform.machine()!='aarch64' or os.getuid()!=0 or platform.node()!='e850-96':
        raise RuntimeError('Expected root on e850-96')
    boot=Path('/dev/mmcblk0p15')
    if (Path(command('findmnt','-n','-o','SOURCE','/')).resolve()!=Path('/dev/mmcblk0p24')
        or not boot.is_block_device() or command('blockdev','--getsize64',str(boot))!='104857600'
        or 'PARTNAME=boot' not in Path('/sys/class/block/mmcblk0p15/uevent').read_text().splitlines()):
        raise RuntimeError('Unexpected root or boot partition, stopping before backup')
    root=Path('/var/tmp')/('e850-export-'+code)
    root.mkdir(mode=0o700,exist_ok=True)
    if root.is_symlink() or root.stat().st_uid!=0 or root.stat().st_mode & 0o077:
        raise RuntimeError('Unsafe staging directory')
    if (root/'complete').exists():
        return root
    if list(root.iterdir()):
        report_tar_log(root)
        if recover_archive(root, boot):
            return root
        raise RuntimeError('Incomplete staging folder. Inspect the reported tar log before retrying.')
    usage=shutil.disk_usage('/')
    if shutil.disk_usage(root).free < usage.used+512*1024**2:
        raise RuntimeError('Insufficient disk space for staging')
    say('STAGE',code,platform.release(),'used_MiB',usage.used//2**20)
    (root/'packages.tsv').write_text(command('dpkg-query','-W','-f=${binary:Package}\t${Version}\n')+'\n')
    (root/'kernel.txt').write_text(platform.release()+'\n'+command('lsmod')+'\n')
    (root/'storage.txt').write_text(command('lsblk','-o','NAME,SIZE,FSTYPE,PARTLABEL,MOUNTPOINT')+'\n')
    (root/'services.txt').write_text(command('systemctl','list-unit-files','--no-pager','--no-legend')+'\n')
    with (root/'boot.img').open('xb') as out:
        subprocess.run(['dd','if='+str(boot),'bs=1M','status=none'],stdout=out,check=True)
    if (root/'boot.img').stat().st_size!=104857600 or digest(root/'boot.img')!=digest(boot):
        raise RuntimeError('Boot partition verification failed')
    with (root/'boot.img').open('rb') as f:
        say('BOOT',hashlib.sha256(f.read(64929792)).hexdigest())
    # Skip transient trees, every staging directory, and private user data.
    skip=['dev/*','proc/*','sys','run/*','tmp/*','mnt/*','media/*','lost+found/*',
          'var/tmp/e850-export-*','var/log/*','var/cache/apt/archives/*.deb',
          'root/.cache/*','root/.ssh','home/*/.ssh','root/.bash_history','home/*/.bash_history',
          'root/.Xauthority','root/.ICEauthority','etc/ssh/ssh_host_*','etc/NetworkManager/system-connections/*',
          'root/.config/gh','root/.git-credentials','var/lib/e850-headset-recorder/*.wav*']
    args=['tar','--one-file-system','--numeric-owner','--acls','--xattrs','--xattrs-include=*','--sparse',
          '-I','gzip -1','-cf',str(root/'debian.tar.gz'),'-C','/']+['--exclude=./'+x for x in skip]+['.']
    with (root/'tar.log').open('wb') as err:
        p=subprocess.Popen(args,stderr=err)
        while p.poll() is None:
            try: p.wait(10)
            except subprocess.TimeoutExpired: say('PACK', (root/'debian.tar.gz').stat().st_size//2**20)
    if p.returncode:
        report_tar_log(root)
        raise RuntimeError(f'tar exited with status {p.returncode}. Staged files are still at {root}')
    (root/'complete').touch()
    return root

def receive():
    if not select.select([0],[],[],120)[0]: raise TimeoutError('Host stopped responding')
    parts=sys.stdin.readline().strip().split()
    if not parts or parts[0]!=marker: raise RuntimeError('Session stopped')
    return parts[1:]

def transfer(root):
    for f in sorted(root.iterdir()):
        if f.name=='complete': continue
        n=f.stat().st_size
        say('FILE',f.name,n,digest(f))
        with f.open('rb') as stream:
            while True:
                request=receive()
                if request==['OK']: break
                if len(request)!=2 or request[0]!='GET': raise RuntimeError('Bad request')
                pos=int(request[1])
                if not 0<=pos<n: raise RuntimeError('Bad offset')
                stream.seek(pos)
                data=stream.read(96*1024)
                say('DATA',pos,hashlib.sha256(data).hexdigest(),base64.b64encode(data).decode())
    say('DONE',code)
    if receive()==['VERIFIED']:
        for f in root.iterdir():
            if f.name in FILES or f.name=='complete':
                f.unlink()
        root.rmdir()
        say('CLEAN',code)

if __name__=='__main__':
    marker,code=sys.argv[1:]
    if not re.fullmatch('[a-f0-9]{20}',code): raise ValueError('Backup ID')
    try: transfer(stage())
    except Exception as e: say('ERROR',str(e)[:300])
