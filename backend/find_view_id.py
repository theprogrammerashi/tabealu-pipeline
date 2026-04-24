"""
Helper script to find your Tableau Cloud View ID.
Run this AFTER setting up your .env file with server URL, site ID, and PAT.

Usage:
  cd backend
  python find_view_id.py
"""
import sys
sys.path.insert(0, ".")

try:
    import tableauserverclient as TSC
except ImportError:
    print("ERROR: tableauserverclient not installed.")
    print("Run:   pip install tableauserverclient")
    sys.exit(1)

from app.core.config import settings

if not settings.TABLEAU_SERVER_URL:
    print("ERROR: TABLEAU_SERVER_URL not set in .env file")
    sys.exit(1)
if not settings.TABLEAU_TOKEN_NAME:
    print("ERROR: TABLEAU_TOKEN_NAME not set in .env file")
    sys.exit(1)

print("Connecting to Tableau Cloud...")
print(f"  Server: {settings.TABLEAU_SERVER_URL}")
print(f"  Site:   {settings.TABLEAU_SITE_ID}")
print(f"  Token:  {settings.TABLEAU_TOKEN_NAME}")

auth = TSC.PersonalAccessTokenAuth(
    settings.TABLEAU_TOKEN_NAME,
    settings.TABLEAU_TOKEN_VALUE,
    site_id=settings.TABLEAU_SITE_ID,
)
server = TSC.Server(settings.TABLEAU_SERVER_URL, use_server_version=True)

try:
    with server.auth.sign_in(auth):
        print("\n[OK] Connected successfully!\n")

        all_views, _ = server.views.get()

        print("=" * 60)
        print("YOUR VIEWS:")
        print("=" * 60)
        for view in all_views:
            print(f"  Name: {view.name}")
            print(f"  ID:   {view.id}")
            print(f"  ---")

        print()
        print("Copy the ID of the view that has your FSA transaction data")
        print("and paste it into your .env file as:")
        print()
        print("  TABLEAU_VIEW_ID=<paste-the-id-here>")
        print()

except Exception as e:
    print(f"\n[ERROR] Failed to connect: {e}")
    print("\nCheck your .env values:")
    print("  - TABLEAU_SERVER_URL (no trailing slash)")
    print("  - TABLEAU_SITE_ID (from URL after /site/)")
    print("  - TABLEAU_TOKEN_NAME and TABLEAU_TOKEN_VALUE")
