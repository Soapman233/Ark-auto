global using System.IO;
global using System.Text.Json.Nodes;
using System.Text;
using System.Windows;
using System.Diagnostics;
using System.Runtime.InteropServices;

namespace ArkAuto;

internal static class Program
{
    [DllImport("user32.dll")]
    static extern bool SetForegroundWindow(IntPtr hWnd);
    [DllImport("user32.dll")]
    static extern bool ShowWindow(IntPtr hWnd, int command);
    public static readonly string Version="v"+typeof(Program).Assembly.GetName().Version!.ToString(3);
    public static string BuildId(string root)
    {
        var folder=new DirectoryInfo(root);
        return folder.Parent?.Name=="packs" && folder.Name.Length==16 && folder.Name.All(Uri.IsHexDigit)
            ? folder.Name : typeof(Program).Module.ModuleVersionId.ToString("N")[..12].ToUpperInvariant();
    }
    internal static bool SameClient(string? running,string? requested) =>
        !string.IsNullOrEmpty(running)&&string.Equals(running,requested,StringComparison.OrdinalIgnoreCase);
    static int ShowExisting()
    {
        using var current=Process.GetCurrentProcess();
        foreach(var other in Process.GetProcessesByName(current.ProcessName)){
            using(other){
                try {
                    if(other.Id==current.Id||other.SessionId!=current.SessionId||other.MainWindowHandle==IntPtr.Zero)continue;
                    var path=other.MainModule?.FileName;
                    if(SameClient(path,Environment.ProcessPath)){
                        ShowWindow(other.MainWindowHandle,9);
                        if(!SetForegroundWindow(other.MainWindowHandle)){
                            MessageBox.Show("卫戍助手已在运行，请从任务栏切换到原窗口。","卫戍助手");
                            return 3;
                        }
                        return 0;
                    }
                    MessageBox.Show($"另一份卫戍助手正在运行。为避免重复接管，本次 {Version} 未启动。\n\n当前程序\n{path}\n\n请在任务停止后关闭原窗口，再打开新版。","卫戍助手 · 版本冲突",
                        MessageBoxButton.OK,MessageBoxImage.Information);
                    return 3;
                }catch(Exception ex) when(ex is InvalidOperationException or System.ComponentModel.Win32Exception){ }
            }
        }
        MessageBox.Show($"卫戍助手正在启动或退出。本次 {Version} 未启动，请稍后再试。","卫戍助手");
        return 3;
    }
    public static bool HasEngine(string root) =>
        new[]{"tools/desktop_worker.py","tools/desktop_control.py","tools/desktop_probe.py","tools/desktop_policy.py","tools/desktop_pivot.py","tools/desktop_clock.py","tools/ladder_adb.py",
              "tools/desktop_capture.py","tools/desktop_core_guard.py","tools/desktop_recovery.py","tools/desktop_spectator.py","tools/desktop_stop_channel.py","tools/desktop_policy_receipt.py","tools/desktop_solo_perf.py",
                "tools/desktop_joint.py","tools/desktop_briefing.py","tools/desktop_terrain.py","tools/desktop_roster.py",
                "tools/desktop_facing.py","tools/desktop_read_timing.py","tools/desktop_board_evidence.py",
                "tools/desktop_shop_recovery.py","tools/desktop_rescan_budget.py","tools/desktop_shop_audit.py",
                "tools/desktop_ready.py","tools/desktop_ready_failure.py","tools/desktop_ready_dispatch.py","tools/desktop_pc_settle.py","tools/desktop_pc_timer.py","tools/desktop_pc_clock.py","tools/desktop_pc_stage.py","tools/desktop_pc_continuity.py",".runtime/pc-clock-v1.bin","tools/desktop_round_read.py",
                "tools/desktop_round_order.py","tools/desktop_obstruction.py","tools/desktop_task_stop.py",
                "tools/desktop_replacement.py","tools/desktop_sale_guard.py",
                "tools/desktop_move_guard.py","tools/desktop_drag_geometry.py","tools/desktop_move_audit.py","tools/desktop_deployment_recovery.py","tools/desktop_first_field.py","tools/desktop_bench.py",
                "tools/desktop_bench_review.py","tools/desktop_lesson_economy.py",
                "tools/desktop_squad.py","tools/desktop_squad.mjs","tools/desktop_squad_rules.mjs",
                "tools/desktop_alliance.py","tools/desktop_alliance.mjs",
                "tools/desktop_course.py","tools/desktop_training.py","tools/desktop_lesson.py","tools/desktop_guide.py",
                "tools/desktop_bison_probe.py","tools/desktop_lesson_view.py","tools/desktop_lesson_move.py","tools/desktop_text.py",
                "tools/desktop_lesson_follow.py","tools/desktop_lesson_evidence.py",
                "tools/desktop_prep_link.py",
                "tools/desktop_lesson_board.py","tools/desktop_tutorial.py","tools/desktop_tutorial_board.py",
                "tools/desktop_candidates.py","tools/desktop_candidates.mjs","tools/desktop_pair_evidence.mjs","tools/desktop_resolution.py","tools/desktop_operator_details.py",
              "tools/desktop_draft.py","tools/desktop_opening.py","tools/desktop_rank.py","tools/desktop_tactic_clock.py","tools/desktop_tactic_dispatch.py","tools/desktop_reverse.py",
              "tools/desktop_supply.py","tools/desktop_supply_view.py","tools/desktop_supply_clock.py","tools/desktop_supply_confirm.py",
              "tools/desktop_supply_rack.py","tools/desktop_supply_audit.py","tools/desktop_supply_native.py",
              "tools/desktop_mumu_supply_view.py","tools/desktop_mumu_supply_policy.py","tools/desktop_phase_watch.py",
              "tools/ladder_idle.py","tools/ladder_performance.py","tools/ladder_vision.py",
              "tools/desktop_portrait.py","tools/desktop_shop.py","tools/ark_shop_name.py","tools/desktop_funds.py","tools/desktop_fastview.py","tools/ladder_recovery.py","tools/desktop_reward.py","tools/desktop_beacon.py","tools/desktop_equipment_reward.py","tools/desktop_coupon.py","tools/desktop_equipment_detail.py",
              "tools/desktop_diagnostics.py",".runtime/ark-full/ArkHarness/runtime/python.exe",".runtime/ark-full/ArkHarness/config.yaml",
              "tools/desktop_alpha.py","tools/desktop_alpha040.py","tools/desktop_alpha040.mjs","tools/desktop_alpha_state.mjs",
              ".runtime/ark-full/ArkHarness/engines/alpha040/ark_alpha040.exe",
              ".runtime/ark-full/ArkHarness/engines/alpha040/assets.json",
              ".runtime/ark-full/ArkHarness/models/alpha-ark/placement.onnx",
              ".runtime/ark-full/ArkHarness/models/alpha-ark/scorer.onnx"}.All(s=>File.Exists(Path.Combine(root,s)))
        &&AlphaModel.Installed(root);
    public static string FindRoot()
    {
        var dir = new DirectoryInfo(AppContext.BaseDirectory);
        while(dir!=null&&!File.Exists(Path.Combine(dir.FullName,"client/data/styles.json")))dir=dir.Parent;
        return dir?.FullName??throw new IOException("未找到流派数据。请完整解压客户端后再运行。");
    }

