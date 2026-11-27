"""Shared test setup: registered users for the access gate.

Tests lower the password work factor so they run quickly. Each stored hash
records its own work factor, so this does not weaken real users.
"""

from recall_check import access

access.ITERATIONS = 1_000

PASSWORD = "test-password"
USERS = [("Test Manager", "manager"), ("Ana", "manager"), ("Ben", "floor")]


def add_users(conn):
    for name, role in USERS:
        access.add_user(conn, name, role, PASSWORD)
