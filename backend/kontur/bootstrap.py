"""One-time administrator setup; run interactively with the migrator DB identity."""
import getpass
import uuid

from sqlalchemy import create_engine, text

from .auth import Credentials, audit, hash_password
from .config import load_settings


def main():
    email = input('Administrator email: ')
    password = getpass.getpass('Administrator password (at least 12 characters): ')
    if password != getpass.getpass('Repeat password: '):
        raise SystemExit('Passwords do not match')
    try:
        data = Credentials(email=email, password=password)
    except ValueError:
        raise SystemExit('Invalid credentials') from None
    pw_hash = hash_password(data.password)
    engine = create_engine(load_settings().database_url.get_secret_value())
    with engine.begin() as conn:
        conn.execute(text('SELECT pg_advisory_xact_lock(648239123)'))
        if conn.execute(text("SELECT EXISTS (SELECT 1 FROM users WHERE role='ADMIN')")).scalar_one():
            raise SystemExit('An administrator already exists; bootstrap refused')
        uid = uuid.uuid4()
        conn.execute(text("INSERT INTO users (id,email,password_hash,role) VALUES (:id,:email,:hash,'ADMIN')"),
                     {'id': uid, 'email': data.email, 'hash': pw_hash})
        audit(conn, 'admin.bootstrap', uid, 'user', uid)
    engine.dispose()
    print('Administrator created.')


if __name__ == '__main__':
    main()
