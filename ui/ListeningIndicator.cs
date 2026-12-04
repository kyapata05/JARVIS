using System;
using System.Drawing;
using System.Windows.Forms;

public sealed class ListeningIndicator : Form
{
    private readonly Panel accent = new Panel();
    private readonly Label status = new Label();
    private readonly Font titleFont = new Font("Segoe UI", 8, FontStyle.Bold);
    private readonly Font statusFont = new Font("Segoe UI Semibold", 11);

    public ListeningIndicator()
    {
        Name = "JarvisListeningIndicator";
        Text = "JARVIS status";
        FormBorderStyle = FormBorderStyle.None;
        ShowInTaskbar = false;
        StartPosition = FormStartPosition.Manual;
        TopMost = true;
        AutoScaleDimensions = new SizeF(96, 96);
        AutoScaleMode = AutoScaleMode.Dpi;
        ClientSize = new Size(222, 62);
        BackColor = Color.FromArgb(22, 30, 33);

        accent.Dock = DockStyle.Left;
        accent.Width = 4;
        var title = new Label {
            Text = "JARVIS", AutoSize = true, Location = new Point(16, 9),
            ForeColor = Color.FromArgb(185, 202, 204), Font = titleFont
        };
        status.Font = statusFont;
        status.AutoSize = true;
        status.Location = new Point(16, 29);
        status.ForeColor = Color.WhiteSmoke;
        Controls.AddRange(new Control[] { accent, title, status });
        ShowPhase("starting");
    }

    protected override bool ShowWithoutActivation { get { return true; } }

    protected override CreateParams CreateParams
    {
        get {
            var parameters = base.CreateParams;
            // Keep the indicator out of Alt+Tab and leave focus in the current application.
            parameters.ExStyle |= 0x08000080; // WS_EX_NOACTIVATE | WS_EX_TOOLWINDOW
            return parameters;
        }
    }

    public string StatusText { get { return status.Text; } }

    public void ShowPhase(string phase)
    {
        string text;
        Color colour;
        switch (phase) {
            case "waiting": text = "Say “Jarvis” to start"; colour = Color.MediumTurquoise; break;
            case "listening": text = "Listening…"; colour = Color.MediumSpringGreen; break;
            case "working": text = "Working…"; colour = Color.Khaki; break;
            case "speaking": text = "Speaking…"; colour = Color.LightSkyBlue; break;
            case "paused": text = "Microphone paused"; colour = Color.Silver; break;
            case "preparing": text = "Getting ready…"; colour = Color.Khaki; break;
            case "restarting": text = "Restarting…"; colour = Color.Khaki; break;
            case "disconnected": text = "Reconnecting…"; colour = Color.Silver; break;
            default: text = "Starting…"; colour = Color.Khaki; break;
        }
        status.Text = text;
        accent.BackColor = colour;
        var area = Screen.PrimaryScreen.WorkingArea;
        Location = new Point(Math.Max(area.Left, area.Right - Width - 16),
                             Math.Max(area.Top, area.Bottom - Height - 16));
    }

    protected override void Dispose(bool disposing)
    {
        base.Dispose(disposing);
        if (disposing) { titleFont.Dispose(); statusFont.Dispose(); }
    }
}
