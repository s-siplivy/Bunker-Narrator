"""Console command that resets a forgotten password: python -m app.reset_password NAME."""

import argparse
import getpass
import sys

from app.core import db, users
from app.core.config import load_config


def main() -> None:
    """Ask for a new password and store it."""
    parser = argparse.ArgumentParser(prog="python -m app.reset_password", description=__doc__)
    parser.add_argument("name", nargs="?", help="user name; leave it out to list the users")
    name = parser.parse_args().name

    path = load_config().db_path
    if not path.exists():
        sys.exit(f"No database at {path}.")
    db.init_db(path)
    with db.connect(path) as conn:
        names = users.user_names(conn)
    if name not in names:
        print("Users:", ", ".join(names) or "none")
        sys.exit(f"No user named '{name}'." if name else 0)

    password = getpass.getpass("New password: ")
    if len(password) < users.MIN_PASSWORD_LENGTH:
        sys.exit(f"The password needs at least {users.MIN_PASSWORD_LENGTH} characters.")
    if getpass.getpass("Repeat it: ") != password:
        sys.exit("The passwords differ.")
    with db.connect(path) as conn:
        users.set_password(conn, name, password)
    print("Password changed. Old logins of this user no longer work.")


if __name__ == "__main__":
    main()