    [STAThread]
    public static int Main(string[] args)
    {
        bool smoke=args.Contains("--smoke");
        try
        {
            var root=FindRoot();
            if(args.Contains("--rank-test")){
                JsonNode Data(string name)=>JsonNode.Parse(File.ReadAllText(Path.Combine(root,"client/data",name+".json")))!;
                var pool=Data("pool").AsObject();
                var styles=Data("styles").AsArray();
                var cases=JsonNode.Parse(Console.OpenStandardInput())!.AsArray();
                var values=new JsonArray(cases.Select(s=>Strategy.Rank(pool,styles,s!.AsObject())).ToArray());
                Console.OpenStandardOutput().Write(Encoding.UTF8.GetBytes(values.ToJsonString()));
                return 0;
            }
            using var gate=new Mutex(true,@"Local\ArkAuto-Windows"+(smoke?"-preview":""),out var first);
            if(!first)return smoke?3:ShowExisting();
            var app=new Application {ShutdownMode=ShutdownMode.OnMainWindowClose};
            var win=new Shell(root,smoke);
            return app.Run(win);
        }
        catch(Exception error){
            if(smoke||args.Contains("--rank-test"))Console.Error.WriteLine(error);
            else MessageBox.Show(error.GetBaseException().Message,"卫戍助手",MessageBoxButton.OK,MessageBoxImage.Error);
            return 1;
        }
    }
}
