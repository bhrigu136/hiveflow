# Staging authentication

Only the dev-1 staging entry point installs Google sign-in. Keep the browser
password gate and the isolated Render database. Never copy a production
database URL, Flask secret or session cookie into staging.

Set STAGING_ALLOWED_EMAIL to one test mailbox. Use a verified MAIL_SENDER
and BREVO_API_KEY. Prefer a separate free test key. A shared Brevo account
shares quota. All staging mail is limited to the approved address and labeled
in the subject. Removing the approved address disables personal access and mail.

Use a Google web client with GOOGLE_CLIENT_ID and GOOGLE_CLIENT_SECRET.
Add this exact authorized redirect URI and preserve existing URIs.

    https://hiveflow-dev1-staging.onrender.com/auth/google/callback

If the consent screen is in testing, include the approved account as a test
user. Google sign-in requests only openid and email. It does not connect Calendar.
Keep the browser gate enabled when returning from email or Google.

1. Register with the approved email and a unique staging password.
2. For an existing unverified account, sign in with the email and password
   and request another verification email. Open the latest link.
3. Sign in, sign out, then use Forgot password and the code in your email.
4. Sign out and choose Sign in with Google using the same verified email.

A successful configuration check at startup confirms settings are present.
It cannot validate provider credentials, mail delivery or consent. Verify
these steps in a real browser before relying on the integration.
