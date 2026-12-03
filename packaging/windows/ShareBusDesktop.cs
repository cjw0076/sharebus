using System;
using System.Diagnostics;
using System.Drawing;
using System.IO;
using System.Reflection;
using System.Runtime.InteropServices;
using System.Security.Cryptography;
using System.Text;
using System.Threading.Tasks;
using System.Windows.Forms;
using Microsoft.Web.WebView2.Core;
using Microsoft.Web.WebView2.WinForms;

[assembly: AssemblyTitle("ShareBus Desktop")]
[assembly: AssemblyProduct("ShareBus Desktop")]
[assembly: AssemblyVersion("0.2.0.1")]
[assembly: AssemblyInformationalVersion("0.2.0-alpha.1")]

internal sealed class ShareBusDesktop : Form
{
    const string Version = "0.2.0-alpha.1";
    readonly string workspace;
    readonly WebView2 view = new WebView2();
    readonly Label loading = new Label();
    [DllImport("user32.dll")] static extern bool SetProcessDPIAware();

    [STAThread]
    static int Main(string[] args)
    {
        if (args.Length == 1 && args[0] == "--version") {
            Console.WriteLine("ShareBus Desktop " + Version);
            return 0;
        }
        if (args.Length != 0 && (args.Length != 2 || args[0] != "--workspace")) {
            Console.Error.WriteLine("Usage: ShareBus.exe [--workspace EXISTING_FOLDER | --version]");
            return 2;
        }
        SetProcessDPIAware();
        Application.EnableVisualStyles();
        Application.SetCompatibleTextRenderingDefault(false);
        string folder;
        if (args.Length == 2) {
            folder = Path.GetFullPath(args[1]);
        } else {
            using (var picker = new FolderBrowserDialog()) {
                picker.Description = "ShareBus 작업실 폴더를 선택하세요";
                picker.ShowNewFolderButton = true;
                if (picker.ShowDialog() != DialogResult.OK) return 0;
                folder = picker.SelectedPath;
            }
        }
        if (!Directory.Exists(folder)) {
            MessageBox.Show("작업실 폴더를 찾을 수 없습니다.", "ShareBus");
            return 2;
        }
        using (var form = new ShareBusDesktop(folder)) Application.Run(form);
        return 0;
    }

    ShareBusDesktop(string folder)
    {
        workspace = folder;
        Text = "ShareBus · " + new DirectoryInfo(folder).Name;
        Icon = Icon.ExtractAssociatedIcon(Application.ExecutablePath);
        Size = new Size(1200, 800);
        MinimumSize = new Size(420, 360);
        StartPosition = FormStartPosition.CenterScreen;
        view.Dock = DockStyle.Fill;
        loading.Text = "작업실을 여는 중입니다…";
        loading.TextAlign = ContentAlignment.MiddleCenter;
        loading.Dock = DockStyle.Fill;
        Controls.Add(view);
        Controls.Add(loading);
        Shown += async delegate { await OpenWorkspace(); };
    }

    string[] Connect()
    {
        string root = AppDomain.CurrentDomain.BaseDirectory;
        var start = new ProcessStartInfo(Path.Combine(root, "python", "python.exe"), "-B -X utf8 desktop_session.py");
        start.WorkingDirectory = root;
        start.UseShellExecute = false;
        start.CreateNoWindow = true;
        start.RedirectStandardInput = true;
        start.RedirectStandardOutput = true;
        start.StandardOutputEncoding = Encoding.UTF8;
        using (var child = Process.Start(start)) {
            // UTF-8 over an anonymous pipe. The workspace and capability never appear in argv.
            byte[] bytes = Encoding.UTF8.GetBytes(workspace + "\n");
            child.StandardInput.BaseStream.Write(bytes, 0, bytes.Length);
            child.StandardInput.Close();
            string url = child.StandardOutput.ReadLine();
            string cookieName = child.StandardOutput.ReadLine();
            string token = child.StandardOutput.ReadLine();
            child.WaitForExit();
            Uri address;
            if (child.ExitCode != 0 || !Uri.TryCreate(url, UriKind.Absolute, out address) ||
                address.Scheme != "http" || address.Host != "127.0.0.1" || address.IsDefaultPort ||
                !String.IsNullOrEmpty(address.UserInfo) || address.PathAndQuery != "/" ||
                !String.IsNullOrEmpty(address.Fragment) || String.IsNullOrEmpty(cookieName) ||
                !cookieName.StartsWith("sharebus_", StringComparison.Ordinal) || String.IsNullOrEmpty(token))
                throw new InvalidOperationException("작업실 서비스에 연결할 수 없습니다. 작업실 경로와 ShareBus 설치 상태를 확인하세요.");
            return new string[] {address.GetLeftPart(UriPartial.Authority), cookieName, token};
        }
    }

    async Task OpenWorkspace()
    {
        try {
            string profile;
            using (var sha = SHA256.Create()) {
                string key = BitConverter.ToString(sha.ComputeHash(Encoding.UTF8.GetBytes(workspace.ToUpperInvariant()))).Replace("-", "");
                profile = Path.Combine(Environment.GetFolderPath(Environment.SpecialFolder.LocalApplicationData), "ShareBus", "WebView2", key);
            }
            var env = await CoreWebView2Environment.CreateAsync(null, profile);
            if (IsDisposed) return;
            await view.EnsureCoreWebView2Async(env);
            if (IsDisposed) return;
            string[] connection = await Task.Run((Func<string[]>)Connect);
            if (IsDisposed) return;
            string origin = connection[0];
            var core = view.CoreWebView2;
            core.Settings.AreDevToolsEnabled = false;
            core.Settings.AreHostObjectsAllowed = false;
            core.Settings.IsWebMessageEnabled = false;
            core.Settings.IsStatusBarEnabled = false;
            EventHandler<CoreWebView2NavigationStartingEventArgs> sameOrigin = delegate(object s, CoreWebView2NavigationStartingEventArgs e) {
                Uri target;
                if (!Uri.TryCreate(e.Uri, UriKind.Absolute, out target) ||
                    !String.Equals(origin, target.GetLeftPart(UriPartial.Authority), StringComparison.OrdinalIgnoreCase))
                    e.Cancel = true;
            };
            core.NavigationStarting += sameOrigin;
            core.FrameNavigationStarting += sameOrigin;
            core.NewWindowRequested += delegate(object s, CoreWebView2NewWindowRequestedEventArgs e) { e.Handled = true; };
            core.PermissionRequested += delegate(object s, CoreWebView2PermissionRequestedEventArgs e) { e.State = CoreWebView2PermissionState.Deny; };
            var cookie = core.CookieManager.CreateCookie(connection[1], connection[2], "127.0.0.1", "/");
            cookie.IsHttpOnly = true;
            cookie.SameSite = CoreWebView2CookieSameSiteKind.Strict;
            core.CookieManager.AddOrUpdateCookie(cookie);
            core.Navigate(origin + "/");
            loading.Hide();
        } catch (Exception ex) {
            if (IsDisposed) return;
            loading.Text = ex is WebView2RuntimeNotFoundException
                ? "Microsoft Edge WebView2 Runtime을 설치한 후 ShareBus를 다시 여세요."
                : (ex is InvalidOperationException ? ex.Message : "ShareBus 작업실을 열지 못했습니다. 설치 상태를 확인하세요.");
        }
    }
}
