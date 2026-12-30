# NexusLoan Project Runbook

## Canonical local workflow

Use this workflow for the existing project database. It uses `db.sqlite3`, which is the database containing the existing project users and loans. Run only one development server.

```bash
cd /home/ubuntu/Documents/ZIPS/Others/Test/Loan-Manager

# Configure the current terminal for local development.
export SECRET_KEY='replace-this-with-a-local-secret'
export DEBUG=True
export ALLOWED_HOSTS='127.0.0.1,localhost'

# Apply any pending schema migrations to db.sqlite3.
../venv/bin/python manage.py migrate

# Start the one application server.
../venv/bin/python manage.py runserver 127.0.0.1:8011
```

Open `http://127.0.0.1:8011/`. Keep the server terminal running. Stop it with `Ctrl+C` before starting it again. Do not run `manage_local.py runserver` at the same time; that command uses the separate `local.sqlite3` database and is only for isolated previews/tests.

## Existing database checks

Run these commands from a second terminal, without starting another server:

```bash
cd /home/ubuntu/Documents/ZIPS/Others/Test/Loan-Manager
export SECRET_KEY='replace-this-with-a-local-secret'
../venv/bin/python manage.py showmigrations
../venv/bin/python manage.py shell -c "from django.db import connection; from django.contrib.auth.models import User; print(connection.settings_dict['NAME']); print(list(User.objects.values_list('username','is_active','is_staff')))"
```

The application must report a database path ending in `db.sqlite3`. If it reports `local.sqlite3`, the wrong runner is being used.

## Password changes

Always use the same runner as the server:

```bash
cd /home/ubuntu/Documents/ZIPS/Others/Test/Loan-Manager
export SECRET_KEY='replace-this-with-a-local-secret'
../venv/bin/python manage.py changepassword <username>
```

For example, if the server is running from `manage.py`, changing a password with `manage_local.py` will not change the password in the active `db.sqlite3` database.

## Common startup problems

- `Invalid username or password`: the username/password is not valid in `db.sqlite3`, or the password was changed using the other database runner.
- Generic `Server Error (500)` before the page loads: `SECRET_KEY` is missing. Set it in the same terminal before running `manage.py`.
- `That port is already in use`: an older server is still running. Stop that process with `Ctrl+C`; do not start a second server on the same port.
- `No directory at staticfiles`: this is a development static-files warning. It is separate from authentication and does not cause invalid credentials.

## Production note

Do not use Django's development server in production. Set a strong protected `SECRET_KEY`, use `DEBUG=False`, configure the real database through environment variables, run migrations after a backup, collect static files, and use the approved WSGI/ASGI process.
