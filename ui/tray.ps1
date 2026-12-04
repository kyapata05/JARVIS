$ErrorActionPreference = 'Stop'
Add-Type -AssemblyName System.Windows.Forms,System.Drawing
Add-Type -ReferencedAssemblies System.Windows.Forms -TypeDefinition @'
using System;
using System.Runtime.InteropServices;
using System.Windows.Forms;
public class JarvisHotkey : NativeWindow, IDisposable {
    [DllImport("user32")] static extern bool RegisterHotKey(IntPtr h,int id,uint mod,uint key);
    [DllImport("user32")] static extern bool UnregisterHotKey(IntPtr h,int id);
    [DllImport("user32")] public static extern bool PostMessage(IntPtr h,int msg,IntPtr w,IntPtr l);
    [DllImport("user32")] public static extern bool DestroyIcon(IntPtr icon);
    [DllImport("user32", EntryPoint="GetWindowLongW")] static extern int GetWindowStyle(IntPtr h,int index);
    [DllImport("user32")] static extern IntPtr GetForegroundWindow();
    public event EventHandler Pressed;
    public bool Registered;
    public static bool IsPassiveIndicator(IntPtr h) {
        int style=GetWindowStyle(h,-20);
        const int required=0x08000088; // no activate, tool window, topmost
        return (style & required)==required && (style & 0x00040000)==0 && GetForegroundWindow()!=h;
    }
    public JarvisHotkey() {
        CreateHandle(new CreateParams());
        Registered=RegisterHotKey(Handle,1,0x4003,0x4A);
    }
    protected override void WndProc(ref Message m) {
        if(m.Msg==0x312 && m.WParam.ToInt32()==1 && Pressed!=null) Pressed(this,EventArgs.Empty);
        base.WndProc(ref m);
    }
    public void Dispose() { if(Registered) UnregisterHotKey(Handle,1); DestroyHandle(); }
}
'@
[Windows.Forms.Application]::EnableVisualStyles()
Add-Type -TypeDefinition (Get-Content -LiteralPath (Join-Path $PSScriptRoot 'ListeningIndicator.cs') -Raw -Encoding UTF8) -ReferencedAssemblies System,System.Windows.Forms,System.Drawing
$indicator = [ListeningIndicator]::new()
$base = $env:JARVIS_URL
$headers = @{Authorization="Bearer $env:JARVIS_TOKEN"}
$owner = [Diagnostics.Process]::GetProcessById([int]$env:JARVIS_PARENT)
function Api($route,$method='Get') {
    Invoke-RestMethod -Uri ($base+$route) -Method $method -Headers $headers -TimeoutSec 5 -UseBasicParsing
}
function MakeIcon($color) {
    $bmp=[Drawing.Bitmap]::new(32,32)
    $g=[Drawing.Graphics]::FromImage($bmp)
    $g.SmoothingMode='AntiAlias'
    $brush=[Drawing.SolidBrush]::new([Drawing.ColorTranslator]::FromHtml($color))
    $g.FillEllipse($brush,2,2,28,28)
    $g.DrawString('J',[Drawing.SystemFonts]::CaptionFont,[Drawing.Brushes]::White,10,7)
    $handle=$bmp.GetHicon()
    $image=[Drawing.Icon]::FromHandle($handle).Clone()
    [void][JarvisHotkey]::DestroyIcon($handle)
    $brush.Dispose(); $g.Dispose(); $bmp.Dispose()
    return $image
}
$green=MakeIcon '#18714f'
$gray=MakeIcon '#626774'
$amber=MakeIcon '#926319'
$tray=[Windows.Forms.NotifyIcon]::new()
$tray.Icon=$amber
$tray.Text='JARVIS - starting'
$menu=[Windows.Forms.ContextMenuStrip]::new()
$pause=$menu.Items.Add('Pause listening')
$resume=$menu.Items.Add('Resume listening')
$indicatorToggle=$menu.Items.Add('Show status window')
$indicatorToggle.CheckOnClick=$true
$indicatorToggle.Checked=$true
function UpdateIndicator($status) {
    if ($indicatorToggle.Checked -and $status.state -eq 'conversation' -and $status.phase -ne 'ending' -and !$status.paused) {
        $indicator.ShowPhase($status.phase)
        if (!$indicator.Visible) { $indicator.Show() }
    } elseif ($indicator.Visible) {
        $indicator.Hide()
    }
}
$indicatorToggle.add_CheckedChanged({ UpdateIndicator $script:lastStatus })
$chat=$menu.Items.Add('Open Chat Console')
$type=$menu.Items.Add('Quick command')
$dashboard=$menu.Items.Add('Open dashboard')
$settings=$menu.Items.Add('Settings')
$geminiKey=$menu.Items.Add('Set Gemini API key')
$log=$menu.Items.Add('View logs')
$quit=$menu.Items.Add('Quit JARVIS')
$tray.ContextMenuStrip=$menu
$tray.Visible=$true
$form=[Windows.Forms.Form]::new()
$form.Text='Ask JARVIS'
$form.Size=[Drawing.Size]::new(480,220)
$form.MinimumSize=$form.Size
$form.StartPosition='CenterScreen'
$form.TopMost=$true
$box=[Windows.Forms.TextBox]::new()
$box.SetBounds(16,18,335,26)
$send=[Windows.Forms.Button]::new()
$send.Text='Send'
$send.SetBounds(360,16,84,28)
$reply=[Windows.Forms.TextBox]::new()
$reply.Multiline=$true
$reply.ReadOnly=$true
$reply.ScrollBars='Vertical'
$reply.SetBounds(16,60,428,98)
$form.Controls.AddRange(@($box,$send,$reply))
$form.AcceptButton=$send
$form.add_FormClosing({param($sender,$eventArgs) $eventArgs.Cancel=$true; $form.Hide()})
function ShowInput { $form.Show(); $form.Activate(); [void]$box.Focus() }
function OpenChat {
    if ($env:JARVIS_TRAY_TEST -eq '1') {
        $evidence.hotkey_opens_chat=$true
        ShowInput
    } else {
        Start-Process ($base+'/chat#'+$env:JARVIS_TOKEN)
    }
}
$hotkey=[JarvisHotkey]::new()
$hotkey.add_Pressed({OpenChat})
if(!$hotkey.Registered) { $chat.Text='Open Chat Console (hotkey unavailable)' }
$chat.add_Click({OpenChat})
$type.add_Click({ShowInput})
$tray.add_DoubleClick({OpenChat})
$send.add_Click({
    if(!$box.Text.Trim() -or $script:pending){return}
    $client=[Net.WebClient]::new()
    $client.Encoding=[Text.UTF8Encoding]::new($false)
    $client.Headers['Authorization']=$headers.Authorization
    $client.Headers['Content-Type']='application/json'
    $script:client=$client
    $script:pending=$client.UploadStringTaskAsync([Uri]($base+'/command'),'POST',(@{text=$box.Text}|ConvertTo-Json -Compress))
    $reply.Text='Working...'; $box.Clear(); $send.Enabled=$false
})
$pause.add_Click({try {[void](Api '/pause' 'Post')}catch{$tray.ShowBalloonTip(3000,'JARVIS','Pause failed. Check the desktop log.','Error')}})
$resume.add_Click({try {[void](Api '/resume' 'Post')}catch{$tray.ShowBalloonTip(3000,'JARVIS','Resume failed. Check the desktop log.','Error')}})
$dashboard.add_Click({Start-Process ($base+'/#'+$env:JARVIS_TOKEN)})
$settings.add_Click({Start-Process notepad.exe -ArgumentList ('"'+(Join-Path (Split-Path $PSScriptRoot) 'config.yaml')+'"')})
$geminiKey.add_Click({
    Start-Process powershell.exe -WorkingDirectory (Split-Path $PSScriptRoot) -WindowStyle Normal -ArgumentList '-NoProfile -NoExit -Command python setup_gemini.py'
})
$log.add_Click({Start-Process explorer.exe -ArgumentList ('"'+(Join-Path $env:JARVIS_DATA 'logs')+'"')})
$quit.add_Click({try {[void](Api '/quit' 'Post')}finally{[Windows.Forms.Application]::ExitThread()}})
$timer=[Windows.Forms.Timer]::new()
$timer.Interval=300
$script:lastAlert=0
$script:stage=if(Test-Path -LiteralPath (Join-Path $env:JARVIS_DATA "tray-test.json")){5}else{0}
$evidence=@{}
$timer.add_Tick({
    if($owner.HasExited){[Windows.Forms.Application]::ExitThread();return}
    if($script:pending -and $script:pending.IsCompleted){
        try{$reply.Text=($script:pending.GetAwaiter().GetResult()|ConvertFrom-Json).message}
        catch{$reply.Text='The command failed. Try again.'}
        $script:pending=$null; $script:client.Dispose(); $send.Enabled=$true
    }
    try{
        $status=Api ("/status?alert_after="+$script:lastAlert)
        $script:lastStatus=$status
        foreach ($notice in $status.notifications.items) {
            if ($notice.id -le [int]$status.last_notification) {
                $script:lastAlert=$notice.id
                continue
            }
            $tray.ShowBalloonTip(5000,'JARVIS reminder',$notice.message,[Windows.Forms.ToolTipIcon]::Info)
            $script:lastAlert=$notice.id
            Invoke-RestMethod -Uri ($base+'/tray-notified') -Method Post -UseBasicParsing -Headers $headers -ContentType 'application/json' -Body (@{id=$notice.id}|ConvertTo-Json -Compress) -TimeoutSec 3 | Out-Null
        }
        UpdateIndicator $status
        $tray.Text='JARVIS - '+$status.state
        $tray.Icon=if($status.paused){$gray}elseif($status.state -in @('listening','conversation')){$green}else{$amber}
        $pause.Enabled=!$status.paused
        $resume.Enabled=$status.paused
        if($env:JARVIS_TRAY_TEST -eq '1'){
            switch($script:stage){
                0 {if($status.state -eq 'listening'){
                    $evidence.indicator_standby_hidden=!$indicator.Visible
                    UpdateIndicator @{state='conversation';phase='listening';paused=$false}
                    $evidence.indicator_conversation_visible=$indicator.Visible -and $indicator.StatusText.StartsWith('Listening')
                    $evidence.indicator_unobtrusive=[JarvisHotkey]::IsPassiveIndicator($indicator.Handle)
                    $bounds=[Windows.Forms.Screen]::PrimaryScreen.WorkingArea
                    $evidence.indicator_placed=$bounds.Contains($indicator.Bounds) -and ($bounds.Right-$indicator.Right -le 24) -and ($bounds.Bottom-$indicator.Bottom -le 24)
                    UpdateIndicator @{state='conversation';phase='ending';paused=$false}
                    $evidence.indicator_abort_hidden=!$indicator.Visible
                    $evidence.first_voice=$status.voice_pid;$evidence.first_bridge=$status.bridge_pid
                    $pause.PerformClick();$script:stage=1}}
                1 {if($status.paused -and !$status.voice_pid -and !$status.bridge_pid){
                    $evidence.indicator_paused_hidden=!$indicator.Visible
                    $evidence.pause_released=!(Get-Process -Id $evidence.first_voice,$evidence.first_bridge -ErrorAction SilentlyContinue)
                    $resume.PerformClick();$script:stage=2}}
                2 {if($status.state -eq 'listening'){
                    $evidence.indicator_resumed_hidden=!$indicator.Visible
                    $evidence.resumed_voice=$status.voice_pid;$evidence.resumed_bridge=$status.bridge_pid
                    $evidence.hotkey_registered=$hotkey.Registered
                    [void][JarvisHotkey]::PostMessage($hotkey.Handle,0x312,[IntPtr]1,[IntPtr]0)
                    $script:stage=3}}
                3 {if($form.Visible){$box.Text='two plus two';$send.PerformClick();$script:stage=4}}
                4 {if($reply.Text -eq 'Four.'){$evidence.hotkey_reply=$reply.Text;$form.Hide()
                    $evidence|ConvertTo-Json|Set-Content -LiteralPath (Join-Path $env:JARVIS_DATA 'tray-test.json')
                    $script:stage=5}}
            }
        }
    }catch{$tray.Text='JARVIS - reconnecting';$tray.Icon=$amber;$script:lastStatus=$null;$indicator.Hide()}
})
Invoke-RestMethod -Uri ($base+'/tray-ready') -Method Post -UseBasicParsing -Headers $headers -ContentType 'application/json' -Body (@{pid=$PID;registered=$hotkey.Registered}|ConvertTo-Json -Compress) | Out-Null
$timer.Start()
try{[Windows.Forms.Application]::Run()}finally{
    $timer.Stop();$timer.Dispose();$tray.Visible=$false;$tray.Dispose()
    $hotkey.Dispose();$green.Dispose();$amber.Dispose();$gray.Dispose();$menu.Dispose();$form.Dispose();$indicator.Dispose()
}
