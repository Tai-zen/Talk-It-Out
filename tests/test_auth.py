import hashlib
import os
import tempfile
import unittest

import app as application
from werkzeug.security import check_password_hash


class AuthenticationTests(unittest.TestCase):
    def setUp(self):
        handle, self.database = tempfile.mkstemp(suffix=".sqlite3")
        os.close(handle)
        application.DATABASE = self.database
        application.init_db()
        application.app.config.update(TESTING=True, SECRET_KEY="test-secret")
        self.client = application.app.test_client()

    def tearDown(self):
        for suffix in ("", "-shm", "-wal"):
            try:
                os.remove(self.database + suffix)
            except FileNotFoundError:
                pass

    def register(self, email="test@example.com", password="StrongPass123"):
        return self.client.post("/register", json={
            "firstname": "Test", "lastname": "User",
            "email": email, "password": password,
        })

    def test_registration_creates_secure_account_and_session(self):
        response = self.register()
        self.assertEqual(response.status_code, 201)
        self.assertEqual(response.json["status"], "success")
        with application.get_db_connection() as conn:
            user = conn.execute("SELECT * FROM users WHERE email = ?", ("test@example.com",)).fetchone()
        self.assertTrue(check_password_hash(user["password_hash"], "StrongPass123"))
        self.assertEqual(self.client.get("/chat.html").status_code, 200)

    def test_duplicate_email_is_rejected(self):
        self.assertEqual(self.register().status_code, 201)
        response = self.register(email="TEST@example.com")
        self.assertEqual(response.status_code, 409)

    def test_login_accepts_email_and_rejects_wrong_password(self):
        self.register()
        self.client.get("/logout")
        failed = self.client.post("/login", json={"username": "test@example.com", "password": "wrong"})
        self.assertEqual(failed.status_code, 401)
        passed = self.client.post("/login", json={"username": "test@example.com", "password": "StrongPass123"})
        self.assertEqual(passed.status_code, 200)
        self.assertEqual(self.client.get("/chat.html").status_code, 200)

    def test_legacy_sha256_password_is_upgraded_on_login(self):
        legacy_password = "OldPassword123"
        with application.get_db_connection() as conn:
            conn.execute(
                "INSERT INTO users (id, username, email, password_hash) VALUES (?, ?, ?, ?)",
                ("legacy-user", "Legacy User", "legacy@example.com",
                 hashlib.sha256(legacy_password.encode()).hexdigest()),
            )
        response = self.client.post("/login", json={
            "username": "legacy@example.com", "password": legacy_password,
        })
        self.assertEqual(response.status_code, 200)
        with application.get_db_connection() as conn:
            stored = conn.execute(
                "SELECT password_hash FROM users WHERE id = ?", ("legacy-user",)
            ).fetchone()["password_hash"]
        self.assertTrue(check_password_hash(stored, legacy_password))

    def test_password_reset_token_changes_password_and_cannot_be_reused(self):
        self.register()
        with application.get_db_connection() as conn:
            user = conn.execute(
                "SELECT email, password_hash FROM users WHERE email = ?",
                ("test@example.com",),
            ).fetchone()
        token = application.password_reset_serializer.dumps(
            {"email": user["email"], "password_hash": user["password_hash"]},
            salt="talk-it-out-password-reset",
        )
        response = self.client.post("/reset-password", json={
            "token": token, "password": "BrandNewPass456",
        })
        self.assertEqual(response.status_code, 200)
        reused = self.client.post("/reset-password", json={
            "token": token, "password": "AnotherNewPass789",
        })
        self.assertEqual(reused.status_code, 400)
        self.client.get("/logout")
        login = self.client.post("/login", json={
            "username": "test@example.com", "password": "BrandNewPass456",
        })
        self.assertEqual(login.status_code, 200)

    def test_premium_status_requires_session_with_json_response(self):
        response = self.client.get("/premium_status")
        self.assertEqual(response.status_code, 401)
        self.assertEqual(response.json["status"], "error")

    def test_chat_requires_authentication(self):
        response = self.client.post("/chat.html", json={"msg": "Hello"})
        self.assertEqual(response.status_code, 401)


if __name__ == "__main__":
    unittest.main()
