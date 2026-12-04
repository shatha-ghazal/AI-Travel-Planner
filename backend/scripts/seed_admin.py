import argparse
import sys
import warnings
from getpass import GetPassWarning, getpass

from pydantic import ValidationError
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session

from app.auth.accounts import create_account
from app.core.config import Settings
from app.db.session import create_database_engine
from app.schemas.auth import Registration


def main() -> int:
    parser = argparse.ArgumentParser(description="Create an administrator using a hidden password prompt.")
    parser.add_argument("--email", required=True)
    args = parser.parse_args()
    if not sys.stdin.isatty():
        print("Run this command in an interactive terminal.", file=sys.stderr)
        return 2

    try:
        with warnings.catch_warnings():
            warnings.simplefilter("error", GetPassWarning)
            password = getpass("Administrator password: ")
            confirmation = getpass("Confirm password: ")
        if password != confirmation:
            print("Passwords do not match.", file=sys.stderr)
            return 2
        credentials = Registration(email=args.email, password=password)
        url = Settings().sqlalchemy_url()
    except (ValidationError, EOFError, KeyboardInterrupt, GetPassWarning):
        print("Administrator setup cancelled or credentials or configuration are invalid.", file=sys.stderr)
        return 2
    if url is None:
        print("Configure the project database before seeding an administrator.", file=sys.stderr)
        return 2

    engine = create_database_engine(url)
    try:
        with Session(engine) as db:
            account = create_account(db, credentials.email, credentials.password.get_secret_value(), "admin")
            if account is None:
                print("An account with that email already exists.", file=sys.stderr)
                return 1
            db.commit()
    except SQLAlchemyError:
        print("Administrator creation failed. Check the project database and migrations.", file=sys.stderr)
        return 1
    finally:
        engine.dispose()
    print("Administrator account created.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
