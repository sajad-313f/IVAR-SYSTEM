"""Admin command line: python -m ivar.cli <command>"""
import getpass
import os
import shutil
import sqlite3
import sys

from . import create_app
from .core import hash_pw, norm_name, now, validate_password, ApiError


def main(argv):
    if len(argv) < 2:
        print('commands: backup | restore <file> | platform-admin <email> <name> | check')
        return 1
    app = create_app({'TESTING': True})
    cmd = argv[1]
    db = app.config['DB_PATH']
    if cmd == 'backup':
        from .system import backup_now
        with app.app_context():
            print('backup:', *backup_now(app.config['BACKUP_DIR']))
    elif cmd == 'restore':
        src = argv[2]
        c = sqlite3.connect(src)
        ok = c.execute('PRAGMA integrity_check').fetchone()[0] == 'ok'
        c.close()
        if not ok:
            print('backup file failed integrity check; aborting')
            return 2
        print('Stop the server first. Current DB will be saved as', db + '.before-restore')
        if input('type RESTORE to continue: ') != 'RESTORE':
            return 1
        shutil.copy2(db, db + '.before-restore')
        shutil.copy2(src, db)
        for ext in ('-wal', '-shm'):
            if os.path.exists(db + ext):
                os.remove(db + ext)
        print('restored')
    elif cmd == 'platform-admin':
        email, name = argv[2].lower(), argv[3]
        pw = getpass.getpass('password: ')
        try:
            validate_password(pw)
        except ApiError as e:
            print(e.msg)
            return 2
        c = sqlite3.connect(db)
        c.execute("INSERT INTO users(tenant_id,role,email,email_verified,full_name,name_norm,password_hash,created_at) VALUES(NULL,'platform_super_admin',?,1,?,?,?,?)",
                  (email, name, norm_name(name), hash_pw(pw), now()))
        c.commit()
        print('created')
    elif cmd == 'check':
        c = sqlite3.connect(db)
        print(c.execute('PRAGMA integrity_check').fetchone()[0])
    else:
        print('unknown command')
        return 1
    return 0


if __name__ == '__main__':
    sys.exit(main(sys.argv))
