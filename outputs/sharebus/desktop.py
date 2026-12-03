"""Show a selected local Sharebus workspace in a Windows WebView2 window."""
import argparse
from pathlib import Path
import sys
from urllib.parse import urlsplit

from desktop_connection import open_session


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--workspace", type=Path, default=Path.cwd(), help="Directory for this workspace")
    args = parser.parse_args()
    if sys.platform != "win32":
        parser.exit(1, "The desktop shell requires Windows and WebView2. Use sharebus open for the browser console.\n")
    try:
        import webview
    except ImportError:
        parser.exit(1, 'Install the desktop dependency with pip install "sharebus-local[desktop]".\n')
    workspace = args.workspace.absolute()
    url, cookie_name, token = open_session(workspace)
    origin = urlsplit(url)
    webview.settings["ALLOW_FILE_URLS"] = False
    webview.settings["ALLOW_DOWNLOADS"] = True
    window = webview.create_window("ShareBus — " + workspace.name, html="<title>ShareBus</title>",
                                   width=1250, height=850, min_size=(640, 480), text_select=True)

    def connect():
        # The first document is an inert, local bootstrap. Install native navigation
        # policy and the HttpOnly cookie before the WebView visits the broker.
        window.events.loaded -= connect
        from System import Action
        from Microsoft.Web.WebView2.Core import CoreWebView2CookieSameSiteKind

        def navigate():
            core = window.native.webview.CoreWebView2

            def allow_room(_sender, event):
                destination = urlsplit(str(event.Uri))
                event.Cancel = (destination.scheme, destination.netloc) != (origin.scheme, origin.netloc)

            def prevent_popup(_sender, event):
                event.Handled = True

            core.NavigationStarting += allow_room
            core.FrameNavigationStarting += allow_room
            core.NewWindowRequested += prevent_popup
            core.Settings.AreHostObjectsAllowed = False
            core.Settings.AreDevToolsEnabled = False
            core.Settings.IsWebMessageEnabled = False
            cookie = core.CookieManager.CreateCookie(cookie_name, token, origin.hostname, "/")
            cookie.IsHttpOnly = True
            cookie.SameSite = CoreWebView2CookieSameSiteKind.Strict
            core.CookieManager.AddOrUpdateCookie(cookie)
            core.Navigate(url + "/")

        window.native.Invoke(Action(navigate))

    window.events.loaded += connect
    webview.start(gui="edgechromium", private_mode=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
